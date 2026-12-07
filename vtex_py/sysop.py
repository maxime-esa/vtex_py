"""Sysop Control Panel window for local MultiM server administration.

Lists all registered MultiM (.USR) users with their passwords, connection stats,
and mailbox info, and lets the Sysop broadcast messages directly onto line 0
(the top status line) of the connected Minitel screen.
"""

from __future__ import annotations

from datetime import datetime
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
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .mlm_users import (
    MAILBOX_BODY_LINES,
    MAILBOX_MAX_COLS,
    MailboxMessage,
    MultiMUserManager,
    UserRecord,
    format_mailbox_body,
)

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


class SysopUserDialog(QDialog):
    """Per-user Sysop dialog: read BAL messages, write a new message, change password, delete user."""

    userChanged = Signal(str)  # code_id
    userDeleted = Signal(str)  # code_id

    def __init__(
        self,
        user_manager: MultiMUserManager,
        code_id: str,
        active_pseudo: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.user_manager = user_manager
        self.code_id = code_id.strip()
        self._active_pseudo = active_pseudo.strip()
        self._record: Optional[UserRecord] = self.user_manager.load_by_code(self.code_id)
        self._messages: list[MailboxMessage] = []

        pseudo = self._record.pseudo if self._record else self.code_id
        self.setWindowTitle(f"Sysop — {pseudo} ({self.code_id})")
        self.setModal(False)
        self.resize(780, 540)

        self._build_ui()
        self.reload_user_data()

    def _is_active_user(self) -> bool:
        if not self._active_pseudo or self._record is None:
            return False
        return self._record.pseudo.strip().upper() == self._active_pseudo.upper()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # --- Header summary ---
        hdr_row = QHBoxLayout()
        self.lbl_title = QLabel()
        self.lbl_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #88c0d0;")
        hdr_row.addWidget(self.lbl_title, stretch=1)

        self.lbl_badges = QLabel()
        self.lbl_badges.setStyleSheet("font-family: monospace; font-size: 11px;")
        hdr_row.addWidget(self.lbl_badges)
        root.addLayout(hdr_row)

        self.lbl_meta = QLabel()
        self.lbl_meta.setStyleSheet(
            "font-family: monospace; font-size: 11px; color: #9aa5b8; "
            "background: #11141a; border: 1px solid #2c3342; border-radius: 4px; padding: 5px 8px;"
        )
        root.addWidget(self.lbl_meta)

        # --- Tabs ---
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_read_tab(), "Messages reçus")
        self.tabs.addTab(self._build_write_tab(), "Écrire un message")
        self.tabs.addTab(self._build_account_tab(), "Compte && Sécurité")
        root.addWidget(self.tabs, stretch=1)

        # --- Footer feedback + close ---
        footer = QHBoxLayout()
        self.lbl_feedback = QLabel("")
        self.lbl_feedback.setStyleSheet("font-family: monospace; font-size: 11px; color: #a3be8c;")
        footer.addWidget(self.lbl_feedback, stretch=1)

        btn_close = QPushButton("Fermer")
        btn_close.clicked.connect(self.close)
        footer.addWidget(btn_close)
        root.addLayout(footer)

    def _build_read_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        splitter = QSplitter(Qt.Horizontal)

        self.msg_list = QListWidget()
        self.msg_list.setStyleSheet(
            "QListWidget { background-color: #11141a; color: #eceff4; border: 1px solid #323949; "
            "border-radius: 4px; font-family: monospace; font-size: 12px; }"
            "QListWidget::item { padding: 4px 6px; }"
            "QListWidget::item:selected { background-color: #3b5575; color: #ffffff; }"
        )
        self.msg_list.currentRowChanged.connect(self._on_message_selected)
        splitter.addWidget(self.msg_list)

        viewer_box = QWidget()
        v_layout = QVBoxLayout(viewer_box)
        v_layout.setContentsMargins(0, 0, 0, 0)
        v_layout.setSpacing(6)

        self.lbl_msg_header = QLabel("Aucun message sélectionné.")
        self.lbl_msg_header.setStyleSheet(
            "font-family: monospace; font-size: 12px; font-weight: bold; color: #ebcb8b; "
            "background: #1b202b; border: 1px solid #323949; border-radius: 4px; padding: 5px 8px;"
        )
        v_layout.addWidget(self.lbl_msg_header)

        self.msg_viewer = QPlainTextEdit()
        self.msg_viewer.setReadOnly(True)
        self.msg_viewer.setStyleSheet(
            "QPlainTextEdit { background-color: #11141a; color: #eceff4; "
            "border: 1px solid #323949; border-radius: 4px; "
            "font-family: monospace; font-size: 13px; padding: 6px; }"
        )
        v_layout.addWidget(self.msg_viewer, stretch=1)
        splitter.addWidget(viewer_box)
        splitter.setSizes([275, 465])
        layout.addWidget(splitter, stretch=1)

        btn_row = QHBoxLayout()
        self.btn_msg_refresh = QPushButton("↻ Actualiser")
        self.btn_msg_refresh.clicked.connect(self.reload_user_data)
        btn_row.addWidget(self.btn_msg_refresh)

        self.btn_msg_delete = QPushButton("Supprimer ce message")
        self.btn_msg_delete.setEnabled(False)
        self.btn_msg_delete.clicked.connect(self._on_delete_selected_message)
        btn_row.addWidget(self.btn_msg_delete)

        btn_row.addStretch(1)

        self.btn_goto_write = QPushButton("Écrire un nouveau message...")
        self.btn_goto_write.setStyleSheet(
            "QPushButton { background-color: #2e5947; border: 1px solid #52a37f; font-weight: bold; }"
            "QPushButton:hover { background-color: #3a7059; }"
        )
        self.btn_goto_write.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        btn_row.addWidget(self.btn_goto_write)
        layout.addLayout(btn_row)
        return page

    def _build_write_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        meta_row = QHBoxLayout()
        meta_row.addWidget(QLabel("Expéditeur :"))
        self.edit_sender = QLineEdit("Sysop")
        self.edit_sender.setMaxLength(12)
        self.edit_sender.setFixedWidth(150)
        meta_row.addWidget(self.edit_sender)

        meta_row.addSpacing(12)
        meta_row.addWidget(QLabel("Date :"))
        self.edit_date = QLineEdit(datetime.now().strftime("%d/%m/%Y"))
        self.edit_date.setMaxLength(10)
        self.edit_date.setFixedWidth(110)
        meta_row.addWidget(self.edit_date)

        meta_row.addStretch(1)
        self.lbl_write_count = QLabel(f"0 / {MAILBOX_BODY_LINES} lignes (max {MAILBOX_MAX_COLS} car./ligne)")
        self.lbl_write_count.setStyleSheet("font-family: monospace; font-size: 11px; color: #9aa5b8;")
        meta_row.addWidget(self.lbl_write_count)
        layout.addLayout(meta_row)

        self.edit_body = QPlainTextEdit()
        self.edit_body.setPlaceholderText(
            "Tapez votre message ici (format BAL Minitel : 16 lignes × 40 caractères max).\n"
            "Les lignes plus longues que 40 caractères seront automatiquement découpées."
        )
        self.edit_body.setStyleSheet(
            "QPlainTextEdit { background-color: #11141a; color: #eceff4; "
            "border: 1px solid #3d4659; border-radius: 4px; "
            "font-family: monospace; font-size: 13px; padding: 6px; }"
        )
        self.edit_body.textChanged.connect(self._update_write_counter)
        layout.addWidget(self.edit_body, stretch=1)

        send_row = QHBoxLayout()
        self.chk_notify_msg = QCheckBox("Notifier l'utilisateur à la connexion (créer .MSG)")
        self.chk_notify_msg.setChecked(True)
        send_row.addWidget(self.chk_notify_msg)
        send_row.addStretch(1)

        self.btn_send_msg = QPushButton("Envoyer le message")
        self.btn_send_msg.setStyleSheet(
            "QPushButton { background-color: #2e5947; border: 1px solid #52a37f; "
            "font-weight: bold; padding: 6px 14px; }"
            "QPushButton:hover { background-color: #3a7059; }"
        )
        self.btn_send_msg.clicked.connect(self._on_send_message)
        send_row.addWidget(self.btn_send_msg)
        layout.addLayout(send_row)
        return page

    def _build_account_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(12)

        # --- Password change ---
        pwd_box = QGroupBox("Changer le mot de passe")
        pwd_layout = QVBoxLayout(pwd_box)
        pwd_layout.setSpacing(8)

        self.lbl_cur_pwd = QLabel()
        self.lbl_cur_pwd.setStyleSheet("font-family: monospace; color: #d8dee9;")
        pwd_layout.addWidget(self.lbl_cur_pwd)

        pwd_row = QHBoxLayout()
        self.edit_new_pwd = QLineEdit()
        self.edit_new_pwd.setMaxLength(40)
        self.edit_new_pwd.setPlaceholderText(
            "Nouveau mot de passe (8 car. max conseillé pour la connexion OB1)"
        )
        self.edit_new_pwd.returnPressed.connect(self._on_change_password)
        pwd_row.addWidget(self.edit_new_pwd, stretch=1)

        self.btn_save_pwd = QPushButton("Enregistrer le mot de passe")
        self.btn_save_pwd.setStyleSheet(
            "QPushButton { background-color: #334e6f; border: 1px solid #5e81ac; font-weight: bold; }"
            "QPushButton:hover { background-color: #41628a; }"
        )
        self.btn_save_pwd.clicked.connect(self._on_change_password)
        pwd_row.addWidget(self.btn_save_pwd)
        pwd_layout.addLayout(pwd_row)
        layout.addWidget(pwd_box)

        # --- Danger zone: delete user ---
        del_box = QGroupBox("Effacer l'utilisateur")
        del_box.setStyleSheet("QGroupBox { border-color: #7c3840; color: #bf616a; }")
        del_layout = QVBoxLayout(del_box)
        del_layout.setSpacing(8)

        self.lbl_del_info = QLabel(
            "Supprime définitivement le compte (.USR) du répertoire utilisateurs."
        )
        self.lbl_del_info.setWordWrap(True)
        self.lbl_del_info.setStyleSheet("color: #d8dee9;")
        del_layout.addWidget(self.lbl_del_info)

        self.chk_del_mailbox = QCheckBox(
            "Supprimer aussi sa boîte aux lettres (.MSS / .MSG)"
        )
        self.chk_del_mailbox.setChecked(True)
        del_layout.addWidget(self.chk_del_mailbox)

        del_row = QHBoxLayout()
        del_row.addStretch(1)
        self.btn_delete_user = QPushButton("Effacer cet utilisateur")
        self.btn_delete_user.setStyleSheet(
            "QPushButton { background-color: #6e2b33; border: 1px solid #bf616a; "
            "color: #ffffff; font-weight: bold; padding: 6px 14px; }"
            "QPushButton:hover { background-color: #8c3640; }"
        )
        self.btn_delete_user.clicked.connect(self._on_delete_user)
        del_row.addWidget(self.btn_delete_user)
        del_layout.addLayout(del_row)
        layout.addWidget(del_box)

        layout.addStretch(1)
        return page

    def reload_user_data(self, select_msg_index: int | None = None) -> None:
        self._record = self.user_manager.load_by_code(self.code_id)
        if self._record is None:
            self.lbl_title.setText(f"Compte introuvable ({self.code_id})")
            self.lbl_meta.setText("Ce fichier .USR n'existe plus.")
            return

        rec = self._record
        self.setWindowTitle(f"Sysop — {rec.pseudo} ({rec.code_id})")
        self.lbl_title.setText(f"{rec.pseudo}")

        badges: list[str] = []
        if self._is_active_user():
            badges.append("<span style='color:#a3be8c;'>● Connecté</span>")
        if self.user_manager.has_unread_mail(self.code_id):
            badges.append("<span style='color:#ebcb8b;'>✉ Nouveau courrier (.MSG)</span>")
        self.lbl_badges.setText("   ".join(badges))

        last_cnx = " ".join(rec.userdata[0].split()) if rec.userdata and rec.userdata[0] else "—"
        self.lbl_meta.setText(
            f"Code BAL : {rec.code_id}  |  Cnx : {rec.cnx}  |  "
            f"Cumul : {rec.cumul} mn  |  Dernière cnx : {last_cnx}"
        )
        self.lbl_cur_pwd.setText(
            f"Mot de passe actuel : {rec.password if rec.password else '(aucun)'}"
        )
        if self._is_active_user():
            self.lbl_del_info.setText(
                "Attention : cet utilisateur est actuellement connecté au serveur. "
                "Sa session sera détachée et son fichier .USR supprimé."
            )

        # Reload mailbox messages
        prev_row = self.msg_list.currentRow()
        self._messages = self.user_manager.read_mailbox_messages(self.code_id)
        self.tabs.setTabText(0, f"Messages reçus ({len(self._messages)})")

        self.msg_list.clear()
        for msg in self._messages:
            sender = msg.sender or "(inconnu)"
            date_s = msg.date or "??/??/????"
            item = QListWidgetItem(f"#{msg.index:02d}  {date_s}  {sender}")
            self.msg_list.addItem(item)

        if not self._messages:
            self.lbl_msg_header.setText(f"Boîte aux lettres vide ({rec.code_id}.MSS)")
            self.msg_viewer.setPlainText(
                "Aucun message dans cette boîte aux lettres.\n\n"
                "Utilisez l'onglet « Écrire un message » pour envoyer un message à cet utilisateur."
            )
            self.btn_msg_delete.setEnabled(False)
        else:
            target_row = (
                select_msg_index - 1
                if select_msg_index is not None and 1 <= select_msg_index <= len(self._messages)
                else (min(prev_row, len(self._messages) - 1) if prev_row >= 0 else len(self._messages) - 1)
            )
            self.msg_list.setCurrentRow(target_row)

    def _on_message_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._messages):
            self.btn_msg_delete.setEnabled(False)
            return
        msg = self._messages[row]
        self.lbl_msg_header.setText(
            f"Message #{msg.index}  |  De : {msg.sender or '?'}  |  "
            f"Pour : {msg.recipient or '?'}  |  Date : {msg.date or '?'}"
        )
        self.msg_viewer.setPlainText(msg.body_text)
        self.btn_msg_delete.setEnabled(True)

    def _update_write_counter(self) -> None:
        text = self.edit_body.toPlainText()
        if not text:
            used = 0
        else:
            # Count wrapped lines before padding
            wrapped_lines: list[str] = []
            for raw_ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
                if not raw_ln:
                    wrapped_lines.append("")
                elif len(raw_ln) <= MAILBOX_MAX_COLS:
                    wrapped_lines.append(raw_ln)
                else:
                    # Count exact chunks using format_mailbox_body logic
                    sub = format_mailbox_body(raw_ln, max_lines=999, max_cols=MAILBOX_MAX_COLS)
                    while sub and not sub[-1]:
                        sub.pop()
                    wrapped_lines.extend(sub if sub else [""])
            used = len(wrapped_lines)
        if used > MAILBOX_BODY_LINES:
            self.lbl_write_count.setStyleSheet(
                "font-family: monospace; font-size: 11px; color: #ebcb8b; font-weight: bold;"
            )
            self.lbl_write_count.setText(
                f"{used} / {MAILBOX_BODY_LINES} lignes (tronqué à {MAILBOX_BODY_LINES})"
            )
        else:
            self.lbl_write_count.setStyleSheet(
                "font-family: monospace; font-size: 11px; color: #9aa5b8;"
            )
            self.lbl_write_count.setText(
                f"{used} / {MAILBOX_BODY_LINES} lignes (max {MAILBOX_MAX_COLS} car./ligne)"
            )

    def _on_send_message(self) -> None:
        if self._record is None:
            return
        body = self.edit_body.toPlainText()
        if not body.strip():
            self._set_feedback("Le message est vide.", warn=True)
            return
        sender = self.edit_sender.text().strip() or "Sysop"
        date_str = self.edit_date.text().strip() or datetime.now().strftime("%d/%m/%Y")
        notify = self.chk_notify_msg.isChecked()

        msg = self.user_manager.append_mailbox_message(
            code_id=self.code_id,
            recipient=self._record.pseudo,
            sender=sender,
            body=body,
            date_str=date_str,
            mark_unread=notify,
        )
        self.edit_body.clear()
        self.reload_user_data(select_msg_index=msg.index)
        self.tabs.setCurrentIndex(0)
        suffix = " + notification .MSG" if notify else ""
        self._set_feedback(f"Message #{msg.index} envoyé dans {self.code_id}.MSS ({suffix.lstrip(' +') or 'enregistré'}).")
        self.userChanged.emit(self.code_id)

    def _on_delete_selected_message(self) -> None:
        row = self.msg_list.currentRow()
        if row < 0 or row >= len(self._messages):
            return
        msg = self._messages[row]
        ans = QMessageBox.question(
            self,
            "Supprimer le message",
            f"Supprimer le message #{msg.index} de « {msg.sender} » ({msg.date}) ?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        if self.user_manager.delete_mailbox_message(self.code_id, msg.index):
            self.reload_user_data()
            self._set_feedback(f"Message #{msg.index} supprimé.")
            self.userChanged.emit(self.code_id)

    def _on_change_password(self) -> None:
        if self._record is None:
            return
        new_pwd = self.edit_new_pwd.text().strip()
        if not self.user_manager.update_password(self.code_id, new_pwd):
            self._set_feedback("Impossible de mettre à jour le mot de passe.", warn=True)
            return
        self.edit_new_pwd.clear()
        self.reload_user_data()
        display_pwd = new_pwd if new_pwd else "(vide)"
        self._set_feedback(f"Mot de passe mis à jour : {display_pwd}")
        self.userChanged.emit(self.code_id)

    def _on_delete_user(self) -> None:
        if self._record is None:
            return
        pseudo = self._record.pseudo
        del_bal = self.chk_del_mailbox.isChecked()
        extra = "\nSa boîte aux lettres (.MSS / .MSG) sera également supprimée." if del_bal else ""
        ans = QMessageBox.question(
            self,
            "Effacer l'utilisateur",
            f"Voulez-vous vraiment effacer l'utilisateur « {pseudo} » ({self.code_id}.USR) ?{extra}",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            return
        if self.user_manager.delete_user_account(self.code_id, delete_mailbox=del_bal):
            self.userDeleted.emit(self.code_id)
            self.accept()
        else:
            self._set_feedback("Impossible de supprimer le fichier .USR.", warn=True)

    def _set_feedback(self, text: str, warn: bool = False) -> None:
        color = "#ebcb8b" if warn else "#a3be8c"
        self.lbl_feedback.setStyleSheet(f"font-family: monospace; font-size: 11px; color: {color};")
        self.lbl_feedback.setText(text)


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
        self._user_dialogs: dict[str, SysopUserDialog] = {}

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

        self.btn_manage_user = QPushButton("Gérer...")
        self.btn_manage_user.setToolTip(
            "Ouvrir la fiche de l'utilisateur sélectionné (messages, mot de passe, suppression)"
        )
        self.btn_manage_user.setEnabled(False)
        self.btn_manage_user.clicked.connect(self._on_manage_selected_user)
        filter_row.addWidget(self.btn_manage_user)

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
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)

        users_layout.addWidget(self.table, stretch=1)

        # Selected user detail strip
        self.lbl_detail = QLabel(
            "Double-cliquez sur un pseudo pour lire/écrire ses messages, changer son mot de passe ou le supprimer."
        )
        self.lbl_detail.setStyleSheet(
            "font-family: monospace; font-size: 11px; color: #9aa5b8; "
            "background: #11141a; border: 1px solid #2c3342; border-radius: 4px; padding: 5px 8px;"
        )
        self.lbl_detail.setWordWrap(True)
        users_layout.addWidget(self.lbl_detail)

        root.addWidget(users_box, stretch=1)

    def set_user_manager(self, user_manager: MultiMUserManager) -> None:
        for dlg in list(self._user_dialogs.values()):
            dlg.close()
        self._user_dialogs.clear()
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
            self.btn_manage_user.setEnabled(False)
            return
        row = rows[0].row()
        item0 = self.table.item(row, 0)
        if item0 is None:
            self.btn_manage_user.setEnabled(False)
            return
        self.btn_manage_user.setEnabled(True)
        code_id = item0.data(Qt.UserRole)
        rec: Optional[UserRecord] = next(
            (u for u in self._all_users if u.code_id == code_id), None
        )
        if rec is None:
            return
        msg_cnt = self.user_manager.mailbox_message_count(rec.code_id)
        unread = " • Nouveau!" if self.user_manager.has_unread_mail(rec.code_id) else ""
        pwd_text = rec.password if self.chk_show_pwd.isChecked() else "(masqué)"
        self.lbl_detail.setText(
            f"Pseudo : {rec.pseudo}  |  Code : {pwd_text or '(aucun)'}  |  "
            f"BAL : {rec.code_id}.MSS ({msg_cnt} msg{unread})  |  "
            f"Cnx : {rec.cnx}  |  Cumul : {rec.cumul} mn  —  (double-clic pour gérer)"
        )

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        item0 = self.table.item(row, 0)
        if item0 is None:
            return
        code_id = item0.data(Qt.UserRole)
        if code_id:
            self.open_user_dialog(str(code_id))

    def _on_manage_selected_user(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        self._on_row_double_clicked(rows[0].row(), 0)

    def open_user_dialog(self, code_id: str) -> SysopUserDialog:
        """Open (or focus) the Sysop management window for the user with `code_id`."""
        key = code_id.strip().upper()
        existing = self._user_dialogs.get(key)
        if existing is not None:
            existing.reload_user_data()
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return existing

        dlg = SysopUserDialog(
            user_manager=self.user_manager,
            code_id=code_id,
            active_pseudo=self._active_pseudo,
            parent=self,
        )
        dlg.userChanged.connect(self._on_user_modified)
        dlg.userDeleted.connect(self._on_user_deleted)
        dlg.finished.connect(lambda _res, k=key: self._user_dialogs.pop(k, None))
        self._user_dialogs[key] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def _on_user_modified(self, code_id: str) -> None:
        self.refresh_users()
        self._reselect_by_code(code_id)

    def _on_user_deleted(self, code_id: str) -> None:
        self._user_dialogs.pop(code_id.strip().upper(), None)
        self.refresh_users()
        self.lbl_detail.setText(f"Utilisateur {code_id} supprimé.")

    def _reselect_by_code(self, code_id: str) -> None:
        target = code_id.strip().upper()
        for r in range(self.table.rowCount()):
            item0 = self.table.item(r, 0)
            if item0 and str(item0.data(Qt.UserRole)).upper() == target:
                self.table.selectRow(r)
                return

    def _on_send_line0(self) -> None:
        text = self.edit_line0.text().strip()
        if not text:
            return
        idx = self.combo_style.currentIndex()
        _, prefix = LINE0_STYLES[idx] if 0 <= idx < len(LINE0_STYLES) else LINE0_STYLES[0]
        self.sendLine0Requested.emit(text, prefix)
        self.edit_line0.selectAll()
