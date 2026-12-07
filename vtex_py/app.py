"""Main PySide6 window and CLI entry point for VTEX."""

from __future__ import annotations

import argparse
import glob
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .emulm2 import EmulM2
from .inspector import CharInspectorWidget
from .keypad import MinitelKeypadWidget
from .mlm_interp import MultiMInterpreter, WaitMode, text_to_vdt_bytes
from .multim import (
    RAW_VDT_EXTENSIONS,
    MultiMFrame,
    MultiMProgram,
    is_multim_script,
    load_vdt_bytes,
    parse_multim_script,
)
from .recorder import RecordOptions, ffmpeg_available, record_program
from .screen import MinitelScreenWidget
from .sysop import SysopPanelWindow
from .vdtdisp import VDispScreen

# 1200 baud = 120 bytes/sec (10 bits/byte) -> ~8.33 ms/byte (VTEX.PAS delay(8))
BAUD_1200_INTERVAL_MS = 8

# Playback speed presets: (speed_key, UI label, timer_interval_ms, bytes_per_tick)
SPEED_PRESETS: tuple[tuple[str, str, int, int], ...] = (
    ("300", "300 bauds (¼×)", 33, 1),
    ("600", "600 bauds (½×)", 17, 1),
    ("1200", "1200 bauds (Minitel)", 8, 1),
    ("4800", "4800 bauds (4×)", 8, 4),
    ("slideshow", "Diaporama (instantané)", 8, 0),
)
DEFAULT_SPEED_INDEX = 3  # 4800 bauds (4x)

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
    padding: 5px 8px;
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
QPushButton:disabled {
    color: #5c6578;
    background-color: #1c2029;
    border-color: #282e3b;
}
QComboBox {
    background-color: #262c38;
    border: 1px solid #3d4659;
    border-radius: 4px;
    padding: 3px 6px;
    color: #eceff4;
}
QComboBox QAbstractItemView {
    background-color: #1f2430;
    border: 1px solid #3d4659;
    selection-background-color: #3b5575;
}
QLineEdit {
    background-color: #11141a;
    border: 1px solid #3d4659;
    border-radius: 4px;
    padding: 4px 6px;
    color: #eceff4;
}
QLineEdit:focus {
    border-color: #88c0d0;
}
QTabWidget::pane {
    border: 1px solid #323949;
    border-radius: 4px;
    background-color: #161920;
    top: -1px;
}
QTabBar::tab {
    background-color: #1e232e;
    color: #9aa5b8;
    border: 1px solid #323949;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 6px 12px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #2b3344;
    color: #eceff4;
    font-weight: bold;
}
QTabBar::tab:hover:!selected {
    background-color: #252b38;
    color: #d8dee9;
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


def load_program(path: Path) -> MultiMProgram:
    """Load either a MultiM script/sequence or a single raw Videotex file."""
    if is_multim_script(path):
        return parse_multim_script(path)
    data = load_vdt_bytes(path)
    return MultiMProgram(
        path=path.resolve(),
        title=path.name,
        frames=[MultiMFrame(label=path.name, data=data, source_path=path.resolve())],
        loop=False,
        is_sequence=False,
        referenced_files=set(),
    )


def collect_paths(args: Sequence[str]) -> list[Path]:
    """Expand CLI arguments (files, globs, directories) into a deduplicated list of pages/scripts."""
    seen: set[Path] = set()
    result: list[Path] = []

    def add_file(p: Path) -> None:
        rp = p.resolve()
        if rp.is_file() and rp not in seen:
            seen.add(rp)
            result.append(rp)

    def scan_directory(directory: Path) -> None:
        children = sorted(directory.iterdir(), key=lambda c: c.name.lower())
        multim_files: list[Path] = []
        vdt_files: list[Path] = []
        referenced_frames: set[Path] = set()

        for child in children:
            if not child.is_file():
                continue
            if child.suffix.lower() in RAW_VDT_EXTENSIONS:
                vdt_files.append(child)
            elif is_multim_script(child):
                multim_files.append(child)
                try:
                    prog = parse_multim_script(child)
                    if prog.referenced_files:
                        referenced_frames.update(prog.referenced_files)
                except OSError:
                    pass

        for p in sorted(multim_files + vdt_files, key=lambda c: c.name.lower()):
            if p.resolve() not in referenced_frames:
                add_file(p)

    for raw in args:
        p = Path(raw)
        if p.is_dir():
            scan_directory(p)
        elif p.is_file():
            add_file(p)
        else:
            matches = sorted(glob.glob(raw), key=lambda s: s.lower())
            for m in matches:
                mp = Path(m)
                if mp.is_dir():
                    scan_directory(mp)
                else:
                    add_file(mp)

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


def resolve_server_entry(target: Path) -> Optional[tuple[Path, Path]]:
    """Resolve a MultiM server target (dir or .MLM file) into (server_root, entry_mlm).

    Accepts:
      - An .MLM file directly (e.g. OB1/MLM/ACCUEIL.MLM)
      - An MLM/ directory containing ACCUEIL.MLM (or MENU.MLM / DEBUT.MLM)
      - A MultiM root directory (e.g. OB1/) containing MLM/ACCUEIL.MLM
    """
    p = target.expanduser().resolve()
    if p.is_file():
        if p.parent.name.upper() == "MLM":
            return p.parent.parent, p
        return p.parent, p

    if p.is_dir():
        mlm_dir = p
        server_root = p
        for child in p.iterdir():
            if child.is_dir() and child.name.upper() == "MLM":
                mlm_dir = child.resolve()
                server_root = p
                break
        else:
            if p.name.upper() == "MLM":
                server_root = p.parent

        for candidate in ("ACCUEIL.MLM", "DEBUT.MLM", "MENU.MLM"):
            for child in mlm_dir.iterdir():
                if child.is_file() and child.name.upper() == candidate:
                    return server_root, child.resolve()
        # Fallback: first .MLM file in mlm_dir
        mlms = sorted(c for c in mlm_dir.iterdir() if c.is_file() and c.suffix.upper() == ".MLM")
        if mlms:
            return server_root, mlms[0].resolve()
    return None


class VTexMainWindow(QMainWindow):
    """Main window replicating VTEX (MS-DOS) with MultiM animation & local server support."""

    def __init__(
        self,
        files: list[Path],
        start_color: bool = False,
        server_target: Optional[Path] = None,
        open_sysop: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"VTEX {__version__} — Décodeur Vidéotex Minitel 2 & Serveur MultiM")
        self.setAcceptDrops(True)

        self.files: list[Path] = list(files)
        self._program_meta: dict[Path, tuple[bool, int]] = {}
        self.current_index: int = 0 if self.files else -1
        self._current_program: Optional[MultiMProgram] = None

        # Playback state (shared by single-page 1200-baud replay & MultiM animations)
        self._playing: bool = False
        self._play_frame_idx: int = 0
        self._play_byte_pos: int = 0
        self._waiting_between_frames: bool = False
        self._force_1200_baud: bool = False

        # Local MultiM Server state
        self._server: Optional[MultiMInterpreter] = None
        self._server_entry: Optional[Path] = None
        self._server_root: Optional[Path] = None
        self._server_speed: str = "instant"
        self._server_tx_queue = bytearray()
        self._sysop_win: Optional[SysopPanelWindow] = None

        # Core Minitel 2 screen & emulator
        self.vdisp = VDispScreen(use_drcs=True)
        self.emul = EmulM2(self.vdisp)
        self.vdisp.on_ram_change = self._on_ram_change
        self.emul.on_drcs_update = self._on_drcs_update

        # Byte streaming timer (1200 baud = 1 byte / 8ms; 4800 baud = 4 bytes / 8ms)
        self._stream_timer = QTimer(self)
        self._stream_timer.setInterval(BAUD_1200_INTERVAL_MS)
        self._stream_timer.timeout.connect(self._on_stream_tick)

        # Inter-frame pause timer for MultiM multi-page animations
        self._frame_pause_timer = QTimer(self)
        self._frame_pause_timer.setSingleShot(True)
        self._frame_pause_timer.timeout.connect(self._on_frame_pause_done)

        # MultiM server timers (delay & optional baud-limited output)
        self._server_delay_timer = QTimer(self)
        self._server_delay_timer.setSingleShot(True)
        self._server_delay_timer.timeout.connect(self._on_server_delay_done)

        self._server_tx_timer = QTimer(self)
        self._server_tx_timer.setInterval(BAUD_1200_INTERVAL_MS)
        self._server_tx_timer.timeout.connect(self._on_server_tx_tick)

        self._build_ui()
        self._build_menus()

        if start_color:
            self.screen_widget.set_grey_mode(False)
            self._sync_palette_button()

        self.installEventFilter(self)
        self.screen_widget.installEventFilter(self)

        self._refresh_file_list()
        if server_target is not None:
            self.start_server_mode(server_target)
            if open_sysop:
                self.open_sysop_panel()
        elif self.files:
            self.load_page(0, slow=False)
        else:
            self._show_welcome_screen()

        self.resize(1180, 700)
        self.screen_widget.setFocus()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 8)
        root.setSpacing(10)

        # --- Left panel: Character inspector + display controls + branding ---
        left_col = QVBoxLayout()
        left_col.setSpacing(8)

        self.inspector = CharInspectorWidget()
        self.inspector.setFixedWidth(230)
        left_col.addWidget(self.inspector)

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

        brand = QLabel(
            "<b>V T E X</b><br>"
            "<span style='color:#8892a6;font-size:11px'>"
            "(C) 1995 Thierry JAOUEN<br>"
            "Port Python / PySide6 + MultiM"
            "</span>"
        )
        brand.setAlignment(Qt.AlignCenter)
        brand.setStyleSheet(
            "border: 1px solid #323949; border-radius: 6px; padding: 8px; background: #11141a;"
        )
        brand.setFixedWidth(230)
        left_col.addWidget(brand)
        left_col.addStretch()

        root.addLayout(left_col)

        # --- Center: Minitel 40x25 screen + MultiM animation bar ---
        center_col = QVBoxLayout()
        center_col.setSpacing(8)

        self.screen_widget = MinitelScreenWidget(self.emul)
        self.screen_widget.cellClicked.connect(self._on_cell_clicked)
        center_col.addWidget(self.screen_widget, stretch=1)

        # MultiM Animation transport bar (visible when a multi-frame MultiM sequence is loaded)
        self.anim_box = QGroupBox("Animation MultiM (^DESSIN)")
        anim_layout = QVBoxLayout(self.anim_box)
        anim_layout.setSpacing(6)

        top_anim = QHBoxLayout()
        self.lbl_frame = QLabel("Étape 01/01")
        self.lbl_frame.setStyleSheet("font-family: monospace; font-weight: bold; color: #a3be8c;")
        top_anim.addWidget(self.lbl_frame)
        top_anim.addStretch()

        self.combo_speed = QComboBox()
        self.combo_speed.setFocusPolicy(Qt.NoFocus)
        self.combo_speed.addItems([label for _, label, _, _ in SPEED_PRESETS])
        self.combo_speed.setCurrentIndex(DEFAULT_SPEED_INDEX)
        self.combo_speed.currentIndexChanged.connect(self._on_speed_changed)
        top_anim.addWidget(QLabel("Vitesse :"))
        top_anim.addWidget(self.combo_speed)

        self.chk_loop = QCheckBox("Boucle")
        self.chk_loop.setFocusPolicy(Qt.NoFocus)
        top_anim.addWidget(self.chk_loop)

        self.btn_record_anim = QPushButton("⏺ Enregistrer...")
        self.btn_record_anim.setToolTip("Enregistrer l'animation dans un fichier (.gif / .webp / .apng)")
        self.btn_record_anim.setFocusPolicy(Qt.NoFocus)
        self.btn_record_anim.clicked.connect(self.record_animation_dialog)
        top_anim.addWidget(self.btn_record_anim)
        anim_layout.addLayout(top_anim)

        slider_row = QHBoxLayout()
        self.btn_frame_first = QPushButton("⏮")
        self.btn_frame_first.setToolTip("Première étape")
        self.btn_frame_first.setFixedWidth(34)
        self.btn_frame_first.setFocusPolicy(Qt.NoFocus)
        self.btn_frame_first.clicked.connect(lambda: self.seek_frame(0))
        slider_row.addWidget(self.btn_frame_first)

        self.btn_frame_prev = QPushButton("◀")
        self.btn_frame_prev.setToolTip("Étape précédente (Ctrl+Gauche)")
        self.btn_frame_prev.setFixedWidth(34)
        self.btn_frame_prev.setFocusPolicy(Qt.NoFocus)
        self.btn_frame_prev.clicked.connect(self.prev_frame)
        slider_row.addWidget(self.btn_frame_prev)

        self.btn_play_pause = QPushButton("▶ Lecture")
        self.btn_play_pause.setToolTip("Lecture / Pause de l'animation (F2)")
        self.btn_play_pause.setFixedWidth(88)
        self.btn_play_pause.setFocusPolicy(Qt.NoFocus)
        self.btn_play_pause.clicked.connect(self.toggle_animation_playback)
        slider_row.addWidget(self.btn_play_pause)

        self.btn_frame_next = QPushButton("▶")
        self.btn_frame_next.setToolTip("Étape suivante (Ctrl+Droite)")
        self.btn_frame_next.setFixedWidth(34)
        self.btn_frame_next.setFocusPolicy(Qt.NoFocus)
        self.btn_frame_next.clicked.connect(self.next_frame)
        slider_row.addWidget(self.btn_frame_next)

        self.frame_slider = QSlider(Qt.Horizontal)
        self.frame_slider.setFocusPolicy(Qt.NoFocus)
        self.frame_slider.setMinimum(0)
        self.frame_slider.setMaximum(0)
        self.frame_slider.sliderMoved.connect(self.seek_frame)
        slider_row.addWidget(self.frame_slider, stretch=1)

        anim_layout.addLayout(slider_row)
        self.anim_box.setVisible(False)
        center_col.addWidget(self.anim_box)

        # Minitel function keypad (visible in local MultiM Server Mode)
        self.keypad = MinitelKeypadWidget()
        self.keypad.functionKeyPressed.connect(self._on_minitel_key)
        self.keypad.reconnectRequested.connect(self._restart_server_session)
        self.keypad.exitServerRequested.connect(self.stop_server_mode)
        self.keypad.sysopRequested.connect(self.open_sysop_panel)
        self.keypad.speedChanged.connect(self._on_server_speed_changed)
        self.keypad.setVisible(False)
        center_col.addWidget(self.keypad)

        root.addLayout(center_col, stretch=1)

        # --- Right panel: File info + Page list + Navigation + Shortcuts ---
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        info_box = QGroupBox("Page Vidéotex")
        info_box.setFixedWidth(250)
        info_layout = QVBoxLayout(info_box)
        info_layout.setSpacing(4)

        self.lbl_filename = QLabel("(aucun fichier)")
        self.lbl_filename.setStyleSheet(
            "font-family: monospace; font-weight: bold; font-size: 13px; color: #eceff4;"
        )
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
        self.btn_replay.setToolTip("Revoir la page / l'animation (Home)")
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

        list_box = QGroupBox("Pages && Animations")
        list_box.setFixedWidth(250)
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

        btn_dir = QPushButton("Dossier...")
        btn_dir.setFocusPolicy(Qt.NoFocus)
        btn_dir.clicked.connect(self.open_folder_dialog)
        file_btn_row.addWidget(btn_dir)

        btn_png = QPushButton("PNG")
        btn_png.setToolTip("Exporter l'écran en image PNG")
        btn_png.setFocusPolicy(Qt.NoFocus)
        btn_png.clicked.connect(self.export_png_dialog)
        file_btn_row.addWidget(btn_png)
        list_layout.addLayout(file_btn_row)

        right_col.addWidget(list_box, stretch=1)

        help_box = QGroupBox("Raccourcis VTEX")
        help_box.setFixedWidth(250)
        help_layout = QVBoxLayout(help_box)
        help_lbl = QLabel(
            "<pre style='margin:0; font-size:11px; color:#d8dee9;'>"
            "[PgDn / PgUp] Page suiv./préc.\n"
            "[Home]        Revoir\n"
            "[Ctrl+Home]   Revoir 1200 bds\n"
            "[F1]          Couleurs / Gris\n"
            "[F2]          Lecture / Pause\n"
            "[Ctrl+◀ / ▶]  Étape MultiM\n"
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
        act_open = QAction("&Ouvrir des fichiers VDT / MultiM...", self)
        act_open.triggered.connect(self.open_files_dialog)
        file_menu.addAction(act_open)

        act_dir = QAction("Ouvrir un &dossier...", self)
        act_dir.triggered.connect(self.open_folder_dialog)
        file_menu.addAction(act_dir)

        act_srv = QAction("Lancer un &serveur MultiM (.MLM)...", self)
        act_srv.triggered.connect(self.open_server_dialog)
        file_menu.addAction(act_srv)

        file_menu.addSeparator()

        act_export = QAction("&Exporter en PNG...", self)
        act_export.triggered.connect(self.export_png_dialog)
        file_menu.addAction(act_export)

        act_record = QAction("&Enregistrer l'animation (.gif / .webp / .apng)...", self)
        act_record.triggered.connect(self.record_animation_dialog)
        file_menu.addAction(act_record)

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

        view_menu.addSeparator()

        act_sysop = QAction("Panneau &Sysop (F12)...", self)
        act_sysop.triggered.connect(self.open_sysop_panel)
        view_menu.addAction(act_sysop)

        page_menu = menu_bar.addMenu("&Page")
        act_next = QAction("Page &suivante (PgDn)", self)
        act_next.triggered.connect(self.next_page)
        page_menu.addAction(act_next)

        act_prev = QAction("Page &précédente (PgUp)", self)
        act_prev.triggered.connect(self.prev_page)
        page_menu.addAction(act_prev)

        page_menu.addSeparator()

        act_play = QAction("Lecture / Pause &animation (F2)", self)
        act_play.triggered.connect(self.toggle_animation_playback)
        page_menu.addAction(act_play)

        act_replay = QAction("&Revoir (Home)", self)
        act_replay.triggered.connect(lambda: self.replay_page(slow=False))
        page_menu.addAction(act_replay)

        act_slow = QAction("Revoir à &1200 bauds (Ctrl+Home)", self)
        act_slow.triggered.connect(lambda: self.replay_page(slow=True))
        page_menu.addAction(act_slow)

    # --- Emulator callbacks & UI refresh ---

    def _on_ram_change(self, x: int, y: int, lg: int, ht: int) -> None:
        self.screen_widget.mark_dirty()

    def _on_drcs_update(self) -> None:
        self.screen_widget.mark_dirty()

    def _refresh_inspector(self) -> None:
        self.inspector.update_from_emul(self.emul, grey_mode=self.screen_widget.grey_mode)

    def _refresh_file_list(self) -> None:
        self.page_list.clear()
        self._program_meta.clear()
        for path in self.files:
            label = path.name
            if is_multim_script(path):
                try:
                    prog = parse_multim_script(path)
                    self._program_meta[path] = (prog.is_sequence, len(prog.frames))
                    if prog.is_sequence and len(prog.frames) > 1:
                        label = f"▶ {path.name} ({len(prog.frames)} p.)"
                    else:
                        label = f"◇ {path.name}"
                except OSError:
                    pass
            item = QListWidgetItem(label)
            item.setToolTip(str(path))
            self.page_list.addItem(item)

        has_files = bool(self.files)
        self.btn_prev.setEnabled(has_files)
        self.btn_next.setEnabled(has_files)
        self.btn_replay.setEnabled(has_files)
        self.btn_slow.setEnabled(has_files)

    def _update_file_info(self) -> None:
        prog = self._current_program
        if prog is not None and 0 <= self.current_index < len(self.files):
            length = prog.total_bytes
            tenths = length // 12
            if prog.is_sequence and len(prog.frames) > 1:
                self.lbl_filename.setText(f"▶ {prog.title} ({len(prog.frames)} pages)")
            else:
                self.lbl_filename.setText(prog.title)
            self.lbl_filename.setToolTip(str(prog.path))
            self.lbl_filesize.setText(
                f"{length} octets ({tenths // 10}.{tenths % 10} s)"
            )
            self.lbl_counter.setText(
                f"{self.current_index + 1:04d}/{len(self.files):04d}"
            )
            self.page_list.setCurrentRow(self.current_index)
        else:
            self.lbl_filename.setText("(aucun fichier)")
            self.lbl_filesize.setText("0 octets (0.0 s)")
            self.lbl_counter.setText("0000/0000")

    def _update_anim_controls(self) -> None:
        prog = self._current_program
        is_seq = prog is not None and len(prog.frames) > 1
        self.anim_box.setVisible(is_seq)
        if not is_seq or prog is None:
            return

        total = len(prog.frames)
        idx = max(0, min(total - 1, self._play_frame_idx))
        frame = prog.frames[idx]
        self.lbl_frame.setText(f"Étape {idx + 1:02d}/{total:02d} — {frame.label}")
        self.frame_slider.blockSignals(True)
        self.frame_slider.setMaximum(total - 1)
        self.frame_slider.setValue(idx)
        self.frame_slider.blockSignals(False)
        self.btn_play_pause.setText("⏸ Pause" if self._playing else "▶ Lecture")

    def _show_welcome_screen(self) -> None:
        self._stop_playback()
        self._current_program = None
        self.emul.reset_full()
        msg = (
            b"\x1fDC\x1bG\x1bO  VTEX Minitel 2"
            b"\x1fGC\x1bF\x1bL  Glissez des fichiers .VDT / MultiM"
            b"\x1fIC\x1bF  ou utilisez Fichier -> Ouvrir."
            b"\x1fLC\x1bC  Supporte ^DESSIN (animations),"
            b"\x1fMC\x1bC  .DES, DRCS et clavier Minitel !"
            b"\x1fPA"
        )
        self.emul.emul_bytes(msg)
        self._update_file_info()
        self._update_anim_controls()
        self.screen_widget.mark_dirty()
        self._refresh_inspector()

    # --- Playback & MultiM Animation Engine ---

    def _stop_playback(self) -> None:
        self._stream_timer.stop()
        self._frame_pause_timer.stop()
        self._playing = False
        self._waiting_between_frames = False
        self._force_1200_baud = False
        self._update_anim_controls()

    def _finish_single_page_slow_immediately(self) -> None:
        prog = self._current_program
        if not self._playing or prog is None:
            return
        self._stream_timer.stop()
        self._frame_pause_timer.stop()
        self._playing = False
        self._waiting_between_frames = False
        self._force_1200_baud = False

        if prog.frames:
            fr = prog.frames[self._play_frame_idx]
            if self._play_byte_pos < len(fr.data):
                self.emul.emul_bytes(fr.data[self._play_byte_pos :])
                self._play_byte_pos = len(fr.data)
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        self._update_anim_controls()
        self.statusBar().showMessage(f"Affiché : {prog.title}")

    def _current_speed_preset(self) -> tuple[str, str, int, int]:
        idx = self.combo_speed.currentIndex()
        if 0 <= idx < len(SPEED_PRESETS):
            return SPEED_PRESETS[idx]
        return SPEED_PRESETS[DEFAULT_SPEED_INDEX]

    def _on_speed_changed(self, _index: int) -> None:
        if not self._force_1200_baud:
            _, _, interval_ms, _ = self._current_speed_preset()
            self._stream_timer.setInterval(interval_ms)

    def _bytes_per_tick(self) -> int:
        if self._force_1200_baud:
            return 1
        return self._current_speed_preset()[3]

    def _start_playback(self, from_frame: int = 0, force_1200: bool = False) -> None:
        prog = self._current_program
        if prog is None or not prog.frames:
            return
        self._stream_timer.stop()
        self._frame_pause_timer.stop()
        self._force_1200_baud = force_1200
        self._waiting_between_frames = False

        if force_1200:
            self._stream_timer.setInterval(BAUD_1200_INTERVAL_MS)
        else:
            self._stream_timer.setInterval(self._current_speed_preset()[2])

        # Reconstruct exact accumulated emulator state up to `from_frame - 1`
        self.emul.reset_full()
        for i in range(from_frame):
            self.emul.emul_bytes(prog.frames[i].data)

        self._play_frame_idx = from_frame
        self._play_byte_pos = 0
        self._playing = True
        self._update_anim_controls()
        self._stream_timer.start()

    def _advance_to_next_frame_or_finish(self) -> None:
        prog = self._current_program
        if prog is None or not self._playing:
            return
        cur_frame = prog.frames[self._play_frame_idx]
        next_idx = self._play_frame_idx + 1

        if next_idx >= len(prog.frames):
            if self.chk_loop.isChecked() and len(prog.frames) > 1:
                self._waiting_between_frames = True
                self._stream_timer.stop()
                self._frame_pause_timer.start(1500)
                self.statusBar().showMessage(
                    f"Fin de {prog.title} — redémarrage en boucle..."
                )
            else:
                self._stop_playback()
                self.statusBar().showMessage(
                    f"Terminé : {prog.title} ({len(prog.frames)} étape(s))"
                )
            return

        next_frame = prog.frames[next_idx]
        # Compute inter-frame pause:
        # - Explicit ^DELAY takes priority
        # - If next frame clears the screen (0x0C), pause long enough to read current screen
        # - Otherwise (incremental overlay or empty frame), short fluid transition
        if cur_frame.delay_ms > 0:
            delay_ms = cur_frame.delay_ms
        elif not cur_frame.data:
            delay_ms = 60
        elif next_frame.clears_screen:
            delay_ms = 1400 if self._bytes_per_tick() == 0 else 1100
        else:
            delay_ms = 450 if self._bytes_per_tick() == 0 else 180

        self._waiting_between_frames = True
        self._stream_timer.stop()
        self._frame_pause_timer.start(delay_ms)

    def _on_frame_pause_done(self) -> None:
        prog = self._current_program
        if not self._playing or prog is None:
            return
        self._waiting_between_frames = False
        next_idx = self._play_frame_idx + 1
        if next_idx >= len(prog.frames):
            if self.chk_loop.isChecked():
                self._start_playback(from_frame=0, force_1200=self._force_1200_baud)
            else:
                self._stop_playback()
            return

        self._play_frame_idx = next_idx
        self._play_byte_pos = 0
        self._update_anim_controls()
        self._stream_timer.start()

    def _on_stream_tick(self) -> None:
        prog = self._current_program
        if not self._playing or prog is None or not prog.frames:
            self._stop_playback()
            return

        fr = prog.frames[self._play_frame_idx]
        data = fr.data
        bpt = self._bytes_per_tick()

        if bpt == 0:
            # Slideshow instant frame rendering
            if self._play_byte_pos < len(data):
                self.emul.emul_bytes(data[self._play_byte_pos :])
                self._play_byte_pos = len(data)
        else:
            end = min(len(data), self._play_byte_pos + bpt)
            if end > self._play_byte_pos:
                self.emul.emul_bytes(data[self._play_byte_pos : end])
                self._play_byte_pos = end

        self.screen_widget.mark_dirty()
        self._refresh_inspector()

        if len(prog.frames) > 1:
            self.statusBar().showMessage(
                f"Animation {prog.title} : étape {self._play_frame_idx + 1}/{len(prog.frames)} "
                f"({fr.label}) — {self._play_byte_pos}/{len(data)} octets"
            )
        else:
            pct = int(100 * self._play_byte_pos / max(1, len(data)))
            self.statusBar().showMessage(
                f"Lecture 1200 bauds : {self._play_byte_pos}/{len(data)} octets ({pct}%) — Appuyez sur une touche pour accélérer"
            )

        if self._play_byte_pos >= len(data):
            self._advance_to_next_frame_or_finish()

    def seek_frame(self, frame_idx: int) -> None:
        """Jump directly to frame `frame_idx` (replaying 0..frame_idx instantaneously)."""
        prog = self._current_program
        if prog is None or not prog.frames:
            return
        self._stop_playback()
        idx = max(0, min(len(prog.frames) - 1, frame_idx))
        self.emul.reset_full()
        for i in range(idx + 1):
            self.emul.emul_bytes(prog.frames[i].data)
        self._play_frame_idx = idx
        self._play_byte_pos = len(prog.frames[idx].data)
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        self._update_anim_controls()
        self.statusBar().showMessage(
            f"{prog.title} — Étape {idx + 1}/{len(prog.frames)} ({prog.frames[idx].label})"
        )

    def next_frame(self) -> None:
        prog = self._current_program
        if prog is None or len(prog.frames) <= 1:
            return
        nxt = (self._play_frame_idx + 1) % len(prog.frames)
        self.seek_frame(nxt)

    def prev_frame(self) -> None:
        prog = self._current_program
        if prog is None or len(prog.frames) <= 1:
            return
        prv = (self._play_frame_idx - 1) % len(prog.frames)
        self.seek_frame(prv)

    def toggle_animation_playback(self) -> None:
        prog = self._current_program
        if prog is None or len(prog.frames) <= 1:
            return
        if self._playing:
            self._stop_playback()
            self.statusBar().showMessage(
                f"Pause : {prog.title} — Étape {self._play_frame_idx + 1}/{len(prog.frames)}"
            )
        else:
            # Resume from next frame if current frame finished, or restart from 0 if at end
            if self._play_frame_idx >= len(prog.frames) - 1 and self._play_byte_pos >= len(
                prog.frames[-1].data
            ):
                self._start_playback(from_frame=0, force_1200=False)
            elif self._play_byte_pos >= len(prog.frames[self._play_frame_idx].data):
                self._start_playback(
                    from_frame=self._play_frame_idx + 1, force_1200=False
                )
            else:
                self._playing = True
                self._update_anim_controls()
                self._stream_timer.start()

    # --- Local MultiM Server Mode ---

    def _is_server_active(self) -> bool:
        return self._server is not None

    def open_server_dialog(self) -> None:
        start_dir = str(self._server_root) if self._server_root else os.getcwd()
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Choisir le programme d'entrée MultiM (ex. ACCUEIL.MLM)",
            start_dir,
            "Scripts MultiM (*.mlm *.MLM);;Tous les fichiers (*)",
        )
        if path_str:
            self.start_server_mode(Path(path_str))

    def start_server_mode(self, target: Path) -> None:
        resolved = resolve_server_entry(target)
        if resolved is None:
            QMessageBox.warning(
                self,
                "Serveur MultiM introuvable",
                f"Impossible de trouver un programme .MLM dans :\n{target}",
            )
            return

        server_root, entry_mlm = resolved
        self._stop_playback()
        self._server_delay_timer.stop()
        self._server_tx_timer.stop()
        self._server_tx_queue.clear()

        self._server_root = server_root
        self._server_entry = entry_mlm
        self._current_program = None

        self.anim_box.setVisible(False)
        self.keypad.setVisible(True)
        self.emul.reset_full()

        self._server = MultiMInterpreter(
            server_root=server_root,
            on_vdt_output=self._on_server_vdt_output,
            on_status=self._on_server_status,
            on_delay=self._on_server_delay,
            on_stopped=self._on_server_stopped,
            get_cursor=self._get_emul_cursor_after_flush,
        )
        self.lbl_filename.setText(f"Serveur : {entry_mlm.name}")
        self.lbl_filesize.setText(f"Racine : {server_root.name}/")
        self.lbl_counter.setText("SERVEUR LOCAL")
        self._server.start(entry_mlm)
        if self._sysop_win is not None:
            self._sysop_win.set_user_manager(self._server.users)
            self._sync_sysop_window()
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        self.screen_widget.setFocus()

    def _restart_server_session(self) -> None:
        if self._server_entry is not None:
            self.start_server_mode(self._server_entry)

    def stop_server_mode(self) -> None:
        self._server_delay_timer.stop()
        self._server_tx_timer.stop()
        self._server_tx_queue.clear()
        if self._sysop_win is not None:
            self._sysop_win.close()
            self._sysop_win = None
        if self._server is not None:
            self._server.users.release_user()
            self._server = None
        self.keypad.setVisible(False)
        if self.files:
            self.load_page(max(0, self.current_index), slow=False)
        else:
            self._show_welcome_screen()

    def open_sysop_panel(self) -> None:
        if self._server is None:
            QMessageBox.information(
                self,
                "Mode serveur requis",
                "Le panneau Sysop est disponible lorsque le serveur MultiM local est actif.",
            )
            return
        if self._sysop_win is None:
            self._sysop_win = SysopPanelWindow(self._server.users, parent=self)
            self._sysop_win.sendLine0Requested.connect(self.send_sysop_line0)
            self._sysop_win.clearLine0Requested.connect(self.clear_sysop_line0)
        else:
            self._sysop_win.set_user_manager(self._server.users)
        self._sync_sysop_window()
        self._sysop_win.show()
        self._sysop_win.raise_()
        self._sysop_win.activateWindow()

    def _sync_sysop_window(self) -> None:
        if self._sysop_win is None or self._server is None:
            return
        user_name = self._server.vars.get("NOM", "")
        prog_name = self._server.prog.path.name if self._server.prog else ""
        self._sysop_win.set_session_context(user_name, prog_name)

    def send_sysop_line0(self, text: str, style_prefix: bytes = b"\x1bG") -> None:
        """Write a live Sysop message on line 0 without disturbing the user's cursor/input."""
        self._flush_server_tx()
        was_situ = self.emul.situ.copy()
        was_saved = self.emul.saved
        was_save = self.emul.save.copy()

        # Trim to fit before Minitel's col 36..38 status indicator ('  C')
        max_chars = 34 if style_prefix.endswith(b" ") else 35
        payload = (
            b"\x1f@A\x18"
            + style_prefix
            + text_to_vdt_bytes(text[:max_chars])
        )
        self.emul.emul_bytes(payload)

        # Restore exact cursor state so active ^INPUT / ^EDIT / ^LISTE is untouched
        self.emul.situ = was_situ
        self.emul.saved = was_saved
        self.emul.save = was_save
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        self.statusBar().showMessage(f"[Sysop -> Ligne 0] {text[:max_chars]}")

    def clear_sysop_line0(self) -> None:
        """Clear line 0 without disturbing the user's cursor/input."""
        self._flush_server_tx()
        was_situ = self.emul.situ.copy()
        was_saved = self.emul.saved
        was_save = self.emul.save.copy()
        self.emul.emul_bytes(b"\x1f@A\x18")
        self.emul.situ = was_situ
        self.emul.saved = was_saved
        self.emul.save = was_save
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        self.statusBar().showMessage("[Sysop] Ligne 0 effacée.")

    def _on_server_speed_changed(self, speed: str) -> None:
        self._server_speed = speed
        if speed == "instant":
            self._flush_server_tx()

    def _flush_server_tx(self) -> None:
        self._server_tx_timer.stop()
        if self._server_tx_queue:
            self.emul.emul_bytes(bytes(self._server_tx_queue))
            self._server_tx_queue.clear()
            self.screen_widget.mark_dirty()
            self._refresh_inspector()

    def _get_emul_cursor_after_flush(self) -> tuple[int, int]:
        # Ensure cursor coordinates reflect all emitted bytes before ^INPUT grabs them
        if self._server_tx_queue:
            self._flush_server_tx()
        return self.emul.situ.x, self.emul.situ.y

    def _on_server_vdt_output(self, data: bytes) -> None:
        if self._server_speed == "instant":
            self.emul.emul_bytes(data)
            self.screen_widget.mark_dirty()
            self._refresh_inspector()
        else:
            self._server_tx_queue.extend(data)
            if not self._server_tx_timer.isActive():
                self._server_tx_timer.start()

    def _on_server_tx_tick(self) -> None:
        if not self._server_tx_queue:
            self._server_tx_timer.stop()
            return
        take = 4 if self._server_speed == "4800" else 1
        chunk = bytes(self._server_tx_queue[:take])
        del self._server_tx_queue[:take]
        self.emul.emul_bytes(chunk)
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        if not self._server_tx_queue:
            self._server_tx_timer.stop()

    def _on_server_status(self, msg: str) -> None:
        user_name = self._server.vars.get("NOM", "") if self._server else ""
        self.keypad.set_session_info(msg, user_name)
        self._sync_sysop_window()
        self.statusBar().showMessage(f"[MultiM] {msg}")

    def _on_server_delay(self, ms: int) -> None:
        self._server_delay_timer.start(max(10, ms))

    def _on_server_delay_done(self) -> None:
        if self._server is not None:
            self._server.on_delay_done()
            self.screen_widget.mark_dirty()
            self._refresh_inspector()

    def _on_server_stopped(self, reason: str) -> None:
        self._flush_server_tx()
        self.keypad.set_session_info(f"{reason} (cliquez Relancer)", "")
        self.statusBar().showMessage(f"[MultiM] {reason}")

    def _on_minitel_key(self, code: str) -> None:
        if self._server is None:
            return
        self._flush_server_tx()
        self._server.feed_function_key(code)
        self.screen_widget.mark_dirty()
        self._refresh_inspector()
        self.screen_widget.setFocus()

    # --- Page Loading ---

    def load_page(self, index: int, slow: bool = False) -> None:
        if not self.files:
            return
        if self._server is not None:
            self._server_delay_timer.stop()
            self._server_tx_timer.stop()
            self._server_tx_queue.clear()
            self._server.users.release_user()
            self._server = None
            self.keypad.setVisible(False)
            self._sync_sysop_window()
        self._stop_playback()
        self.current_index = index % len(self.files)
        path = self.files[self.current_index]

        self.emul.reset_full()
        try:
            prog = load_program(path)
        except OSError as exc:
            self._current_program = None
            self.emul.emul_bytes(b"\x1fDE!!! Je trouve plus la page !!!")
            self.statusBar().showMessage(f"Erreur lecture {path}: {exc}")
            self._update_file_info()
            self._update_anim_controls()
            self.screen_widget.mark_dirty()
            self._refresh_inspector()
            return

        self._current_program = prog
        self._play_frame_idx = 0
        self._play_byte_pos = 0
        self.chk_loop.setChecked(prog.loop)
        self._update_file_info()
        self._update_anim_controls()

        if prog.is_sequence and len(prog.frames) > 1:
            # MultiM multi-page animation: start playing automatically!
            self._start_playback(from_frame=0, force_1200=slow)
        elif slow and prog.frames and prog.frames[0].data:
            self._start_playback(from_frame=0, force_1200=True)
        else:
            for fr in prog.frames:
                self.emul.emul_bytes(fr.data)
            if prog.frames:
                self._play_byte_pos = len(prog.frames[-1].data)
            self.statusBar().showMessage(f"Affiché : {prog.title}")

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

    # --- UI Interactions ---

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
            "Ouvrir des fichiers Vidéotex ou scripts MultiM",
            start_dir,
            "Tous les fichiers (*);;Pages Vidéotex & MultiM (*.vdt *.VDT *.pag *.PAG *.vtx *.VTX *.des *.DES *.mlm *.MLM)",
        )
        if paths:
            self.files = [Path(p).resolve() for p in paths]
            self._refresh_file_list()
            self.load_page(0, slow=False)

    def open_folder_dialog(self) -> None:
        start_dir = str(self.files[0].parent) if self.files else os.getcwd()
        folder = QFileDialog.getExistingDirectory(
            self, "Ouvrir un dossier de pages Vidéotex / MultiM", start_dir
        )
        if folder:
            found = collect_paths([folder])
            if not found:
                QMessageBox.information(
                    self,
                    "Aucun fichier Vidéotex",
                    f"Aucun fichier .VDT / MultiM trouvé dans :\n{folder}",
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

    def record_animation_dialog(self) -> None:
        prog = self._current_program
        if prog is None:
            QMessageBox.information(
                self, "Aucune page", "Chargez une page Vidéotex ou une animation MultiM d'abord."
            )
            return

        default_name = f"{prog.path.stem}.gif"
        filters = [
            "Animation GIF (*.gif)",
            "Animation WebP sans perte (*.webp)",
            "Animation PNG (*.apng)",
        ]
        if ffmpeg_available():
            filters.append("Vidéo MP4 (*.mp4)")
            filters.append("Vidéo WebM (*.webm)")

        out_path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Enregistrer le rendu de l'animation",
            default_name,
            ";;".join(filters),
        )
        if not out_path:
            return

        # Append extension matching selected filter if user omitted it
        p = Path(out_path)
        if not p.suffix:
            for ext in (".gif", ".webp", ".apng", ".mp4", ".webm"):
                if ext in selected_filter:
                    p = p.with_suffix(ext)
                    break

        if len(prog.frames) > 1:
            speed = self._current_speed_preset()[0]
            loop = self.chk_loop.isChecked()
        else:
            speed = "1200"
            loop = True

        opts = RecordOptions(
            speed=speed,
            grey_mode=self.screen_widget.grey_mode,
            scale=2,
            fps=20,
            blink_enabled=self.screen_widget.blink_enabled,
            reveal_masked=self.screen_widget.reveal_masked,
            loop=loop,
        )

        progress = QProgressDialog(
            f"Enregistrement de {prog.title} ({speed})...",
            "Annuler",
            0,
            max(1, prog.total_bytes),
            self,
        )
        progress.setWindowTitle("Enregistrement de l'animation")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(150)

        def on_progress(done: int, total: int) -> bool:
            progress.setValue(min(done, total))
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            res = record_program(prog, p, opts=opts, progress_cb=on_progress)
            progress.setValue(progress.maximum())
        except InterruptedError:
            self.statusBar().showMessage("Enregistrement annulé.")
            return
        except Exception as exc:
            progress.close()
            QMessageBox.warning(
                self,
                "Erreur d'enregistrement",
                f"Impossible d'enregistrer l'animation :\n{exc}",
            )
            return
        finally:
            progress.close()

        kb = res.file_size / 1024.0
        secs = res.duration_ms / 1000.0
        self.statusBar().showMessage(
            f"Animation enregistrée : {res.output_path.name} "
            f"({res.frame_count} images, {secs:.1f} s, {kb:.1f} Ko)"
        )

    # --- Drag & Drop ---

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

    # --- Keyboard handling (faithful to VTEX.PAS + MultiM controls) ---

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.KeyPress and isinstance(event, QKeyEvent):
            if self._handle_vtex_key(event):
                return True
        return super().eventFilter(obj, event)

    def _handle_vtex_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        mods = event.modifiers()

        if key in (Qt.Key_Shift, Qt.Key_Control, Qt.Key_Alt, Qt.Key_Meta):
            return False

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

        # Sysop control panel toggle: F12
        if key == Qt.Key_F12:
            self.open_sysop_panel()
            return True

        # --- Local MultiM Server Mode Keyboard Handling ---
        if self._server is not None:
            if self._server.wait_mode == WaitMode.STOPPED:
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    self._restart_server_session()
                    return True
                return False

            fn_key_map = {
                Qt.Key_Return: "ENV",
                Qt.Key_Enter: "ENV",
                Qt.Key_F3: "SOM",
                Qt.Key_F4: "SUI",
                Qt.Key_PageDown: "SUI",
                Qt.Key_F5: "RET",
                Qt.Key_PageUp: "RET",
                Qt.Key_F6: "REP",
                Qt.Key_F7: "GUI",
                Qt.Key_F8: "ANN",
                Qt.Key_Escape: "ANN",
                Qt.Key_Backspace: "COR",
                Qt.Key_F9: "CON",
            }
            if key in fn_key_map:
                self._on_minitel_key(fn_key_map[key])
                return True
            if self._server.wait_mode == WaitMode.EDIT:
                if key == Qt.Key_Down:
                    self._on_minitel_key("SUI")
                    return True
                if key == Qt.Key_Up:
                    self._on_minitel_key("RET")
                    return True
            if mods & (Qt.ControlModifier | Qt.AltModifier):
                return False
            text = event.text()
            if len(text) == 1 and ord(text) >= 32:
                self._flush_server_tx()
                self._server.feed_char(text)
                self.screen_widget.mark_dirty()
                self._refresh_inspector()
                return True
            return False

        # MultiM animation play/pause: F2
        if key == Qt.Key_F2:
            self.toggle_animation_playback()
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

        # MultiM frame stepping: Ctrl+Left / Ctrl+Right
        if (mods & Qt.ControlModifier) and key == Qt.Key_Right:
            self.next_frame()
            return True
        if (mods & Qt.ControlModifier) and key == Qt.Key_Left:
            self.prev_frame()
            return True

        # During single-page 1200-baud replay, any other key finishes immediately (VTEX.PAS)
        if self._playing and (
            self._current_program is None or len(self._current_program.frames) <= 1
        ):
            self._finish_single_page_slow_immediately()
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
        description="VTEX — Décodeur et afficheur de pages Vidéotex Minitel 2 & animations MultiM (PySide6)",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Fichiers Vidéotex (.VDT, .PAG), scripts MultiM (^DESSIN, .DES, .MLM) ou dossiers",
    )
    parser.add_argument(
        "--server",
        metavar="PATH",
        help="Démarrer un serveur MultiM local (dossier OB1, dossier MLM ou fichier ACCUEIL.MLM)",
    )
    parser.add_argument(
        "--sysop",
        action="store_true",
        help="Ouvrir automatiquement le panneau Sysop au démarrage du serveur MultiM",
    )
    parser.add_argument(
        "--color",
        action="store_true",
        help="Démarrer en mode Couleurs VGA au lieu du mode Gris Minitel",
    )
    parser.add_argument(
        "--export-png",
        metavar="OUTPUT.PNG",
        help="Exporter la première page/animation en PNG sans ouvrir de fenêtre",
    )
    parser.add_argument(
        "--record",
        metavar="OUTPUT.GIF",
        help="Enregistrer le rendu de l'animation dans un seul fichier (.gif, .webp, .apng, .mp4, .webm)",
    )
    parser.add_argument(
        "--speed",
        default=None,
        help="Vitesse pour --record : débit en bauds (ex. 300, 600, 1200, 4800) ou 'slideshow' (défaut: 4800 MultiM / 1200 VDT)",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=20,
        help="Images par seconde pour --record (défaut: 20)",
    )
    parser.add_argument(
        "--no-loop",
        action="store_true",
        help="Ne pas boucler l'animation enregistrée (--record)",
    )
    parser.add_argument(
        "--frame",
        type=int,
        default=None,
        help="Pour une animation MultiM avec --export-png, rendre jusqu'à l'étape N (1..total)",
    )
    parser.add_argument(
        "--scale",
        type=int,
        default=2,
        help="Facteur d'échelle pour --export-png / --record (défaut: 2 => 640x500)",
    )
    parsed = parser.parse_args(argv)

    files = collect_paths(parsed.files) if parsed.files else find_default_images()

    if parsed.record:
        if not files:
            print("Erreur : aucun fichier Vidéotex ou MultiM à enregistrer.", file=sys.stderr)
            return 1
        prog = load_program(files[0])
        speed = parsed.speed or ("4800" if len(prog.frames) > 1 else "1200")
        opts = RecordOptions(
            speed=speed,
            grey_mode=not parsed.color,
            scale=max(1, parsed.scale),
            fps=max(5, parsed.fps),
            blink_enabled=True,
            loop=not parsed.no_loop,
        )
        try:
            res = record_program(prog, parsed.record, opts=opts)
        except Exception as exc:
            print(f"Erreur lors de l'enregistrement : {exc}", file=sys.stderr)
            return 1
        print(
            f"Enregistré : {res.output_path} "
            f"({res.frame_count} images, {res.duration_ms / 1000.0:.1f} s, "
            f"{res.file_size / 1024.0:.1f} Ko)"
        )
        return 0

    if parsed.export_png:
        if not files:
            print("Erreur : aucun fichier Vidéotex à exporter.", file=sys.stderr)
            return 1
        app = QApplication.instance() or QApplication(sys.argv[:1])
        vdisp = VDispScreen(use_drcs=True)
        emul = EmulM2(vdisp)
        emul.reset_full()
        prog = load_program(files[0])
        limit = (
            max(1, min(len(prog.frames), parsed.frame))
            if parsed.frame is not None
            else len(prog.frames)
        )
        for fr in prog.frames[:limit]:
            emul.emul_bytes(fr.data)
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

    server_target = Path(parsed.server) if parsed.server else None
    # Also auto-enter Server Mode if user directly passed an interactive .MLM file (e.g. ACCUEIL.MLM)
    if (
        server_target is None
        and len(parsed.files) == 1
        and Path(parsed.files[0]).is_file()
        and Path(parsed.files[0]).suffix.lower() == ".mlm"
    ):
        server_target = Path(parsed.files[0])

    win = VTexMainWindow(
        files=files,
        start_color=parsed.color,
        server_target=server_target,
        open_sysop=parsed.sysop,
    )
    win.show()
    return app.exec()
