"""Minitel 2 Videotex terminal emulator and decoder.

Ported from EMULM2.PAS (VTEX v1.1b by Thierry Jaouen).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable, Optional

from .vdtdisp import (
    ATT_INIT,
    ATT_NOTHING,
    COMPLEMENT_NULL,
    DELIM,
    DISJOINT,
    DRCS,
    FOND,
    GRAPHIK,
    INVERSE,
    MASK,
    SCREEN_HIGH,
    SCREEN_LONG,
    SOULIGNE,
    STABLE,
    TAILLE,
    TAILLE_HAUTE,
    TAILLE_LARGE,
    TRAIT,
    VDispRamEl,
    VDispScreen,
)

LONG_PCODE = 10

# Videotex color index (0..7) -> Minitel luminance / VGA palette index (0..7)
COUL_PC: tuple[int, ...] = (0, 2, 4, 6, 1, 3, 5, 7)

# EMOP = EMul OPération return codes
EMOP_NIL = 0
EMOP_CHGSTATUSFONC = 1
EMOP_ACKRESET = 2

EMOP_ROLLON = 32
EMOP_ROLLOFF = 33
EMOP_RESET = 34
EMOP_CONNEXION = 35
EMOP_DECONNEXION = 36
EMOP_CURON = 37
EMOP_CUROFF = 38
EMOP_RET = 39
EMOP_RETINV = 40
EMOP_ENQROM = 41
EMOP_PROCON = 42
EMOP_PROCOFF = 43
EMOP_POSCUR = 44
EMOP_IDEN1 = 45
EMOP_IDEN2 = 46
EMOP_ENQRAM1 = 47
EMOP_ENQRAM2 = 48
EMOP_TELEINFO = 49
EMOP_MIXTE1 = 50
EMOP_MIXTE2 = 51
EMOP_REPSTATUSFONC = 52
EMOP_OPPO = 53
EMOP_OPPORE = 54
EMOP_MINUSCULE = 55
EMOP_MAJUSCULE = 56
EMOP_MSKON = 57
EMOP_MSKOFF = 58

CAR_ERROR_M1B = 127

# Exact raw CP437/CP850 byte values from EMULM2.PAS TabExt[32..127]
_U = ord("_")
TAB_EXT: tuple[int, ...] = (
    # 32..47
    _U, _U, _U, 0x9C, ord("$"), _U, ord("#"), 21, _U, _U, _U, _U, 27, 24, 26, 25,
    # 48..63
    0xF8, 0xF1, _U, _U, _U, _U, _U, _U, 0xF6, _U, _U, _U, 0xAC, 0xAB, 0xED, _U,
    # 64..79
    _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U,
    # 80..95
    _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, _U,
    # 96..111
    _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, 0x92, _U, _U, _U, _U, _U,
    # 112..127
    _U, _U, _U, _U, _U, _U, _U, _U, _U, _U, 0x91, 0xE1, _U, _U, _U, _U,
)

# Exact raw byte values from EMULM2.PAS TabAccent_*[65..72]
TAB_ACCENT_A: tuple[int, ...] = (0x85, ord("a"), 0x83, ord("a"), ord("a"), ord("a"), ord("a"), 0x84)
TAB_ACCENT_E: tuple[int, ...] = (0x8A, 0x82, 0x88, ord("e"), ord("e"), ord("e"), ord("e"), 0x89)
TAB_ACCENT_I: tuple[int, ...] = (ord("i"), ord("i"), 0x8C, ord("i"), ord("i"), ord("i"), ord("i"), 0x8B)
TAB_ACCENT_O: tuple[int, ...] = (ord("o"), ord("o"), 0x93, ord("o"), ord("o"), ord("o"), ord("o"), 0x94)
TAB_ACCENT_U: tuple[int, ...] = (0x97, ord("u"), 0x96, ord("u"), ord("u"), ord("u"), ord("u"), 0x81)

_SS2_FILTERED = frozenset(range(68, 72)) | {74} | frozenset(range(77, 80))
_SEP_RESET_CODES = frozenset({0x53, 0x59, 0x5E, 0x70, 0x71})


def traducteur_two(car_one: int, car: int) -> int:
    """Combine an SS2 accent code (65..72 or 75) with a base character."""
    if car_one == 75:
        if car == ord("c"):
            return 0x87
        if car == ord("C"):
            return 0x80
        return car
    idx = car_one - 65
    if 0 <= idx <= 7:
        if car == ord("a"):
            return TAB_ACCENT_A[idx]
        if car == ord("e"):
            return TAB_ACCENT_E[idx]
        if car == ord("i"):
            return TAB_ACCENT_I[idx]
        if car == ord("o"):
            return TAB_ACCENT_O[idx]
        if car == ord("u"):
            return TAB_ACCENT_U[idx]
    return car


class EmulAiguillage(Enum):
    NUL = auto()
    REP = auto()
    SEP = auto()
    SS2 = auto()
    SS2_M = auto()
    SS3 = auto()
    US = auto()
    ESC = auto()
    FILT = auto()
    PRO1 = auto()
    PRO2 = auto()
    PRO3 = auto()
    ISO_6429 = auto()
    ISO_2022 = auto()
    TRANS_MODE = auto()
    JEU_DRCS = auto()
    TELE_DRCS = auto()


@dataclass
class EmulCfg:
    emul_trans: bool = True
    visuel_convert: bool = True
    rtic: bool = True
    ins_low_only: bool = False
    c15_clr: bool = False


@dataclass
class EmulRdy:
    cur_off_on: bool = False


@dataclass
class EmulSitu:
    x: int = 0
    y: int = 1
    g0: bool = True       # False => G'0 (DRCS) active
    g1: bool = True       # False => G'1 (DRCS) active
    att: int = ATT_INIT
    latent: int = 0
    cur_pos: bool = False

    def copy(self) -> EmulSitu:
        return EmulSitu(
            x=self.x,
            y=self.y,
            g0=self.g0,
            g1=self.g1,
            att=self.att,
            latent=self.latent,
            cur_pos=self.cur_pos,
        )


@dataclass
class EmulStat:
    last_car: int = 0
    last_not_drcs: bool = False
    md_ins: bool = False
    md_page: bool = True
    cur_on: bool = False
    n_g: int = 0          # DRCS charset being downloaded (0 = G'0, 1 = G'1)
    msk_ecran: bool = False


@dataclass
class ProRec:
    par1: int = 0
    par2: int = 0
    par3: int = 0
    par4: int = 0
    par5: int = 0
    par6: int = 0
    par7: int = 0
    pcode: list[int] = field(default_factory=lambda: [0] * LONG_PCODE)


class EmulM2:
    """Minitel 2 Videotex decoder / terminal emulator."""

    def __init__(self, screen: VDispScreen) -> None:
        self.screen = screen
        self.aig: EmulAiguillage = EmulAiguillage.NUL
        self.cfg: EmulCfg = EmulCfg()
        self.stat: EmulStat = EmulStat()
        self.situ: EmulSitu = EmulSitu()
        self.saved: bool = False
        self.save: EmulSitu = EmulSitu()
        self.rdy: EmulRdy = EmulRdy()
        self.pro: ProRec = ProRec()
        self.on_drcs_update: Optional[Callable[[], None]] = None

    def init_emul(self) -> None:
        """Reset emulator state (without clearing RAM/DRCS), matching EMULM2.PAS InitEmul."""
        self.aig = EmulAiguillage.NUL
        self.cfg = EmulCfg()
        self.stat = EmulStat()
        self.situ = EmulSitu()
        self.saved = False
        self.save = EmulSitu()
        self.rdy = EmulRdy()
        self.pro = ProRec()

    def reset_full(self) -> None:
        """Clear RAM & DRCS, init emulator, and execute VTEX's initial screen-clear sequence."""
        self.screen.clear_ram()
        self.screen.clear_drcs()
        self.init_emul()
        # Same initial sequence as VTEX.PAS line 855: #12 #31 '@A' #24 #10
        self.emul_bytes(b"\x0c\x1f@A\x18\x0a")

    def emul_bytes(self, data: bytes) -> None:
        for b in data:
            self.emul(b)

    # --- Low-level RAM operations (EMULM2.PAS) ---

    def _scr_up(self, y: int) -> None:
        """Scroll lines y..24 up by 1 line (y in 1..23)."""
        if 0 < y < SCREEN_HIGH - 1:
            ram = self.screen.ram
            ext = self.screen.ext
            for row in range(y, SCREEN_HIGH - 1):
                ram[row] = ram[row + 1]
                ext[row] = ext[row + 1]
            ram[SCREEN_HIGH - 1] = [VDispRamEl() for _ in range(SCREEN_LONG)]
            ext[SCREEN_HIGH - 1] = [COMPLEMENT_NULL] * SCREEN_LONG
            self.screen.notify_change(0, y, SCREEN_LONG, SCREEN_HIGH - y)

    def _scr_down(self, y: int) -> None:
        """Scroll lines y..24 down by 1 line (y in 1..23)."""
        if 0 < y < SCREEN_HIGH - 1:
            ram = self.screen.ram
            ext = self.screen.ext
            for row in range(SCREEN_HIGH - 1, y, -1):
                ram[row] = ram[row - 1]
                ext[row] = ext[row - 1]
            ram[y] = [VDispRamEl() for _ in range(SCREEN_LONG)]
            ext[y] = [COMPLEMENT_NULL] * SCREEN_LONG
            self.screen.notify_change(0, y, SCREEN_LONG, SCREEN_HIGH - y)

    def _clr_ligne_mntl(self, y: int, x_start: int, lim: int) -> None:
        ram = self.screen.ram
        ext = self.screen.ext
        for i in range(x_start + 1, lim + 1):
            ram[y][i].car = 0
            ram[y][i].att = ATT_NOTHING
            ext[y][i] = COMPLEMENT_NULL
        self.screen.in_ram(x_start, y, 0, ATT_NOTHING, COMPLEMENT_NULL)
        if lim > x_start:
            self.screen.notify_change(x_start + 1, y, lim - x_start, 1)

    def _clr_scr_mntl(self, y: int, lim: int) -> None:
        for row in range(y, lim + 1):
            self._clr_ligne_mntl(row, 0, SCREEN_LONG - 1)

    def _sup_mntl(self, x: int, y: int, nbre: int) -> None:
        if x + nbre < SCREEN_LONG:
            ram = self.screen.ram
            ext = self.screen.ext
            for i in range(x + nbre, SCREEN_LONG):
                nc = ext[y][i]
                self.screen.in_ram(i - nbre, y, ram[y][i].car, ram[y][i].att, nc)
            x = SCREEN_LONG - nbre
        self._clr_ligne_mntl(y, x, SCREEN_LONG - 1)

    def _ins_mntl(self, x: int, y: int, nbre: int) -> None:
        if x + nbre < SCREEN_LONG:
            ram = self.screen.ram
            ext = self.screen.ext
            for i in range(SCREEN_LONG - 1, x + nbre - 1, -1):
                ram[y][i].car = ram[y][i - nbre].car
                ram[y][i].att = ram[y][i - nbre].att
                ext[y][i] = ext[y][i - nbre]
            self.screen.notify_change(x + nbre, y, SCREEN_LONG - (x + nbre), 1)
        else:
            nbre = SCREEN_LONG - x
        self._clr_ligne_mntl(y, x, x + nbre - 1)

    # --- Cursor & attribute helpers ---

    def _cur_home(self) -> None:
        self.situ.x = 0
        self.situ.y = 1
        self.situ.att = ATT_INIT
        self.situ.latent = 0
        self.situ.cur_pos = True
        self.saved = False

    def _corrige_car(self, car: int, att: int) -> int:
        if (att & DRCS) == 0:
            if (att & GRAPHIK) == 0:
                if self.cfg.visuel_convert:
                    if car == 96:
                        return 196
                    if car == 124:
                        return 179
            else:
                if 64 <= car <= 94:
                    return car + 32
                if car == 127:
                    return 95
        return car

    def _prop_att(
        self,
        y: int,
        car: int,
        att: int,
        latent: int,
        prec_att: int,
        can_be_delim: bool,
    ) -> tuple[int, int]:
        if (att & GRAPHIK) == 0:
            if can_be_delim and car == 32 and latent != 0:
                att |= DELIM
                latent = 0
            else:
                if (prec_att & GRAPHIK) != 0:
                    prec_att &= ~SOULIGNE
                att = (att & ~(FOND + SOULIGNE + MASK + DELIM)) | (
                    prec_att & (FOND + SOULIGNE + MASK)
                )
        else:
            if can_be_delim and car == 32 and (latent & MASK) != 0:
                att |= DELIM
                latent = 0
            else:
                att = (att & ~(MASK + DELIM)) | (prec_att & MASK)
                latent &= ~(FOND + SOULIGNE)
        if y <= 1 and (att & TAILLE) == TAILLE:
            att &= ~TAILLE
        return att, latent

    def _cur_move(self, x: int, y: int, att: int) -> tuple[int, int]:
        if (att & TAILLE_LARGE) != 0:
            x += 2
        else:
            x += 1
        if x > SCREEN_LONG - 1:
            if y > 0:
                x = 0
                if (att & TAILLE_HAUTE) != 0:
                    y += 2
                    if y > SCREEN_HIGH - 1:
                        if self.stat.md_page:
                            y = 2
                        else:
                            self._scr_up(1)
                            if y > SCREEN_HIGH:
                                self._scr_up(1)
                            y = SCREEN_HIGH - 1
                else:
                    y += 1
                    if y > SCREEN_HIGH - 1:
                        if self.stat.md_page:
                            y = 1
                        else:
                            self._scr_up(1)
                            y = SCREEN_HIGH - 1
            else:
                x = SCREEN_LONG - 1
        return x, y

    def _insert_att(self, x: int, y: int, att: int) -> None:
        if (att & TAILLE_HAUTE) != 0 and y > 1 and not self.cfg.ins_low_only:
            if (att & TAILLE_LARGE) != 0 and x < SCREEN_LONG - 1:
                self._ins_mntl(x, y - 1, 2)
            else:
                self._ins_mntl(x, y - 1, 1)
        if (att & TAILLE_LARGE) != 0 and x < SCREEN_LONG - 1:
            self._ins_mntl(x, y, 2)
        else:
            self._ins_mntl(x, y, 1)

    def _add_drcs(self, att: int) -> int:
        if (att & GRAPHIK) == 0:
            if not self.situ.g0:
                att |= DRCS
        else:
            if not self.situ.g1:
                att |= DRCS
        return att

    def _new_car(self, car: int, not_drcs: bool) -> None:
        prec_att = (
            self.screen.ram[self.situ.y][self.situ.x - 1].att
            if self.situ.x > 0
            else ATT_NOTHING
        )
        att = self.situ.att if not_drcs else self._add_drcs(self.situ.att)
        x = self.situ.x
        y = self.situ.y
        latent = self.situ.latent

        self.stat.last_car = car
        self.stat.last_not_drcs = not_drcs

        car = self._corrige_car(car, att)
        att, latent = self._prop_att(y, car, att, latent, prec_att, True)

        if self.stat.md_ins and y > 0:
            self._insert_att(x, y, att)

        self.screen.write_vd_ram(x, y, car, att)
        x, y = self._cur_move(x, y, att)

        self.situ.x = x
        self.situ.y = y
        self.situ.att = (self.situ.att & ~TAILLE) | (att & TAILLE)
        self.situ.latent = latent

    def _can(self) -> None:
        att = self._add_drcs(self.situ.att)
        latent = self.situ.latent
        prec_att = (
            self.screen.ram[self.situ.y][self.situ.x - 1].att
            if self.situ.x > 0
            else ATT_NOTHING
        )
        att, latent = self._prop_att(self.situ.y, 32, att, latent, prec_att, False)

        i = self.situ.x
        while i < SCREEN_LONG:
            self.screen.direct_vd_ram(i, self.situ.y, 32, att)
            if (att & TAILLE_LARGE) != 0 and i < SCREEN_LONG - 1:
                i += 1
            i += 1

        self.situ.att = (self.situ.att & ~TAILLE) | (att & TAILLE)
        self.situ.latent = latent

    def _quit_line0(self) -> None:
        if self.saved:
            self.situ = self.save.copy()
            self.saved = False
        else:
            self.situ = EmulSitu()

    def _repetition(self, how: int) -> None:
        if self.stat.last_car == 0:
            return
        x = self.situ.x
        y = self.situ.y
        latent = self.situ.latent
        att = self.situ.att
        if not self.stat.last_not_drcs:
            att = self._add_drcs(self.situ.att)

        car = self._corrige_car(self.stat.last_car, att)

        while how > 0:
            prec_att = self.screen.ram[y][x - 1].att if x > 0 else ATT_NOTHING
            att, latent = self._prop_att(y, car, att, latent, prec_att, False)

            if self.stat.md_ins and y > 0:
                self._insert_att(x, y, att)

            if how > 1:
                self.screen.direct_vd_ram(x, y, car, att)
            else:
                self.screen.write_vd_ram(x, y, car, att)

            x, y = self._cur_move(x, y, att)
            how -= 1

        self.situ.x = x
        self.situ.y = y
        self.situ.att = (self.situ.att & ~TAILLE) | (att & TAILLE)
        self.situ.latent = latent

    def _reset_minitel(self) -> None:
        self.stat.cur_on = False
        self.rdy.cur_off_on = True
        self.stat.md_page = True
        self.situ.att = ATT_INIT
        self.situ.latent = 0
        self.stat.md_ins = False
        self.stat.n_g = 0
        self.situ.g0 = True
        self.situ.g1 = True
        self.stat.msk_ecran = False

    def _emul_ctrl(self, car: int) -> int:
        op = EMOP_NIL
        if car == 5:
            op = EMOP_ENQRAM1
        elif car == 8:  # Left
            if self.situ.x == 0:
                if self.situ.y > 0:
                    self.situ.x = SCREEN_LONG - 1
                    self.situ.y -= 1
                    if self.situ.y == 0:
                        if self.stat.md_page:
                            self.situ.y = SCREEN_HIGH - 1
                        else:
                            self.situ.y = 1
                            self._scr_down(1)
            else:
                self.situ.x -= 1
        elif car == 9:  # Right
            self.situ.x += 1
            if self.situ.x >= SCREEN_LONG:
                if self.situ.y > 0:
                    self.situ.x = 0
                    self.situ.y += 1
                    if self.situ.y >= SCREEN_HIGH:
                        if self.stat.md_page:
                            self.situ.y = 1
                        else:
                            self.situ.y = SCREEN_HIGH - 1
                            self._scr_up(1)
                else:
                    self.situ.x = SCREEN_LONG - 1
        elif car == 10:  # Down (LF)
            if self.situ.y > 0:
                self.situ.y += 1
                if self.situ.y >= SCREEN_HIGH:
                    if self.stat.md_page:
                        self.situ.y = 1
                    else:
                        self.situ.y = SCREEN_HIGH - 1
                        self._scr_up(1)
            else:
                self._quit_line0()
        elif car == 11:  # Up (VT)
            if self.situ.y > 0:
                self.situ.y -= 1
                if self.situ.y == 0:
                    if self.stat.md_page:
                        self.situ.y = SCREEN_HIGH - 1
                    else:
                        self.situ.y = 1
                        self._scr_down(1)
        elif car == 12:  # FF (Clear screen + home)
            self._clr_scr_mntl(1, SCREEN_HIGH - 1)
            self._cur_home()
        elif car == 13:  # CR
            self.situ.x = 0
        elif car == 14:  # SO (Graphic mode)
            self.situ.att = (
                self.situ.att & ~(DISJOINT + INVERSE + TAILLE)
            ) | GRAPHIK
            self.situ.latent &= ~DISJOINT
        elif car == 15:  # SI (Text mode)
            if self.cfg.c15_clr:
                self.situ.latent &= ~SOULIGNE
            else:
                if (self.situ.att & GRAPHIK) != 0:
                    self.situ.latent &= ~SOULIGNE
            self.situ.att &= ~(SOULIGNE + INVERSE + TAILLE + GRAPHIK)
        elif car == 17:  # CON (Cursor ON)
            self.stat.cur_on = True
            self.rdy.cur_off_on = True
            op = EMOP_CURON
        elif car == 18:  # REP
            self.aig = EmulAiguillage.REP
        elif car == 19:  # SEP
            self.aig = EmulAiguillage.SEP
        elif car == 20:  # COFF (Cursor OFF)
            self.stat.cur_on = False
            self.rdy.cur_off_on = True
            op = EMOP_CUROFF
        elif car == 24:  # CAN
            self._can()
        elif car in (22, 25):  # SS2
            if (self.situ.att & GRAPHIK) == 0:
                self.aig = EmulAiguillage.SS2
        elif car == 26:  # SUB (reception error symbol)
            self._new_car(CAR_ERROR_M1B, True)
        elif car == 27:  # ESC
            self.aig = EmulAiguillage.ESC
        elif car == 29:  # SS3
            self.aig = EmulAiguillage.SS3
        elif car == 30:  # RS (Cursor home)
            self._cur_home()
        elif car == 31:  # US (Cursor positioning / DRCS)
            self.aig = EmulAiguillage.US
            self.pro.par3 = 0
        return op

    def _accu_tele(self, car: int) -> None:
        if self.pro.par3 == 0:
            self.pro.par5 = 0
            self.pro.par6 = 0

        drcs = self.screen.drcs
        idx = self.pro.par2 - ord("!")
        mat = drcs[self.stat.n_g][idx] if (drcs is not None and 0 <= idx < 94) else None

        p3 = self.pro.par3
        if p3 in (1, 5, 9, 13):
            o = ((self.pro.par4 & 63) << 2) | ((car >> 4) & 3)
            if mat is not None and self.pro.par6 < 10:
                mat[self.pro.par6] = o & 0xFF
            self.pro.par6 += 1
        elif p3 in (2, 6, 10):
            o = ((self.pro.par4 & 15) << 4) | ((car >> 2) & 15)
            if mat is not None and self.pro.par6 < 10:
                mat[self.pro.par6] = o & 0xFF
            self.pro.par6 += 1
        elif p3 in (3, 7, 11):
            o = ((self.pro.par4 & 3) << 6) | (car & 63)
            if mat is not None and self.pro.par6 < 10:
                mat[self.pro.par6] = o & 0xFF
            self.pro.par6 += 1

        self.pro.par4 = car
        self.pro.par3 += 1
        if self.pro.par3 >= 14:
            self.pro.par2 += 1
            self.pro.par1 = 0
            self.pro.par3 = 0
            if self.on_drcs_update is not None:
                self.on_drcs_update()

    def _complete_tele(self) -> None:
        while self.pro.par1 != 0:
            self._accu_tele(0x40)

    def emul(self, raw_byte: int) -> int:
        """Process a single Videotex byte (EMULM2.PAS Emul)."""
        car = raw_byte & 127
        if car == 0:
            return EMOP_NIL

        if car < 32 and self.aig not in (
            EmulAiguillage.TRANS_MODE,
            EmulAiguillage.TELE_DRCS,
        ):
            self.aig = EmulAiguillage.NUL
            return self._emul_ctrl(car)

        aig = self.aig
        op = EMOP_NIL

        if aig == EmulAiguillage.NUL:
            self._new_car(car, False)

        elif aig == EmulAiguillage.REP:
            if car >= 64:
                self._repetition(car - 64)
            self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.SEP:
            if car in _SEP_RESET_CODES:
                self._reset_minitel()
                op = EMOP_ACKRESET
            elif car == 0x56:
                op = EMOP_CHGSTATUSFONC
            self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.SS2:
            if car in (65, 66, 67, 72, 75):
                self.pro.par1 = car
                self.aig = EmulAiguillage.SS2_M
            else:
                if car not in _SS2_FILTERED and 32 <= car <= 127:
                    self._new_car(TAB_EXT[car - 32], True)
                self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.SS2_M:
            if self.situ.g0:
                self._new_car(traducteur_two(self.pro.par1, car), False)
            else:
                self._new_car(car, False)
            self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.SS3:
            self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.US:
            if self.pro.par3 == 0:
                self.pro.par1 = car
                self.pro.par3 = 1
            else:
                self.pro.par2 = car
                if self.pro.par1 == 0x23 and self.screen.drcs is not None:
                    if car == 0x20:
                        self.aig = EmulAiguillage.JEU_DRCS
                    else:
                        self.aig = EmulAiguillage.TELE_DRCS
                    self.pro.par1 = 0
                    self.pro.par3 = 0
                else:
                    if 48 <= self.pro.par1 <= 50 and 48 <= self.pro.par2 <= 57:
                        self.pro.par1 = (
                            64 + (self.pro.par1 - 48) * 10 + (self.pro.par2 - 48)
                        )
                        self.pro.par2 = 65
                    if 64 <= self.pro.par1 <= 88 and 65 <= self.pro.par2 <= 104:
                        if self.pro.par1 == 64:
                            if self.situ.y > 0:
                                self.saved = True
                                self.save = self.situ.copy()
                                self.situ.g0 = True
                                self.situ.g1 = True
                        else:
                            if self.situ.y == 0:
                                self.saved = False
                        self.situ.y = self.pro.par1 - 64
                        self.situ.x = self.pro.par2 - 65
                        self.situ.att = ATT_INIT
                        self.situ.latent = 0
                        self.situ.cur_pos = True
                    self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.ESC:
            if 32 <= car <= 47:
                self.aig = EmulAiguillage.ISO_2022
                self.pro.par1 = 0
                self.pro.par2 = car
            elif 53 <= car <= 55:
                self.aig = EmulAiguillage.FILT
            elif car == 57:
                self.aig = EmulAiguillage.PRO1
                self.pro.par3 = 0
            elif car == 58:
                self.aig = EmulAiguillage.PRO2
                self.pro.par3 = 0
            elif car == 59:
                self.aig = EmulAiguillage.PRO3
                self.pro.par3 = 0
            elif 64 <= car <= 71:
                self.situ.att = (self.situ.att & ~TRAIT) | COUL_PC[car - 64]
            elif car in (72, 73):
                self.situ.att = (self.situ.att & ~STABLE) | ((car - 72) << 9)
            elif 76 <= car <= 79:
                if (self.situ.att & GRAPHIK) == 0:
                    self.situ.att = (self.situ.att & ~TAILLE) | ((car - 76) << 6)
            elif 80 <= car <= 87:
                self.situ.att = (self.situ.att & ~FOND) | (COUL_PC[car - 80] << 3)
                self.situ.latent |= FOND
            elif car == 88:
                self.situ.att = (self.situ.att & ~MASK) | MASK
                self.situ.latent |= MASK
            elif car in (89, 90):
                self.situ.att = (self.situ.att & ~SOULIGNE) | ((car - 89) << 10)
                self.situ.latent |= SOULIGNE
            elif car == 91:
                self.aig = EmulAiguillage.ISO_6429
                self.pro.par1 = 0
                self.pro.par2 = 0
                self.pro.par3 = 0
            elif car in (92, 93):
                if (self.situ.att & GRAPHIK) == 0:
                    self.situ.att = (self.situ.att & ~INVERSE) | ((car - 92) << 8)
            elif car == 95:
                self.situ.att &= ~MASK
                self.situ.latent |= MASK
            elif car == 0x61:
                op = EMOP_POSCUR

            if self.aig == EmulAiguillage.ESC:
                self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.FILT:
            self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.PRO1:
            if car == 0x68:
                self._reset_minitel()
                op = EMOP_CONNEXION
            elif car == 0x69:
                self._reset_minitel()
                op = EMOP_DECONNEXION
            elif car == 0x6C:
                self._reset_minitel()
                op = EMOP_RET
            elif car == 0x6D:
                self._reset_minitel()
                op = EMOP_RETINV
            elif car == 0x6F:
                op = EMOP_OPPO
            elif car == 0x78:
                op = EMOP_IDEN1
            elif car == 0x79:
                op = EMOP_IDEN2
            elif car == 0x7A:
                op = EMOP_ENQRAM1
            elif car == 0x7B:
                op = EMOP_ENQROM
            elif car == 0x7F:
                self._reset_minitel()
                op = EMOP_RESET
            self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.PRO2:
            if self.pro.par3 == 0:
                self.pro.par1 = car
                self.pro.par3 = 1
            else:
                self.pro.par2 = car
                p1, p2 = self.pro.par1, self.pro.par2
                if p1 == 0x31 and p2 == 0x7D:
                    op = EMOP_TELEINFO
                elif p1 == 0x32:
                    if p2 == 0x7D:
                        op = EMOP_MIXTE1
                    elif p2 == 0x7E:
                        op = EMOP_MIXTE2
                elif p1 == 0x66:
                    if p2 > 0 and self.cfg.emul_trans:
                        self.aig = EmulAiguillage.TRANS_MODE
                elif p1 == 0x69:
                    if p2 == 0x43:
                        self.stat.md_page = False
                        op = EMOP_ROLLON
                    elif p2 == 0x44:
                        op = EMOP_PROCON
                    elif p2 == 0x45:
                        op = EMOP_MINUSCULE
                elif p1 == 0x6A:
                    if p2 == 0x43:
                        self.stat.md_page = True
                        op = EMOP_ROLLOFF
                    elif p2 == 0x44:
                        op = EMOP_PROCOFF
                    elif p2 == 0x45:
                        op = EMOP_MAJUSCULE
                elif p1 == 0x6F and p2 == 0x31:
                    op = EMOP_OPPORE
                elif p1 == 0x73:
                    self.stat.md_page = (p2 & 2) == 0
                    op = EMOP_REPSTATUSFONC
                if self.aig == EmulAiguillage.PRO2:
                    self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.PRO3:
            if self.pro.par3 >= 2:
                self.pro.par3 = car
                self.aig = EmulAiguillage.NUL
            else:
                if self.pro.par3 == 0:
                    self.pro.par1 = car
                else:
                    self.pro.par2 = car
                self.pro.par3 += 1

        elif aig == EmulAiguillage.ISO_6429:
            if 48 <= car <= 57:
                if self.pro.par1 < 25:
                    self.pro.par1 = self.pro.par1 * 10 + (car - 48)
                else:
                    self.pro.par1 = 250
            elif car == 59:
                self.pro.pcode[self.pro.par2] = self.pro.par1
                self.pro.par1 = 0
                if self.pro.par2 < LONG_PCODE - 1:
                    self.pro.par2 += 1
            elif car >= 64:
                if self.pro.par3 == 0 and self.situ.y > 0:
                    self.pro.pcode[self.pro.par2] = self.pro.par1
                    ch = chr(car)
                    if ch in ("A", "B", "C", "D"):
                        n = self.pro.pcode[0] or 1
                        if ch == "A":
                            self.situ.y = 1 if n >= self.situ.y else self.situ.y - n
                        elif ch == "B":
                            self.situ.y = min(SCREEN_HIGH - 1, self.situ.y + n)
                        elif ch == "C":
                            self.situ.x = min(SCREEN_LONG - 1, self.situ.x + n)
                        elif ch == "D":
                            self.situ.x = 0 if n >= self.situ.x else self.situ.x - n
                    elif ch == "J":
                        mode = self.pro.pcode[0]
                        if mode == 0:
                            self._clr_ligne_mntl(
                                self.situ.y, self.situ.x, SCREEN_LONG - 1
                            )
                            self._clr_scr_mntl(self.situ.y + 1, SCREEN_HIGH - 1)
                        elif mode == 1:
                            self._clr_scr_mntl(1, self.situ.y - 1)
                            self._clr_ligne_mntl(self.situ.y, 0, self.situ.x)
                        elif mode == 2:
                            self._clr_scr_mntl(1, SCREEN_HIGH - 1)
                    elif ch == "K":
                        mode = self.pro.pcode[0]
                        if mode == 0:
                            self._clr_ligne_mntl(
                                self.situ.y, self.situ.x, SCREEN_LONG - 1
                            )
                        elif mode == 1:
                            self._clr_ligne_mntl(self.situ.y, 0, self.situ.x)
                        elif mode == 2:
                            self._clr_ligne_mntl(self.situ.y, 0, SCREEN_LONG - 1)
                    elif ch == "L":
                        n = self.pro.pcode[0] or 1
                        for _ in range(n):
                            self._scr_down(self.situ.y)
                        self.situ.x = 0
                    elif ch == "M":
                        n = self.pro.pcode[0] or 1
                        for _ in range(n):
                            self._scr_up(self.situ.y)
                        self.situ.x = 0
                    elif ch == "P":
                        n = self.pro.pcode[0] or 1
                        self._sup_mntl(self.situ.x, self.situ.y, n)
                    elif ch == "@" and self.cfg.rtic:
                        n = self.pro.pcode[0] or 1
                        self._ins_mntl(self.situ.x, self.situ.y, n)
                    elif ch == "h":
                        if self.pro.pcode[0] == 4:
                            self.stat.md_ins = True
                    elif ch == "l":
                        if self.pro.pcode[0] == 4:
                            self.stat.md_ins = False
                    elif ch == "H":
                        if self.pro.par2 == 0:
                            self.pro.pcode[1] = 0
                        x = self.pro.pcode[1]
                        y = self.pro.pcode[0]
                        x = max(0, x - 1) if x > 0 else 0
                        y = max(1, y)
                        self.situ.x = min(SCREEN_LONG - 1, x)
                        self.situ.y = min(SCREEN_HIGH - 1, y)
                self.aig = EmulAiguillage.NUL
            else:
                self.pro.par3 = 1

        elif aig == EmulAiguillage.ISO_2022:
            self.pro.pcode[self.pro.par1] = car
            if car >= 48 or self.pro.par1 >= LONG_PCODE - 1:
                p2 = self.pro.par2
                if p2 == 0x23:
                    if self.pro.par1 == 1 and self.pro.pcode[0] == 0x20:
                        if car == 0x58:
                            self.stat.msk_ecran = True
                            op = EMOP_MSKON
                        elif car == 0x5F:
                            self.stat.msk_ecran = False
                            op = EMOP_MSKOFF
                elif p2 == 0x28 and self.screen.drcs is not None:
                    if self.pro.par1 == 0 and car == 0x40:
                        self.situ.g0 = True
                    elif (
                        self.pro.par1 == 1
                        and self.pro.pcode[0] == 0x20
                        and car == 0x42
                    ):
                        self.situ.g0 = False
                elif p2 == 0x29 and self.screen.drcs is not None:
                    if self.pro.par1 == 0 and car == 0x63:
                        self.situ.g1 = True
                    elif (
                        self.pro.par1 == 1
                        and self.pro.pcode[0] == 0x20
                        and car == 0x43
                    ):
                        self.situ.g1 = False
                self.aig = EmulAiguillage.NUL
            else:
                self.pro.par1 += 1

        elif aig == EmulAiguillage.TRANS_MODE:
            self.pro.par2 -= 1
            if self.pro.par2 == 0:
                self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.JEU_DRCS:
            if self.screen.drcs is None:
                self.aig = EmulAiguillage.NUL
            elif self.pro.par3 <= 1:
                if car == ord(" "):
                    self.pro.par3 += 1
                else:
                    self.aig = EmulAiguillage.NUL
            elif self.pro.par3 == 2:
                if car in (ord("B"), ord("C")):
                    self.pro.par1 = car
                    self.pro.par3 += 1
                else:
                    self.aig = EmulAiguillage.NUL
            else:
                if car == 0x49:
                    self.stat.n_g = self.pro.par1 - ord("B")
                self.aig = EmulAiguillage.NUL

        elif aig == EmulAiguillage.TELE_DRCS:
            if self.screen.drcs is None:
                self.aig = EmulAiguillage.NUL
            elif self.pro.par1 != 0 and 0x40 <= car <= 0x7F:
                self._accu_tele(car)
            elif car == 0x1F:
                self._complete_tele()
                self.aig = EmulAiguillage.NUL
                op = self._emul_ctrl(car)
            elif car == 0x30:
                if self.pro.par1 != 0:
                    self._complete_tele()
                if self.pro.par2 < 0x7F:
                    self.pro.par1 = 1
                    self.pro.par3 = 0
                else:
                    self.pro.par1 = 0

        return op
