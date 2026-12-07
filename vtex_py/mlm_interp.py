"""Complete MultiM v2.26 parser and event-driven local Minitel server interpreter.

Executes MultiM .MLM programs (such as the OB1 Minitel server) using VTEX's
Minitel 2 Videotex renderer, user manager (.USR), and mailbox/record files.
"""

from __future__ import annotations

import datetime
import random
import re
import shutil
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Callable, Optional

from .mlm_users import MultiMUserManager, read_text_lines, write_text_lines
from .multim import (
    MULTIM_ID_TO_CMD,
    MULTIM_TO_VDT_COLOR,
    _draw_box_vdt,
    _encode_star_attr,
    load_vdt_bytes,
)
from .vdtdisp import ibm_vdt

# Complete command ID -> canonical uppercase name mapping (MULTIM.CMD v2.26)
FULL_ID_TO_CMD: dict[int, str] = {
    **MULTIM_ID_TO_CMD,
    15: "FINDFIRST",
    16: "FINDNEXT",
    17: "NAPPEL",
    28: "SUPL",
    29: "INSL",
    30: "MIXTE",
    31: "VIDEOTEX",
    41: "GOTO",
    42: "MENU",
    43: "INPUT",
    44: "CLE",
    45: "LISTE",
    47: "CD",
    51: "EDIT",
    52: "IMPRIME",
    53: "COMPDATES",
    54: "CMONTH",
    55: "DOW",
    56: "IFSERVEUR",
    57: "PUTNOM",
    58: "OPENIN",
    59: "IFNOCODE",
    60: "PUTCODE",
    61: "IFBADCODE",
    62: "MERGEBOX",
    63: "MAKEBOX",
    64: "MAKECODE",
    65: "DELETEBOX",
    66: "MERGED",
    67: "CALCDATE",
    68: "SYN",
    69: "CLR",
    70: "ADD",
    71: "SUB",
    72: "IFX<",
    73: "IFX>",
    74: "IFX<=",
    75: "IFX>=",
    76: "IFX<>",
    77: "DOS",
    78: "STORE",
    79: "RECALL",
    80: "BLANK",
    81: "DISPLAY",
    82: "IFA<",
    83: "IFA>",
    84: "IFA<=",
    85: "IFA>=",
    86: "IFA<>",
    87: "ERA",
    88: "REN",
    89: "MULT",
    90: "DIV",
    91: "PRT",
    92: "GOSUB",
    93: "RETURN",
    94: "SERVICE",
    95: "QUIT",
    97: "PUT",
    98: "IFVOIE=",
    100: "FLUSH",
    101: "ONTIMER",
    102: "NOTIMER",
    103: "ALEA",
    104: "SAVEA",
    105: "DIAL",
    106: "SOUND",
    107: "NOSOUND",
    108: "MAJ",
    109: "MIN",
    110: "SEARCH",
    111: "MID",
    112: "ATOX",
    113: "XTOA",
    117: "HIST",
    119: "DUREE",
    120: "DLOAD",
    121: "EFFCHAMPS",
    122: "DEFCHAMPS",
    123: "AFFCHAMPS",
    124: "DETCHAMPS",
    125: "CATALOG",
    126: "DECONNEXION",
    127: "TEL",
    128: "CONNECTES",
    129: "NOMBREMSG",
    130: "READA",
    131: "RECHERCHE",
    132: "FINRECHERCHE",
    133: "SET",
    134: "DATEC",
    135: "EDLIN",
    136: "OUT",
    137: "PANEL",
    138: "VAR",
    139: "RELEASE",
    140: "TYPETERM",
    141: "COPY",
    142: "HOR",
    143: "VER",
    144: "CADRE",
    145: "CHOIX",
    146: "SENDMSG",
    147: "GETMSG",
    148: "LOC",
    149: "IFMSGREADY",
    150: "MD",
    151: "RD",
    152: "WRITEBOX",
    153: "POS",
    154: "LENGTH",
    157: "MLOCATE",
    158: "MUP",
    159: "MDOWN",
    160: "MRIGHT",
    161: "MLEFT",
    170: "ERASEBOX",
    174: "IMPORT",
    175: "IFA=",
    176: "SYS",
    178: "ONERRORGOTO",
    179: "IFCONNECT",
    180: "CASE",
    181: "TRIM",
    182: "IFNUM",
    184: "ONDECGOTO",
    185: "POP",
    186: "IF",
    187: "READBOX",
    189: "ROUND",
    190: "AVIS",
    192: "INSBOX",
    203: "CALC",
    219: "RETOURNE",
    220: "BUFFER",
    222: "USER",
    223: "DO",
    224: "ENDDO",
    225: "IMAGEDOS",
    227: "TRI",
}

# Canonical 3-letter Minitel function key aliases
MINITEL_KEY_ALIASES: dict[str, str] = {
    "ENV": "ENV", "ENVOI": "ENV",
    "SOM": "SOM", "SOMMAIRE": "SOM",
    "SUI": "SUI", "SUITE": "SUI",
    "RET": "RET", "RETOUR": "RET",
    "REP": "REP", "REPETITION": "REP",
    "GUI": "GUI", "GUIDE": "GUI",
    "ANN": "ANN", "ANNULATION": "ANN",
    "COR": "COR", "CORRECTION": "COR",
    "CON": "CON", "CONNEXION": "CON", "FIN": "CON",
}

FRENCH_DAYS = (
    "Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"
)
FRENCH_MONTHS = (
    "", "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
    "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre",
)

# Simple single-byte/fixed Videotex commands
_SIMPLE_VDT: dict[str, bytes] = {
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
    "MAJ": b"\x1b:jE",
    "MIN": b"\x1b:iE",
    "VIDEOTEX": b"\x1b:2~",
    "MIXTE": b"\x1b:2}",
}


def text_to_vdt_bytes(text: str) -> bytes:
    """Convert Unicode/CP850 text (with MultiM '#X' ESC shortcuts) to 7-bit Minitel bytes."""
    out = bytearray()
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        # MultiM inline ESC shorthand: '#]' -> ESC ], '#\' -> ESC \, '#@'..'#_' -> ESC @.._
        if ch == "#" and i + 1 < n and 0x40 <= ord(text[i + 1]) <= 0x5F:
            out.append(0x1B)
            out.append(ord(text[i + 1]))
            i += 2
            continue
        i += 1
        code = ord(ch)
        if code < 128:
            out.append(code)
        else:
            raw = ch.encode("cp850", errors="replace")
            for b in raw:
                if b < 128:
                    out.append(b)
                else:
                    mapped = ibm_vdt(b)
                    if mapped:
                        out.extend(mapped)
                    else:
                        out.append(ord("?"))
    return bytes(out)


def _norm_key(token: str) -> Optional[tuple[str, bool]]:
    """Normalize a dispatch key token like 'som', '*env', 'Ret' -> ('ENV', is_star)."""
    t = token.strip()
    if not t:
        return None
    star = t.startswith("*")
    base = t[1:] if star else t
    canon = MINITEL_KEY_ALIASES.get(base.upper())
    if canon is None:
        return None
    return canon, star


@dataclass
class FieldDef:
    """A screen field defined with ^DEFCHAMPS (^122)."""

    num: int
    col: int
    row: int
    length: int
    attr: str = ""
    obligatory: bool = False
    field_type: str = ""
    value: str = ""


@dataclass
class ParsedMlm:
    """Parsed .MLM source file indexed by 1-based line numbers and labels."""

    path: Path
    lines: list[str]  # 0-based index -> line (line_no = idx + 1)
    labels: dict[str, int] = field(default_factory=dict)  # UPPER -> 0-based line idx

    @classmethod
    def from_file(cls, path: Path) -> ParsedMlm:
        raw = path.read_bytes()
        eof = raw.find(0x1A)
        if eof >= 0:
            raw = raw[:eof]
        text = raw.decode("cp850", errors="replace")
        lines = text.splitlines()
        labels: dict[str, int] = {}
        for idx, line in enumerate(lines):
            s = line.strip()
            if s.startswith("^") and ":" in s:
                first = s[1:].split()[0]
                if first.endswith(":") and len(first) > 1:
                    labels[first[:-1].upper()] = idx
        return cls(path=path.resolve(), lines=lines, labels=labels)


class WaitMode(Enum):
    RUNNING = auto()
    INPUT = auto()
    MENU = auto()
    EDIT = auto()
    LISTE = auto()
    PAUSE = auto()
    DELAY = auto()
    STOPPED = auto()


@dataclass
class CallFrame:
    prog: ParsedMlm
    line_idx: int


@dataclass
class LoopFrame:
    kind: str  # "LOOP" or "REPEAT"
    start_line_idx: int  # line after ^DO
    var_name: str = ""
    current: int = 0
    end: int = 0
    step: int = 1


@dataclass
class InputState:
    max_len: int
    col: int
    row: int
    fill_char: int
    attr_bytes: bytes
    buf: str = ""
    dispatch: dict[tuple[str, bool], str] = field(default_factory=dict)
    resume_line: int = 0


@dataclass
class MenuState:
    dispatch: dict[tuple[str, bool], str] = field(default_factory=dict)
    resume_line: int = 0
    timeout_ms: int = 0


@dataclass
class EditState:
    c1: int
    c2: int
    cur: int
    dispatch: dict[tuple[str, bool], str] = field(default_factory=dict)
    resume_line: int = 0


@dataclass
class ListeState:
    file_path: Path
    c1: int
    c2: int
    mdp: str
    msg_num: int
    total_msgs: int
    descending: bool
    pos_col: int
    pos_row: int
    buf: str = ""
    dispatch: dict[tuple[str, bool], str] = field(default_factory=dict)
    resume_line: int = 0


class MultiMInterpreter:
    """Event-driven local MultiM v2.26 server interpreter."""

    def __init__(
        self,
        server_root: Path,
        on_vdt_output: Callable[[bytes], None],
        on_status: Optional[Callable[[str], None]] = None,
        on_delay: Optional[Callable[[int], None]] = None,
        on_stopped: Optional[Callable[[str], None]] = None,
        get_cursor: Optional[Callable[[], tuple[int, int]]] = None,
    ) -> None:
        self.server_root = server_root.resolve()
        self.on_vdt_output = on_vdt_output
        self.on_status = on_status
        self.on_delay = on_delay
        self.on_stopped = on_stopped
        self.get_cursor = get_cursor

        # Directory configuration (DOS C:\MULTIM\... maps onto server_root)
        self.mlm_dir = self._resolve_dir_ci(self.server_root, "MLM") or self.server_root
        self.cwd = self.mlm_dir
        self.pgdir = self._resolve_dir_ci(self.server_root, "VDT") or self.server_root
        self.usrdir = self._resolve_dir_ci(self.server_root, "BAL") or self.server_root

        self.users = MultiMUserManager(self.usrdir)
        self._prog_cache: dict[Path, ParsedMlm] = {}

        # Execution state
        self.prog: Optional[ParsedMlm] = None
        self.line_idx: int = 0
        self.call_stack: list[CallFrame] = []
        self.loop_stack: list[LoopFrame] = []
        self.wait_mode: WaitMode = WaitMode.STOPPED

        # Registers & variables
        self.reg_a: str = ""
        self.reg_x: float = 0.0
        self.vars: dict[str, str] = {}
        self.fields: dict[int, FieldDef] = {}
        self.inbuffer: str = ""
        self.start_time: float = time.monotonic()

        # File & search state
        self.current_file: Optional[Path] = None
        self.fond_vdt: Optional[str] = None
        self.identite_text: str = ""
        self.fill_car: int = 32
        self.echo: bool = True
        self.poscur: tuple[int, int] = (1, 0)
        self.on_error_target: Optional[str] = None
        self.on_dec_target: Optional[str] = None
        self.global_tf: dict[str, str] = {}
        self._find_matches: list[Path] = []
        self._find_idx: int = 0
        self._search_file: Optional[Path] = None
        self._search_c1: int = 1
        self._search_c2: int = 1
        self._search_idx: int = 0

        # Active interactive wait state payloads
        self._input_state: Optional[InputState] = None
        self._menu_state: Optional[MenuState] = None
        self._edit_state: Optional[EditState] = None
        self._liste_state: Optional[ListeState] = None
        self._pause_resume_line: int = 0
        self._delay_resume_line: int = 0

    # --- Path helpers ---

    @staticmethod
    def _resolve_dir_ci(parent: Path, name: str) -> Optional[Path]:
        direct = parent / name
        if direct.is_dir():
            return direct.resolve()
        low = name.lower()
        try:
            for c in parent.iterdir():
                if c.is_dir() and c.name.lower() == low:
                    return c.resolve()
        except OSError:
            pass
        return None

    @staticmethod
    def _resolve_file_ci(parent: Path, name: str) -> Optional[Path]:
        clean = name.lstrip("*").strip()
        if not clean:
            return None
        direct = parent / clean
        if direct.is_file():
            return direct.resolve()
        low = clean.lower()
        try:
            for c in parent.iterdir():
                if c.is_file() and c.name.lower() == low:
                    return c.resolve()
        except OSError:
            pass
        return None

    def resolve_dos_path(self, raw_path: str, *, for_page: bool = False, for_create: bool = False) -> Path:
        """Map a DOS/MultiM path (e.g. C:\\MULTIM\\VDT, &.mss, edito.txt) onto Linux paths."""
        clean = raw_path.strip().strip('"').lstrip("*").strip()
        if not clean:
            return self.cwd

        # Normalize backslashes
        norm = clean.replace("\\", "/")
        # Strip DOS drive prefix (C:)
        if len(norm) >= 2 and norm[1] == ":":
            norm = norm[2:]

        # Map /MULTIM/... or /multim/... onto server_root
        parts = [p for p in norm.split("/") if p]
        if norm.startswith("/"):
            if parts and parts[0].lower() == "multim":
                parts = parts[1:]
            base = self.server_root
        else:
            # Relative path
            if len(parts) == 1:
                ext = Path(parts[0]).suffix.lower()
                if for_page:
                    for cand_dir in (
                        self.pgdir,
                        self.cwd,
                        self._resolve_dir_ci(self.server_root, "VTEX") or self.server_root,
                        self.server_root,
                    ):
                        found = self._resolve_file_ci(cand_dir, parts[0])
                        if found is not None:
                            return found
                    return (self.pgdir / parts[0]).resolve()
                if ext in (".mss", ".msg", ".usr"):
                    found = self._resolve_file_ci(self.usrdir, parts[0])
                    return found if found is not None else (self.usrdir / parts[0].upper()).resolve()
                # Check cwd first, then mlm_dir, then usrdir
                for cand_dir in (self.cwd, self.mlm_dir, self.usrdir, self.server_root):
                    found = self._resolve_file_ci(cand_dir, parts[0])
                    if found is not None:
                        return found
                return (self.cwd / parts[0]).resolve()
            base = self.cwd

        # Walk path components case-insensitively
        cur = base
        for idx, part in enumerate(parts):
            if part == ".":
                continue
            if part == "..":
                cur = cur.parent
                continue
            is_last = idx == len(parts) - 1
            if is_last:
                found = self._resolve_file_ci(cur, part) or self._resolve_dir_ci(cur, part)
                cur = found if found is not None else (cur / part)
            else:
                found_d = self._resolve_dir_ci(cur, part)
                cur = found_d if found_d is not None else (cur / part)
        return cur.resolve()

    def _load_mlm(self, name_or_path: str | Path) -> Optional[ParsedMlm]:
        if isinstance(name_or_path, Path):
            p = name_or_path.resolve()
        else:
            raw = name_or_path.strip()
            if not raw.lower().endswith(".mlm"):
                raw_with_ext = raw + ".mlm"
            else:
                raw_with_ext = raw
            p = self.resolve_dos_path(raw_with_ext)
            if not p.is_file():
                p = self.resolve_dos_path(raw)
        if not p.is_file():
            return None
        if p not in self._prog_cache:
            self._prog_cache[p] = ParsedMlm.from_file(p)
        return self._prog_cache[p]

    # --- Public lifecycle API ---

    def start(self, entry_mlm: Path) -> None:
        self.reset_state()
        prog = self._load_mlm(entry_mlm)
        if prog is None:
            self._stop(f"Fichier MLM introuvable : {entry_mlm}")
            return
        self.prog = prog
        self.line_idx = 0
        self.wait_mode = WaitMode.RUNNING
        self.run_until_wait()

    def reset_state(self) -> None:
        self._prog_cache.clear()
        self.cwd = self.mlm_dir
        self.pgdir = self._resolve_dir_ci(self.server_root, "VDT") or self.server_root
        self.usrdir = self._resolve_dir_ci(self.server_root, "BAL") or self.server_root
        self.users.set_usrdir(self.usrdir)
        self.users.current_user = None
        self.prog = None
        self.line_idx = 0
        self.call_stack.clear()
        self.loop_stack.clear()
        self.reg_a = ""
        self.reg_x = 0.0
        self.vars.clear()
        self.fields.clear()
        self.inbuffer = ""
        self.start_time = time.monotonic()
        self.current_file = None
        self.fond_vdt = None
        self.identite_text = ""
        self.fill_car = 32
        self.echo = True
        self.poscur = (1, 0)
        self.on_error_target = None
        self.on_dec_target = None
        self.global_tf.clear()
        self._input_state = None
        self._menu_state = None
        self._edit_state = None
        self._liste_state = None
        self.wait_mode = WaitMode.STOPPED

    def _emit(self, data: bytes) -> None:
        if data:
            self.on_vdt_output(data)

    def _emit_status(self, msg: str) -> None:
        if self.on_status is not None:
            self.on_status(msg)

    def _stop(self, reason: str) -> None:
        self.wait_mode = WaitMode.STOPPED
        self._emit_status(reason)
        if self.on_stopped is not None:
            self.on_stopped(reason)

    def _emit_service_line0(self, text: str) -> None:
        # US @ A (line 0 col 1), CAN (clear line 0), optional white-on-black text, LF (restore cursor)
        data = b"\x1f@A\x18\x1bG" + text_to_vdt_bytes(text[:35]) + b"\x0a"
        self._emit(data)

    # --- Variable & Expression Engine ---

    def _get_var(self, name: str) -> str:
        up = name.upper()
        if up == "DATE":
            return datetime.datetime.now().strftime("%d/%m/%Y")
        if up == "HEURE":
            return datetime.datetime.now().strftime("%H:%M:%S")
        if up == "VERSION":
            return "2.26"
        if up == "INBUFFER":
            return self.inbuffer
        if up in self.vars:
            return self.vars[up]
        return ""

    def _expand_token(self, tok: str) -> str:
        """Expand &, &Var, and bare # inside a single command argument."""
        if tok == "#":
            if self.reg_x == int(self.reg_x):
                return str(int(self.reg_x))
            return str(self.reg_x)
        if tok == "&":
            return self.reg_a

        out: list[str] = []
        i = 0
        n = len(tok)
        while i < n:
            if tok[i] == "&":
                j = i + 1
                while j < n and (tok[j].isalnum() or tok[j] == "_"):
                    j += 1
                if j > i + 1:
                    var_name = tok[i + 1 : j]
                    out.append(self._get_var(var_name))
                    i = j
                else:
                    out.append(self.reg_a)
                    i += 1
            else:
                out.append(tok[i])
                i += 1
        return "".join(out)

    def _eval_string_expr(self, expr: str) -> str:
        """Evaluate MultiM string expressions used in ^PUT (^97) and ^AVIS (^190).

        Handles:
          - Quoted literals: "hello", "Le "
          - Concatenation with '+' or adjacency: "Le "+&D" durant "+&T "mn"
          - Bare register '&', named variables '&nom', numeric register '#'
          - Unquoted text: Réf msg en "#]"+&"#\"
        """
        s = expr.strip()
        if not s:
            return ""
        if '"' not in s and "+" not in s:
            return self._expand_token(s)

        out: list[str] = []
        i = 0
        n = len(s)
        while i < n:
            ch = s[i]
            if ch == '"':
                end = s.find('"', i + 1)
                if end == -1:
                    out.append(s[i + 1 :])
                    break
                out.append(s[i + 1 : end])
                i = end + 1
            elif ch == "+":
                i += 1
            elif ch == "&":
                j = i + 1
                while j < n and (s[j].isalnum() or s[j] == "_"):
                    j += 1
                if j > i + 1:
                    out.append(self._get_var(s[i + 1 : j]))
                    i = j
                else:
                    out.append(self.reg_a)
                    i += 1
            elif ch == "#" and (i + 1 == n or s[i + 1] in (" ", "+", '"')):
                val = str(int(self.reg_x)) if self.reg_x == int(self.reg_x) else str(self.reg_x)
                out.append(val)
                i += 1
            elif ch == " " and (
                (i + 1 < n and s[i + 1] in ('"', "+", "&"))
                or (i > 0 and s[i - 1] in ('"', "+"))
            ):
                i += 1
            else:
                j = i
                while j < n and s[j] not in ('"', "+", "&"):
                    j += 1
                out.append(s[i:j])
                i = j
        return "".join(out)

    def _eval_number(self, tok: str, default: float = 0.0) -> float:
        s = self._expand_token(tok).strip().strip('"')
        if not s:
            return default
        try:
            return float(s)
        except ValueError:
            return default

    # --- Dispatch block scanning ---

    def _scan_dispatch_block(self, start_line: int) -> tuple[dict[tuple[str, bool], str], int]:
        """Scan key-dispatch lines starting at `start_line` up to ^FIN (^99)."""
        assert self.prog is not None
        dispatch: dict[tuple[str, bool], str] = {}
        idx = start_line
        lines = self.prog.lines
        while idx < len(lines):
            s = lines[idx].strip()
            idx += 1
            if not s:
                continue
            up = s.upper()
            if up.startswith("^FIN") or re.match(r"^\^\s*99\b", up):
                return dispatch, idx
            if up.startswith("^118") or up.startswith("^REM") or up.startswith("^C "):
                continue
            parts = s.split(None, 1)
            if not parts:
                continue
            key_info = _norm_key(parts[0])
            if key_info is not None:
                dispatch[key_info] = parts[1] if len(parts) > 1 else ""
        return dispatch, idx

    def _has_dispatch_block_at(self, start_line: int) -> bool:
        """Check whether `start_line` starts a ^99-terminated key-dispatch block."""
        assert self.prog is not None
        lines = self.prog.lines
        idx = start_line
        while idx < len(lines):
            s = lines[idx].strip()
            if not s:
                idx += 1
                continue
            up = s.upper()
            if up.startswith("^FIN") or re.match(r"^\^\s*99\b", up):
                return True
            if up.startswith("^118") or up.startswith("^REM"):
                idx += 1
                continue
            if s.startswith("^"):
                return False
            first = s.split()[0]
            if _norm_key(first) is not None:
                idx += 1
                continue
            return False
        return False

    # --- Main Execution Loop ---

    def run_until_wait(self, max_steps: int = 50_000) -> None:
        """Execute MultiM instructions until an interactive wait state or program end."""
        steps = 0
        while self.wait_mode == WaitMode.RUNNING:
            if self.prog is None:
                self._stop("Fin de programme.")
                return
            if self.line_idx < 0 or self.line_idx >= len(self.prog.lines):
                if self.call_stack:
                    frame = self.call_stack.pop()
                    self.prog = frame.prog
                    self.line_idx = frame.line_idx
                    continue
                self._stop(f"Fin de {self.prog.path.name}.")
                return

            steps += 1
            if steps > max_steps:
                self._stop("Limite d'instructions atteinte (boucle infinie ?).")
                return

            line = self.prog.lines[self.line_idx]
            self.line_idx += 1
            self._exec_line(line)

    def _exec_line(self, line: str) -> None:
        s = line.strip()
        if not s:
            return
        # Label definition line (^LABEL:) — may also have commands after label? Usually standalone.
        if s.startswith("^") and not s.startswith("^*") and not s.startswith("^$"):
            first = s[1:].split()[0] if s[1:].split() else ""
            if first.endswith(":") and len(first) > 1:
                rest = s[1 + len(first) :].strip()
                if not rest:
                    return
                line = rest

        self._exec_inline(line)

    def _exec_inline(self, text: str) -> None:
        """Execute one or more ^commands (and literal text) on a single MultiM line."""
        pos = 0
        n = len(text)
        while pos < n and self.wait_mode == WaitMode.RUNNING:
            # Skip whitespace before a ^ command
            while pos < n and text[pos] in (" ", "\t"):
                j = pos
                while j < n and text[j] in (" ", "\t"):
                    j += 1
                if j >= n:
                    return
                if text[j] == "^":
                    pos = j
                    break
                else:
                    break

            if pos >= n:
                return

            if text[pos] != "^":
                # Literal text until next '^' or ';'
                semi = text.find(";", pos)
                caret = text.find("^", pos)
                if semi >= 0 and (caret == -1 or semi < caret):
                    lit = text[pos:semi]
                    self._emit(text_to_vdt_bytes(lit))
                    pos = semi + 1
                    continue
                if caret >= 0:
                    lit = text[pos:caret]
                    self._emit(text_to_vdt_bytes(lit))
                    pos = caret
                    continue
                self._emit(text_to_vdt_bytes(text[pos:]))
                return

            # Parse '^' command
            pos += 1
            if pos >= n:
                return

            ch = text[pos]
            if ch == "*":
                pos += 1
                start = pos
                while pos < n and text[pos] not in (" ", "\t", "^", ";"):
                    pos += 1
                spec = text[start:pos]
                self._emit(_encode_star_attr(spec))
                if pos < n and text[pos] == " ":
                    pos += 1
                continue

            if ch == "$":
                pos += 1
                start = pos
                while pos < n and text[pos] not in (" ", "\t", "^", ";"):
                    pos += 1
                hex_str = text[start:pos]
                try:
                    self._emit(bytes.fromhex(hex_str))
                except ValueError:
                    pass
                if pos < n and text[pos] == " ":
                    pos += 1
                continue

            while pos < n and text[pos] == " ":
                pos += 1
            start = pos
            while pos < n and text[pos] not in (" ", "\t", "^", ";"):
                pos += 1
            tok = text[start:pos]
            if not tok:
                continue
            if tok.endswith(":"):
                continue

            if tok.isdigit():
                cmd = FULL_ID_TO_CMD.get(int(tok), f"UNK_{tok}")
            else:
                cmd = tok.upper()

            # Helper to read the next space-separated argument (respecting "quoted strings")
            def read_arg(stop_at_caret: bool = True) -> Optional[str]:
                nonlocal pos
                while pos < n and text[pos] in (" ", "\t"):
                    pos += 1
                if pos >= n or (stop_at_caret and text[pos] == "^") or text[pos] == ";":
                    return None
                if text[pos] == '"':
                    end = text.find('"', pos + 1)
                    if end == -1:
                        val = text[pos:]
                        pos = n
                        return val
                    val = text[pos : end + 1]
                    pos = end + 1
                    return val
                a_start = pos
                while pos < n and text[pos] not in (" ", "\t", ";") and not (stop_at_caret and text[pos] == "^"):
                    pos += 1
                return text[a_start:pos]

            def read_rest_until_caret() -> str:
                nonlocal pos
                if pos < n and text[pos] == " ":
                    pos += 1
                start_r = pos
                in_q = False
                while pos < n:
                    c = text[pos]
                    if c == '"':
                        in_q = not in_q
                    elif not in_q and c == "^":
                        break
                    pos += 1
                return text[start_r:pos].rstrip()

            # --- Execute command ---
            cont = self._exec_command(cmd, text, pos, read_arg, read_rest_until_caret)
            if cont == "STOP_LINE":
                return
            if isinstance(cont, int):
                pos = cont
            else:
                # Consume single separator space after 0-arg commands before literal text
                if pos < n and text[pos] == " ":
                    pos += 1

    def _exec_command(
        self,
        cmd: str,
        line_text: str,
        pos_after_cmd: int,
        read_arg: Callable[..., Optional[str]],
        read_rest_until_caret: Callable[[], str],
    ) -> Optional[str | int]:
        # Comments
        if cmd in ("REM", "C"):
            return "STOP_LINE"

        # Simple Videotex control codes
        if cmd in _SIMPLE_VDT:
            self._emit(_SIMPLE_VDT[cmd])
            return None

        if cmd in ("FLUSH", "SYN", "SOUND", "NOSOUND", "RETOURNE", "ONERRORGOTO", "ONDECGOTO"):
            if cmd == "ONERRORGOTO":
                self.on_error_target = read_arg()
            elif cmd == "ONDECGOTO":
                self.on_dec_target = read_arg()
            elif cmd in ("SOUND", "RETOURNE"):
                read_arg()
            return None

        if cmd in ("END.", "QUIT", "DECONNEXION"):
            self.users.release_user()
            self._stop("Déconnexion du serveur MultiM.")
            return "STOP_LINE"

        if cmd == "FIN":
            return None

        # --- Positioning & Drawing ---
        if cmd == "LIGNE":
            arg = read_arg()
            row = max(0, min(24, int(self._eval_number(arg or "1", 1))))
            self._emit(bytes((0x1F, 64 + row, 65)))
            return None

        if cmd == "LOCATE" or cmd == "MLOCATE":
            c_arg = read_arg()
            r_arg = read_arg()
            col = max(1, min(40, int(self._eval_number(c_arg or "1", 1))))
            row = max(0, min(24, int(self._eval_number(r_arg or "1", 1))))
            self._emit(bytes((0x1F, 64 + row, 64 + col)))
            return None

        if cmd == "REP":
            cnt = max(0, int(self._eval_number(read_arg() or "0", 0)))
            out = bytearray()
            while cnt > 0:
                chunk = min(63, cnt)
                out.extend((0x12, 0x40 + chunk))
                cnt -= chunk
            self._emit(bytes(out))
            return None

        if cmd == "EFFACE":
            r1 = max(1, min(24, int(self._eval_number(read_arg() or "1", 1))))
            r2 = max(1, min(24, int(self._eval_number(read_arg() or str(r1), r1))))
            out = bytearray()
            for r in range(min(r1, r2), max(r1, r2) + 1):
                out.extend((0x1F, 64 + r, 65, 0x18))
            self._emit(bytes(out))
            return None

        if cmd == "SUPL":
            n_del = max(1, int(self._eval_number(read_arg() or "1", 1)))
            self._emit(f"\x1b[{n_del}M".encode("ascii"))
            return None

        if cmd == "INSL":
            n_ins = max(1, int(self._eval_number(read_arg() or "1", 1)))
            self._emit(f"\x1b[{n_ins}L".encode("ascii"))
            return None

        if cmd in ("MUP", "MDOWN", "MRIGHT", "MLEFT"):
            n_mv = max(1, int(self._eval_number(read_arg() or "1", 1)))
            code_map = {"MUP": "A", "MDOWN": "B", "MRIGHT": "C", "MLEFT": "D"}
            self._emit(f"\x1b[{n_mv}{code_map[cmd]}".encode("ascii"))
            return None

        if cmd == "BOITE":
            c = int(self._eval_number(read_arg() or "1", 1))
            r = int(self._eval_number(read_arg() or "1", 1))
            w = int(self._eval_number(read_arg() or "1", 1))
            h = int(self._eval_number(read_arg() or "1", 1))
            col = int(self._eval_number(read_arg() or "7", 7))
            self._emit(_draw_box_vdt(c, r, w, h, col))
            return None

        if cmd == "AFFICHE":
            page_arg = read_arg()
            if page_arg:
                page_name = self._expand_token(page_arg)
                p = self.resolve_dos_path(page_name, for_page=True)
                if p.is_file():
                    self._emit(load_vdt_bytes(p))
            return None

        if cmd == "DESSIN" or cmd == "DESSINB":
            base = self._expand_token(read_arg() or "")
            p1 = int(self._eval_number(read_arg() or "1", 1))
            p2 = int(self._eval_number(read_arg() or str(p1), p1))
            step = 1 if p2 >= p1 else -1
            for n in range(p1, p2 + step, step):
                p = self.resolve_dos_path(f"{base}.{n:03d}", for_page=True)
                if p.is_file():
                    self._emit(load_vdt_bytes(p))
            if self._has_dispatch_block_at(self.line_idx):
                _, resume = self._scan_dispatch_block(self.line_idx)
                self.line_idx = resume
            return "STOP_LINE"

        if cmd == "SERVICE":
            msg = self._eval_string_expr(read_rest_until_caret())
            self._emit_service_line0(msg)
            return None

        if cmd == "AVIS":
            msg = self._eval_string_expr(read_rest_until_caret())
            self._emit_service_line0(msg)
            return None

        if cmd == "DISPLAY":
            self._emit(text_to_vdt_bytes(self.reg_a))
            return None

        if cmd == "PRT":
            width = int(self._eval_number(read_arg() or "5", 5))
            decs = int(self._eval_number(read_arg() or "0", 0))
            if decs <= 0:
                s = f"{int(round(self.reg_x)):{width}d}"
            else:
                s = f"{self.reg_x:{width}.{decs}f}"
            self._emit(text_to_vdt_bytes(s))
            return None

        # --- Variables & Registers ---
        if cmd == "VAR":
            name = read_arg()
            if name:
                self.vars.setdefault(name.upper(), "")
            return None

        if cmd == "RELEASE":
            name = read_arg()
            if name:
                self.vars.pop(name.upper(), None)
            return None

        if cmd == "PUT":
            expr = read_rest_until_caret()
            self.reg_a = self._eval_string_expr(expr)
            return None

        if cmd == "STORE":
            target = read_arg()
            if target is None:
                return None
            if target.isdigit():
                fnum = int(target)
                if fnum in self.fields:
                    self.fields[fnum].value = self.reg_a
                else:
                    self.fields[fnum] = FieldDef(fnum, 1, 1, 40, value=self.reg_a)
            else:
                self.vars[target.upper()] = self.reg_a
            return None

        if cmd == "RECALL":
            target = read_arg()
            if target is None:
                return None
            if target.isdigit():
                fnum = int(target)
                self.reg_a = self.fields[fnum].value if fnum in self.fields else ""
            else:
                self.reg_a = self._get_var(target)
            return None

        if cmd == "BLANK":
            target = read_arg()
            if target is None:
                self.reg_a = ""
            elif target.isdigit():
                fnum = int(target)
                if fnum in self.fields:
                    self.fields[fnum].value = ""
            else:
                self.vars[target.upper()] = ""
            return None

        # --- Numeric Register X ---
        if cmd == "CLR":
            self.reg_x = 0.0
            return None

        if cmd == "ADD":
            self.reg_x += self._eval_number(read_arg() or "0", 0.0)
            return None

        if cmd == "SUB":
            self.reg_x -= self._eval_number(read_arg() or "0", 0.0)
            return None

        if cmd == "MULT":
            self.reg_x *= self._eval_number(read_arg() or "1", 1.0)
            return None

        if cmd == "DIV":
            val = self._eval_number(read_arg() or "1", 1.0)
            self.reg_x = (self.reg_x / val) if val != 0 else 0.0
            return None

        if cmd == "ROUND":
            n_dec = int(self._eval_number(read_arg() or "0", 0))
            self.reg_x = round(self.reg_x, n_dec)
            return None

        if cmd == "ALEA":
            hi = max(1, int(self._eval_number(read_arg() or "1", 1)))
            self.reg_x = float(random.randint(1, hi))
            return None

        if cmd == "ATOX":
            try:
                self.reg_x = float(self.reg_a.strip())
            except ValueError:
                self.reg_x = 0.0
            return None

        if cmd == "XTOA":
            width = int(self._eval_number(read_arg() or "1", 1))
            decs = int(self._eval_number(read_arg() or "0", 0))
            if decs <= 0:
                self.reg_a = f"{int(round(self.reg_x)):{width}d}"
            else:
                self.reg_a = f"{self.reg_x:{width}.{decs}f}"
            return None

        if cmd == "CALC":
            expr = self._eval_string_expr(read_rest_until_caret())
            stack: list[float] = []
            for tk in expr.split():
                if tk in ("+", "-", "*", "/") and len(stack) >= 2:
                    b, a = stack.pop(), stack.pop()
                    if tk == "+":
                        stack.append(a + b)
                    elif tk == "-":
                        stack.append(a - b)
                    elif tk == "*":
                        stack.append(a * b)
                    elif tk == "/":
                        stack.append(a / b if b != 0 else 0.0)
                else:
                    try:
                        stack.append(float(tk))
                    except ValueError:
                        pass
            if stack:
                self.reg_x = stack[-1]
            return None

        # --- String Manipulation ---
        if cmd == "MID":
            start_1 = int(self._eval_number(read_arg() or "1", 1))
            length = int(self._eval_number(read_arg() or "0", 0))
            if start_1 <= 0 or start_1 > len(self.reg_a) or length <= 0:
                self.reg_a = ""
            else:
                self.reg_a = self.reg_a[start_1 - 1 : start_1 - 1 + length]
            return None

        if cmd == "LENGTH":
            arg = read_arg()
            val = self.reg_a if arg is None else self._expand_token(arg).strip('"')
            self.reg_x = float(len(val))
            return None

        if cmd == "POS":
            arg = read_arg()
            needle = self._expand_token(arg).strip('"') if arg is not None else ""
            if not needle:
                self.reg_x = 0.0
            else:
                idx = self.reg_a.find(needle)
                self.reg_x = float(idx + 1) if idx >= 0 else 0.0
            return None

        if cmd == "CASE":
            mode = (read_arg() or "H").upper()
            self.reg_a = self.reg_a.upper() if mode == "H" else self.reg_a.lower()
            return None

        if cmd == "TRIM":
            mode = (read_arg() or "A").upper()
            if mode == "X":
                self.reg_a = self.reg_a.replace(" ", "")
            elif mode == "9":
                self.reg_a = "".join(c for c in self.reg_a if c.isdigit() or c in ".-")
            else:
                self.reg_a = self.reg_a.strip()
            return None

        # --- Date & Time ---
        if cmd == "DATEC":
            self.reg_a = datetime.datetime.now().strftime("%d/%m/%Y  %H:%M")
            return None

        if cmd == "DUREE":
            mins = max(1, int((time.monotonic() - self.start_time) // 60) + 1)
            self.reg_x = float(mins)
            return None

        if cmd == "DOW":
            ds = self._expand_token(read_arg() or "").strip('"')
            try:
                dt = datetime.datetime.strptime(ds, "%d/%m/%Y")
                self.reg_a = FRENCH_DAYS[dt.weekday()]
            except ValueError:
                self.reg_a = ""
            return None

        if cmd == "CMONTH":
            ds = self._expand_token(read_arg() or "").strip('"')
            try:
                dt = datetime.datetime.strptime(ds, "%d/%m/%Y")
                self.reg_a = FRENCH_MONTHS[dt.month]
            except ValueError:
                self.reg_a = ""
            return None

        if cmd == "COMPDATES":
            d1 = self._expand_token(read_arg() or "").strip('"')
            d2 = self._expand_token(read_arg() or "").strip('"')
            try:
                dt1 = datetime.datetime.strptime(d1, "%d/%m/%Y")
                dt2 = datetime.datetime.strptime(d2, "%d/%m/%Y")
                self.reg_x = float((dt2 - dt1).days)
            except ValueError:
                self.reg_x = 0.0
            return None

        # --- Control Flow ---
        if cmd in ("GOTO", "GOSUB"):
            t1 = read_arg()
            t2 = read_arg()
            if t1 is None:
                return "STOP_LINE"
            self._do_jump(cmd == "GOSUB", t1, t2)
            return "STOP_LINE"

        if cmd == "RETURN":
            if self.call_stack:
                frame = self.call_stack.pop()
                self.prog = frame.prog
                self.line_idx = frame.line_idx
            else:
                self._stop("RETURN sans GOSUB.")
            return "STOP_LINE"

        if cmd == "POP":
            if self.call_stack:
                self.call_stack.pop()
            return None

        if cmd == "CLE":
            self._exec_cle()
            return "STOP_LINE"

        if cmd == "DO":
            kind = (read_arg() or "LOOP").upper()
            if kind == "LOOP":
                vname = (read_arg() or "I").upper()
                l1 = int(self._eval_number(read_arg() or "1", 1))
                l2 = int(self._eval_number(read_arg() or "1", 1))
                st_arg = read_arg()
                if st_arg is not None:
                    step = int(self._eval_number(st_arg, 1))
                else:
                    step = 1 if l2 >= l1 else -1
                self.vars[vname] = str(l1)
                self.loop_stack.append(
                    LoopFrame("LOOP", self.line_idx, vname, l1, l2, step)
                )
            else:
                self.loop_stack.append(LoopFrame("REPEAT", self.line_idx))
            return "STOP_LINE"

        if cmd == "ENDDO":
            if not self.loop_stack:
                return "STOP_LINE"
            lf = self.loop_stack[-1]
            if lf.kind == "LOOP":
                nxt = lf.current + lf.step
                done = (lf.step >= 0 and nxt > lf.end) or (lf.step < 0 and nxt < lf.end)
                if done:
                    self.loop_stack.pop()
                else:
                    lf.current = nxt
                    self.vars[lf.var_name] = str(nxt)
                    self.line_idx = lf.start_line_idx
            else:
                # ^ENDDO WHEN expr1 op expr2
                kw = (read_arg() or "").upper()
                if kw == "WHEN":
                    e1 = read_arg() or ""
                    op = read_arg() or "="
                    e2 = read_arg() or ""
                    if self._eval_cond(e1, op, e2):
                        self.loop_stack.pop()
                    else:
                        self.line_idx = lf.start_line_idx
                else:
                    self.loop_stack.pop()
            return "STOP_LINE"

        # --- Conditionals ---
        if cmd == "IF":
            e1 = read_arg() or ""
            op = read_arg() or "="
            e2 = read_arg() or ""
            if not self._eval_cond(e1, op, e2):
                return "STOP_LINE"
            return None

        if cmd.startswith("IFA"):
            op = cmd[3:]
            arg = read_arg() or '""'
            rhs = self._expand_token(arg).strip('"')
            if not self._compare_values(self.reg_a, op, rhs, force_str=True):
                return "STOP_LINE"
            return None

        if cmd.startswith("IFX"):
            op = cmd[3:]
            rhs = self._eval_number(read_arg() or "0", 0.0)
            if not self._compare_nums(self.reg_x, op, rhs):
                return "STOP_LINE"
            return None

        if cmd == "IFVOIE=":
            v = int(self._eval_number(read_arg() or "1", 1))
            if v != 1:  # Local session is Voie 1
                return "STOP_LINE"
            return None

        if cmd == "IFSERVEUR":
            # Running locally (non-modem) -> FALSE
            return "STOP_LINE"

        if cmd == "IFCONNECT":
            v = int(self._eval_number(read_arg() or "1", 1))
            if v != 1:
                return "STOP_LINE"
            return None

        if cmd == "IFNUM":
            arg = read_arg()
            val = self._get_var(arg) if arg else self.reg_a
            try:
                float(val.strip())
            except ValueError:
                return "STOP_LINE"
            return None

        if cmd == "IFMSGREADY":
            return "STOP_LINE"

        # --- Fields (CHAMPS) ---
        if cmd == "DEFCHAMPS":
            toks: list[str] = []
            while True:
                t = read_arg()
                if t is None:
                    break
                toks.append(t)
            if toks:
                oblig = False
                if toks[0].upper() == "O":
                    oblig = True
                    toks = toks[1:]
                if len(toks) >= 4:
                    fnum = int(self._eval_number(toks[0], 0))
                    col = max(1, min(40, int(self._eval_number(toks[1], 1))))
                    row = max(0, min(24, int(self._eval_number(toks[2], 1))))
                    length = max(1, min(40, int(self._eval_number(toks[3], 1))))
                    attr = ""
                    ftype = ""
                    for extra in toks[4:]:
                        if extra.startswith("*"):
                            attr = extra[1:]
                        elif not ftype and extra.isalpha():
                            ftype = extra.upper()
                    old_val = self.fields[fnum].value if fnum in self.fields else ""
                    self.fields[fnum] = FieldDef(
                        fnum, col, row, length, attr=attr, obligatory=oblig, field_type=ftype, value=old_val
                    )
            return None

        if cmd == "EFFCHAMPS":
            a1 = read_arg()
            a2 = read_arg()
            if a1 is None or a1.upper() == "TOUS":
                for f in self.fields.values():
                    f.value = ""
            else:
                c1 = int(self._eval_number(a1, 0))
                c2 = int(self._eval_number(a2, c1)) if a2 else c1
                for k in range(min(c1, c2), max(c1, c2) + 1):
                    if k in self.fields:
                        self.fields[k].value = ""
            return None

        if cmd == "DETCHAMPS":
            a1 = read_arg()
            a2 = read_arg()
            if a1 is None or a1.upper() == "TOUS":
                self.fields.clear()
            else:
                c1 = int(self._eval_number(a1, 0))
                c2 = int(self._eval_number(a2, c1)) if a2 else c1
                for k in range(min(c1, c2), max(c1, c2) + 1):
                    self.fields.pop(k, None)
            return None

        if cmd == "AFFCHAMPS":
            a1 = read_arg()
            a2 = read_arg()
            if a1 is None or a1.upper() == "TOUS":
                keys = sorted(self.fields.keys())
            else:
                c1 = int(self._eval_number(a1, 0))
                c2 = int(self._eval_number(a2, c1)) if a2 else c1
                step = 1 if c2 >= c1 else -1
                keys = list(range(c1, c2 + step, step))
            for k in keys:
                self._render_field(k)
            return None

        # --- SET (^133) ---
        if cmd == "SET":
            sub = (read_arg() or "").upper()
            if sub == "PGDIR":
                p = self.resolve_dos_path(self._expand_token(read_arg() or ""))
                if p.is_dir():
                    self.pgdir = p
            elif sub == "USRDIR":
                p = self.resolve_dos_path(self._expand_token(read_arg() or ""))
                if p.is_dir():
                    self.usrdir = p
                    self.users.set_usrdir(p)
            elif sub == "CAR":
                self.fill_car = max(32, min(126, int(self._eval_number(read_arg() or "32", 32))))
            elif sub == "ECHO":
                val = (read_arg() or "OUI").upper()
                self.echo = val != "NON"
            elif sub == "FOND":
                self.fond_vdt = self._expand_token(read_arg() or "")
            elif sub == "POSCUR":
                cx = max(1, min(40, int(self._eval_number(read_arg() or "1", 1))))
                cy = max(0, min(24, int(self._eval_number(read_arg() or "0", 0))))
                self.poscur = (cx, cy)
            elif sub == "IDENTITE":
                fn = self._expand_token(read_arg() or "")
                p = self.resolve_dos_path(fn)
                if p.is_file():
                    self.identite_text = p.read_bytes().decode("cp850", errors="replace").strip()
            elif sub == "TF":
                _num = read_arg()
                key_tok = read_arg()
                rest = read_rest_until_caret()
                if key_tok:
                    ki = _norm_key(key_tok)
                    if ki is not None:
                        # Capture rest of line from current pos as global trap
                        # Note: read_rest_until_caret stops at ^, so take full remainder of line!
                        idx_k = line_text.lower().find(key_tok.lower(), pos_after_cmd)
                        if idx_k >= 0:
                            trap_code = line_text[idx_k + len(key_tok) :].strip()
                            self.global_tf[ki[0]] = trap_code
                            return "STOP_LINE"
            else:
                # Consume remaining args of ignored SET options (delaidec, rappel, output, etc.)
                read_rest_until_caret()
            return None

        # --- Files & Mailboxes ---
        if cmd == "CD":
            arg = self._expand_token(read_arg() or "")
            p = self.resolve_dos_path(arg)
            if p.is_dir():
                self.cwd = p
            return None

        if cmd == "PUTNOM":
            arg = self._expand_token(read_arg() or "")
            self.current_file = self.resolve_dos_path(arg)
            return None

        if cmd == "OPENIN":
            if self.current_file is None or not self.current_file.is_file():
                return "STOP_LINE"
            return None

        if cmd == "MAKEBOX":
            if self.current_file is not None:
                self.current_file.parent.mkdir(parents=True, exist_ok=True)
                if not self.current_file.exists():
                    self.current_file.write_bytes(b"")
            return None

        if cmd == "ERA":
            arg = self._expand_token(read_arg() or "")
            p = self.resolve_dos_path(arg)
            if p.is_file():
                try:
                    p.unlink()
                except OSError:
                    pass
            return None

        if cmd == "COPY":
            src = self.resolve_dos_path(self._expand_token(read_arg() or ""))
            dst = self.resolve_dos_path(self._expand_token(read_arg() or ""))
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
            return None

        if cmd == "NOMBREMSG":
            rec_len = max(1, int(self._eval_number(read_arg() or "1", 1)))
            if self.current_file is not None and self.current_file.is_file():
                lines = read_text_lines(self.current_file)
                self.reg_x = float(len(lines) // rec_len)
            else:
                self.reg_x = 0.0
            return None

        if cmd == "READA":
            fn = read_arg() or "*"
            ln_arg = read_arg() or "1"
            p = self.current_file if fn == "*" else self.resolve_dos_path(self._expand_token(fn))
            ln = int(self._eval_number(ln_arg, 1))
            if p is not None and p.is_file():
                lines = read_text_lines(p)
                if 1 <= ln <= len(lines):
                    self.reg_a = lines[ln - 1]
                else:
                    self.reg_a = "EOF"
            else:
                self.reg_a = "EOF"
            return None

        if cmd == "SAVEA":
            fn = read_arg() or "*"
            ln_arg = read_arg() or "A"
            p = self.current_file if fn == "*" else self.resolve_dos_path(self._expand_token(fn))
            if p is not None:
                lines = read_text_lines(p)
                if ln_arg.upper() == "A":
                    lines.append(self.reg_a)
                else:
                    ln = max(1, int(self._eval_number(ln_arg, 1)))
                    while len(lines) < ln:
                        lines.append("")
                    lines[ln - 1] = self.reg_a
                write_text_lines(p, lines)
            return None

        if cmd == "READBOX":
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            rec_no = max(1, int(self._eval_number(read_arg() or "1", 1)))
            rec_len = max(1, c2 - c1 + 1)
            lines = read_text_lines(self.current_file) if self.current_file else []
            start = (rec_no - 1) * rec_len
            for i in range(rec_len):
                val = lines[start + i] if start + i < len(lines) else ""
                fnum = c1 + i
                if fnum in self.fields:
                    self.fields[fnum].value = val
                else:
                    self.fields[fnum] = FieldDef(fnum, 1, 1, 40, value=val)
            return None

        if cmd in ("MERGEBOX", "MERGED"):
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            if self.current_file is not None:
                lines = read_text_lines(self.current_file)
                for fnum in range(c1, c2 + 1):
                    lines.append(self.fields[fnum].value if fnum in self.fields else "")
                write_text_lines(self.current_file, lines)
            return None

        if cmd == "WRITEBOX":
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            rec_no = max(1, int(self._eval_number(read_arg() or "1", 1)))
            rec_len = max(1, c2 - c1 + 1)
            if self.current_file is not None:
                lines = read_text_lines(self.current_file)
                start = (rec_no - 1) * rec_len
                while len(lines) < start + rec_len:
                    lines.append("")
                for i in range(rec_len):
                    fnum = c1 + i
                    lines[start + i] = self.fields[fnum].value if fnum in self.fields else ""
                write_text_lines(self.current_file, lines)
            return None

        if cmd == "INSBOX":
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            rec_no = max(1, int(self._eval_number(read_arg() or "1", 1)))
            rec_len = max(1, c2 - c1 + 1)
            if self.current_file is not None:
                lines = read_text_lines(self.current_file)
                start = max(0, min(len(lines), (rec_no - 1) * rec_len))
                new_rec = [
                    self.fields[c1 + i].value if (c1 + i) in self.fields else ""
                    for i in range(rec_len)
                ]
                lines[start:start] = new_rec
                write_text_lines(self.current_file, lines)
            return None

        if cmd == "ERASEBOX":
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            rec_no = max(1, int(self._eval_number(read_arg() or "1", 1)))
            rec_len = max(1, c2 - c1 + 1)
            if self.current_file is not None:
                lines = read_text_lines(self.current_file)
                start = (rec_no - 1) * rec_len
                if start < len(lines):
                    del lines[start : start + rec_len]
                    write_text_lines(self.current_file, lines)
            return None

        if cmd == "SEARCH":
            fn = read_arg() or "*"
            needle = self._expand_token(read_arg() or "").strip('"').lower()
            _opt = read_arg()
            p = self.current_file if fn == "*" else self.resolve_dos_path(self._expand_token(fn))
            found_line = 0
            if p is not None and p.is_file() and needle:
                for idx, ln in enumerate(read_text_lines(p), 1):
                    if needle in ln.lower():
                        found_line = idx
                        break
            self.reg_x = float(found_line)
            return None

        if cmd == "RECHERCHE":
            fn = read_arg() or "*"
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            self._search_file = self.current_file if fn == "*" else self.resolve_dos_path(self._expand_token(fn))
            self._search_c1 = c1
            self._search_c2 = c2
            self._search_idx = 0
            self.reg_a = "EOF"
            return None

        if cmd == "FINRECHERCHE":
            self._search_file = None
            return None

        if cmd == "FINDFIRST":
            mask = self._expand_token(read_arg() or "*.*")
            self._find_matches = sorted(self.cwd.glob(mask))
            self._find_idx = 0
            if self._find_matches:
                self.reg_a = self._find_matches[0].name
                self._find_idx = 1
                return "STOP_LINE"
            return None

        if cmd == "FINDNEXT":
            if self._find_idx < len(self._find_matches):
                self.reg_a = self._find_matches[self._find_idx].name
                self._find_idx += 1
                return None
            return "STOP_LINE"

        # --- User Database (^USER / ^222) ---
        if cmd == "USER":
            return self._exec_user(read_arg)

        # --- System / Terminal Info ---
        if cmd == "TYPETERM":
            # Respond as Telic Alcatel Minitel 2 (manufacturer 67, type 118, ver 49)
            self.inbuffer = " 67118 49"
            self.reg_a = self.inbuffer
            return None

        if cmd == "SYS":
            code = int(self._eval_number(read_arg() or "0", 0))
            if code == 11:
                self.reg_a = "1"
            else:
                self.reg_a = "0"
            return None

        if cmd == "CONNECTES":
            _fmt = read_arg()
            pseudo = self._get_var("NOM") or "Local"
            self._emit(text_to_vdt_bytes(f" 1  {pseudo}\r\n"))
            return None

        if cmd == "LOC":
            _opt = read_arg()
            self.reg_a = self._get_var("NOM") or "Local"
            return None

        if cmd == "CATALOG":
            row = max(1, int(self._eval_number(read_arg() or "5", 5)))
            n_rows = max(1, int(self._eval_number(read_arg() or "8", 8)))
            cols = max(1, int(self._eval_number(read_arg() or "2", 2)))
            mask = self._expand_token(read_arg() or "*.*")
            files = sorted(
                p.name for p in self.cwd.glob(mask) if p.is_file()
            )[: n_rows * cols]
            col_w = 40 // cols
            for i, name in enumerate(files):
                r = row + (i // cols)
                c = 1 + (i % cols) * col_w
                self._emit(bytes((0x1F, 64 + r, 64 + c)) + text_to_vdt_bytes(name[: col_w - 1]))
            return None

        if cmd == "DIAL":
            _salon = read_arg()
            self._emit_service_line0("Salon local (mode mono-voie)")
            return None

        if cmd in ("DOS", "IMAGEDOS", "EDLIN", "DLOAD", "SENDMSG", "GETMSG", "IMPORT", "TEL", "TRI"):
            read_rest_until_caret()
            return None

        # --- Interactive Wait Commands ---
        if cmd == "DELAY":
            val = max(1, int(self._eval_number(read_arg() or "10", 10)))
            ms = min(3000, max(20, val * 10))
            self._delay_resume_line = self.line_idx
            self.wait_mode = WaitMode.DELAY
            if self.on_delay is not None:
                self.on_delay(ms)
            else:
                self.wait_mode = WaitMode.RUNNING
            return "STOP_LINE"

        if cmd == "PAUSE":
            self._pause_resume_line = self.line_idx
            self.wait_mode = WaitMode.PAUSE
            self._emit_status(f"{self.prog.path.name} — Pause (appuyez sur une touche)")
            return "STOP_LINE"

        if cmd == "INPUT":
            max_len = max(1, min(40, int(self._eval_number(read_arg() or "1", 1))))
            # Check for optional trailing ^*attr on the same line (e.g. ACCUEIL.MLM:55 `^ 43 8 ^*11`)
            attr_bytes = b""
            rest_after = line_text[pos_after_cmd:]
            m_star = re.search(r"\^\*([^\s\r\n;^]+)", rest_after)
            if m_star:
                attr_bytes = _encode_star_attr(m_star.group(1))
                self._emit(attr_bytes)

            dispatch, resume_line = self._scan_dispatch_block(self.line_idx)
            cx, cy = self.get_cursor() if self.get_cursor else (0, 23)
            # Draw fill characters using current Minitel cursor attributes (do NOT emit US,
            # which would reset ^* attributes set right before ^INPUT!), then backspace to start.
            fill = bytes([self.fill_car]) * max_len
            self._emit(fill + (b"\x08" * max_len) + b"\x11")
            self._input_state = InputState(
                max_len=max_len,
                col=cx + 1,
                row=cy,
                fill_char=self.fill_car,
                attr_bytes=attr_bytes,
                buf="",
                dispatch=dispatch,
                resume_line=resume_line,
            )
            self.wait_mode = WaitMode.INPUT
            self._emit_status(f"{self.prog.path.name} — Saisie ({max_len} car.)")
            return "STOP_LINE"

        if cmd == "MENU":
            timeout_arg = read_arg()
            timeout_ms = 0
            if timeout_arg is not None:
                timeout_ms = max(20, int(self._eval_number(timeout_arg, 0)) * 10)
            dispatch, resume_line = self._scan_dispatch_block(self.line_idx)
            if timeout_ms > 0 and not dispatch:
                # Non-blocking brief menu wait (e.g. IDENT.MLM:14 `^ 42 5 ^ 99`)
                self.line_idx = resume_line
                self._delay_resume_line = resume_line
                self.wait_mode = WaitMode.DELAY
                if self.on_delay is not None:
                    self.on_delay(min(500, timeout_ms))
                else:
                    self.wait_mode = WaitMode.RUNNING
                return "STOP_LINE"
            self._menu_state = MenuState(
                dispatch=dispatch,
                resume_line=resume_line,
                timeout_ms=timeout_ms,
            )
            self.wait_mode = WaitMode.MENU
            keys_hint = ", ".join(sorted({k for k, _ in dispatch}))
            self._emit_status(
                f"{self.prog.path.name} — Attente touche ({keys_hint or 'ENVOI'})"
            )
            return "STOP_LINE"

        if cmd == "EDIT":
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            opt3 = read_arg()
            start_c = c1
            if opt3 is not None and opt3.upper() != "V":
                start_c = max(c1, min(c2, int(self._eval_number(opt3, c1))))
            dispatch, resume_line = self._scan_dispatch_block(self.line_idx)
            self._edit_state = EditState(
                c1=c1, c2=c2, cur=start_c, dispatch=dispatch, resume_line=resume_line
            )
            self.wait_mode = WaitMode.EDIT
            self._focus_edit_field()
            return "STOP_LINE"

        if cmd == "LISTE":
            fn = read_arg() or "*"
            c1 = int(self._eval_number(read_arg() or "1", 1))
            c2 = int(self._eval_number(read_arg() or str(c1), c1))
            mdp = read_arg() or "*"
            start_arg = read_arg()

            p = self.current_file if fn == "*" else self.resolve_dos_path(self._expand_token(fn))
            rec_len = max(1, c2)
            lines = read_text_lines(p) if (p is not None and p.is_file()) else []
            total_msgs = len(lines) // rec_len

            descending = False
            if start_arg is None or start_arg == "<":
                msg_num = 1
            elif start_arg == ">":
                msg_num = max(1, total_msgs)
                descending = True
            else:
                msg_num = max(1, min(max(1, total_msgs), int(self._eval_number(start_arg, 1))))
                if total_msgs > 1 and msg_num == total_msgs:
                    descending = True

            if total_msgs > 0:
                self._display_liste_record(lines, rec_len, c1, c2, msg_num, total_msgs)
            self.reg_x = float(msg_num)

            if self._has_dispatch_block_at(self.line_idx):
                dispatch, resume_line = self._scan_dispatch_block(self.line_idx)
                px, py = self.poscur
                self._liste_state = ListeState(
                    file_path=p or Path(),
                    c1=c1,
                    c2=c2,
                    mdp=mdp,
                    msg_num=msg_num,
                    total_msgs=total_msgs,
                    descending=descending,
                    pos_col=px,
                    pos_row=py,
                    buf="",
                    dispatch=dispatch,
                    resume_line=resume_line,
                )
                self._emit(bytes((0x1F, 64 + py, 64 + px)) + b"\x11")
                self.wait_mode = WaitMode.LISTE
                self._emit_status(
                    f"{self.prog.path.name} — Lecture {msg_num}/{total_msgs} "
                    f"([SUITE]/[RETOUR] naviguer, [ENVOI]/[SOMMAIRE])"
                )
                return "STOP_LINE"
            return None

        return None

    # --- Helper methods for commands ---

    def _exec_user(self, read_arg: Callable[..., Optional[str]]) -> Optional[str]:
        sub = (read_arg() or "").upper()
        if sub == "INIT":
            self.users.init_user(self.reg_a)
            return None
        if sub == "OPEN":
            exists = self.users.open_user()
            # MultiM ^USER OPEN <on_not_found>: executes rest of line if user does NOT exist
            return None if not exists else "STOP_LINE"
        if sub == "RELEASE":
            self.users.release_user()
            return None
        if sub == "CODE":
            self.reg_a = self.users.code_for_pseudo(self.reg_a)
            return None
        if sub == "GET":
            fname = (read_arg() or "").upper()
            idx = int(self._eval_number(read_arg() or "1", 1)) if fname == "USERDATA" else 1
            sval, nval = self.users.get_field(fname, idx)
            self.reg_a = sval
            if nval is not None:
                self.reg_x = nval
            return None
        if sub == "PUT":
            fname = (read_arg() or "").upper()
            idx = int(self._eval_number(read_arg() or "1", 1)) if fname == "USERDATA" else 1
            self.users.put_field(fname, self.reg_a, idx)
            return None
        if sub == "READ":
            fname = (read_arg() or "").upper()
            idx = int(self._eval_number(read_arg() or "1", 1)) if fname == "USERDATA" else 1
            res = self.users.read_field_by_code(self.reg_a, fname, idx)
            if res is None:
                return None  # Error -> run rest of line
            sval, nval = res
            self.reg_a = sval
            if nval is not None:
                self.reg_x = nval
            return "STOP_LINE"
        if sub == "WRITE":
            fname = (read_arg() or "").upper()
            idx = 1
            if fname == "USERDATA":
                idx = int(self._eval_number(read_arg() or "1", 1))
            kw = (read_arg() or "").upper()
            val_arg = read_arg() if kw == "AS" else kw
            val = self._expand_token(val_arg or "")
            ok = self.users.write_field_by_code(self.reg_a, fname, val, idx)
            return "STOP_LINE" if ok else None
        if sub == "DELETE":
            ok = self.users.delete_by_code(self.reg_a)
            return "STOP_LINE" if ok else None
        return None

    def _do_jump(self, is_gosub: bool, t1: str, t2: Optional[str]) -> None:
        assert self.prog is not None
        if is_gosub:
            self.call_stack.append(CallFrame(self.prog, self.line_idx))

        target1 = self._expand_token(t1).strip()
        target2 = self._expand_token(t2).strip() if t2 else None

        # @N -> 1-based line number in current program
        if target1.startswith("@") and target1[1:].isdigit():
            self.line_idx = max(0, int(target1[1:]) - 1)
            return

        # >LABEL -> label in current program
        lbl_cand = target1[1:] if target1.startswith(">") else target1
        if target2 is None and lbl_cand.upper() in self.prog.labels:
            self.line_idx = self.prog.labels[lbl_cand.upper()]
            return

        # Load external .MLM program
        new_prog = self._load_mlm(target1)
        if new_prog is None:
            if is_gosub and self.call_stack:
                self.call_stack.pop()
            self._emit_service_line0(f"Introuvable: {target1}")
            return

        self.prog = new_prog
        if target2:
            if target2.startswith("@") and target2[1:].isdigit():
                self.line_idx = max(0, int(target2[1:]) - 1)
            else:
                k = target2.lstrip(">").upper()
                self.line_idx = new_prog.labels.get(k, 0)
        else:
            self.line_idx = 0

    def _exec_cle(self) -> None:
        assert self.prog is not None
        val = self.reg_a.strip().upper()
        lines = self.prog.lines
        idx = self.line_idx
        matched_code: Optional[str] = None
        while idx < len(lines):
            s = lines[idx].strip()
            idx += 1
            if not s:
                continue
            up = s.upper()
            if up.startswith("^FIN") or re.match(r"^\^\s*99\b", up):
                break
            if up.startswith("^118") or up.startswith("^REM"):
                continue
            parts = s.split(None, 1)
            if parts and parts[0].upper() == val and matched_code is None:
                matched_code = parts[1] if len(parts) > 1 else ""
        self.line_idx = idx
        if matched_code:
            self._exec_inline(matched_code)

    def _eval_cond(self, e1: str, op: str, e2: str) -> bool:
        v1 = self._expand_token(e1).strip('"')
        v2 = self._expand_token(e2).strip('"')
        return self._compare_values(v1, op, v2, force_str=False)

    @staticmethod
    def _compare_nums(a: float, op: str, b: float) -> bool:
        if op == "=":
            return a == b
        if op in ("<>", "!="):
            return a != b
        if op == "<":
            return a < b
        if op == ">":
            return a > b
        if op == "<=":
            return a <= b
        if op == ">=":
            return a >= b
        return False

    def _compare_values(self, v1: str, op: str, v2: str, force_str: bool) -> bool:
        if not force_str:
            try:
                return self._compare_nums(float(v1.strip()), op, float(v2.strip()))
            except ValueError:
                pass
        s1, s2 = v1.upper(), v2.upper()
        if op == "=":
            return s1 == s2
        if op in ("<>", "!="):
            return s1 != s2
        if op == "<":
            return s1 < s2
        if op == ">":
            return s1 > s2
        if op == "<=":
            return s1 <= s2
        if op == ">=":
            return s1 >= s2
        return False

    def _render_field(self, fnum: int, pad: bool = True) -> None:
        fd = self.fields.get(fnum)
        if fd is None:
            return
        out = bytearray()
        out.extend((0x1F, 64 + fd.row, 64 + fd.col))
        if fd.attr:
            out.extend(_encode_star_attr(fd.attr))
        text = fd.value[: fd.length]
        if pad and len(text) < fd.length:
            text = text + chr(self.fill_car) * (fd.length - len(text))
        out.extend(text_to_vdt_bytes(text))
        self._emit(bytes(out))

    def _display_liste_record(
        self,
        lines: list[str],
        rec_len: int,
        c1: int,
        c2: int,
        msg_num: int,
        total_msgs: int,
    ) -> None:
        if c1 == 0 and 0 in self.fields:
            self.fields[0].value = f"{msg_num}/{total_msgs}"
        start = (msg_num - 1) * rec_len
        for i in range(rec_len):
            fnum = i + 1
            val = lines[start + i] if start + i < len(lines) else ""
            if fnum in self.fields:
                self.fields[fnum].value = val
            else:
                self.fields[fnum] = FieldDef(fnum, 1, 1, 40, value=val)
        for fnum in range(c1, c2 + 1):
            self._render_field(fnum, pad=True)

    def _focus_edit_field(self) -> None:
        st = self._edit_state
        if st is None:
            return
        fd = self.fields.get(st.cur)
        if fd is None:
            return
        self._render_field(st.cur, pad=True)
        cur_col = min(40, fd.col + len(fd.value))
        out = bytearray((0x1F, 64 + fd.row, 64 + cur_col))
        if fd.attr:
            out.extend(_encode_star_attr(fd.attr))
        out.append(0x11)  # CON
        self._emit(bytes(out))
        self._emit_status(
            f"{self.prog.path.name if self.prog else ''} — Édition champ {st.cur}/{st.c2} "
            f"([SUITE/↓] ligne suiv., [RETOUR/↑] ligne préc., [ENVOI] valider)"
        )

    # --- Interactive Event Handlers (called by PySide6 UI or tests) ---

    def on_delay_done(self) -> None:
        if self.wait_mode == WaitMode.DELAY:
            self.line_idx = self._delay_resume_line
            self.wait_mode = WaitMode.RUNNING
            self.run_until_wait()

    def feed_char(self, ch: str) -> None:
        """Deliver a typed character to the active Minitel input/edit/liste/pause state."""
        if not ch or len(ch) != 1:
            return
        if self.wait_mode == WaitMode.PAUSE:
            self.line_idx = self._pause_resume_line
            self.wait_mode = WaitMode.RUNNING
            self.run_until_wait()
            return

        if self.wait_mode == WaitMode.INPUT and self._input_state is not None:
            st = self._input_state
            if len(st.buf) < st.max_len:
                st.buf += ch
                if self.echo:
                    self._emit(text_to_vdt_bytes(ch))
            return

        if self.wait_mode == WaitMode.EDIT and self._edit_state is not None:
            st = self._edit_state
            fd = self.fields.get(st.cur)
            if fd is None:
                return
            if len(fd.value) < fd.length:
                fd.value += ch
                if self.echo:
                    self._emit(text_to_vdt_bytes(ch))
                if len(fd.value) >= fd.length and st.cur < st.c2:
                    st.cur += 1
                    self._focus_edit_field()
            elif st.cur < st.c2:
                st.cur += 1
                nxt = self.fields.get(st.cur)
                if nxt is not None and len(nxt.value) < nxt.length:
                    nxt.value += ch
                self._focus_edit_field()
            return

        if self.wait_mode == WaitMode.LISTE and self._liste_state is not None:
            st = self._liste_state
            if len(st.buf) < 20:
                st.buf += ch
                if self.echo:
                    self._emit(text_to_vdt_bytes(ch))
            return

    def feed_function_key(self, key: str) -> None:
        """Deliver a Minitel function key (ENV, SOM, SUI, RET, REP, GUI, ANN, COR, CON)."""
        norm = MINITEL_KEY_ALIASES.get(key.upper())
        if norm is None:
            return

        if self.wait_mode == WaitMode.PAUSE:
            self.line_idx = self._pause_resume_line
            self.wait_mode = WaitMode.RUNNING
            self.run_until_wait()
            return

        if self.wait_mode == WaitMode.INPUT and self._input_state is not None:
            st = self._input_state
            if norm == "COR":
                if st.buf:
                    st.buf = st.buf[:-1]
                    self._emit(b"\x08" + bytes([st.fill_char]) + b"\x08")
                return
            if norm == "ANN" and ("ANN", False) not in st.dispatch and ("ANN", True) not in st.dispatch:
                n_prev = len(st.buf)
                st.buf = ""
                if n_prev > 0:
                    self._emit(
                        (b"\x08" * n_prev)
                        + bytes([st.fill_char]) * n_prev
                        + (b"\x08" * n_prev)
                    )
                return

            self.reg_a = st.buf
            handler = self._pick_handler(st.dispatch, norm, is_empty=(st.buf == ""))
            if handler is not None:
                self._emit(b"\x14")  # COFF
                self._input_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(handler)
                self.run_until_wait()
                return
            if norm == "ENV":
                self._emit(b"\x14")  # COFF
                self._input_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self.run_until_wait()
                return
            if norm in self.global_tf:
                self._emit(b"\x14")
                self._input_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(self.global_tf[norm])
                self.run_until_wait()
                return
            return

        if self.wait_mode == WaitMode.MENU and self._menu_state is not None:
            st = self._menu_state
            handler = self._pick_handler(st.dispatch, norm, is_empty=True)
            if handler is not None:
                self._menu_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(handler)
                self.run_until_wait()
                return
            if norm in self.global_tf:
                self._menu_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(self.global_tf[norm])
                self.run_until_wait()
                return
            return

        if self.wait_mode == WaitMode.EDIT and self._edit_state is not None:
            st = self._edit_state
            fd = self.fields.get(st.cur)
            if norm == "COR":
                if fd is not None and fd.value:
                    fd.value = fd.value[:-1]
                    self._focus_edit_field()
                elif st.cur > st.c1:
                    st.cur -= 1
                    self._focus_edit_field()
                return
            if norm == "ANN":
                if fd is not None:
                    fd.value = ""
                    self._focus_edit_field()
                return
            if norm == "SUI":
                if st.cur < st.c2:
                    st.cur += 1
                    self._focus_edit_field()
                else:
                    # Finish edit on SUITE past last line
                    self._emit(b"\x14")
                    self._edit_state = None
                    self.line_idx = st.resume_line
                    self.wait_mode = WaitMode.RUNNING
                    self.run_until_wait()
                return
            if norm == "RET":
                if st.cur > st.c1:
                    st.cur -= 1
                    self._focus_edit_field()
                return
            handler = self._pick_handler(st.dispatch, norm, is_empty=True)
            if handler is not None:
                self._emit(b"\x14")
                self._edit_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(handler)
                self.run_until_wait()
                return
            if norm == "ENV":
                self._emit(b"\x14")
                self._edit_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self.run_until_wait()
                return
            if norm in self.global_tf:
                self._emit(b"\x14")
                self._edit_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(self.global_tf[norm])
                self.run_until_wait()
                return
            return

        if self.wait_mode == WaitMode.LISTE and self._liste_state is not None:
            st = self._liste_state
            if norm == "COR":
                if st.buf:
                    st.buf = st.buf[:-1]
                    self._emit(b"\x08 \x08")
                return
            if norm == "ANN" and st.buf:
                st.buf = ""
                self._emit(bytes((0x1F, 64 + st.pos_row, 64 + st.pos_col)) + b"\x18")
                return

            # Check explicit handler in ^LISTE dispatch block first
            handler = self._pick_handler(st.dispatch, norm, is_empty=(st.buf == ""))
            if handler is not None:
                self.reg_a = st.buf
                self.reg_x = float(st.msg_num)
                self._emit(b"\x14")
                self._liste_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(handler)
                self.run_until_wait()
                return

            # Built-in ^LISTE navigation (SUITE / RETOUR / ANN delete)
            if norm in ("SUI", "RET") and st.total_msgs > 0:
                delta = (-1 if st.descending else 1) if norm == "SUI" else (1 if st.descending else -1)
                new_num = st.msg_num + delta
                if 1 <= new_num <= st.total_msgs:
                    st.msg_num = new_num
                    self.reg_x = float(st.msg_num)
                    if self.fond_vdt:
                        fp = self.resolve_dos_path(self.fond_vdt, for_page=True)
                        if fp.is_file():
                            self._emit(load_vdt_bytes(fp))
                    lines = read_text_lines(st.file_path)
                    self._display_liste_record(
                        lines, max(1, st.c2), st.c1, st.c2, st.msg_num, st.total_msgs
                    )
                    st.buf = ""
                    self._emit(bytes((0x1F, 64 + st.pos_row, 64 + st.pos_col)) + b"\x11")
                    self._emit_status(
                        f"{self.prog.path.name if self.prog else ''} — Lecture {st.msg_num}/{st.total_msgs}"
                    )
                else:
                    self._emit_service_line0("Fin de la liste.")
                    self._emit(bytes((0x1F, 64 + st.pos_row, 64 + st.pos_col)) + b"\x11")
                return

            if norm == "ANN" and st.mdp == "*" and st.total_msgs > 0:
                rec_len = max(1, st.c2)
                lines = read_text_lines(st.file_path)
                start = (st.msg_num - 1) * rec_len
                if start < len(lines):
                    del lines[start : start + rec_len]
                    write_text_lines(st.file_path, lines)
                    st.total_msgs = len(lines) // rec_len
                    if st.total_msgs == 0:
                        self._emit_service_line0("Message effacé (BAL vide).")
                        self._liste_state = None
                        self.line_idx = st.resume_line
                        self.wait_mode = WaitMode.RUNNING
                        self.run_until_wait()
                        return
                    st.msg_num = max(1, min(st.total_msgs, st.msg_num))
                    self.reg_x = float(st.msg_num)
                    if self.fond_vdt:
                        fp = self.resolve_dos_path(self.fond_vdt, for_page=True)
                        if fp.is_file():
                            self._emit(load_vdt_bytes(fp))
                    self._display_liste_record(
                        lines, rec_len, st.c1, st.c2, st.msg_num, st.total_msgs
                    )
                    self._emit_service_line0("Message effacé.")
                    self._emit(bytes((0x1F, 64 + st.pos_row, 64 + st.pos_col)) + b"\x11")
                return

            if norm in self.global_tf:
                self._emit(b"\x14")
                self._liste_state = None
                self.line_idx = st.resume_line
                self.wait_mode = WaitMode.RUNNING
                self._exec_inline(self.global_tf[norm])
                self.run_until_wait()
                return

    @staticmethod
    def _pick_handler(
        dispatch: dict[tuple[str, bool], str],
        key: str,
        *,
        is_empty: bool,
    ) -> Optional[str]:
        if is_empty and (key, True) in dispatch:
            return dispatch[(key, True)]
        if (key, False) in dispatch:
            return dispatch[(key, False)]
        if (key, True) in dispatch:
            return dispatch[(key, True)]
        return None
