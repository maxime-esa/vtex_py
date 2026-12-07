"""MultiM v2.26 user database (.USR) and mailbox/record file (.MSS/.MSG/.TXT) manager.

Reads and writes authentic 475-byte MultiM binary .USR files and multi-line
CP850 text mailbox/rubrique files (matching MULTIM.EXE / OB1 server conventions).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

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

    def mailbox_message_count(self, code_id: str, lines_per_msg: int = 19) -> int:
        """Return number of messages in `{code_id}.MSS` inside `usrdir`."""
        if not self.usrdir.is_dir():
            return 0
        target = f"{code_id.strip().lower()}.mss"
        try:
            for child in self.usrdir.iterdir():
                if child.is_file() and child.name.lower() == target:
                    return len(read_text_lines(child)) // max(1, lines_per_msg)
        except OSError:
            pass
        return 0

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
