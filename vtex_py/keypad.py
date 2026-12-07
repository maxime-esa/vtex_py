"""Minitel 2 function keypad and MultiM local server control bar widget."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# (code, label, shortcut_hint, style_variant)
MINITEL_KEYS: tuple[tuple[str, str, str, str], ...] = (
    ("SOM", "SOMMAIRE", "F3", "normal"),
    ("ANN", "ANNUL.", "Échap / F8", "normal"),
    ("RET", "RETOUR", "PgUp / F5", "normal"),
    ("REP", "RÉPÉT.", "F6", "normal"),
    ("GUI", "GUIDE", "F7", "normal"),
    ("COR", "CORR.", "⌫", "normal"),
    ("SUI", "SUITE", "PgDn / F4", "normal"),
    ("ENV", "ENVOI", "Entrée", "primary"),
    ("CON", "CXN/FIN", "F9", "danger"),
)


class MinitelKeypadWidget(QGroupBox):
    """Interactive Minitel 2 function keypad + MultiM server session controls."""

    functionKeyPressed = Signal(str)
    reconnectRequested = Signal()
    exitServerRequested = Signal()
    sysopRequested = Signal()
    speedChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Clavier Minitel — Serveur MultiM local", parent)

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        # Top row: session info + speed + reconnect/stop
        top = QHBoxLayout()
        top.setSpacing(6)

        self.lbl_session = QLabel("Prêt")
        self.lbl_session.setStyleSheet(
            "font-family: monospace; font-weight: bold; color: #a3be8c;"
        )
        top.addWidget(self.lbl_session, stretch=1)

        self.lbl_user = QLabel("Non connecté")
        self.lbl_user.setStyleSheet(
            "font-family: monospace; color: #88c0d0; padding: 2px 6px; "
            "background: #1f2430; border: 1px solid #323949; border-radius: 3px;"
        )
        top.addWidget(self.lbl_user)

        top.addWidget(QLabel("Débit :"))
        self.combo_speed = QComboBox()
        self.combo_speed.setFocusPolicy(Qt.NoFocus)
        self.combo_speed.addItems(
            ["Instantané", "4800 bauds", "1200 bauds (Minitel)"]
        )
        self.combo_speed.setCurrentIndex(0)
        self.combo_speed.currentIndexChanged.connect(self._on_speed_idx)
        top.addWidget(self.combo_speed)

        self.btn_sysop = QPushButton("⚙ Sysop (F12)")
        self.btn_sysop.setToolTip(
            "Ouvrir le panneau Sysop (liste des utilisateurs, mots de passe, message ligne 0)"
        )
        self.btn_sysop.setStyleSheet(
            "QPushButton { background-color: #3b4b6b; border: 1px solid #6b88bd; font-weight: bold; }"
            "QPushButton:hover { background-color: #4a5e85; }"
        )
        self.btn_sysop.setFocusPolicy(Qt.NoFocus)
        self.btn_sysop.clicked.connect(self.sysopRequested.emit)
        top.addWidget(self.btn_sysop)

        self.btn_reconnect = QPushButton("↻ Relancer")
        self.btn_reconnect.setToolTip("Redémarrer le serveur MultiM depuis le début")
        self.btn_reconnect.setFocusPolicy(Qt.NoFocus)
        self.btn_reconnect.clicked.connect(self.reconnectRequested.emit)
        top.addWidget(self.btn_reconnect)

        self.btn_exit = QPushButton("✕ Arrêter")
        self.btn_exit.setToolTip("Quitter le mode serveur MultiM")
        self.btn_exit.setFocusPolicy(Qt.NoFocus)
        self.btn_exit.clicked.connect(self.exitServerRequested.emit)
        top.addWidget(self.btn_exit)

        layout.addLayout(top)

        # Bottom row: 9 Minitel function keys
        keys_row = QHBoxLayout()
        keys_row.setSpacing(4)
        for code, label, hint, variant in MINITEL_KEYS:
            btn = QPushButton(f"{label}\n[{hint}]")
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setToolTip(f"Touche Minitel {label} ({hint})")
            if variant == "primary":
                btn.setStyleSheet(
                    "QPushButton { background-color: #2e5947; border: 1px solid #52a37f; "
                    "font-weight: bold; font-size: 11px; padding: 4px 6px; }"
                    "QPushButton:hover { background-color: #3a7059; }"
                )
            elif variant == "danger":
                btn.setStyleSheet(
                    "QPushButton { background-color: #5c2a30; border: 1px solid #a84853; "
                    "font-weight: bold; font-size: 11px; padding: 4px 6px; }"
                    "QPushButton:hover { background-color: #75353d; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: #262c38; border: 1px solid #434e63; "
                    "font-weight: bold; font-size: 11px; padding: 4px 6px; }"
                    "QPushButton:hover { background-color: #343d4f; border-color: #88c0d0; }"
                )
            btn.clicked.connect(lambda _checked=False, c=code: self.functionKeyPressed.emit(c))
            keys_row.addWidget(btn)
        layout.addLayout(keys_row)

    def _on_speed_idx(self, idx: int) -> None:
        mapping = {0: "instant", 1: "4800", 2: "1200"}
        self.speedChanged.emit(mapping.get(idx, "instant"))

    def set_session_info(self, status_text: str, user_name: str = "") -> None:
        self.lbl_session.setText(status_text)
        if user_name:
            self.lbl_user.setText(f"Connecté : {user_name}")
        else:
            self.lbl_user.setText("Non connecté")
