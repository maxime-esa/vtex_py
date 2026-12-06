"""Videotex display RAM, DRCS matrices, attribute constants, and character utilities.

Ported from VDTDISP.PAS and VTEX.PAS (VTEX v1.1b by Thierry Jaouen).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .fonts import C_CEDILLE, JEU_G0, JEU_G2, JEU_G2B, mat_graphik

SCREEN_LONG = 40
SCREEN_HIGH = 25  # Line 0 is the special Minitel status line

# Attribute bitmasks (16-bit word, identical to VDTDISP.PAS / EMULM2.PAS)
TRAIT = 7
FOND = 56

TAILLE_HAUTE = 64
TAILLE_LARGE = 128
TAILLE = TAILLE_LARGE + TAILLE_HAUTE

INVERSE = 256
STABLE = 512
DISJOINT = 1024
SOULIGNE = 1024
MASK = 2048

ATT_COMPLEMENT = 4096   # Complement cell of a double-width/double-height character
GRAPHIK = 8192
DRCS = 16384
DELIM = 32768

# Extension byte values (complement quadrant for double-size characters)
COMPLEMENT_NULL = 0x00
COMPLEMENT_HAUT = 0x01
COMPLEMENT_DROITE = 0x02
COMPLEMENT_HAUT_DROITE = 0x03

ATT_NOTHING = TRAIT + STABLE + GRAPHIK
ATT_INIT = TRAIT + STABLE
BASE_PANEL = TRAIT + STABLE

TXT_COUL: tuple[str, ...] = (
    "Noir",
    "Bleu",
    "Rouge",
    "Magenta",
    "Vert",
    "Cyan",
    "Jaune",
    "Blanc",
)

TXT_TAIL: tuple[str, ...] = (
    "Normale",
    "Haute",
    "Large",
    "Double",
)

ACCENT: tuple[int, ...] = (65, 66, 67, 72, 75)

SS2_CODES: tuple[int, ...] = (
    0x21, 0x23, 0x24, 0x26, 0x27, 0x2C, 0x2D, 0x2E, 0x2F, 0x30, 0x31,
    0x38, 0x3C, 0x3D, 0x3E, 0x6A, 0x7A, 0x7B,
)

VOYELLE: tuple[int, ...] = (ord("a"), ord("e"), ord("i"), ord("o"), ord("u"))

# Arrow characters (< 32) mapping to SS2 codes (VDTDISP.PAS TabInf32)
TAB_INF32: dict[int, int] = {
    24: ord("-"),
    25: ord("/"),
    26: ord("."),
    27: ord(","),
}

# CP437/CP850 (>= 128) -> Videotex (SS2 byte, G0 byte) (VDTDISP.PAS TabSup128)
TAB_SUP128: dict[int, tuple[int, int]] = {
    128: (75, 67),    # Ç
    129: (72, 117),   # ü
    130: (66, 101),   # é
    131: (67, 97),    # â
    132: (72, 97),    # ä
    133: (65, 97),    # à
    135: (75, 99),    # ç
    136: (67, 101),   # ê
    137: (72, 101),   # ë
    138: (65, 101),   # è
    139: (72, 105),   # ï
    140: (67, 105),   # î
    141: (0, 105),    # ì -> i
    142: (0, 65),     # Ä -> A
    143: (67, 65),    # Å -> Â
    144: (66, 69),    # É
    145: (122, 0),    # æ
    146: (106, 0),    # Æ
    147: (67, 111),   # ô
    148: (72, 111),   # ö
    149: (0, 111),    # ò -> o
    150: (67, 117),   # û
    151: (65, 117),   # ù
    152: (0, 121),    # ÿ -> y
    153: (0, 79),     # Ö -> O
    154: (0, 85),     # Ü -> U
    156: (35, 0),     # £
    160: (0, 97),     # á -> a
    161: (0, 105),    # í -> i
    162: (0, 111),    # ó -> o
    163: (0, 117),    # ú -> u
    164: (0, 110),    # ñ -> n
    165: (0, 78),     # Ñ -> N
    171: (61, 0),     # ½
    172: (60, 0),     # ¼
    176: (0, 127),    # ░
    177: (0, 127),    # ▒
    178: (0, 127),    # ▓
    179: (0, 124),    # │ -> |
    186: (0, 124),    # ║ -> |
    196: (0, 96),     # ─ -> `
    205: (0, 96),     # ═ -> `
    219: (0, 127),    # █
    220: (0, 95),     # ▄ -> _
    221: (0, 123),    # ▌ -> {
    222: (0, 125),    # ▐ -> }
    223: (0, 126),    # ▀ -> ~
    225: (123, 0),    # ß
    237: (62, 0),     # ¾
    241: (49, 0),     # ±
    246: (56, 0),     # ÷
    248: (48, 0),     # °
}


@dataclass
class VDispRamEl:
    """Single cell in the 40x25 Minitel display RAM."""

    car: int = 0
    att: int = ATT_NOTHING


RamChangeCallback = Callable[[int, int, int, int], None]


class VDispScreen:
    """Holds the 40x25 display RAM, complement Ext map, and 2x94 DRCS matrices."""

    def __init__(self, use_drcs: bool = True) -> None:
        self.ram: list[list[VDispRamEl]] = [
            [VDispRamEl() for _ in range(SCREEN_LONG)]
            for _ in range(SCREEN_HIGH)
        ]
        self.ext: list[list[int]] = [
            [COMPLEMENT_NULL] * SCREEN_LONG for _ in range(SCREEN_HIGH)
        ]
        self.use_drcs = use_drcs
        self.drcs: Optional[list[list[list[int]]]] = (
            [[[0] * 10 for _ in range(94)] for _ in range(2)] if use_drcs else None
        )
        self.drcs_detected: bool = False
        self.on_ram_change: Optional[RamChangeCallback] = None

    def notify_change(self, x: int, y: int, lg: int, ht: int) -> None:
        if self.on_ram_change is not None:
            self.on_ram_change(x, y, lg, ht)

    def clear_ram(self) -> None:
        for y in range(SCREEN_HIGH):
            row = self.ram[y]
            ext_row = self.ext[y]
            for x in range(SCREEN_LONG):
                row[x].car = 0
                row[x].att = ATT_NOTHING
                ext_row[x] = COMPLEMENT_NULL
            self.notify_change(0, y, SCREEN_LONG, 1)

    def clear_drcs(self) -> None:
        if self.drcs is not None:
            for g in range(2):
                for idx in range(94):
                    self.drcs[g][idx] = [0] * 10
        self.drcs_detected = False

    def in_ram(self, x: int, y: int, car: int, att: int, n_complement: int) -> None:
        """Write a cell to RAM and propagate serial attributes to the right (VDTDISP.PAS InRam)."""
        bx = x
        by = y

        el = self.ram[y][x]
        el.car = car & 0xFF
        el.att = att & 0xFFFF
        self.ext[y][x] = n_complement
        if car != 0 and (att & DRCS) != 0:
            self.drcs_detected = True

        x += 1
        if x <= SCREEN_LONG - 1:
            ex_att = self.ram[y][x].att
            if (
                ((ex_att & GRAPHIK) != 0 and (ex_att & MASK) != (att & MASK))
                or (
                    (ex_att & GRAPHIK) == 0
                    and (ex_att & (FOND + SOULIGNE + MASK))
                    != (att & (FOND + SOULIGNE + MASK))
                )
            ):
                end_b = False
                while x < SCREEN_LONG and not end_b:
                    el = self.ram[y][x]
                    ex_att = el.att
                    if (ex_att & DELIM) != 0:
                        end_b = True
                    else:
                        if (ex_att & GRAPHIK) != 0:
                            att = (att & ~(FOND + SOULIGNE)) | (
                                ex_att & (FOND + SOULIGNE)
                            )
                            ex_att = (ex_att & ~MASK) | (att & MASK)
                        else:
                            ex_att = (ex_att & ~(FOND + SOULIGNE + MASK)) | (
                                att & (FOND + SOULIGNE + MASK)
                            )
                        el.att = ex_att
                        x += 1

        self.notify_change(bx, by, x - bx, 1)

    def write_vd_ram(self, x: int, y: int, car: int, att: int) -> None:
        """Write a character with double-height / double-width complements (VDTDISP.PAS WriteVDRam)."""
        if (att & TAILLE_HAUTE) != 0 and y > 1:
            if car == 0x20 and (att & DELIM) != 0:
                if (att & TAILLE_LARGE) != 0 and x < SCREEN_LONG - 1:
                    self.in_ram(
                        x + 1, y - 1, car, att | ATT_COMPLEMENT, COMPLEMENT_HAUT_DROITE
                    )
                self.in_ram(x, y - 1, car, att | ATT_COMPLEMENT, COMPLEMENT_HAUT)
            else:
                prec_att = self.ram[y - 1][x - 1].att if x > 0 else ATT_NOTHING
                prec_att = (att & ~(FOND + SOULIGNE + MASK)) | (
                    prec_att & (FOND + SOULIGNE + MASK)
                )
                if (prec_att & TAILLE_LARGE) != 0 and x < SCREEN_LONG - 1:
                    self.in_ram(
                        x + 1,
                        y - 1,
                        car,
                        prec_att | ATT_COMPLEMENT,
                        COMPLEMENT_HAUT_DROITE,
                    )
                self.in_ram(x, y - 1, car, prec_att | ATT_COMPLEMENT, COMPLEMENT_HAUT)

        if (att & TAILLE_LARGE) != 0 and x < SCREEN_LONG - 1:
            self.in_ram(x + 1, y, car, att | ATT_COMPLEMENT, COMPLEMENT_DROITE)

        self.in_ram(x, y, car, att & ~ATT_COMPLEMENT, COMPLEMENT_NULL)

    def direct_vd_ram(self, x: int, y: int, car: int, att: int) -> None:
        """Write directly to RAM without serial propagation (VDTDISP.PAS DirectVDRam)."""
        bx, by, blg, bht = x, y, 1, 1
        car &= 0xFF
        att &= 0xFFFF

        self.ram[y][x].car = car
        self.ram[y][x].att = att & ~ATT_COMPLEMENT
        self.ext[y][x] = COMPLEMENT_NULL
        if car != 0 and (att & DRCS) != 0:
            self.drcs_detected = True

        if (att & TAILLE_HAUTE) != 0 and y > 1:
            by = y - 1
            bht = 2
            self.ram[y - 1][x].car = car
            self.ram[y - 1][x].att = att | ATT_COMPLEMENT
            self.ext[y - 1][x] = COMPLEMENT_HAUT
            if (att & TAILLE_LARGE) != 0 and x < SCREEN_LONG - 1:
                blg = 2
                self.ram[y - 1][x + 1].car = car
                self.ram[y - 1][x + 1].att = att | ATT_COMPLEMENT
                self.ext[y - 1][x + 1] = COMPLEMENT_HAUT_DROITE

        if (att & TAILLE_LARGE) != 0 and x < SCREEN_LONG - 1:
            blg = 2
            self.ram[y][x + 1].car = car
            self.ram[y][x + 1].att = att | ATT_COMPLEMENT
            self.ext[y][x + 1] = COMPLEMENT_DROITE

        self.notify_change(bx, by, blg, bht)


def inv_graph_corrector(val: int) -> int:
    """Restore graphic mosaic value 0..63 from stored byte (VTEX.PAS InvGraphCorrector)."""
    val &= 127
    if val >= 96:
        val -= 64
    elif val == 95:
        val = 63
    else:
        val -= 32
    return val & 63


def ibm_vdt(car: int) -> list[int]:
    """Translate a single internal byte back into Videotex code bytes (VDTDISP.PAS IbmVdt)."""
    dest: list[int] = []
    car &= 0xFF
    if car < 32:
        if 24 <= car <= 27:
            dest.append(25)
            dest.append(TAB_INF32[car])
        elif car == 21:
            dest.append(25)
            dest.append(39)
    elif car < 128:
        dest.append(car)
    else:
        c1, c2 = TAB_SUP128.get(car, (0, 0))
        if c1 > 0:
            dest.append(25)
            dest.append(c1)
        if c2 > 0:
            dest.append(c2)
    return dest


def g_what(
    car: int,
    att: int,
    drcs: Optional[list[list[list[int]]]],
) -> tuple[str, tuple[int, ...]]:
    """Return character description (e.g. 'G0 41', 'G1 7F', 'G2 42 65') and 8x10 matrix.

    Ported from VTEX.PAS GWhat / ShowCar.
    """
    if car == 0:
        return "VIDE", JEU_G0[0]
    if (att & ATT_COMPLEMENT) != 0:
        return "COMPLEM.", JEU_G0[0]

    if (att & GRAPHIK) != 0:
        if (att & DRCS) == 0:
            mat = mat_graphik(inv_graph_corrector(car), disjoint=(att & DISJOINT) != 0)
            label = f"G1 {car:02X}"
        else:
            if car in (32, 127) or drcs is None:
                mat = mat_graphik(inv_graph_corrector(car), disjoint=False)
            else:
                idx = car - ord("!")
                mat = tuple(drcs[1][idx]) if 0 <= idx < 94 else JEU_G0[0]
            label = f"G'1 {car:02X}"
    else:
        d = ibm_vdt(car)
        if not d:
            d = [32]
        if d[0] >= 32:
            if (att & DRCS) == 0:
                idx = d[0] - 32
                mat = JEU_G0[idx] if 0 <= idx < len(JEU_G0) else JEU_G0[0]
                label = f"G0 {d[0]:02X}"
            else:
                if car in (32, 127) or drcs is None:
                    idx = d[0] - 32
                    mat = JEU_G0[idx] if 0 <= idx < len(JEU_G0) else JEU_G0[0]
                else:
                    idx = d[0] - ord("!")
                    mat = tuple(drcs[0][idx]) if 0 <= idx < 94 else JEU_G0[0]
                label = f"G'0 {d[0]:02X}"
        else:
            b2 = d[1] if len(d) > 1 else 0
            if b2 in ACCENT:
                c_idx = ACCENT.index(b2)
                b3 = d[2] if len(d) > 2 else 32
                if b3 in VOYELLE:
                    g_idx = VOYELLE.index(b3)
                    m_idx = c_idx * 5 + g_idx
                    mat = JEU_G2B[m_idx] if m_idx < len(JEU_G2B) else JEU_G0[0]
                elif b3 == ord("c"):
                    mat = JEU_G2B[C_CEDILLE]
                else:
                    idx = b3 - 32
                    mat = JEU_G0[idx] if 0 <= idx < len(JEU_G0) else JEU_G0[0]
                label = f"G2 {b2:02X} {b3:02X}"
            else:
                if b2 in SS2_CODES:
                    mat = JEU_G2[SS2_CODES.index(b2)]
                else:
                    mat = JEU_G0[0]
                label = f"G2 {b2:02X}"

    if car == 0x20 and (att & DELIM) != 0:
        label += " *"
    return label, mat
