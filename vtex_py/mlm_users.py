"""MultiM v2.26 user database (.USR) and mailbox/record file (.MSS/.MSG/.TXT) manager.

Reads and writes authentic 475-byte MultiM binary .USR files and multi-line
CP850 text mailbox/rubrique files (matching MULTIM.EXE / OB1 server conventions).
"""

from __future__ import annotations

import struct
import textwrap
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

MAILBOX_LINES_PER_MSG = 19
MAILBOX_BODY_LINES = 16
MAILBOX_MAX_COLS = 40

USR_RECORD_SIZE = 475
USR_OFF_CODE = 0        # String[8]  (9 bytes: len + 8 chars)
USR_OFF_PSEUDO = 9      # String[40] (41 bytes: len + 40 chars)
USR_OFF_PASS = 50       # String[40] (41 bytes: len + 40 chars)
USR_OFF_CNX = 266       # uint16 LE  (connection count)
USR_OFF_CUMUL = 268     # uint16 LE  (cumulative minutes)
USR_OFF_DATA_BASE = 270 # 5 x String[40] (41 bytes each: 270, 311, 352, 393, 434)
USR_DATA_STRIDE = 41
USR_DATA_COUNT = 5


def _read_pstr(buf: bytes, offset: int, max_len: int) -> str:
    if offset >= len(buf):
        return ""
    length = min(buf[offset], max_len, len(buf) - offset - 1)
    return buf[offset + 1 : offset + 1 + length].decode("cp850", errors="replace")


def _write_pstr(buf: bytearray, offset: int, max_len: int, value: str) -> None:
    encoded = value.encode("cp850", errors="replace")[:max_len]
    buf[offset] = len(encoded)
    buf[offset + 1 : offset + 1 + len(encoded)] = encoded
    for i in range(offset + 1 + len(encoded), offset + 1 + max_len):
        buf[i] = 0


@dataclass
class MailboxMessage:
    """One 19-line MultiM/OB1 mailbox message stored in `{code_id}.MSS`."""

    index: int  # 1-based message number
    recipient: str
    sender: str
    date: str
    body_lines: list[str] = field(default_factory=list)

    @property
    def body_text(self) -> str:
        # Trim trailing empty padding lines for clean display
        end = len(self.body_lines)
        while end > 0 and not self.body_lines[end - 1].strip():
            end -= 1
        return "\n".join(self.body_lines[:end])


def format_mailbox_body(
    body: str,
    max_lines: int = MAILBOX_BODY_LINES,
    max_cols: int = MAILBOX_MAX_COLS,
) -> list[str]:
    """Wrap and pad a plain-text message body to `max_lines` x `max_cols` for MultiM BAL."""
    out: list[str] = []
    for raw_line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not raw_line:
            out.append("")
        elif len(raw_line) <= max_cols:
            out.append(raw_line)
        else:
            wrapped = textwrap.wrap(
                raw_line,
                width=max_cols,
                break_long_words=True,
                break_on_hyphens=False,
                replace_whitespace=False,
                drop_whitespace=True,
            )
            out.extend(wrapped if wrapped else [""])
        if len(out) >= max_lines:
            break
    out = [ln[:max_cols] for ln in out[:max_lines]]
    while len(out) < max_lines:
        out.append("")
    return out


@dataclass
class UserRecord:
    """In-memory representation of a 475-byte MultiM .USR record."""

    code_id: str = ""          # 8-digit code (filename stem)
    pseudo: str = ""           # Display username
    password: str = ""         # User password ('code' in ^USER GET/PUT CODE)
    cnx: int = 0               # Connection counter
    cumul: int = 0             # Cumulative connection minutes
    userdata: list[str] = field(default_factory=lambda: [""] * USR_DATA_COUNT)
    raw_extra: Optional[bytes] = None  # Preserves untouched bytes 91..265 if loaded from disk

    @classmethod
    def from_bytes(cls, buf: bytes) -> UserRecord:
        if len(buf) < USR_RECORD_SIZE:
            buf = buf + b"\x00" * (USR_RECORD_SIZE - len(buf))
        rec = cls(
            code_id=_read_pstr(buf, USR_OFF_CODE, 8),
            pseudo=_read_pstr(buf, USR_OFF_PSEUDO, 40),
            password=_read_pstr(buf, USR_OFF_PASS, 40),
            cnx=struct.unpack_from("<H", buf, USR_OFF_CNX)[0],
            cumul=struct.unpack_from("<H", buf, USR_OFF_CUMUL)[0],
            userdata=[
                _read_pstr(buf, USR_OFF_DATA_BASE + i * USR_DATA_STRIDE, 40)
                for i in range(USR_DATA_COUNT)
            ],
            raw_extra=bytes(buf[91:266]),
        )
        return rec

    def to_bytes(self) -> bytes:
        buf = bytearray(USR_RECORD_SIZE)
        if self.raw_extra and len(self.raw_extra) == (266 - 91):
            buf[91:266] = self.raw_extra
        _write_pstr(buf, USR_OFF_CODE, 8, self.code_id)
        _write_pstr(buf, USR_OFF_PSEUDO, 40, self.pseudo)
        _write_pstr(buf, USR_OFF_PASS, 40, self.password)
        struct.pack_into("<H", buf, USR_OFF_CNX, max(0, min(65535, int(self.cnx))))
        struct.pack_into("<H", buf, USR_OFF_CUMUL, max(0, min(65535, int(self.cumul))))
        for i in range(USR_DATA_COUNT):
            val = self.userdata[i] if i < len(self.userdata) else ""
            _write_pstr(buf, USR_OFF_DATA_BASE + i * USR_DATA_STRIDE, 40, val)
        return bytes(buf)


class MultiMUserManager:
    """Manages MultiM .USR accounts in `usrdir`, compatible with existing OB1 BAL/ files."""

    def __init__(self, usrdir: Path) -> None:
        self.usrdir = usrdir
        self._pseudo_to_code: dict[str, str] = {}
        self._code_to_path: dict[str, Path] = {}
        self.current_user: Optional[UserRecord] = None
        self.current_path: Optional[Path] = None
        self.rescan()

    def set_usrdir(self, usrdir: Path) -> None:
        self.usrdir = usrdir
        self.rescan()

    def rescan(self) -> None:
        """Index all existing .USR files in `usrdir` so historic usernames map to exact codes."""
        self._pseudo_to_code.clear()
        self._code_to_path.clear()
        if not self.usrdir.is_dir():
            return
        try:
            entries = sorted(self.usrdir.iterdir(), key=lambda p: p.name.upper())
            for p in entries:
                if not p.is_file() or p.suffix.lower() != ".usr":
                    continue
                try:
                    raw = p.read_bytes()
                except OSError:
                    continue
                if len(raw) < USR_OFF_CUMUL + 2:
                    continue
                rec = UserRecord.from_bytes(raw)
                code = rec.code_id or p.stem
                if code:
                    code_key = code.upper()
                    existing = self._code_to_path.get(code_key)
                    # Prefer the canonical `<code_id>.USR` file over older renamed copies
                    if existing is None or p.stem.upper() == code_key:
                        self._code_to_path[code_key] = p.resolve()
                if rec.pseudo:
                    self._pseudo_to_code[rec.pseudo.strip().upper()] = code
        except OSError:
            pass

    def code_for_pseudo(self, pseudo: str) -> str:
        """Return the 8-digit user code for `pseudo` (exact match for existing .USR files)."""
        key = pseudo.strip().upper()
        if not key:
            return "00000000"
        if key in self._pseudo_to_code:
            return self._pseudo_to_code[key]
        # Deterministic 8-digit code for new users, avoiding collisions
        h = zlib.crc32(key.encode("cp850", errors="replace")) % 100_000_000
        code = f"{h:08d}"
        while code in self._code_to_path:
            h = (h + 1) % 100_000_000
            code = f"{h:08d}"
        return code

    def _path_for_code(self, code: str) -> Path:
        key = code.strip().upper()
        if key in self._code_to_path:
            return self._code_to_path[key]
        return (self.usrdir / f"{code.strip()}.USR").resolve()

    def load_by_code(self, code: str) -> Optional[UserRecord]:
        p = self._path_for_code(code)
        if not p.is_file():
            return None
        try:
            raw = p.read_bytes()
        except OSError:
            return None
        if len(raw) < USR_OFF_CUMUL + 2:
            return None
        return UserRecord.from_bytes(raw)

    def save_record(self, rec: UserRecord) -> Path:
        self.usrdir.mkdir(parents=True, exist_ok=True)
        p = self._path_for_code(rec.code_id)
        p.write_bytes(rec.to_bytes())
        self._code_to_path[rec.code_id.upper()] = p
        if rec.pseudo:
            self._pseudo_to_code[rec.pseudo.strip().upper()] = rec.code_id
        return p

    # --- ^USER (^222) operations ---

    def init_user(self, pseudo: str) -> UserRecord:
        clean = pseudo.strip()
        code = self.code_for_pseudo(clean)
        rec = UserRecord(code_id=code, pseudo=clean, password="", cnx=1, cumul=0)
        self.current_user = rec
        self.current_path = self._path_for_code(code)
        return rec

    def open_user(self) -> bool:
        """Open existing .USR file for `current_user`. Returns True if found, False if new."""
        if self.current_user is None:
            return False
        existing = self.load_by_code(self.current_user.code_id)
        if existing is None:
            # Create the new user file on disk so subsequent ^USER PUT works immediately
            self.save_record(self.current_user)
            return False
        existing.cnx += 1
        self.current_user = existing
        self.current_path = self.save_record(existing)
        return True

    def release_user(self) -> None:
        if self.current_user is not None:
            self.save_record(self.current_user)
        self.current_user = None
        self.current_path = None

    def get_field(self, field_name: str, index: int = 1) -> tuple[str, Optional[float]]:
        """Read field from current user. Returns (str_val, numeric_val_or_None)."""
        rec = self.current_user
        if rec is None:
            return "", 0.0
        return self._extract_field(rec, field_name, index)

    def put_field(self, field_name: str, value: str, index: int = 1) -> None:
        if self.current_user is None:
            return
        self._assign_field(self.current_user, field_name, value, index)
        self.save_record(self.current_user)

    def read_field_by_code(
        self, code: str, field_name: str, index: int = 1
    ) -> Optional[tuple[str, Optional[float]]]:
        rec = self.load_by_code(code)
        if rec is None:
            return None
        return self._extract_field(rec, field_name, index)

    def write_field_by_code(
        self, code: str, field_name: str, value: str, index: int = 1
    ) -> bool:
        rec = self.load_by_code(code)
        if rec is None:
            return False
        self._assign_field(rec, field_name, value, index)
        self.save_record(rec)
        if self.current_user is not None and self.current_user.code_id == rec.code_id:
            self.current_user = rec
        return True

    def delete_by_code(self, code: str) -> bool:
        p = self._path_for_code(code)
        if not p.is_file():
            return False
        rec = self.load_by_code(code)
        try:
            p.unlink()
        except OSError:
            return False
        self._code_to_path.pop(code.strip().upper(), None)
        if rec and rec.pseudo:
            self._pseudo_to_code.pop(rec.pseudo.strip().upper(), None)
        return True

    def list_all_users(self) -> list[UserRecord]:
        """Return all valid .USR accounts currently stored in `usrdir`, sorted by pseudo."""
        self.rescan()
        records: list[UserRecord] = []
        for path in self._code_to_path.values():
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            if len(raw) < USR_OFF_CUMUL + 2:
                continue
            rec = UserRecord.from_bytes(raw)
            if not rec.code_id:
                rec.code_id = path.stem
            records.append(rec)
        records.sort(key=lambda r: (r.pseudo.lower(), r.code_id))
        return records

    def mailbox_file_path(self, code_id: str, ext: str = ".MSS") -> Path:
        """Resolve existing `{code_id}{ext}` case-insensitively in `usrdir`, or default uppercase path."""
        clean_ext = ext if ext.startswith(".") else f".{ext}"
        target = f"{code_id.strip().lower()}{clean_ext.lower()}"
        if self.usrdir.is_dir():
            try:
                for child in self.usrdir.iterdir():
                    if child.is_file() and child.name.lower() == target:
                        return child.resolve()
            except OSError:
                pass
        return (self.usrdir / f"{code_id.strip()}{clean_ext.upper()}").resolve()

    def has_unread_mail(self, code_id: str) -> bool:
        """Return True if the unread-mail flag `{code_id}.MSG` exists."""
        return self.mailbox_file_path(code_id, ".MSG").is_file()

    def mailbox_message_count(
        self, code_id: str, lines_per_msg: int = MAILBOX_LINES_PER_MSG
    ) -> int:
        """Return number of messages in `{code_id}.MSS` inside `usrdir`."""
        mss = self.mailbox_file_path(code_id, ".MSS")
        if not mss.is_file():
            return 0
        try:
            return len(read_text_lines(mss)) // max(1, lines_per_msg)
        except OSError:
            return 0

    def read_mailbox_messages(
        self, code_id: str, lines_per_msg: int = MAILBOX_LINES_PER_MSG
    ) -> list[MailboxMessage]:
        """Parse all messages in `{code_id}.MSS` (19 lines per message in OB1)."""
        mss = self.mailbox_file_path(code_id, ".MSS")
        if not mss.is_file():
            return []
        try:
            lines = read_text_lines(mss)
        except OSError:
            return []
        stride = max(4, lines_per_msg)
        messages: list[MailboxMessage] = []
        for idx, start in enumerate(range(0, len(lines), stride), start=1):
            chunk = lines[start : start + stride]
            if len(chunk) < 3:
                continue
            recipient = chunk[0].strip()
            sender = chunk[1].strip()
            date_str = chunk[2].strip()
            body = list(chunk[3:])
            while len(body) < stride - 3:
                body.append("")
            messages.append(
                MailboxMessage(
                    index=idx,
                    recipient=recipient,
                    sender=sender,
                    date=date_str,
                    body_lines=body,
                )
            )
        return messages

    def append_mailbox_message(
        self,
        code_id: str,
        recipient: str,
        sender: str,
        body: str,
        date_str: Optional[str] = None,
        mark_unread: bool = True,
        lines_per_msg: int = MAILBOX_LINES_PER_MSG,
    ) -> MailboxMessage:
        """Append a 19-line MultiM message to `{code_id}.MSS` and optionally touch `{code_id}.MSG`."""
        self.usrdir.mkdir(parents=True, exist_ok=True)
        mss = self.mailbox_file_path(code_id, ".MSS")
        existing = read_text_lines(mss) if mss.is_file() else []
        stride = max(4, lines_per_msg)
        # Ensure existing file aligns cleanly on a message boundary
        rem = len(existing) % stride
        if rem != 0:
            existing.extend([""] * (stride - rem))

        clean_recipient = recipient.strip()[:12]
        clean_sender = (sender.strip() or "Sysop")[:12]
        clean_date = (date_str.strip() if date_str else datetime.now().strftime("%d/%m/%Y"))[:10]
        body_lines = format_mailbox_body(body, max_lines=stride - 3, max_cols=MAILBOX_MAX_COLS)

        new_block = [clean_recipient, clean_sender, clean_date] + body_lines
        existing.extend(new_block)
        write_text_lines(mss, existing)

        if mark_unread:
            msg_flag = self.mailbox_file_path(code_id, ".MSG")
            if not msg_flag.is_file():
                msg_flag.write_bytes(b"")

        return MailboxMessage(
            index=len(existing) // stride,
            recipient=clean_recipient,
            sender=clean_sender,
            date=clean_date,
            body_lines=body_lines,
        )

    def delete_mailbox_message(
        self, code_id: str, msg_index_1based: int, lines_per_msg: int = MAILBOX_LINES_PER_MSG
    ) -> bool:
        """Delete a single message (1-based index) from `{code_id}.MSS`."""
        mss = self.mailbox_file_path(code_id, ".MSS")
        if not mss.is_file():
            return False
        lines = read_text_lines(mss)
        stride = max(4, lines_per_msg)
        start = (msg_index_1based - 1) * stride
        if start < 0 or start >= len(lines):
            return False
        del lines[start : start + stride]
        write_text_lines(mss, lines)
        return True

    def update_password(self, code_id: str, new_password: str) -> bool:
        """Change password for `code_id` in `.USR` (and active session if logged in)."""
        return self.write_field_by_code(code_id, "code", new_password)

    def delete_user_account(self, code_id: str, delete_mailbox: bool = True) -> bool:
        """Delete a user's `.USR` record(s) and optionally their `.MSS`/`.MSG` mailbox files."""
        code_up = code_id.strip().upper()
        deleted = self.delete_by_code(code_id)

        # Also clean up any older duplicate .USR copies sharing the same internal code_id
        if self.usrdir.is_dir():
            try:
                for p in list(self.usrdir.iterdir()):
                    if not p.is_file() or p.suffix.lower() != ".usr":
                        continue
                    try:
                        raw = p.read_bytes()
                    except OSError:
                        continue
                    if len(raw) >= USR_OFF_CUMUL + 2:
                        rec = UserRecord.from_bytes(raw)
                        if (rec.code_id or p.stem).strip().upper() == code_up:
                            try:
                                p.unlink()
                                deleted = True
                            except OSError:
                                pass
            except OSError:
                pass

        if delete_mailbox:
            for ext in (".MSS", ".MSG"):
                mf = self.mailbox_file_path(code_id, ext)
                if mf.is_file():
                    try:
                        mf.unlink()
                    except OSError:
                        pass

        if (
            self.current_user is not None
            and self.current_user.code_id.strip().upper() == code_up
        ):
            self.current_user = None
            self.current_path = None

        self.rescan()
        return deleted

    @staticmethod
    def _extract_field(
        rec: UserRecord, field_name: str, index: int
    ) -> tuple[str, Optional[float]]:
        fn = field_name.upper()
        if fn == "CODE":
            return rec.password, None
        if fn == "PSEUDO":
            return rec.pseudo, None
        if fn == "CNX":
            return str(rec.cnx), float(rec.cnx)
        if fn == "CUMUL":
            return str(rec.cumul), float(rec.cumul)
        if fn == "USERDATA":
            idx = max(1, min(USR_DATA_COUNT, index)) - 1
            return rec.userdata[idx], None
        return "", None

    @staticmethod
    def _assign_field(
        rec: UserRecord, field_name: str, value: str, index: int
    ) -> None:
        fn = field_name.upper()
        if fn == "CODE":
            rec.password = value
        elif fn == "PSEUDO":
            rec.pseudo = value
        elif fn == "CNX":
            try:
                rec.cnx = int(float(value))
            except ValueError:
                pass
        elif fn == "CUMUL":
            try:
                rec.cumul = int(float(value))
            except ValueError:
                pass
        elif fn == "USERDATA":
            idx = max(1, min(USR_DATA_COUNT, index)) - 1
            rec.userdata[idx] = value


# --- MultiM text/mailbox record file helpers (CP850, CRLF) ---

def read_text_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    raw = path.read_bytes()
    eof = raw.find(0x1A)
    if eof >= 0:
        raw = raw[:eof]
    return raw.decode("cp850", errors="replace").splitlines()


def write_text_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\r\n".join(lines) + ("\r\n" if lines else "")
    path.write_bytes(text.encode("cp850", errors="replace"))
