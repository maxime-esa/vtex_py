"""Sysop Control Panel window for local MultiM server administration.

Lists all registered MultiM (.USR) users with their passwords, connection stats,
and mailbox info, and lets the Sysop broadcast messages directly onto line 0
(the top status line) of the connected Minitel screen.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .mlm_users import MultiMUserManager, UserRecord

# (label, leading Videotex ESC prefix for line 0)
LINE0_STYLES: tuple[tuple[str, bytes], ...] = (
    ("Blanc / Noir", b"\x1bG"),
    ("Inversé (Noir / Blanc)", b"\x1bG\x1b]"),
    ("Jaune / Bleu", b"\x1bC\x1bT "),
    ("Blanc / Rouge", b"\x1bG\x1bQ "),
    ("Noir / Jaune", b"\x1b@\x1bS "),
)


class _NumericTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically rather than lexicographically."""

    def __init__(self, value: int) -> None:
        super().__init__(str(value))
        self._num = value
        self.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericTableItem):
            return self._num < other._num
        return super().__lt__(other)


class SysopPanelWindow(QDialog):
    """Non-modal Sysop Control Panel for monitoring users and messaging line 0."""

    # (message_text, style_prefix_bytes)
    sendLine0Requested = Signal(str, bytes)
    clearLine0Requested = Signal()

    def __init__(
        self,
        user_manager: MultiMUserManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Panneau Sysop — Serveur MultiM")
        self.setModal(False)
        self.resize(840, 580)

        self.user_manager = user_manager
        self._all_users: list[UserRecord] = []
        self._active_pseudo: str = ""

        self._build_ui()
        self.refresh_users()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        # --- Top header: active session summary ---
        header = QHBoxLayout()
        self.lbl_session = QLabel("Session : Non connecté")
        self.lbl_session.setStyleSheet(
            "font-family: monospace; font-weight: bold; color: #a3be8c;"
        )
        header.addWidget(self.lbl_session, stretch=1)

        self.lbl_count = QLabel("0 utilisateurs")
        self.lbl_count.setStyleSheet(
            "font-family: monospace; color: #88c0d0; padding: 2px 8px; "
            "background: #1f2430; border: 1px solid #323949; border-radius: 3px;"
        )
        header.addWidget(self.lbl_count)
        root.addLayout(header)

        # --- Line 0 Sysop broadcast box ---
        msg_box = QGroupBox("Message Sysop — Ligne 0 du Minitel")
        msg_layout = QHBoxLayout(msg_box)
        msg_layout.setSpacing(6)

        self.edit_line0 = QLineEdit()
        self.edit_line0.setMaxLength(35)
        self.edit_line0.setPlaceholderText(
            "Tapez un message à afficher en haut de l'écran Minitel (35 car. max)..."
        )
        self.edit_line0.returnPressed.connect(self._on_send_line0)
        msg_layout.addWidget(self.edit_line0, stretch=1)

        self.combo_style = QComboBox()
        self.combo_style.addItems([lbl for lbl, _ in LINE0_STYLES])
        self.combo_style.setCurrentIndex(2)  # Jaune / Bleu (stands out nicely!)
        msg_layout.addWidget(self.combo_style)

        self.btn_send = QPushButton("Envoyer ligne 0")
        self.btn_send.setStyleSheet(
            "QPushButton { background-color: #2e5947; border: 1px solid #52a37f; font-weight: bold; }"
            "QPushButton:hover { background-color: #3a7059; }"
        )
        self.btn_send.clicked.connect(self._on_send_line0)
        msg_layout.addWidget(self.btn_send)

        self.btn_clear = QPushButton("Effacer")
        self.btn_clear.setToolTip("Effacer la ligne 0 du Minitel")
        self.btn_clear.clicked.connect(self.clearLine0Requested.emit)
        msg_layout.addWidget(self.btn_clear)

        root.addWidget(msg_box)

        # --- Users list & filter ---
        users_box = QGroupBox("Utilisateurs enregistrés (.USR)")
        users_layout = QVBoxLayout(users_box)
        users_layout.setSpacing(6)

        filter_row = QHBoxLayout()
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText(
            "Filtrer par pseudo, mot de passe ou code BAL..."
        )
        self.edit_search.setClearButtonEnabled(True)
        self.edit_search.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self.edit_search, stretch=1)

        self.chk_show_pwd = QCheckBox("Afficher les mots de passe")
        self.chk_show_pwd.setChecked(True)
        self.chk_show_pwd.toggled.connect(self._apply_filter)
        filter_row.addWidget(self.chk_show_pwd)

        self.btn_refresh = QPushButton("↻ Actualiser")
        self.btn_refresh.clicked.connect(self.refresh_users)
        filter_row.addWidget(self.btn_refresh)
        users_layout.addLayout(filter_row)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            [
                "Pseudo",
                "Mot de passe",
                "Code BAL",
                "Cnx",
                "Cumul (mn)",
                "Dernière connexion",
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setSortIndicator(0, Qt.AscendingOrder)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(False)
        self.table.setStyleSheet(
            "QTableWidget { background-color: #11141a; alternate-background-color: #181c24; "
            "color: #eceff4; gridline-color: #2b3140; font-family: monospace; font-size: 12px; }"
            "QTableWidget::item:selected { background-color: #3b5575; color: #ffffff; }"
            "QHeaderView::section { background-color: #222733; color: #88c0d0; "
            "padding: 4px 6px; border: 1px solid #323949; font-weight: bold; }"
        )

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Interactive)
        hdr.setSectionResizeMode(1, QHeaderView.Interactive)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 145)
        self.table.setColumnWidth(1, 130)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)

        users_layout.addWidget(self.table, stretch=1)

        # Selected user detail strip
        self.lbl_detail = QLabel("Sélectionnez un utilisateur pour voir les détails de sa BAL.")
        self.lbl_detail.setStyleSheet(
            "font-family: monospace; font-size: 11px; color: #9aa5b8; "
            "background: #11141a; border: 1px solid #2c3342; border-radius: 4px; padding: 5px 8px;"
        )
        self.lbl_detail.setWordWrap(True)
        users_layout.addWidget(self.lbl_detail)

        root.addWidget(users_box, stretch=1)

    def set_user_manager(self, user_manager: MultiMUserManager) -> None:
        self.user_manager = user_manager
        self.refresh_users()

    def set_session_context(self, active_pseudo: str, prog_name: str = "") -> None:
        changed = active_pseudo.strip().upper() != self._active_pseudo.strip().upper()
        self._active_pseudo = active_pseudo.strip()
        if self._active_pseudo:
            extra = f" — {prog_name}" if prog_name else ""
            self.lbl_session.setText(f"Connecté : {self._active_pseudo}{extra}")
        else:
            extra = f" — {prog_name}" if prog_name else ""
            self.lbl_session.setText(f"Session : Non connecté{extra}")
        if changed:
            self.refresh_users()

    def refresh_users(self) -> None:
        self._all_users = self.user_manager.list_all_users()
        self._apply_filter()

    def _apply_filter(self) -> None:
        query = self.edit_search.text().strip().lower()
        show_pwd = self.chk_show_pwd.isChecked()
        active_up = self._active_pseudo.upper()

        filtered = [
            u
            for u in self._all_users
            if not query
            or query in u.pseudo.lower()
            or query in u.code_id.lower()
            or (show_pwd and query in u.password.lower())
            or query in (u.userdata[0].lower() if u.userdata else "")
        ]

        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(filtered))

        active_bg = QBrush(QColor(42, 74, 58))
        active_fg = QBrush(QColor(235, 255, 240))

        for row, rec in enumerate(filtered):
            is_active = bool(active_up) and rec.pseudo.strip().upper() == active_up
            pwd_display = (
                rec.password
                if show_pwd
                else ("•" * len(rec.password) if rec.password else "")
            )
            last_cnx = " ".join(rec.userdata[0].split()) if rec.userdata else ""

            items = [
                QTableWidgetItem(rec.pseudo),
                QTableWidgetItem(pwd_display),
                QTableWidgetItem(rec.code_id),
                _NumericTableItem(rec.cnx),
                _NumericTableItem(rec.cumul),
                QTableWidgetItem(last_cnx),
            ]
            items[0].setData(Qt.UserRole, rec.code_id)

            for col, item in enumerate(items):
                if is_active:
                    item.setBackground(active_bg)
                    item.setForeground(active_fg)
                self.table.setItem(row, col, item)

        self.table.setSortingEnabled(True)

        if query:
            self.lbl_count.setText(f"{len(filtered)} / {len(self._all_users)} utilisateurs")
        else:
            self.lbl_count.setText(f"{len(self._all_users)} utilisateurs ({self.user_manager.usrdir.name}/)")

    def _on_selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        item0 = self.table.item(row, 0)
        if item0 is None:
            return
        code_id = item0.data(Qt.UserRole)
        rec: Optional[UserRecord] = next(
            (u for u in self._all_users if u.code_id == code_id), None
        )
        if rec is None:
            return
        msg_cnt = self.user_manager.mailbox_message_count(rec.code_id)
        pwd_text = rec.password if self.chk_show_pwd.isChecked() else "(masqué)"
        self.lbl_detail.setText(
            f"Pseudo : {rec.pseudo}  |  Code : {pwd_text or '(aucun)'}  |  "
            f"BAL : {rec.code_id}.MSS ({msg_cnt} msg)  |  "
            f"Cnx : {rec.cnx}  |  Cumul : {rec.cumul} mn"
        )

    def _on_send_line0(self) -> None:
        text = self.edit_line0.text().strip()
        if not text:
            return
        idx = self.combo_style.currentIndex()
        _, prefix = LINE0_STYLES[idx] if 0 <= idx < len(LINE0_STYLES) else LINE0_STYLES[0]
        self.sendLine0Requested.emit(text, prefix)
        self.edit_line0.selectAll()
