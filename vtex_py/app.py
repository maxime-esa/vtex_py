"""Main PySide6 window and CLI entry point for VTEX."""

from __future__ import annotations

import argparse
import glob
import os
import sys
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .emulm2 import EmulM2
from .inspector import CharInspectorWidget
from .screen import MinitelScreenWidget
from .vdtdisp import VDispScreen

# 1200 baud = 120 bytes/sec (10 bits/byte) -> ~8.33 ms/byte (VTEX.PAS delay(8))
BAUD_1200_INTERVAL_MS = 8

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #161920;
    color: #d8dee9;
    font-family: sans-serif;
    font-size: 12px;
}
QGroupBox {
    border: 1px solid #323949;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: bold;
    color: #88c0d0;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    background-color: #262c38;
    border: 1px solid #3d4659;
    border-radius: 4px;
    padding: 5px 10px;
    color: #eceff4;
}
QPushButton:hover {
    background-color: #343d4f;
    border-color: #5e81ac;
}
QPushButton:pressed {
    background-color: #1f2430;
}
QPushButton:checked {
    background-color: #3b5575;
    border-color: #88c0d0;
}
QListWidget {
    background-color: #11141a;
    border: 1px solid #323949;
    border-radius: 4px;
    font-family: monospace;
    font-size: 12px;
    outline: none;
}
QListWidget::item {
    padding: 3px 6px;
}
QListWidget::item:selected {
    background-color: #3b5575;
    color: #ffffff;
}
QMenuBar {
    background-color: #1b1f28;
    border-bottom: 1px solid #2c3342;
}
QMenuBar::item:selected {
    background-color: #343d4f;
}
QMenu {
    background-color: #1f2430;
    border: 1px solid #3d4659;
}
QMenu::item:selected {
    background-color: #3b5575;
}
QStatusBar {
    background-color: #1b1f28;
    border-top: 1px solid #2c3342;
    color: #9aa5b8;
    font-family: monospace;
    font-size: 11px;
}
"""


def collect_paths(args: Sequence[str]) -> list[Path]:
    """Expand CLI arguments (files, globs, directories) into a deduplicated list of files."""
    seen: set[Path] = set()
    result: list[Path] = []

    def add_file(p: Path) -> None:
        rp = p.resolve()
        if rp.is_file() and rp not in seen:
            seen.add(rp)
            result.append(rp)

    for raw in args:
        p = Path(raw)
        if p.is_dir():
            for child in sorted(p.iterdir(), key=lambda c: c.name.lower()):
                if child.is_file() and child.suffix.lower() in (".vdt", ".pag", ".vtx"):
                    add_file(child)
        elif p.is_file():
            add_file(p)
        else:
            matches = sorted(glob.glob(raw), key=lambda s: s.lower())
            for m in matches:
                add_file(Path(m))

    return result


def find_default_images() -> list[Path]:
    """Look for bundled sample VDT files in ./IMAGES or next to the package."""
    candidates = [
        Path.cwd() / "IMAGES",
        Path(__file__).resolve().parent.parent / "IMAGES",
    ]
    for d in candidates:
        if d.is_dir():
            files = collect_paths([str(d)])
            if files:
                return files
    return []


class VTexMainWindow(QMainWindow):
    """Main window replicating VTEX (MS-DOS) with native Linux PySide6 UX."""

    def __init__(
        self,
        files: list[Path],
        start_color: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"VTEX {__version__} — Décodeur Vidéotex Minitel 2")
        self.setAcceptDrops(True)

        self.files: list[Path] = list(files)
        self.current_index: int = 0 if self.files else -1
        self._current_data: bytes = b""
        self._slow_pos: int = 0
        self._slow_active: bool = False

        # Core Minitel 2 screen & emulator
        self.vdisp = VDispScreen(use_drcs=True)
        self.emul = EmulM2(self.vdisp)
        self.vdisp.on_ram_change = self._on_ram_change
        self.emul.on_drcs_update = self._on_drcs_update

        # 1200-baud playback timer
        self._slow_timer = QTimer(self)
        self._slow_timer.setInterval(BAUD_1200_INTERVAL_MS)
        self._slow_timer.timeout.connect(self._on_slow_tick)

        self._build_ui()
        self._build_menus()

        if start_color:
            self.screen_widget.set_grey_mode(False)
            self._sync_palette_button()

        # Intercept keyboard events globally within the window so VTEX keys work reliably
        self.installEventFilter(self)
        self.screen_widget.installEventFilter(self)

        self._refresh_file_list()
        if self.files:
            self.load_page(0, slow=False)
        else:
            self._show_welcome_screen()

        self.resize(1120, 620)
        self.screen_widget.setFocus()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 8)
        root.setSpacing(10)

        # --- Left panel: Character inspector + VTEX branding ---
        left_col = QVBoxLayout()
        left_col.setSpacing(8)

        self.inspector = CharInspectorWidget()
        self.inspector.setFixedWidth(230)
        left_col.addWidget(self.inspector)

        # Controls box
        ctrl_box = QGroupBox("Affichage")
        ctrl_box.setFixedWidth(230)
        ctrl_layout = QVBoxLayout(ctrl_box)
        ctrl_layout.setSpacing(6)

        self.btn_palette = QPushButton("Mode : Gris Minitel (F1)")
        self.btn_palette.setFocusPolicy(Qt.NoFocus)
        self.btn_palette.clicked.connect(self.toggle_palette)
        ctrl_layout.addWidget(self.btn_palette)

        self.btn_blink = QPushButton("Clignotement : Activé")
        self.btn_blink.setCheckable(True)
        self.btn_blink.setChecked(True)
        self.btn_blink.setFocusPolicy(Qt.NoFocus)
        self.btn_blink.toggled.connect(self._on_toggle_blink)
        ctrl_layout.addWidget(self.btn_blink)

        self.btn_cursor = QPushButton("Curseur : Visible")
        self.btn_cursor.setCheckable(True)
        self.btn_cursor.setChecked(True)
        self.btn_cursor.setFocusPolicy(Qt.NoFocus)
        self.btn_cursor.toggled.connect(self._on_toggle_cursor)
        ctrl_layout.addWidget(self.btn_cursor)

        left_col.addWidget(ctrl_box)

        # Branding footer matching VTEX.PAS
        brand = QLabel("<b>V T E X</b><br><span style='color:#8892a6;font-size:11px'>(C) 1995 Thierry JAOUEN<br>Port Python / PySide6</span>")
        brand.setAlignment(Qt.AlignCenter)
        brand.setStyleSheet(
            "border: 1px solid #323949; border-radius: 6px; padding: 8px; background: #11141a;"
        )
        brand.setFixedWidth(230)
        left_col.addWidget(brand)
        left_col.addStretch()

        root.addLayout(left_col)

        # --- Center: Minitel 40x25 screen ---
        self.screen_widget = MinitelScreenWidget(self.emul)
        self.screen_widget.cellClicked.connect(self._on_cell_clicked)
        root.addWidget(self.screen_widget, stretch=1)

        # --- Right panel: File info + Page list + Navigation + Shortcuts ---
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        info_box = QGroupBox("Page Vidéotex")
        info_box.setFixedWidth(240)
        info_layout = QVBoxLayout(info_box)
        info_layout.setSpacing(4)

        self.lbl_filename = QLabel("(aucun fichier)")
        self.lbl_filename.setStyleSheet("font-family: monospace; font-weight: bold; font-size: 13px; color: #eceff4;")
        self.lbl_filename.setWordWrap(True)
        info_layout.addWidget(self.lbl_filename)

        self.lbl_filesize = QLabel("0 octets (0.0 s)")
        self.lbl_filesize.setStyleSheet("font-family: monospace; color: #a3be8c;")
        info_layout.addWidget(self.lbl_filesize)

        self.lbl_counter = QLabel("0000/0000")
        self.lbl_counter.setAlignment(Qt.AlignCenter)
        self.lbl_counter.setStyleSheet(
            "font-family: monospace; font-weight: bold; background: #3b5575; color: #ffffff; "
            "padding: 3px; border-radius: 3px;"
        )
        info_layout.addWidget(self.lbl_counter)

        # Nav buttons
        nav_row = QHBoxLayout()
        self.btn_prev = QPushButton("◀ Préc.")
        self.btn_prev.setToolTip("Page précédente (PgUp)")
        self.btn_prev.setFocusPolicy(Qt.NoFocus)
        self.btn_prev.clicked.connect(self.prev_page)
        nav_row.addWidget(self.btn_prev)

        self.btn_next = QPushButton("Suiv. ▶")
        self.btn_next.setToolTip("Page suivante (PgDn)")
        self.btn_next.setFocusPolicy(Qt.NoFocus)
        self.btn_next.clicked.connect(self.next_page)
        nav_row.addWidget(self.btn_next)
        info_layout.addLayout(nav_row)

        replay_row = QHBoxLayout()
        self.btn_replay = QPushButton("Revoir")
        self.btn_replay.setToolTip("Revoir la page (Home)")
        self.btn_replay.setFocusPolicy(Qt.NoFocus)
        self.btn_replay.clicked.connect(lambda: self.replay_page(slow=False))
        replay_row.addWidget(self.btn_replay)

        self.btn_slow = QPushButton("1200 bauds")
        self.btn_slow.setToolTip("Revoir à 1200 bauds (Ctrl+Home)")
        self.btn_slow.setFocusPolicy(Qt.NoFocus)
        self.btn_slow.clicked.connect(lambda: self.replay_page(slow=True))
        replay_row.addWidget(self.btn_slow)
        info_layout.addLayout(replay_row)

        right_col.addWidget(info_box)

        # Page list
        list_box = QGroupBox("Pages chargées")
        list_box.setFixedWidth(240)
        list_layout = QVBoxLayout(list_box)
        list_layout.setSpacing(6)

        self.page_list = QListWidget()
        self.page_list.setFocusPolicy(Qt.NoFocus)
        self.page_list.itemClicked.connect(self._on_list_item_clicked)
        list_layout.addWidget(self.page_list)

        file_btn_row = QHBoxLayout()
        btn_open = QPushButton("Ouvrir...")
        btn_open.setFocusPolicy(Qt.NoFocus)
        btn_open.clicked.connect(self.open_files_dialog)
        file_btn_row.addWidget(btn_open)

        btn_png = QPushButton("PNG...")
        btn_png.setToolTip("Exporter l'écran en image PNG")
        btn_png.setFocusPolicy(Qt.NoFocus)
        btn_png.clicked.connect(self.export_png_dialog)
        file_btn_row.addWidget(btn_png)
        list_layout.addLayout(file_btn_row)

        right_col.addWidget(list_box, stretch=1)

        # Shortcut help card matching VTEX.PAS
        help_box = QGroupBox("Raccourcis VTEX")
        help_box.setFixedWidth(240)
        help_layout = QVBoxLayout(help_box)
        help_lbl = QLabel(
            "<pre style='margin:0; font-size:11px; color:#d8dee9;'>"
            "[PgDn]        Page suivante\n"
            "[PgUp]        Page précédente\n"
            "[Home]        Revoir la page\n"
            "[Ctrl+Home]   Revoir 1200 bds\n"
            "[F1]          Couleurs / Gris\n"
            "[Flèches]     Déplacer curseur\n"
            "[F10 / Alt+X] Quitter"
            "</pre>"
        )
        help_layout.addWidget(help_lbl)
        right_col.addWidget(help_box)

        root.addLayout(right_col)

        self.statusBar().showMessage(
            "Prêt — Clavier Minitel actif (ex: [Echap]+[T]+[Espace], [Ctrl+L] effacer)"
        )

    def _build_menus(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("&Fichier")
        act_open = QAction("&Ouvrir des fichiers VDT...", self)
        act_open.triggered.connect(self.open_files_dialog)
        file_menu.addAction(act_open)

        act_dir = QAction("Ouvrir un &dossier...", self)
        act_dir.triggered.connect(self.open_folder_dialog)
        file_menu.addAction(act_dir)

        file_menu.addSeparator()

        act_export = QAction("&Exporter en PNG...", self)
        act_export.triggered.connect(self.export_png_dialog)
        file_menu.addAction(act_export)

        file_menu.addSeparator()

        act_quit = QAction("&Quitter (F10 / Alt+X)", self)
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        view_menu = menu_bar.addMenu("&Affichage")
        act_pal = QAction("Basculer &Couleurs / Gris (F1)", self)
        act_pal.triggered.connect(self.toggle_palette)
        view_menu.addAction(act_pal)

        act_reveal = QAction("&Révéler les zones masquées", self)
        act_reveal.setCheckable(True)
        act_reveal.toggled.connect(self.screen_widget.set_reveal_masked)
        view_menu.addAction(act_reveal)

        page_menu = menu_bar.addMenu("&Page")
        act_next = QAction("Page &suivante (PgDn)", self)
        act_next.triggered.connect(self.next_page)
        page_menu.addAction(act_next)

        act_prev = QAction("Page &précédente (PgUp)", self)
        act_prev.triggered.connect(self.prev_page)
        page_menu.addAction(act_prev)

        page_menu.addSeparator()

        act_replay = QAction("&Revoir instantanément (Home)", self)
        act_replay.triggered.connect(lambda: self.replay_page(slow=False))
        page_menu.addAction(act_replay)

        act_slow = QAction("Revoir à &1200 bauds (Ctrl+Home)", self)
        act_slow.triggered.connect(lambda: self.replay_page(slow=True))
        page_menu.addAction(act_slow)

    # --- Emulator callbacks & screen refresh ---

    def _on_ram_change(self, x: int, y: int, lg: int, ht: int) -> None:
        self.screen_widget.mark_dirty()

    def _on_drcs_update(self) -> None:
        self.screen_widget.mark_dirty()

    def _refresh_inspector(self) -> None:
        self.inspector.update_from_emul(self.emul, grey_mode=self.screen_widget.grey_mode)

    def _refresh_file_list(self) -> None:
        self.page_list.clear()
        for path in self.files:
            item = QListWidgetItem(path.name)
            item.setToolTip(str(path))
            self.page_list.addItem(item)
        has_files = bool(self.files)
        self.btn_prev.setEnabled(has_files)
        self.btn_next.setEnabled(has_files)
        self.btn_replay.setEnabled(has_files)
        self.btn_slow.setEnabled(has_files)

    def _update_file_info(self) -> None:
        if 0 <= self.current_index < len(self.files):
            path = self.files[self.current_index]
            length = len(self._current_data)
            tenths = length // 12
            self.lbl_filename.setText(path.name)
            self.lbl_filename.setToolTip(str(path))
            self.lbl_filesize.setText(f"{length} octets ({tenths // 10}.{tenths % 10} s)")
            self.lbl_counter.setText(
                f"{self.current_index + 1:04d}/{len(self.files):04d}"
            )
            self.page_list.setCurrentRow(self.current_index)
        else:
            self.lbl_filename.setText("(aucun fichier)")
            self.lbl_filesize.setText("0 octets (0.0 s)")
            self.lbl_counter.setText("0000/0000")

    def _show_welcome_screen(self) -> None:
        self._stop_slow_playback()
        self.emul.reset_full()
        # Display a clean Videotex welcome banner
        msg = (
            b"\x1fDC\x1bG\x1bO  VTEX Minitel 2"
            b"\x1fGC\x1bF\x1bL  Glissez des fichiers .VDT ici"
            b"\x1fIC\x1bF  ou utilisez Fichier -> Ouvrir."
            b"\x1fLC\x1bC  Tapez au clavier pour tester"
            b"\x1fMC\x1bC  l'emulation Minitel 2 en direct !"
            b"\x1fPA"
        )
        self.emul.emul_bytes(msg)
        self._update_file_info()
        self.screen_widget.mark_dirty()
        self._refresh_inspector()

    # --- Page loading & 1200-baud playback ---

    def _stop_slow_playback(self) -> None:
        if self._slow_active:
            self._slow_timer.stop()
            self._slow_active = False

    def _finish_slow_playback_immediately(self) -> None:
        if not self._slow_active:
            return
        self._slow_timer.stop()
        self._slow_active = False
        if self._slow_pos < len(self._current_data):
            self.emul.emul_bytes(self._current_data[self._slow_pos :])
            self._slow_pos = len(self._current_data)
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        self.statusBar().showMessage(
            f"Affiché : {self.files[self.current_index].name}"
        )

    def _on_slow_tick(self) -> None:
        if not self._slow_active:
            return
        if self._slow_pos < len(self._current_data):
            self.emul.emul(self._current_data[self._slow_pos])
            self._slow_pos += 1
            self.screen_widget.mark_dirty()
            self._refresh_inspector()
            pct = int(100 * self._slow_pos / max(1, len(self._current_data)))
            self.statusBar().showMessage(
                f"Lecture 1200 bauds : {self._slow_pos}/{len(self._current_data)} octets ({pct}%) — Appuyez sur une touche pour accélérer"
            )
        else:
            self._slow_timer.stop()
            self._slow_active = False
            self.statusBar().showMessage(
                f"Affiché : {self.files[self.current_index].name}"
            )

    def load_page(self, index: int, slow: bool = False) -> None:
        if not self.files:
            return
        self._stop_slow_playback()
        self.current_index = index % len(self.files)
        path = self.files[self.current_index]

        self.emul.reset_full()
        try:
            self._current_data = path.read_bytes()
        except OSError as exc:
            self._current_data = b""
            self.emul.emul_bytes(b"\x1fDE!!! Je trouve plus la page !!!")
            self.statusBar().showMessage(f"Erreur lecture {path}: {exc}")
            self._update_file_info()
            self.screen_widget.mark_dirty()
            self._refresh_inspector()
            return

        self._update_file_info()

        if slow and self._current_data:
            self._slow_pos = 0
            self._slow_active = True
            self._slow_timer.start()
            self.statusBar().showMessage(f"Lecture 1200 bauds : {path.name}...")
        else:
            self.emul.emul_bytes(self._current_data)
            self.statusBar().showMessage(f"Affiché : {path.name}")

        self.screen_widget.mark_dirty()
        self._refresh_inspector()

    def next_page(self) -> None:
        if self.files:
            self.load_page(self.current_index + 1, slow=False)

    def prev_page(self) -> None:
        if self.files:
            self.load_page(self.current_index - 1, slow=False)

    def replay_page(self, slow: bool = False) -> None:
        if self.files and self.current_index >= 0:
            self.load_page(self.current_index, slow=slow)

    # --- UI interactions ---

    def _sync_palette_button(self) -> None:
        if self.screen_widget.grey_mode:
            self.btn_palette.setText("Mode : Gris Minitel (F1)")
        else:
            self.btn_palette.setText("Mode : Couleurs VGA (F1)")

    def toggle_palette(self) -> None:
        self.screen_widget.toggle_grey_mode()
        self._sync_palette_button()
        self._refresh_inspector()

    def _on_toggle_blink(self, checked: bool) -> None:
        self.screen_widget.set_blink_enabled(checked)
        self.btn_blink.setText(
            "Clignotement : Activé" if checked else "Clignotement : Désactivé"
        )

    def _on_toggle_cursor(self, checked: bool) -> None:
        self.screen_widget.set_show_cursor(checked)
        self.btn_cursor.setText(
            "Curseur : Visible" if checked else "Curseur : Masqué"
        )

    def _on_cell_clicked(self, x: int, y: int) -> None:
        self.emul.situ.x = x
        self.emul.situ.y = y
        self.screen_widget.mark_dirty()
        self._refresh_inspector()

    def _on_list_item_clicked(self, item: QListWidgetItem) -> None:
        row = self.page_list.row(item)
        if 0 <= row < len(self.files):
            self.load_page(row, slow=False)

    def open_files_dialog(self) -> None:
        start_dir = str(self.files[0].parent) if self.files else os.getcwd()
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Ouvrir des fichiers Vidéotex",
            start_dir,
            "Pages Vidéotex (*.vdt *.VDT *.pag *.PAG *.vtx *.VTX);;Tous les fichiers (*)",
        )
        if paths:
            self.files = [Path(p).resolve() for p in paths]
            self._refresh_file_list()
            self.load_page(0, slow=False)

    def open_folder_dialog(self) -> None:
        start_dir = str(self.files[0].parent) if self.files else os.getcwd()
        folder = QFileDialog.getExistingDirectory(
            self, "Ouvrir un dossier de pages Vidéotex", start_dir
        )
        if folder:
            found = collect_paths([folder])
            if not found:
                QMessageBox.information(
                    self,
                    "Aucun fichier Vidéotex",
                    f"Aucun fichier .VDT / .PAG trouvé dans :\n{folder}",
                )
                return
            self.files = found
            self._refresh_file_list()
            self.load_page(0, slow=False)

    def export_png_dialog(self) -> None:
        default_name = (
            f"{self.files[self.current_index].stem}.png"
            if 0 <= self.current_index < len(self.files)
            else "minitel.png"
        )
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Exporter l'écran Minitel en PNG",
            default_name,
            "Images PNG (*.png)",
        )
        if out_path:
            img = self.screen_widget.render_qimage(include_cursor=False, scale=2)
            if img.save(out_path, "PNG"):
                self.statusBar().showMessage(f"Exporté : {out_path}")
            else:
                QMessageBox.warning(
                    self, "Erreur", f"Impossible d'enregistrer {out_path}"
                )

    # --- Drag & drop ---

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        raw_paths = [u.toLocalFile() for u in urls if u.isLocalFile()]
        found = collect_paths(raw_paths)
        if found:
            self.files = found
            self._refresh_file_list()
            self.load_page(0, slow=False)

    # --- Keyboard handling (faithful to VTEX.PAS) ---

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            if self._handle_vtex_key(event):
                return True
        return super().eventFilter(obj, event)

    def _handle_vtex_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        mods = event.modifiers()

        # Ignore lone modifier presses
        if key in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta):
            return False

        # Any key during 1200-baud playback finishes it immediately (VTEX.PAS line 446)
        if self._slow_active:
            self._finish_slow_playback_immediately()
            return True

        # Quit: F10, Alt+X, Alt+Q
        if key == Qt.Key_F10 or (
            (mods & Qt.AltModifier) and key in (Qt.Key_X, Qt.Key_Q)
        ):
            self.close()
            return True

        # Palette toggle: F1
        if key == Qt.Key_F1:
            self.toggle_palette()
            return True

        # Page navigation: PgDn / PgUp
        if key == Qt.Key_PageDown:
            self.next_page()
            return True
        if key == Qt.Key_PageUp:
            self.prev_page()
            return True

        # Replay: Home / Ctrl+Home
        if key == Qt.Key_Home:
            self.replay_page(slow=bool(mods & Qt.ControlModifier))
            return True

        # Cursor movement arrows -> Minitel control codes
        arrow_map = {
            Qt.Key_Up: 11,
            Qt.Key_Down: 10,
            Qt.Key_Right: 9,
            Qt.Key_Left: 8,
        }
        if key in arrow_map:
            self.emul.emul(arrow_map[key])
            self.screen_widget.mark_dirty()
            self._refresh_inspector()
            return True

        # Don't swallow Alt-menu accelerators
        if mods & Qt.AltModifier:
            return False

        # Minitel interactive keyboard passthrough (< 128)
        code: int | None = None
        if key == Qt.Key_Escape:
            code = 27
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            code = 13
        elif key == Qt.Key_Backspace:
            code = 8
        elif key == Qt.Key_Tab:
            code = 9
        elif (mods & Qt.ControlModifier) and Qt.Key_A <= key <= Qt.Key_Z:
            code = key - Qt.Key_A + 1
        else:
            text = event.text()
            if len(text) == 1:
                o = ord(text)
                if 0 < o < 128:
                    code = o

        if code is not None:
            self.emul.emul(code)
            self.screen_widget.mark_dirty()
            self._refresh_inspector()
            return True

        return False


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vtex",
        description="VTEX — Décodeur et afficheur de pages Vidéotex Minitel 2 (PySide6)",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Fichiers Vidéotex (.VDT, .PAG, ...) ou dossiers à afficher",
    )
    parser.add_argument(
        "--color",
        action="store_true",
        help="Démarrer en mode Couleurs VGA au lieu du mode Gris Minitel",
    )
    parser.add_argument(
        "--export-png",
        metavar="OUTPUT.PNG",
        help="Exporter la première page en PNG sans ouvrir de fenêtre interactive",
    )
    parser.add_argument(
        "--scale",
        type=int,
        default=2,
        help="Facteur d'échelle pour --export-png (défaut: 2 => 640x500)",
    )
    parsed = parser.parse_args(argv)

    files = collect_paths(parsed.files) if parsed.files else find_default_images()

    if parsed.export_png:
        if not files:
            print("Erreur : aucun fichier Vidéotex à exporter.", file=sys.stderr)
            return 1
        app = QApplication.instance() or QApplication(sys.argv[:1])
        vdisp = VDispScreen(use_drcs=True)
        emul = EmulM2(vdisp)
        emul.reset_full()
        emul.emul_bytes(files[0].read_bytes())
        screen = MinitelScreenWidget(emul)
        screen.set_grey_mode(not parsed.color)
        img = screen.render_qimage(include_cursor=False, scale=max(1, parsed.scale))
        ok = img.save(parsed.export_png, "PNG")
        if not ok:
            print(f"Erreur : impossible d'écrire {parsed.export_png}", file=sys.stderr)
            return 1
        return 0

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("VTEX")
    app.setStyleSheet(DARK_STYLESHEET)

    win = VTexMainWindow(files=files, start_color=parsed.color)
    win.show()
    return app.exec()
