"""PySide6 widget and pixel-accurate renderer for the 40x25 Minitel 2 display.

Ports EgaVdtChar (VTEX.PAS) and WC640 / MatDev / Cur640 (VIDEO60.PAS) to Qt.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap, qRgb
from PySide6.QtWidgets import QSizePolicy, QWidget

from .emulm2 import EmulM2
from .fonts import (
    BASE_FONT_TABLES,
    MAT_G1,
    MAT_G1D,
    MAT_GP0,
    MAT_GP1,
    PALETTE_COLOR,
    PALETTE_GREY,
    ascii_to_mat,
    mat_dev,
)
from .vdtdisp import (
    BASE_PANEL,
    COMPLEMENT_DROITE,
    COMPLEMENT_HAUT,
    COMPLEMENT_NULL,
    DELIM,
    DISJOINT,
    DRCS,
    GRAPHIK,
    INVERSE,
    MASK,
    SCREEN_HIGH,
    SCREEN_LONG,
    SOULIGNE,
    STABLE,
    TAILLE_HAUTE,
    TAILLE_LARGE,
)

CELL_W = 8
CELL_H = 10
NATIVE_W = SCREEN_LONG * CELL_W  # 320
NATIVE_H = SCREEN_HIGH * CELL_H  # 250


def _build_color_table(palette: tuple[tuple[int, int, int], ...]) -> list[int]:
    return [qRgb(r, g, b) for r, g, b in palette]


_QT_PALETTE_COLOR = _build_color_table(PALETTE_COLOR)
_QT_PALETTE_GREY = _build_color_table(PALETTE_GREY)


def resolve_cell(
    emul: EmulM2,
    x: int,
    y: int,
    *,
    blink_enabled: bool = True,
    blink_phase: bool = False,
    reveal_masked: bool = False,
) -> tuple[tuple[int, ...], int, int, int, bool]:
    """Return (8x10 matrix, fg_idx, bg_idx, more, hidden_fg) for cell (x, y)."""
    screen = emul.screen
    el = screen.ram[y][x]
    ext = screen.ext[y][x]
    c = el.car
    attr = el.att
    orig_attr = attr
    more = 0
    is_status_panel = y == 0 and 36 <= x <= 38

    if is_status_panel:
        if c == 0:
            attr = BASE_PANEL
        if x in (36, 37):
            pix_car = ord(" ")
            pix_att = ((attr & 56) << 1) | 7
        else:
            pix_car = ord("C")
            pix_att = 112 | ((attr & 56) >> 3)
    elif c == 0:
        pix_car = 32
        pix_att = 0x07
    else:
        pix_car = c if (attr & GRAPHIK) == 0 else 240
        if (attr & DRCS) == 0:
            if (attr & (INVERSE + GRAPHIK)) == INVERSE:
                attr = (
                    (attr & ~(7 + 56))
                    | ((attr & 7) << 3)
                    | ((attr & 56) >> 3)
                )
            pix_att = (attr & 7) + ((attr & 56) << 1)
        else:
            if (attr & (INVERSE + GRAPHIK)) == INVERSE:
                attr = (
                    (attr & ~(7 + 56))
                    | ((attr & 7) << 3)
                    | ((attr & 56) >> 3)
                )
            pix_att = (attr & 7) + ((attr & 56) << 1)
            if c not in (0x20, 0x7F):
                base = MAT_GP0 if (attr & GRAPHIK) == 0 else MAT_GP1
                pix_car = (base + (c - 32)) & 0xFF
                pix_att |= 128 + 8
            else:
                pix_car = c

        if (attr & (GRAPHIK + DRCS)) == GRAPHIK:
            if (attr & DISJOINT) != 0:
                if c < 96:
                    pix_car = MAT_G1D + ((c - 32) & 63)
                else:
                    pix_car = MAT_G1D + ((c - 64) & 63)
            else:
                if c >= 0x40:
                    pix_car = MAT_G1 + (((c - 32) & 31) ^ 31)
                    pix_att = (
                        (pix_att & ~(112 + 7))
                        | ((pix_att & 112) >> 4)
                        | ((pix_att & 7) << 4)
                    )
                else:
                    pix_car = MAT_G1 + ((c - 32) & 31)
            pix_att |= 128

    if (orig_attr & GRAPHIK) == 0:
        if (orig_attr & (TAILLE_LARGE + TAILLE_HAUTE)) != 0:
            if ext == COMPLEMENT_NULL:
                if (orig_attr & (TAILLE_LARGE + TAILLE_HAUTE)) == (
                    TAILLE_LARGE + TAILLE_HAUTE
                ):
                    more |= 11
                elif (orig_attr & TAILLE_LARGE) != 0:
                    more |= 1
                else:
                    more = 6
                if (orig_attr & (SOULIGNE + DELIM)) == SOULIGNE:
                    more |= 128
            elif ext == COMPLEMENT_HAUT:
                more |= 3 if (orig_attr & TAILLE_LARGE) != 0 else 2
            elif ext == COMPLEMENT_DROITE:
                more |= 15 if (orig_attr & TAILLE_HAUTE) != 0 else 5
                if (orig_attr & (SOULIGNE + DELIM)) == SOULIGNE:
                    more |= 128
            else:
                more |= 7
        elif (orig_attr & (SOULIGNE + DELIM)) == SOULIGNE:
            more |= 128

    if ((pix_att & 112) >> 4) == (pix_att & 7):
        pix_car = 0x20
        pix_att ^= 7
        more &= ~128

    slot, final_att = ascii_to_mat(pix_car, pix_att)
    table = 1 if (final_att & 8) else 0
    fg = final_att & 7
    bg = (final_att >> 4) & 7

    if table == 1 and screen.drcs is not None:
        if MAT_GP0 + 1 <= slot <= MAT_GP0 + 94:
            mat: tuple[int, ...] = tuple(screen.drcs[0][slot - (MAT_GP0 + 1)])
        elif MAT_GP1 + 1 <= slot <= MAT_GP1 + 94:
            mat = tuple(screen.drcs[1][slot - (MAT_GP1 + 1)])
        else:
            mat = BASE_FONT_TABLES[256 + slot]
    else:
        mat = BASE_FONT_TABLES[table * 256 + slot]

    if (more & 3) != 0:
        mat = mat_dev(mat, more)

    hidden_fg = False
    if not is_status_panel and c != 0:
        if emul.stat.msk_ecran and not reveal_masked and (orig_attr & MASK) != 0:
            hidden_fg = True
        elif blink_enabled and blink_phase and (orig_attr & STABLE) == 0:
            hidden_fg = True

    return mat, fg, bg, more, hidden_fg


def render_screen_indexed(
    emul: EmulM2,
    buf: bytearray,
    *,
    blink_enabled: bool = True,
    blink_phase: bool = False,
    reveal_masked: bool = False,
    show_cursor: bool = False,
    cursor_phase: bool = False,
) -> None:
    """Render the 40x25 Minitel screen into a 320x250 indexed-color bytearray (indices 0..7)."""
    cur_x = emul.situ.x
    cur_y = emul.situ.y
    draw_cursor = show_cursor and cursor_phase

    for y in range(SCREEN_HIGH):
        py_base = y * CELL_H
        for x in range(SCREEN_LONG):
            mat, fg, bg, more, hidden_fg = resolve_cell(
                emul,
                x,
                y,
                blink_enabled=blink_enabled,
                blink_phase=blink_phase,
                reveal_masked=reveal_masked,
            )
            px_base = x * CELL_W

            if draw_cursor and x == cur_x and y == cur_y:
                fill = bytes([fg]) * CELL_W
                for r in range(CELL_H):
                    ofs = (py_base + r) * NATIVE_W + px_base
                    buf[ofs : ofs + CELL_W] = fill
                continue

            if hidden_fg:
                fill = bytes([bg]) * CELL_W
                for r in range(CELL_H):
                    ofs = (py_base + r) * NATIVE_W + px_base
                    buf[ofs : ofs + CELL_W] = fill
                continue

            underline = (more & 128) != 0
            for r in range(CELL_H):
                bits = 0xFF if (r == 9 and underline) else mat[r]
                ofs = (py_base + r) * NATIVE_W + px_base
                if bits == 0:
                    buf[ofs : ofs + CELL_W] = bytes([bg]) * CELL_W
                elif bits == 0xFF:
                    buf[ofs : ofs + CELL_W] = bytes([fg]) * CELL_W
                else:
                    buf[ofs] = fg if (bits & 0x80) else bg
                    buf[ofs + 1] = fg if (bits & 0x40) else bg
                    buf[ofs + 2] = fg if (bits & 0x20) else bg
                    buf[ofs + 3] = fg if (bits & 0x10) else bg
                    buf[ofs + 4] = fg if (bits & 0x08) else bg
                    buf[ofs + 5] = fg if (bits & 0x04) else bg
                    buf[ofs + 6] = fg if (bits & 0x02) else bg
                    buf[ofs + 7] = fg if (bits & 0x01) else bg


class MinitelScreenWidget(QWidget):
    """Crisp pixel-accurate 40x25 Minitel 2 screen widget."""

    cellClicked = Signal(int, int)

    def __init__(self, emul: EmulM2, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.emul = emul
        self.grey_mode: bool = True  # Matches VTEX.PAS default Grey := TRUE
        self.blink_enabled: bool = True
        self.reveal_masked: bool = False
        self.show_cursor: bool = True

        self._cursor_phase: bool = True
        self._blink_phase: bool = False
        self._buf = bytearray(NATIVE_W * NATIVE_H)
        self._dirty: bool = True
        self._last_target_rect = QRect(0, 0, NATIVE_W, NATIVE_H)

        self.setMinimumSize(NATIVE_W, NATIVE_H)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(False)

        # Cursor blink timer (~220ms)
        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(220)
        self._cursor_timer.timeout.connect(self._on_cursor_tick)
        self._cursor_timer.start()

        # Minitel character blink timer (~500ms half-period = 1 Hz)
        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(500)
        self._blink_timer.timeout.connect(self._on_blink_tick)
        self._blink_timer.start()

    def sizeHint(self):
        return self.minimumSize() * 2  # 640x500 default

    def set_grey_mode(self, grey: bool) -> None:
        if self.grey_mode != grey:
            self.grey_mode = grey
            self.update()

    def toggle_grey_mode(self) -> bool:
        self.grey_mode = not self.grey_mode
        self.update()
        return self.grey_mode

    def set_blink_enabled(self, enabled: bool) -> None:
        self.blink_enabled = enabled
        if not enabled:
            self._blink_phase = False
        self.mark_dirty()

    def set_reveal_masked(self, reveal: bool) -> None:
        self.reveal_masked = reveal
        self.mark_dirty()

    def set_show_cursor(self, show: bool) -> None:
        self.show_cursor = show
        self.mark_dirty()

    def mark_dirty(self) -> None:
        self._dirty = True
        self.update()

    def _on_cursor_tick(self) -> None:
        if self.show_cursor:
            self._cursor_phase = not self._cursor_phase
            self._dirty = True
            self.update()

    def _on_blink_tick(self) -> None:
        if self.blink_enabled:
            self._blink_phase = not self._blink_phase
            self._dirty = True
            self.update()

    def _render_buffer(self, include_cursor: bool = True) -> None:
        render_screen_indexed(
            self.emul,
            self._buf,
            blink_enabled=self.blink_enabled,
            blink_phase=self._blink_phase,
            reveal_masked=self.reveal_masked,
            show_cursor=include_cursor and self.show_cursor,
            cursor_phase=self._cursor_phase,
        )

    def render_qimage(self, include_cursor: bool = False, scale: int = 1) -> QImage:
        """Render the current Minitel screen to a QImage (optionally scaled)."""
        self._render_buffer(include_cursor=include_cursor)
        img = QImage(
            bytes(self._buf), NATIVE_W, NATIVE_H, NATIVE_W, QImage.Format_Indexed8
        )
        img.setColorTable(_QT_PALETTE_GREY if self.grey_mode else _QT_PALETTE_COLOR)
        img = img.convertToFormat(QImage.Format_RGB32)
        if scale > 1:
            img = img.scaled(
                NATIVE_W * scale,
                NATIVE_H * scale,
                Qt.IgnoreAspectRatio,
                Qt.FastTransformation,
            )
        return img

    def paintEvent(self, event) -> None:
        if self._dirty:
            self._render_buffer(include_cursor=True)
            self._dirty = False

        img = QImage(
            self._buf, NATIVE_W, NATIVE_H, NATIVE_W, QImage.Format_Indexed8
        )
        img.setColorTable(_QT_PALETTE_GREY if self.grey_mode else _QT_PALETTE_COLOR)

        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(12, 14, 18))

        avail_w = max(1, self.width() - 8)
        avail_h = max(1, self.height() - 8)
        scale = min(avail_w / NATIVE_W, avail_h / NATIVE_H)
        draw_w = max(1, int(round(NATIVE_W * scale)))
        draw_h = max(1, int(round(NATIVE_H * scale)))
        dx = (self.width() - draw_w) // 2
        dy = (self.height() - draw_h) // 2
        target = QRect(dx, dy, draw_w, draw_h)
        self._last_target_rect = target

        painter.setPen(QColor(58, 66, 82))
        painter.drawRect(target.adjusted(-2, -2, 1, 1))

        pixmap = QPixmap.fromImage(img)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)
        painter.drawPixmap(target, pixmap)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        if event.button() == Qt.LeftButton:
            pos = event.position()
            rect = self._last_target_rect
            if rect.contains(int(pos.x()), int(pos.y())):
                cx = int((pos.x() - rect.x()) * SCREEN_LONG / rect.width())
                cy = int((pos.y() - rect.y()) * SCREEN_HIGH / rect.height())
                cx = max(0, min(SCREEN_LONG - 1, cx))
                cy = max(0, min(SCREEN_HIGH - 1, cy))
                self.cellClicked.emit(cx, cy)
        super().mousePressEvent(event)
