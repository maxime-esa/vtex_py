# VTEX (Python / PySide6)

*[Version française](README.md)*

A Linux-ready Python and PySide6 port of **VTEX**, the classic MS-DOS Minitel 2 Videotex (`.VDT`, `.PAG`, etc.) page decoder, viewer, and interactive terminal emulator originally written in Turbo Pascal by **Thierry Jaouen**.

## Example

Here is a vintage recording (probably from 1990) of a live chat session on a Minitel server!

![Vintage Minitel chat recording (c. 1990)](assets/example.webp)

## Features

- **Faithful Minitel 2 Videotex emulation**:
  - 40×25 screen (line 0 status bar with the classic inverted `C` indicator + 24 display rows).
  - Complete **G0** alphanumeric, **G1** joint/disjoint semi-graphic mosaic, and **G2** accented/symbol character sets using the exact 8×10 bitmap matrices from VTEX.
  - Full **DRCS** (`G'0` and `G'1`) downloadable custom character set support.
  - Double-width, double-height, and double-size characters (with authentic two-row complement attribute handling).
  - Serial/latent attributes & delimiters (background color, underline/disjoint, masking), inverse video, blinking text, and full-screen masking (`ESC # SP X` / `ESC # SP _`).
  - Support for `REP`, `CAN`, `PRO1`–`PRO3`, `ISO 2022`, and `ISO 6429` (`CSI`) control sequences.
- **Authentic Palettes**: Instant toggle (`F1`) between Minitel luminance-ordered **Greyscale** and **VGA Color** palettes matching `VIDEO60`'s original 6-bit DAC tables.
- **1200-Baud Playback**: Replay pages instantaneously (`Home`) or at authentic **1200 baud** (`Ctrl+Home`, pressing any key completes rendering immediately).
- **Minitel Character Inspector**: Inspect any cell via arrow keys or mouse click — displays line/column and US addressing codes (`L:yy C:xx [XY]`), character set & hex code (`G0`, `G1`, `G2`, `G'0`, `G'1`, `VIDE`, `COMPLEM.`), enlarged 8×10 pixel bitmap preview, and all Videotex attributes.
- **Interactive Minitel Keyboard**: Type directly into the Minitel screen (`Esc`, `Ctrl+L` to clear, printable ASCII, etc.).
- **MultiM Multi-Page Animations & Scripts**:
  - Parses **MultiM v2.26** sequence files (such as extensionless `^DESSIN` / `^DESSINB` scripts referencing `.001`..`.NNN` Videotex page sequences) as well as `.DES` / `.MLM` MultiM drawing scripts (`^LOCATE`, `^LIGNE`, `^FF`, `^GRAPH`, `^TEXTE`, `^*`, `^$`, `^REP`, `^AFFICHE`, `^DELAY`, `^PAUSE`, and numeric command IDs).
  - Automatic animated playback with speed selection (`300 bauds (¼×)`, `600 bauds (½×)`, `1200 bauds`, `4800 bauds`, or instant slideshow), frame slider, Play/Pause (`F2`), frame stepping (`Ctrl+Left` / `Ctrl+Right`), and loop toggle.
- **Local MultiM v2.26 Server & Full Minitel Keypad**:
  - Complete **MultiM `.MLM`** script interpreter (variables, `A`/`X` registers, `^DEFCHAMPS`/`^EDIT`/`^LISTE` forms & readers, `^GOTO`/`^GOSUB`/`^CLE`/`^DO`..`^ENDDO`, conditionals, 475-byte `.USR` user database `^USER`, `.MSS`/`.MSG` mailboxes, and `.TXT` boards).
  - Built-in Minitel function keypad (`SOMMAIRE`, `ANNULATION`, `RETOUR`, `RÉPÉTITION`, `GUIDE`, `CORRECTION`, `SUITE`, `ENVOI`, `CONNEXION/FIN`) usable via mouse or keyboard shortcuts, with selectable output baud rate (`Instant`, `4800 baud`, `1200 baud`).
  - **Sysop Control Panel (`⚙ Sysop` / `F12` / `--sysop`)**: searchable table of all registered `.USR` users with password viewing, connection statistics, mailbox message counts, live Sysop line-0 message broadcasting without disrupting active input, and double-click on any user to open their management window (read/delete `.MSS` mailbox messages, send a new message with `.MSG` unread notification, change password, or delete the account).
- **Single-File Animation Recording**: Record the progressive rendering of any MultiM animation (or single `.VDT` page at any baud rate) into a single lossless **Animated GIF (`.gif`)**, **Animated WebP (`.webp`)**, **APNG (`.apng`)**, or **MP4 / WebM** video (when `ffmpeg` is installed) — from both the GUI (`⏺ Enregistrer...` / `Fichier -> Enregistrer l'animation`) and the CLI (`--record`, `--speed`).
- **Desktop & CLI Ergonomics**: File/folder picker, drag-and-drop, clickable page list, and crisp PNG screenshot export (both GUI and headless CLI, with `--frame N` for MultiM animations).

## Requirements

- Python 3.10+
- [PySide6](https://pypi.org/project/PySide6/) (`>= 6.5`)
- [Pillow](https://pypi.org/project/Pillow/) (`>= 10.0`, for recording `.gif`, `.webp`, `.apng` animations)
- Optional: `ffmpeg` on `PATH` for `.mp4` / `.webm` video recording

```bash
pip install -r requirements.txt
```

## Usage

```bash
# Launch the GUI (open files via Fichier -> Ouvrir or drag-and-drop)
./vtex.py

# Open a MultiM multi-page animation script or a folder containing .VDT & MultiM files
./vtex.py path/to/GEN --color
./vtex.py path/to/vdt_folder/

# Launch a local MultiM server (server root, MLM folder, or ACCUEIL.MLM)
./vtex.py --server path/to/OB1 --color --sysop
./vtex.py path/to/OB1/MLM/ACCUEIL.MLM --color

# Headless PNG export (default scale 2 => 640x500; use --frame N for MultiM sequences)
./vtex.py path/to/page.vdt --color --export-png page.png --scale 2
./vtex.py path/to/GEN --frame 7 --color --export-png gen_step7.png

# Record a MultiM animation or VDT reveal into a single animated file (.gif, .webp, .apng, .mp4, .webm)
./vtex.py path/to/GEN --color --record gen.gif
./vtex.py path/to/GEN --color --speed 600 --record gen_slow.gif
./vtex.py path/to/DOLLAR --color --speed 4800 --record dollar.webp
./vtex.py path/to/page.vdt --speed 1200 --record page_1200b.gif
```

## Keyboard Shortcuts

| Key | Action |
| --- | --- |
| `PgDn` | Next page |
| `PgUp` | Previous page |
| `Home` | Replay current page immediately |
| `Ctrl+Home` | Replay current page at 1200 baud (press any key to finish) |
| `F1` | Toggle Minitel Greyscale / VGA Color palette |
| `F2` | Play / Pause MultiM animation |
| `Ctrl+Left` / `Ctrl+Right` | Step backward / forward through MultiM animation frames |
| `Arrow keys` | Move Minitel cursor (also updates the character inspector) |
| `F10` / `Alt+X` / `Alt+Q` | Quit |
| ASCII / `Esc` / `Ctrl+*` | Forwarded directly to the Minitel 2 emulator (e.g. `Esc` `T` `Space`, `Ctrl+L`) |

### Minitel Keys in Local MultiM Server Mode

| PC Key | Minitel Key |
| --- | --- |
| `Enter` | `ENVOI` |
| `F3` | `SOMMAIRE` |
| `PgDn` / `F4` | `SUITE` |
| `PgUp` / `F5` | `RETOUR` |
| `F6` | `RÉPÉTITION` |
| `F7` | `GUIDE` |
| `Esc` / `F8` | `ANNULATION` |
| `Backspace` | `CORRECTION` |
| `F9` | `CONNEXION / FIN` |

## Project Structure

- `vtex.py` — Executable CLI & GUI entry point.
- `vtex_py/fonts.py` — 8×10 Minitel bitmap font matrices, mosaic generators, double-size scaler, and VGA Color / Minitel Greyscale palettes.
- `vtex_py/vdtdisp.py` — 40×25 display RAM, complement map, DRCS storage, serial attribute propagation, and character inspection helpers.
- `vtex_py/emulm2.py` — Minitel 2 Videotex state machine and terminal emulator.
- `vtex_py/multim.py` — MultiM v2.26 script parser and multi-page animation (`^DESSIN` / `^DESSINB` / `.DES` / `.MLM`) compiler.
- `vtex_py/mlm_interp.py` — Complete MultiM v2.26 server script interpreter (`.MLM`).
- `vtex_py/mlm_users.py` — MultiM 475-byte `.USR` user database and `.MSS`/`.MSG`/`.TXT` mailbox/board file manager.
- `vtex_py/keypad.py` — PySide6 Minitel function keypad and local server control widget.
- `vtex_py/sysop.py` — Sysop Control Panel (`.USR` user/password table, live line-0 broadcast, and per-user mailbox/password/delete dialog).
- `vtex_py/recorder.py` — Single-file animation recorder (`.gif`, `.webp`, `.apng`, and optional `ffmpeg` `.mp4`/`.webm`).
- `vtex_py/screen.py` — PySide6 `MinitelScreenWidget` renderer with blinking, block cursor, click-to-inspect, and PNG export.
- `vtex_py/inspector.py` — PySide6 `CharInspectorWidget` showing cursor coordinates, 8×10 matrix, and Videotex attributes.
- `vtex_py/app.py` — PySide6 `VTexMainWindow` application shell and CLI argument handling.

## Credits & Original Author

This project is a Python / PySide6 port of **VTEX v1.1b** (including units `VTEX`, `EMULM2`, `VDTDISP`, `VIDEO60`, and `COLORS`), originally designed and authored in Turbo Pascal for MS-DOS by:

- **Thierry Jaouen** — Copyright © 1995–2003
- Original website: `http://logicos.free.fr`

None of the original MS-DOS binaries, Turbo Pascal sources, documentation, or sample `.VDT` pages are included in this repository.

## License

In accordance with Thierry Jaouen's original notice (*non-commercial use only, attribution preserved, provided as-is without warranty*), this Python / PySide6 port is distributed under **CC BY-NC-SA 4.0** with the original non-commercial restriction preserved. See [LICENSE](LICENSE) for full details.
