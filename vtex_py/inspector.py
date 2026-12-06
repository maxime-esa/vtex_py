"""Character matrix and Videotex attribute inspector panel.

Ported from ShowCar / ShowMat / ShowAttr in VTEX.PAS.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .emulm2 import EmulM2
from .fonts import PALETTE_COLOR, PALETTE_GREY
from .vdtdisp import (
    FOND,
    GRAPHIK,
    INVERSE,
    MASK,
    SOULIGNE,
    STABLE,
    TAILLE,
    TRAIT,
    TXT_COUL,
    TXT_TAIL,
    g_what,
)


class MatrixPreviewWidget(QWidget):
    """Draws an enlarged 8x10 Minitel character matrix with subtle pixel grid."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mat: tuple[int, ...] = (0,) * 10
        self._fg = QColor(230, 236, 245)
        self._bg = QColor(14, 17, 22)
        self.setFixedSize(QSize(8 * 12 + 2, 10 * 12 + 2))

    def set_matrix(
        self,
        mat: tuple[int, ...],
        fg: tuple[int, int, int] = (230, 236, 245),
        bg: tuple[int, int, int] = (14, 17, 22),
    ) -> None:
        self._mat = mat
        self._fg = QColor(*fg)
        self._bg = QColor(*bg)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(36, 42, 54))
        cell = 12
        for r in range(10):
            bits = self._mat[r] if r < len(self._mat) else 0
            for c in range(8):
                on = (bits & (1 << (7 - c))) != 0
                p.fillRect(
                    1 + c * cell,
                    1 + r * cell,
                    cell - 1,
                    cell - 1,
                    self._fg if on else self._bg,
                )
        p.end()


class CharInspectorWidget(QGroupBox):
    """Displays cursor coordinates, 8x10 matrix, charset/hex code, and Videotex attributes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Inspecteur Minitel", parent)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        # Position header: L:yy C:xx [US_Y US_X]
        self.pos_label = QLabel("L:01 C:01 [AA]")
        self.pos_label.setAlignment(Qt.AlignCenter)
        self.pos_label.setObjectName("InspectorPos")
        self.pos_label.setStyleSheet(
            "QLabel#InspectorPos {"
            "  background-color: #d8dee9; color: #11151c;"
            "  font-family: monospace; font-weight: bold; font-size: 13px;"
            "  padding: 4px 6px; border-radius: 3px;"
            "}"
        )
        layout.addWidget(self.pos_label)

        # Charset / hex label
        self.code_label = QLabel("VIDE")
        self.code_label.setAlignment(Qt.AlignCenter)
        self.code_label.setStyleSheet(
            "font-family: monospace; font-weight: bold; font-size: 13px; color: #88c0d0;"
        )
        layout.addWidget(self.code_label)

        # Matrix preview centered
        mat_row = QHBoxLayout()
        mat_row.addStretch()
        self.matrix_widget = MatrixPreviewWidget()
        mat_row.addWidget(self.matrix_widget)
        mat_row.addStretch()
        layout.addLayout(mat_row)

        # Divider
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #3b4252;")
        layout.addWidget(line)

        # Attributes form
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(4)

        self.trait_label = QLabel("-")
        self.fond_label = QLabel("-")
        self.taille_label = QLabel("-")
        self.flags1_label = QLabel("-")
        self.flags2_label = QLabel("-")

        for lbl in (
            self.trait_label,
            self.fond_label,
            self.taille_label,
            self.flags1_label,
            self.flags2_label,
        ):
            lbl.setStyleSheet("font-family: monospace;")

        form.addRow("Trait :", self.trait_label)
        form.addRow("Fond :", self.fond_label)
        form.addRow("Taille :", self.taille_label)
        form.addRow("Effets :", self.flags1_label)
        form.addRow("Style :", self.flags2_label)
        layout.addLayout(form)

        # Mode / DRCS summary
        self.mode_label = QLabel("Mode : Page | G0 / G1")
        self.mode_label.setStyleSheet(
            "font-family: monospace; font-size: 11px; color: #9aa5b8; padding-top: 4px;"
        )
        self.mode_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.mode_label)

    def update_from_emul(self, emul: EmulM2, grey_mode: bool = True) -> None:
        x = emul.situ.x
        y = emul.situ.y
        us_y = chr(64 + y)
        us_x = chr(65 + x)
        self.pos_label.setText(f"L:{y:02d} C:{x + 1:02d} [{us_y}{us_x}]")

        el = emul.screen.ram[y][x]
        label, mat = g_what(el.car, el.att, emul.screen.drcs)
        self.code_label.setText(label)

        pal = PALETTE_GREY if grey_mode else PALETTE_COLOR

        if el.car == 0:
            self.matrix_widget.set_matrix(mat)
            self.trait_label.setText("-")
            self.fond_label.setText("-")
            self.taille_label.setText("-")
            self.flags1_label.setText("-")
            self.flags2_label.setText("-")
        else:
            att = el.att
            fg_idx = att & TRAIT
            bg_idx = (att & FOND) >> 3
            if (att & (INVERSE + GRAPHIK)) == INVERSE:
                fg_rgb, bg_rgb = pal[bg_idx], pal[fg_idx]
            else:
                fg_rgb, bg_rgb = pal[fg_idx], pal[bg_idx]
            self.matrix_widget.set_matrix(mat, fg=fg_rgb, bg=bg_rgb)

            fg_hex = "#{:02x}{:02x}{:02x}".format(*pal[fg_idx])
            bg_hex = "#{:02x}{:02x}{:02x}".format(*pal[bg_idx])
            self.trait_label.setText(
                f'<span style="color:{fg_hex}">■</span> {TXT_COUL[fg_idx]}'
            )
            self.fond_label.setText(
                f'<span style="color:{bg_hex}">■</span> {TXT_COUL[bg_idx]}'
            )
            self.taille_label.setText(TXT_TAIL[(att & TAILLE) >> 6])

            f1 = []
            if (att & INVERSE) != 0:
                f1.append("Inve")
            if (att & STABLE) == 0:
                f1.append("Clig")
            self.flags1_label.setText(" ".join(f1) if f1 else "Normal")

            f2 = []
            if (att & SOULIGNE) != 0:
                f2.append("Soul" if (att & GRAPHIK) == 0 else "Disj")
            if (att & MASK) != 0:
                f2.append("Masq")
            self.flags2_label.setText(" ".join(f2) if f2 else "Normal")

        mode_str = "Page" if emul.stat.md_page else "Rouleau"
        g0_str = "G0" if emul.situ.g0 else "G'0"
        g1_str = "G1" if emul.situ.g1 else "G'1"
        drcs_str = " | DRCS" if emul.screen.drcs_detected else ""
        self.mode_label.setText(f"{mode_str} | {g0_str}/{g1_str}{drcs_str}")
