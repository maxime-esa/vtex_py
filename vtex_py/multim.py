"""MultiM (v2.26) script parser and Videotex sequence compiler.

Supports MultiM multi-page animation scripts (^DESSIN / ^DESSINB) as well as
MultiM Videotex drawing scripts (.DES / .MLM) using both symbolic commands
(^LOCATE, ^FF, ^GRAPH, ^*, ^$, ^REP, ^AFFICHE, etc.) and numeric command IDs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .vdtdisp import ibm_vdt

# Raw Videotex extensions that should not be mistaken for MultiM scripts
RAW_VDT_EXTENSIONS = frozenset({".vdt", ".pag", ".vtx"})

# MultiM luminance-ordered color digit (0..7) -> Videotex ESC offset (0..7)
# 0=Noir(0), 1=Bleu(4), 2=Rouge(1), 3=Magenta(5), 4=Vert(2), 5=Cyan(6), 6=Jaune(3), 7=Blanc(7)
MULTIM_TO_VDT_COLOR: tuple[int, ...] = (0, 4, 1, 5, 2, 6, 3, 7)

# MultiM 2.26 numeric command IDs (from MULTIM.CMD) -> canonical uppercase command name
MULTIM_ID_TO_CMD: dict[int, str] = {
    1: "BEL",
    2: "CLS",
    3: "LIGNE",
    4: "LOCATE",
    5: "CR",
    6: "VT",
    7: "LF",
    8: "BS",
    9: "HT",
    10: "CON",
    11: "COFF",
    12: "CAN",
    13: "GRAPH",
    14: "TEXTE",
    18: "DELAY",
    19: "EFFACE",
    20: "REP",
    21: "SEPARE",
    22: "PLEIN",
    23: "$",
    24: "SS2",
    25: "ESC",
    26: "RS",
    27: "US",
    32: "RON",
    33: "ROFF",
    34: "PRO1",
    35: "PRO2",
    36: "PRO3",
    37: "BOITE",
    38: "*",
    39: "PAUSE",
    40: "AFFICHE",
    46: "DESSIN",
    48: "DEMASQUE",
    49: "MASQUE",
    50: "END.",
    96: "DRCS",
    99: "FIN",
    118: "REM",
    142: "HOR",
    143: "VER",
    144: "CADRE",
}

# Known MultiM command prefixes that identify a text file as a MultiM script
_MULTIM_LEADING_RE = re.compile(
    r"^\s*\^(?:"
    r"DESSINB?|AFFICHE|CLS|FF|LOCATE|LIGNE|GRAPH|TEXTE|DELAY|PAUSE|EFFACE|"
    r"REP|SEPARE|PLEIN|MASQUE|DEMASQUE|BOITE|CADRE|HOR|VER|DRCS|REM|C\b|"
    r"CON|COFF|CAN|BEL|BS|HT|LF|VT|CR|ESC|SS2|RS|US|RON|ROFF|FIN|END\.|"
    r"\*|\$|\s*\d+\b|[A-Za-z_][A-Za-z0-9_]*:"
    r")",
    re.IGNORECASE,
)

# Function-key dispatch lines that appear between ^DESSIN / ^MENU / ^INPUT and ^FIN
_FUNC_KEY_PREFIXES = (
    "SOMMAIRE",
    "SOM",
    "SUITE",
    "SUI",
    "RETOUR",
    "RET",
    "ENVOI",
    "ENV",
    "GUIDE",
    "GUI",
    "ANNULATION",
    "ANN",
    "CORRECTION",
    "COR",
    "REPETITION",
    "REP",
    "CONNEXION",
    "CON",
    "FIN",
)

# Simple single-byte / fixed-sequence MultiM Videotex commands
_FIXED_VDT_CMDS: dict[str, bytes] = {
    "BEL": b"\x07",
    "BS": b"\x08",
    "HT": b"\x09",
    "LF": b"\x0a",
    "VT": b"\x0b",
    "CLS": b"\x0c",
    "FF": b"\x0c",
    "CR": b"\x0d",
    "GRAPH": b"\x0e",
    "TEXTE": b"\x0f",
    "CON": b"\x11",
    "COFF": b"\x14",
    "CAN": b"\x18",
    "SS2": b"\x19",
    "ESC": b"\x1b",
    "RS": b"\x1e",
    "US": b"\x1f",
    "PLEIN": b"\x1bY",
    "SEPARE": b"\x1bZ",
    "MASQUE": b"\x1bX",
    "DEMASQUE": b"\x1b_",
    "RON": b"\x1b:iC",
    "ROFF": b"\x1b:jC",
    "PRO1": b"\x1b9",
    "PRO2": b"\x1b:",
    "PRO3": b"\x1b;",
}

_NUMERIC_EXT_RE = re.compile(r"^\.\d{1,3}$")


@dataclass
class MultiMFrame:
    """One Videotex step/frame inside a MultiM sequence or drawing script."""

    label: str
    data: bytes
    source_path: Optional[Path] = None
    delay_ms: int = 0
    pause: bool = False

    @property
    def clears_screen(self) -> bool:
        return 0x0C in self.data


@dataclass
class MultiMProgram:
    """Parsed MultiM animation sequence or drawing script."""

    path: Path
    title: str
    frames: list[MultiMFrame]
    loop: bool = False
    is_sequence: bool = False
    referenced_files: set[Path] | None = None

    @property
    def total_bytes(self) -> int:
        return sum(len(f.data) for f in self.frames)


def strip_multim_eof(raw: bytes) -> bytes:
    """Trim MultiM captured page data at the 0xFF end-of-page marker.

    MultiM's RECUPERATION saves captured Videotex pages in 128-byte blocks
    terminated by 0xFF and padded with 0x00 bytes. Standard 7-bit Videotex
    streams never contain 0xFF.
    """
    ff_idx = raw.find(0xFF)
    if ff_idx >= 0:
        return raw[:ff_idx]
    return raw


def load_vdt_bytes(path: Path) -> bytes:
    """Read raw Videotex bytes from a .VDT or MultiM .NNN file."""
    raw = path.read_bytes()
    if _NUMERIC_EXT_RE.match(path.suffix) or 0xFF in raw:
        return strip_multim_eof(raw)
    return raw


def _resolve_ci(directory: Path, filename: str) -> Optional[Path]:
    """Resolve a filename inside directory case-insensitively (for DOS paths on Linux)."""
    # Strip optional leading '*' (MultiM cache flag in ^AFFICHE *file.vdt)
    clean = filename.lstrip("*").strip()
    if not clean:
        return None
    direct = directory / clean
    if direct.is_file():
        return direct.resolve()
    target_lower = clean.lower()
    try:
        for child in directory.iterdir():
            if child.name.lower() == target_lower and child.is_file():
                return child.resolve()
    except OSError:
        return None
    return None


def _resolve_sequence_page(directory: Path, base_name: str, page_num: int) -> Optional[Path]:
    """Find {base_name}.{page_num:03d} (or unpadded) case-insensitively."""
    for ext in (f"{page_num:03d}", str(page_num)):
        found = _resolve_ci(directory, f"{base_name}.{ext}")
        if found is not None:
            return found
    return None


def is_multim_script(path: Path) -> bool:
    """Heuristically detect whether `path` is a MultiM text script rather than raw Videotex."""
    if not path.is_file():
        return False
    suffix = path.suffix.lower()
    if suffix in RAW_VDT_EXTENSIONS or _NUMERIC_EXT_RE.match(suffix):
        return False
    # Skip obvious non-MultiM binary / archive / text doc extensions
    if suffix in (".zip", ".exe", ".ovr", ".com", ".tpu", ".pas", ".txt", ".doc", ".hlp", ".png", ".jpg"):
        return False

    try:
        head = path.read_bytes()[:4096]
    except OSError:
        return False
    if not head:
        return False

    # Raw Videotex files contain C0 control bytes (0x0C, 0x0E, 0x12, 0x18, 0x1B, 0x1F, etc.)
    for b in head:
        if b < 32 and b not in (9, 10, 13, 26):
            return False

    text = head.decode("cp850", errors="replace")
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        return bool(_MULTIM_LEADING_RE.match(stripped))
    return False


def _encode_star_attr(spec: str) -> bytes:
    """Compile MultiM ^*XXIHCSM attribute shorthand into Videotex ESC sequences.

    Examples from MultiM scripts:
      ^*1        -> fg blue (ESC D)
      ^*-7       -> bg white (ESC W)
      ^*71       -> fg white, bg blue (ESC G ESC T)
      ^*--I      -> inverse (ESC ])
      ^*---H     -> double height (ESC M)
      ^*---G     -> double size (ESC O)
      ^*----C    -> blinking (ESC H)
      ^*40IH     -> fg green, bg black, inverse, double height
    """
    out = bytearray()
    s = spec.upper()
    i = 0
    n = len(s)
    slot = 0  # 0=fg, 1=bg, 2=inv, 3=size, 4=blink, 5=underline, 6=mask

    while i < n:
        ch = s[i]
        i += 1
        if ch == "-":
            slot += 1
            continue
        if "0" <= ch <= "7":
            c_vdt = MULTIM_TO_VDT_COLOR[int(ch)]
            if slot == 0:
                out.extend((0x1B, 0x40 + c_vdt))
                slot = 1
            elif slot == 1:
                out.extend((0x1B, 0x50 + c_vdt))
                slot = 2
            else:
                # Fallback if extra digit appears
                out.extend((0x1B, 0x40 + c_vdt))
            continue

        # Flag letters (valid both positionally and directly)
        if ch == "I":
            out.extend((0x1B, 0x5D))  # Inverse
            slot = max(slot + 1, 3)
        elif ch == "H":
            out.extend((0x1B, 0x4D))  # Double height
            slot = max(slot + 1, 4)
        elif ch == "L":
            out.extend((0x1B, 0x4E))  # Double width
            slot = max(slot + 1, 4)
        elif ch == "G":
            out.extend((0x1B, 0x4F))  # Double size (Grande)
            slot = max(slot + 1, 4)
        elif ch == "C":
            out.extend((0x1B, 0x48))  # Blinking (Clignotant)
            slot = max(slot + 1, 5)
        elif ch == "F":
            out.extend((0x1B, 0x49))  # Fixed / Stable
            slot = max(slot + 1, 5)
        elif ch == "S":
            out.extend((0x1B, 0x5A))  # Underline / Disjoint (Séparé)
            slot = max(slot + 1, 6)
        elif ch == "P":
            out.extend((0x1B, 0x59))  # No underline / Joint (Plein)
            slot = max(slot + 1, 6)
        elif ch == "M":
            out.extend((0x1B, 0x58))  # Mask
            slot = max(slot + 1, 7)
        elif ch == "D":
            out.extend((0x1B, 0x5F))  # Unmask (Démasqué)
            slot = max(slot + 1, 7)
        elif ch == "N":
            # 'N' resets the attribute corresponding to its positional slot
            if slot <= 2:
                out.extend((0x1B, 0x5C))  # Normal polarity (non-inverse)
            elif slot == 3:
                out.extend((0x1B, 0x4C))  # Normal size
            elif slot == 4:
                out.extend((0x1B, 0x49))  # Normal (fixed/non-blinking)
            else:
                out.extend((0x1B, 0x4C))
            slot += 1

    return bytes(out)


def _encode_literal_bytes(raw_chunk: bytes) -> bytes:
    """Convert raw CP850 literal text from a MultiM script to 7-bit Videotex bytes."""
    out = bytearray()
    for b in raw_chunk:
        if b < 128:
            out.append(b)
        else:
            mapped = ibm_vdt(b)
            if mapped:
                out.extend(mapped)
    return bytes(out)


def _parse_int(tok: str, default: int = 0) -> int:
    try:
        return int(tok)
    except ValueError:
        return default


def _draw_box_vdt(col: int, row: int, w: int, h: int, color: int) -> bytes:
    """Approximate MultiM ^BOITE col row width height color as Videotex bytes."""
    out = bytearray()
    c_vdt = MULTIM_TO_VDT_COLOR[color & 7]
    for r in range(row, min(25, row + h)):
        out.extend((0x1F, 64 + r, 64 + max(1, col)))
        out.extend((0x1B, 0x50 + c_vdt))
        out.append(0x20)
        if w > 1:
            rem = w - 1
            while rem > 0:
                chunk = min(63, rem)
                out.extend((0x12, 0x40 + chunk))
                rem -= chunk
    return bytes(out)


def parse_multim_script(path: Path) -> MultiMProgram:
    """Parse a MultiM script (.MLM, .DES, or extensionless like GEN/DOLLAR) into frames."""
    raw = path.read_bytes()
    # Strip trailing DOS EOF (^Z)
    eof_idx = raw.find(0x1A)
    if eof_idx >= 0:
        raw = raw[:eof_idx]

    base_dir = path.parent
    frames: list[MultiMFrame] = []
    referenced: set[Path] = set()
    buf = bytearray()
    is_loop = False
    is_sequence = False
    in_key_block = False

    def flush_buf(label: str | None = None, delay_ms: int = 0, pause: bool = False) -> None:
        nonlocal buf
        if buf or delay_ms > 0 or pause:
            frames.append(
                MultiMFrame(
                    label=label or f"{path.name} #{len(frames) + 1}",
                    data=bytes(buf),
                    source_path=path,
                    delay_ms=delay_ms,
                    pause=pause,
                )
            )
            buf = bytearray()

    lines = raw.splitlines()
    for raw_line in lines:
        line_str = raw_line.decode("latin1")
        stripped = line_str.strip()
        if not stripped:
            continue

        # Inside a key-dispatch block following ^DESSIN / ^MENU / ^INPUT until ^FIN
        if in_key_block:
            up = stripped.upper()
            if up.startswith("^FIN") or re.match(r"^\^\s*99\b", up):
                in_key_block = False
                continue
            first_word = up.split()[0] if up.split() else ""
            if first_word in _FUNC_KEY_PREFIXES or first_word.startswith("*"):
                continue
            in_key_block = False

        # Process commands and literal text along the line
        pos = 0
        length = len(raw_line)
        stop_program = False

        while pos < length:
            # Skip whitespace only when looking for a ^ command
            if raw_line[pos : pos + 1] in (b" ", b"\t"):
                # Check if next non-space token starts with '^'
                j = pos
                while j < length and raw_line[j : j + 1] in (b" ", b"\t"):
                    j += 1
                if j < length and raw_line[j : j + 1] == b"^":
                    pos = j
                elif j == length:
                    break

            if raw_line[pos : pos + 1] != b"^":
                # Literal text until next '^' or ';' terminator
                # Note: in MultiM .DES files, literal lines end with ';'
                # (e.g. `~;` or `Perdu? Nouveau? Tape [GUIDE];`).
                semi = raw_line.find(b";", pos)
                caret = raw_line.find(b"^", pos)
                # If the line ends with ';', emit everything before ';' literally
                # (even if the literal text itself contains '^', e.g., graphic/text chars)
                if raw_line.endswith(b";") and (caret == -1 or semi == length - 1):
                    lit = raw_line[pos : length - 1]
                    buf.extend(_encode_literal_bytes(lit))
                    break
                if semi >= 0 and (caret == -1 or semi < caret):
                    lit = raw_line[pos:semi]
                    buf.extend(_encode_literal_bytes(lit))
                    pos = semi + 1
                    continue
                if caret >= 0:
                    lit = raw_line[pos:caret]
                    buf.extend(_encode_literal_bytes(lit))
                    pos = caret
                    continue
                # Plain text to end of line
                buf.extend(_encode_literal_bytes(raw_line[pos:]))
                break

            # Parse '^' command
            pos += 1  # consume '^'
            if pos >= length:
                break

            def consume_cmd_sep() -> None:
                nonlocal pos
                if pos < length and raw_line[pos : pos + 1] == b" ":
                    pos += 1

            ch = chr(raw_line[pos])

            # Shorthand: ^*XXIHCSM
            if ch == "*":
                pos += 1
                start = pos
                while pos < length and raw_line[pos : pos + 1] not in (b" ", b"\t", b"^", b";"):
                    pos += 1
                spec = raw_line[start:pos].decode("latin1")
                buf.extend(_encode_star_attr(spec))
                consume_cmd_sep()
                continue

            # Shorthand: ^$HEX
            if ch == "$":
                pos += 1
                start = pos
                while pos < length and raw_line[pos : pos + 1] not in (b" ", b"\t", b"^", b";"):
                    pos += 1
                hex_str = raw_line[start:pos].decode("latin1")
                try:
                    buf.extend(bytes.fromhex(hex_str))
                except ValueError:
                    pass
                consume_cmd_sep()
                continue

            # Numeric command ID: ^ 46 ... or ^118 ...
            while pos < length and raw_line[pos : pos + 1] == b" ":
                pos += 1
            start = pos
            while pos < length and raw_line[pos : pos + 1] not in (b" ", b"\t", b"^", b";"):
                pos += 1
            tok = raw_line[start:pos].decode("latin1")
            if not tok:
                continue

            # Label definition like ^DEBUT:
            if tok.endswith(":"):
                continue

            if tok.isdigit():
                cmd = MULTIM_ID_TO_CMD.get(int(tok), "")
            else:
                cmd = tok.upper()

            def read_args(count: int) -> list[str]:
                nonlocal pos
                args: list[str] = []
                for _ in range(count):
                    while pos < length and raw_line[pos : pos + 1] in (b" ", b"\t"):
                        pos += 1
                    if pos >= length or raw_line[pos : pos + 1] in (b"^", b";"):
                        break
                    a_start = pos
                    while pos < length and raw_line[pos : pos + 1] not in (b" ", b"\t", b"^", b";"):
                        pos += 1
                    args.append(raw_line[a_start:pos].decode("latin1"))
                return args

            if cmd in ("REM", "C"):
                break  # Comment to end of line

            if cmd == "END.":
                stop_program = True
                break

            if cmd == "FIN":
                in_key_block = False
                consume_cmd_sep()
                continue

            if cmd in _FIXED_VDT_CMDS:
                buf.extend(_FIXED_VDT_CMDS[cmd])
                consume_cmd_sep()
                continue

            if cmd in ("DESSIN", "DESSINB"):
                flush_buf()
                args = read_args(3)
                if len(args) >= 3:
                    base_name = args[0]
                    p1 = _parse_int(args[1], 1)
                    p2 = _parse_int(args[2], p1)
                    step = 1 if p2 >= p1 else -1
                    for page_num in range(p1, p2 + step, step):
                        page_path = _resolve_sequence_page(base_dir, base_name, page_num)
                        if page_path is not None:
                            referenced.add(page_path)
                            data = load_vdt_bytes(page_path)
                            frames.append(
                                MultiMFrame(
                                    label=page_path.name,
                                    data=data,
                                    source_path=page_path,
                                )
                            )
                    is_sequence = True
                    if cmd == "DESSINB":
                        is_loop = True
                in_key_block = True
                consume_cmd_sep()
                continue

            if cmd == "AFFICHE":
                args = read_args(1)
                if args:
                    page_path = _resolve_ci(base_dir, args[0])
                    if page_path is not None:
                        referenced.add(page_path)
                        buf.extend(load_vdt_bytes(page_path))
                consume_cmd_sep()
                continue

            if cmd == "LOCATE":
                args = read_args(2)
                if len(args) == 2:
                    col = max(1, min(40, _parse_int(args[0], 1)))
                    row = max(0, min(24, _parse_int(args[1], 1)))
                    buf.extend((0x1F, 64 + row, 64 + col))
                consume_cmd_sep()
                continue

            if cmd == "LIGNE":
                args = read_args(1)
                if args:
                    row = max(0, min(24, _parse_int(args[0], 1)))
                    buf.extend((0x1F, 64 + row, 65))
                consume_cmd_sep()
                continue

            if cmd == "REP":
                args = read_args(1)
                if args:
                    count = max(0, _parse_int(args[0], 0))
                    while count > 0:
                        chunk = min(63, count)
                        buf.extend((0x12, 0x40 + chunk))
                        count -= chunk
                consume_cmd_sep()
                continue

            if cmd == "EFFACE":
                args = read_args(2)
                if len(args) == 2:
                    r1 = max(1, min(24, _parse_int(args[0], 1)))
                    r2 = max(1, min(24, _parse_int(args[1], r1)))
                    for r in range(r1, r2 + 1):
                        buf.extend((0x1F, 64 + r, 65, 0x18))
                consume_cmd_sep()
                continue

            if cmd == "BOITE":
                args = read_args(5)
                if len(args) == 5:
                    buf.extend(
                        _draw_box_vdt(
                            _parse_int(args[0], 1),
                            _parse_int(args[1], 1),
                            _parse_int(args[2], 1),
                            _parse_int(args[3], 1),
                            _parse_int(args[4], 7),
                        )
                    )
                consume_cmd_sep()
                continue

            if cmd == "DELAY":
                args = read_args(1)
                val = _parse_int(args[0], 50) if args else 50
                # MultiM delay units (~10ms ticks)
                flush_buf(delay_ms=max(50, val * 10))
                is_sequence = True
                consume_cmd_sep()
                continue

            if cmd == "PAUSE":
                flush_buf(pause=True)
                consume_cmd_sep()
                continue

            if cmd in ("MENU", "INPUT", "EDIT", "LISTE"):
                in_key_block = True
                break

            # Unknown or server-only MultiM command: skip rest of token
            consume_cmd_sep()
            continue

        if stop_program:
            break

    flush_buf(label=path.name if not frames else None)

    if not frames:
        frames.append(MultiMFrame(label=path.name, data=b"", source_path=path))

    return MultiMProgram(
        path=path.resolve(),
        title=path.name,
        frames=frames,
        loop=is_loop,
        is_sequence=is_sequence or len(frames) > 1,
        referenced_files=referenced,
    )
