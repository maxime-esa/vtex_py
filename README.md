# VTEX (Python / PySide6)

*[English version](README_ENGLISH.md)*

Portage Python et PySide6 pour Linux de **VTEX**, le décodeur, visualiseur de pages Vidéotex Minitel 2 (`.VDT`, `.PAG`, etc.) et émulateur interactif initialement écrit en Turbo Pascal pour MS-DOS par **Thierry Jaouen**.

## Exemple

Voici un enregistrement d'époque (probablement 1990) d'un chat sur un serveur Minitel !

![Enregistrement d'époque d'un chat sur serveur Minitel (env. 1990)](assets/example.webp)

## Fonctionnalités

- **Émulation fidèle du Minitel 2 Vidéotex** :
  - Écran 40×25 (ligne 0 d'état avec le célèbre indicateur `C` inversé + 24 lignes d'affichage).
  - Jeux de caractères complets **G0** alphanumérique, **G1** semi-graphique mosaïque joint/disjoint et **G2** accentué/symboles utilisant les matrices bitmap 8×10 exactes de VTEX.
  - Prise en charge complète du **DRCS** (`G'0` et `G'1`) pour les jeux de caractères redéfinissables téléchargés.
  - Caractères double largeur, double hauteur et double taille (avec gestion fidèle des cellules compléments sur deux lignes).
  - Attributs série/latents et délimiteurs (couleur de fond, soulignement/disjointement, masquage), vidéo inverse, clignotement et masquage plein écran (`ESC # SP X` / `ESC # SP _`).
  - Prise en charge des séquences `REP`, `CAN`, `PRO1`–`PRO3`, `ISO 2022` et `ISO 6429` (`CSI`).
- **Palettes authentiques** : bascule instantanée (`F1`) entre les **nuances de gris Minitel** (triées par luminance) et les **couleurs VGA** correspondant aux tables DAC 6 bits originales de `VIDEO60`.
- **Relecture à 1200 bauds** : réaffichage instantané (`Home`) ou au débit authentique de **1200 bauds** (`Ctrl+Home`, appuyer sur une touche termine immédiatement l'affichage).
- **Inspecteur de caractères Minitel** : inspectez n'importe quelle case au clavier ou à la souris — affiche la position et le codage d'adressage `US` (`L:yy C:xx [XY]`), le jeu et le code hexadécimal (`G0`, `G1`, `G2`, `G'0`, `G'1`, `VIDE`, `COMPLEM.`), un aperçu agrandi de la matrice 8×10 pixels ainsi que tous les attributs Vidéotex.
- **Clavier Minitel interactif** : tapez directement sur l'écran Minitel (`Échap`, `Ctrl+L` pour effacer, caractères ASCII, etc.).
- **Animations multi-pages et scripts MultiM** :
  - Analyse les fichiers de séquences **MultiM v2.26** (tels que les scripts sans extension `^DESSIN` / `^DESSINB` enchaînant les pages `.001`..`.NNN`) ainsi que les scripts de dessin MultiM `.DES` / `.MLM` (`^LOCATE`, `^LIGNE`, `^FF`, `^GRAPH`, `^TEXTE`, `^*`, `^$`, `^REP`, `^AFFICHE`, `^DELAY`, `^PAUSE`, et identifiants numériques de commandes).
  - Lecture animée automatique avec sélection de vitesse (`300 bauds (¼×)`, `600 bauds (½×)`, `1200 bauds`, `4800 bauds` ou diaporama instantané), barre de progression, Lecture/Pause (`F2`), navigation pas à pas (`Ctrl+Gauche` / `Ctrl+Droite`) et mode boucle.
- **Serveur MultiM v2.26 local & Clavier Minitel complet** :
  - Interpréteur complet du langage **MultiM `.MLM`** (variables, registres `A`/`X`, champs `^DEFCHAMPS`/`^EDIT`/`^LISTE`, branchements `^GOTO`/`^GOSUB`/`^CLE`/`^DO`..`^ENDDO`, conditions `^IF`/`^IFA*`/`^IFX*`, gestion des utilisateurs `.USR` 475 octets `^USER`, boîtes aux lettres `.MSS`/`.MSG` et rubriques `.TXT`).
  - Clavier de fonctions Minitel intégré (`SOMMAIRE`, `ANNULATION`, `RETOUR`, `RÉPÉTITION`, `GUIDE`, `CORRECTION`, `SUITE`, `ENVOI`, `CONNEXION/FIN`) utilisable à la souris ou au clavier, avec débit configurable (`Instantané`, `4800 bauds`, `1200 bauds`).
  - **Panneau Sysop (`⚙ Sysop` / `F12` / `--sysop`)** : liste complète et filtrable de tous les utilisateurs enregistrés (`.USR`) avec affichage des mots de passe, statistiques de connexion, nombre de messages en BAL, envoi en direct d'un message Sysop sur la ligne 0 de l'écran Minitel sans perturber la saisie, et double-clic sur un pseudo pour ouvrir sa fiche complète (lecture/suppression des messages `.MSS`, écriture d'un nouveau message avec notification `.MSG`, changement de mot de passe et suppression du compte).
- **Enregistrement d'animation dans un seul fichier** : enregistrez le rendu progressif de toute animation MultiM (ou d'une page `.VDT` à n'importe quel débit) dans un seul fichier sans perte **GIF animé (`.gif`)**, **WebP animé (`.webp`)**, **APNG (`.apng`)**, ou vidéo **MP4 / WebM** (si `ffmpeg` est installé) — aussi bien depuis l'interface graphique (`⏺ Enregistrer...` / `Fichier -> Enregistrer l'animation`) qu'en ligne de commande (`--record`, `--speed`).
- **Ergonomie bureau & ligne de commande** : sélecteur de fichiers/dossiers, glisser-déposer, liste cliquable des pages et export PNG net (en mode graphique ou en ligne de commande, avec `--frame N` pour les séquences MultiM).

## Prérequis

- Python 3.10+
- [PySide6](https://pypi.org/project/PySide6/) (`>= 6.5`)
- [Pillow](https://pypi.org/project/Pillow/) (`>= 10.0`, pour enregistrer les animations `.gif`, `.webp`, `.apng`)
- Optionnel : `ffmpeg` dans le `PATH` pour l'export vidéo `.mp4` / `.webm`

```bash
pip install -r requirements.txt
```

## Utilisation

```bash
# Lancer l'interface graphique (ouvrir des fichiers via Fichier -> Ouvrir ou glisser-déposer)
./vtex.py

# Ouvrir un script d'animation multi-pages MultiM ou un dossier contenant des fichiers .VDT et MultiM
./vtex.py chemin/vers/GEN --color
./vtex.py chemin/vers/dossier_vdt/

# Lancer un serveur MultiM local (dossier racine, dossier MLM ou fichier ACCUEIL.MLM)
./vtex.py --server chemin/vers/OB1 --color --sysop
./vtex.py chemin/vers/OB1/MLM/ACCUEIL.MLM --color

# Export PNG en ligne de commande (échelle 2 par défaut => 640x500 ; --frame N pour les séquences MultiM)
./vtex.py chemin/vers/page.vdt --color --export-png page.png --scale 2
./vtex.py chemin/vers/GEN --frame 7 --color --export-png gen_etape7.png

# Enregistrer une animation MultiM ou l'affichage d'une page VDT dans un seul fichier animé (.gif, .webp, .apng, .mp4, .webm)
./vtex.py chemin/vers/GEN --color --record gen.gif
./vtex.py chemin/vers/GEN --color --speed 600 --record gen_lent.gif
./vtex.py chemin/vers/DOLLAR --color --speed 4800 --record dollar.webp
./vtex.py chemin/vers/page.vdt --speed 1200 --record page_1200b.gif
```

## Raccourcis clavier

| Touche | Action |
| --- | --- |
| `PgDn` | Page suivante |
| `PgUp` | Page précédente |
| `Home` | Revoir la page courante immédiatement |
| `Ctrl+Home` | Revoir la page courante à 1200 bauds (appuyez sur une touche pour accélérer) |
| `F1` | Basculer entre la palette Gris Minitel et Couleurs VGA |
| `F2` | Lecture / Pause de l'animation MultiM |
| `Ctrl+Gauche` / `Ctrl+Droite` | Étape précédente / suivante d'une animation MultiM |
| `Flèches` | Déplacer le curseur Minitel (met à jour l'inspecteur de caractères) |
| `F10` / `Alt+X` / `Alt+Q` | Quitter |
| ASCII / `Échap` / `Ctrl+*` | Transmis directement à l'émulateur Minitel 2 (ex. `Échap` `T` `Espace`, `Ctrl+L`) |

### Touches Minitel en mode Serveur MultiM

| Touche PC | Touche Minitel |
| --- | --- |
| `Entrée` | `ENVOI` |
| `F3` | `SOMMAIRE` |
| `PgDn` / `F4` | `SUITE` |
| `PgUp` / `F5` | `RETOUR` |
| `F6` | `RÉPÉTITION` |
| `F7` | `GUIDE` |
| `Échap` / `F8` | `ANNULATION` |
| `Retour arrière` | `CORRECTION` |
| `F9` | `CONNEXION / FIN` |

## Architecture du projet

- `vtex.py` — Point d'entrée exécutable CLI & GUI.
- `vtex_py/fonts.py` — Matrices bitmap Minitel 8×10, générateurs mosaïques G1, mise à l'échelle double taille et palettes Couleurs VGA / Gris Minitel.
- `vtex_py/vdtdisp.py` — RAM d'affichage 40×25, carte des compléments, mémoire DRCS, propagation des attributs série et fonctions d'inspection.
- `vtex_py/emulm2.py` — Automate Vidéotex et émulateur de terminal Minitel 2.
- `vtex_py/multim.py` — Analyseur de scripts MultiM v2.26 et compilateur d'animations multi-pages (`^DESSIN` / `^DESSINB` / `.DES` / `.MLM`).
- `vtex_py/mlm_interp.py` — Interpréteur complet du langage serveur MultiM v2.26 (`.MLM`).
- `vtex_py/mlm_users.py` — Gestionnaire de base utilisateurs MultiM (`.USR` 475 octets) et de boîtes aux lettres / rubriques (`.MSS`, `.MSG`, `.TXT`).
- `vtex_py/keypad.py` — Clavier de fonctions Minitel PySide6 et barre de contrôle du serveur local.
- `vtex_py/sysop.py` — Panneau de contrôle Sysop (liste des utilisateurs `.USR` / mots de passe, envoi de messages en ligne 0 et fiche utilisateur : BAL, mot de passe, suppression).
- `vtex_py/recorder.py` — Enregistreur d'animations dans un seul fichier (`.gif`, `.webp`, `.apng`, et `.mp4`/`.webm` via `ffmpeg`).
- `vtex_py/screen.py` — Widget PySide6 `MinitelScreenWidget` avec clignotement, curseur bloc, clic d'inspection et export PNG.
- `vtex_py/inspector.py` — Widget PySide6 `CharInspectorWidget` affichant les coordonnées curseur, la matrice 8×10 et les attributs Vidéotex.
- `vtex_py/app.py` — Fenêtre principale PySide6 `VTexMainWindow` et gestion des arguments CLI.

## Crédits & Auteur original

Ce projet est un portage Python / PySide6 de **VTEX v1.1b** (incluant les unités `VTEX`, `EMULM2`, `VDTDISP`, `VIDEO60` et `COLORS`), conçu et écrit à l'origine en Turbo Pascal pour MS-DOS par :

- **Thierry Jaouen** — Copyright © 1995–2003
- Site d'origine : `http://logicos.free.fr`

Aucun exécutable MS-DOS original, code source Turbo Pascal, documentation ou fichier `.VDT` d'origine n'est inclus dans ce dépôt.

## Licence

Conformément à la notice originale de Thierry Jaouen (*usage non commercial uniquement, attribution préservée, fourni tel quel sans garantie*), ce portage Python / PySide6 est distribué sous licence **CC BY-NC-SA 4.0** en préservant la restriction non commerciale d'origine. Voir [LICENSE](LICENSE) pour tous les détails.
