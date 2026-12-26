# Castlevania: Curse of Darkness (Xbox) — 3D Asset & Texture Extractor

A zero-dependency Python 3 desktop application and CLI tool to unpack original **Castlevania: Curse of Darkness (Original Xbox)** disc images and extract **rigged/animated 3D models (`.glb`)**, **static meshes (`.obj`/`.mtl`)**, **full interconnected 3D area maps**, and **clean unswizzled textures (`.png`)** from `.dar` archives.

> **Legal Notice:** This repository contains **only original reverse-engineered extraction code and documentation**. No game ROMs, `.iso`/`.xiso` images, `.dar` files, executables (`default.xbe`), textures, or 3D models from *Castlevania: Curse of Darkness* are included. You must supply your own legally obtained Original Xbox disc dump.

---

## Features

- **Pure Python Standard Library** — zero external runtime dependencies (no Pillow, NumPy, or external ISO tools required).
- **One-Time Xbox ISO / XISO Extraction Wizard** — on first launch, asks for your Original Xbox `.iso` / `.xiso` disc image (supports XISO, XGD1, and XGD2 partitions) and extracts `data/*.dar` read-only without ever modifying your source image.
- **Bilingual Desktop GUI (English / Español)** — launches in **English** by default with a live **English / Español** switcher in the header bar (and inside the setup wizard).
- **Verified In-Game Naming** — all characters, bosses, enemies, Innocent Devils (including Bird, Fairy, Mage, Battle, Devil, Pumpkin, and Isaac's I.D.s), weapons, shields, props, and stage rooms are mapped 1:1 against the game's internal tables (`default.xbe` & `strdataue.dar`).
- **Complete 3D Pipeline (`.glb` glTF 2.0 + `.obj`/`.mtl`)**:
  - **Characters, Bosses, Enemies & Innocent Devils (`type 14` `.mdl`)**: full skeleton (`Armature`), exact bone skinning (including paired extra matrices), vertex welding across seams, outward CCW winding & normals, PBR materials (`Roughness=1.0`, `Metallic=0.0`, automatic `OPAQUE`/`MASK`/`BLEND` alpha detection), exchangeable sub-parts (`part_id`), and embedded `.anm` animation clips (`type 18`).
  - **Weapons, Shields & Type-4 3D Props (`type 4` `0xFFF00000`)**: geometry extraction with exact texture ID assignment and automatic CCW winding repair for Xbox 6-index padded strips.
  - **Individual Stage Rooms (`type 3`)**: full level geometry with baked vertex colors (`COLOR_0`), transparency passes, and zone sub-filtering.
  - **Unified Full-Area 3D Maps**: reconstructs all **12 interconnected game areas** (`Abandoned Castle`, `Baljhet Mountains`, `Garibaldi Temple`, `Mortvia Aqueduct`, `Forest of Jigramunt`, `Cordova Town`, `Eneomaos Machine Tower`, `Aiolon Ruins`, `Infinite Corridor`, `Dracula's Castle Exterior / Main Keep / Throne`) into a single `.glb` and/or `.obj` with verified world coordinates, deduplicated textures, and optional Save/Warp Rooms (`mcmn002`/`mcmn003`).
  - **NV2A Texture Unswizzling (`type 2` `.tex`)**: decodes Xbox `D3DFMT_P8` (`0x0B`) Morton-swizzled textures with 256-color BGRA palettes directly to RGBA PNGs.

---

## Repository Structure

| File | Description |
| :--- | :--- |
| `extract_dar.py` | Core CLI & library: Xbox XDVDFS ISO extractor, `.dar` unpacker, NV2A texture decoder, `.mdl`/`.prp`/`.skl`/`.anm` decoders, vertex welder, glTF 2.0 `.glb` binary writer, `.obj`/`.mtl` writer, and unified area builder. |
| `castlevania_extractor_gui.py` | Dark-themed Tkinter/ttk desktop application with first-run ISO setup dialog (`IsoSetupDialog`), EN/ES live localization, smart category tabs, zone sub-filter, search, batch export, and unified area builder. |
| `castlevania.ico` | Multi-resolution application icon (`256×256`, `48×48`, `32×32`, `16×16`). |
| `build_exe.ps1` | PowerShell script to compile a standalone Windows `CastlevaniaCOD_Extractor.exe` using PyInstaller. |
| `docs/ARCHITECTURE.md` | Deep technical reference explaining every binary format, math transform, and function in the project. |

---

## Quick Start

### Option A: Download Standalone Windows App (Recommended)

Download **`CastlevaniaCOD_Extractor.exe`** directly from the [Latest GitHub Release](https://github.com/dkwrdie/CastlevaniaCOD-3D-Extractor/releases/latest) — no Python installation required.

### Option B: Run from Python Source (Windows / Python 3.10+)

```bash
python castlevania_extractor_gui.py
```

On first launch (both `.exe` and Python), the **First-Time Setup** window appears once:
1. Click **Select ISO...** and choose your *Castlevania: Curse of Darkness* (Original Xbox) `.iso` or `.xiso` file.
2. Click **Extract ISO & Start** — the app extracts the game's `data/` folder into `Game_Assets/` and remembers it in `extractor_config.json`.
   - Already extracted your game files? Click **I already have an extracted `data/` folder...** instead.
3. Switch languages anytime between **English** and **Español** from the top-right dropdown.

### 2. Build Standalone Windows `.exe` (Optional)

```powershell
pip install pyinstaller
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

The standalone executable is written to `dist\CastlevaniaCOD_Extractor.exe`. It also supports CLI automation via `--cli` and skipping the setup prompt via `--skip-setup`.

---

## CLI Usage (`extract_dar.py`)

```bash
# Extract an Original Xbox ISO / XISO disc image
python extract_dar.py --extract-iso "CastlevaniaCOD.iso" -o "Game_Assets"

# Extract a single character / boss / enemy / Innocent Devil (.glb + .obj + .png)
python extract_dar.py "Game_Assets/data/playhector.dar" -o "out/hector" --format both
python extract_dar.py "Game_Assets/data/fmlrdevilman2.dar" -o "out/abel" --format glb

# Extract a Type-4 3D prop (barrel, cannon, treasure chest, chair, etc.)
python extract_dar.py "Game_Assets/data/embgbarrel.dar" -o "out/barrel" --format both

# Export a unified full-area 3D map (e.g., Abandoned Castle = kepa, Main Keep = kepb, or 'all')
python extract_dar.py --area kepa --data-dir "Game_Assets/data" -o "out/unified_kepa" --format both

# Batch export all .dar files matching a glob pattern
python extract_dar.py --all --pattern "fmlr*.dar" --data-dir "Game_Assets/data" -o "out/innocent_devils" --format glb
```

### Useful CLI Flags

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--format` | `both` | Output format: `glb`, `obj`, `both`, or `png` (textures only). |
| `--scale` | `0.005` | Scale factor to meters (`1/200`: Hector ≈ 1.85 m, Crazy Armor ≈ 6.27 m). Use `1.0` for raw game units. |
| `--fps` | `60` | Playback frame rate for embedded `.anm` animation clips in `.glb`. |
| `--raw` | `False` | Also dump raw unpacked subfiles into `raw/`. |
| `--no-skin` | `False` | Skip bind-pose bone matrix skinning (leave vertices in local bone space). |
| `--no-flip-y` | `False` | Keep original Xbox Y-down coordinates instead of rotating to Y-up. |
| `--no-save-warp` | `False` | Exclude Save/Warp rooms (`mcmn002`/`mcmn003`) when exporting `--area`. |

---

## Smart Asset Categories

| Category (EN / ES) | Count | Contents |
| :--- | :---: | :--- |
| **Characters & Bosses** / *Personajes y Jefes* | 46 | Hector, Trevor Belmont, and all bosses (`enbs*`). |
| **Enemies & Innocent Devils** / *Enemigos e Innocent Devils* | 154 | 100% real 3D enemy & Innocent Devil models (`encm*`, `ennm*`, `ensp*`, `fmlr*`). |
| **Weapons, Shields & 3D Props** / *Armas, Escudos y Objetos 3D* | 369 | Hector's weapons/shields (`play*00`), Trevor's whips, stage objects (`bgob*`), and destructible/collectible 3D props (`embg*`). |
| **Maps & Stages** / *Mapas y Escenarios* | 615 | All room stages across 17 zones (12 unifiable main areas + Towers + Save/Warp rooms). |
| **Bestiary, Tips & 2D** / *Bestiario, Consejos y 2D* | 762 | 2D Bestiary / I.D. Encyclopedia portraits (`book*`, 619) and Tip Cards (`encmtips*`, 143). |
| **Other** / *Otros* | 200 | UI/HUD textures, string tables (`strdata*`), effects, and animation-only packs (`fmlrdevil2`, `enbscrazy`). |

---

## Technical Documentation

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for a complete module-by-module and function-by-function breakdown of the binary formats, NV2A swizzling math, skinning & animation decoding, vertex welding, glTF 2.0 binary serialization, unified map reconstruction, XDVDFS ISO extraction, and GUI architecture.

---

## Credits & Acknowledgments

- **[jmafort/CastlevaniaCOD-PC](https://github.com/jmafort/CastlevaniaCOD-PC)** — *Castlevania: Curse of Darkness* Original Xbox XBE recompilation project. The pure-Python Xbox ISO/XISO (`XDVDFS`) extractor in `extract_dar.py` is ported from `tools/extract_iso.ps1` in `CastlevaniaCOD-PC`, and the unified 3D area coordinate conventions (`kRoomTable` / `Placement`) reference its `src/common/minimap.cpp` and `src/common/minimap_model.h`.
- **[@dkwrdie](https://github.com/dkwrdie)** — Project initiator, testing, asset/model visual verification, and curation.
- **Antigravity (Google DeepMind)** — AI collaborator & co-author for `.dar`/`.tex`/`.mdl`/`.prp`/`.skl`/`.anm`/`.stg` reverse engineering, pure-Python glTF 2.0/OBJ/PNG pipeline, unified map builder, desktop GUI, and documentation.

---

## License

MIT License — see [`LICENSE`](LICENSE).
