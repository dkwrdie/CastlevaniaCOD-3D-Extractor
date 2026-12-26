# Technical Architecture & Function Reference

This document explains how every subsystem, binary parser, math conversion, exporter, and GUI component in **Castlevania: Curse of Darkness (Xbox) — 3D Extractor** works.

---

## 1. High-Level Pipeline

```mermaid
flowchart LR
    ISO["Xbox Disc Image (.iso / .xiso)"] -->|extract_xbox_iso| DAR["data/*.dar Archives"]
    DAR -->|parse_dar_entries| SPLIT["Subfile Dispatcher"]
    SPLIT -->|Type 2 .tex| TEX["decode_tex + encode_png_rgba"]
    SPLIT -->|Type 14/3 .mdl/.stg| MDL["decode_mdl"]
    SPLIT -->|Type 4 .prp| PRP["decode_type4_prop"]
    SPLIT -->|Type 15 .skl| SKL["decode_skl"]
    SPLIT -->|Type 18 .anm| ANM["decode_anm"]
    MDL --> WELD["build_unified_parts / _weld_submeshes_by_material"]
    PRP --> WELD
    TEX --> GLB["write_glb (glTF 2.0 Binary)"]
    WELD --> GLB
    SKL --> MDL
    ANM --> GLB
    MDL --> OBJ["write_obj_and_mtl (.obj/.mtl/.png)"]
    PRP --> OBJ
    DAR -->|12 Areas| UNIFY["export_unified_area"]
```

---

## 2. Binary Formats & Core Functions (`extract_dar.py`)

### 2.1 Xbox Disc Extraction (XDVDFS)
- **`extract_xbox_iso(iso_path, out_dir, progress_cb=None, cancel_event=None)`**
  - Pure-Python implementation of the Original Xbox **XDVDFS** filesystem reader, ported from `tools/extract_iso.ps1` of the [jmafort/CastlevaniaCOD-PC](https://github.com/jmafort/CastlevaniaCOD-PC) Xbox recompilation project.
  - Probes the 3 standard game partition base offsets (`0x0` for trimmed XISO, `0x18300000` for full XGD1 dumps, `0xFD90000` for XGD2 dumps) and validates the `MICROSOFT*XBOX*MEDIA` signature at sector 32 (`+0x000` and `+0x7EC`).
  - Traverses the binary directory tree (entries contain 4-byte-scaled `left`/`right` child indices, start sector, byte size, attributes bit `0x10` for directory, and ASCII filename) and streams every file in 8 MB chunks.
  - Auto-detects the extracted `data/` directory containing `.dar` archives. Never writes to the source ISO.

### 2.2 `.dar` Container Unpacking
- **`parse_dar_entries(data)`**
  - Verifies signature `DAR_MAGIC = 0x82734927`.
  - Reads entry count and table offset at `+0x10`, then decodes 16-byte descriptors `(entry_id, entry_type, rel_off, size)`.
  - Each subfile starts at `table_entry_offset + rel_off`.
  - Key entry types:
    - `2`: `.tex` texture (`0x29857294`)
    - `3`: `.stg` stage/room geometry (`0xFFFF0003`)
    - `4`: `.prp` static 3D prop (`0xFFF00000`)
    - `14`: `.mdl` character/boss/enemy/weapon/item 3D model (`0xFFFF0003`)
    - `15`: `.skl` skeleton bind-pose & hierarchy (`0xFFEF0000`)
    - `18`: `.anm` keyframe animation clip (`0xFF010001`)

### 2.3 Texture Decoding & Pure-Python PNG Encoding
- **`_swizzle_masks(width, height)`**, **`_deposit(val, mask)`**, **`_get_swizzle_lut(width, height)`**
  - Computes and caches 2D Morton-order (Z-order curve) row/column lookup tables used by the Xbox NV2A GPU to store swizzled textures.
- **`decode_tex(tex_data)`**
  - Validates `TEX_MAGIC = 0x29857294` and Xbox `D3DFMT_P8` (`0x0B`, 8-bit paletted).
  - Unswizzles pixel indices via the Morton LUT and maps them through the 256-entry BGRA palette into RGBA scanlines.
  - Detects palette-only entries (`tex_common == 0`) and classifies texture transparency as `"OPAQUE"`, `"MASK"` (cutout alpha), or `"BLEND"` (>2% translucent pixels). Forces full opacity if the palette has all-zero alpha bytes.
- **`encode_png_rgba(width, height, rgba_rows)`** / **`write_png_rgba(...)`**
  - Generates valid 8-bit RGBA PNG files (`IHDR`, `zlib`-compressed `IDAT`, `IEND` with CRC32) using only Python's standard `zlib` and `struct` modules.

### 2.4 Coordinate Conventions & Rigid Math Helpers
Original Xbox assets use a **Y-down** coordinate system with inward-facing stored normals:
- **`_MAT_FLIP_XY = diag(-1, -1, 1, 1)`** (det = `+1`, 180° rotation around Z): converts to **glTF 2.0 standard (+Y up, +Z forward)** while preserving right-handedness and CCW winding.
- **`_MAT_FLIP_YZ = diag(1, -1, -1, 1)`** (det = `+1`, 180° rotation around X): converts to **Wavefront OBJ standard (+Y up, -Z forward)**.
- **`_mul_mat4`**, **`_inv_rigid`**, **`_mat_row_to_quat`**, **`_norm_quat`**, **`_transform_pos`**, **`_transform_nrm`**: pure-Python 4×4 row-major matrix and `(x, y, z, w)` unit quaternion operations.

### 2.5 Skeleton, 3D Mesh, Prop, and Animation Decoders
- **`decode_skl(skl_data)`**
  - Parses `SKL_MAGIC = 0xFFEF0000`, extracting 4×4 bind-pose matrices and `uint16` parent bone indices (`0xFFFF` = root).
- **`decode_mdl(mdl_data, apply_skinning=True, y_up=True, z_forward=False, scale=0.005, skl_override=None)`**
  - Parses `MDL_MAGIC = 0xFFFF0003` for both **Type 14 skinned models** and **Type 3 stage meshes**.
  - Evaluates normal bones plus paired extra link matrices (`extra_mat[e] * M[b1]`), mapping vertex blend registers (`bregs[k] / 3`) through each batch's 20-slot `tmap` into real joint indices and normalized 4-bone weights.
  - Supports 36-byte stage vertices (position + BGRA vertex color + UV + normal), 64-byte skinned vertices, and 68-byte skinned vertices with vertex color.
  - Reads `part_id` (`+0x43`) to separate exchangeable body parts (open/closed hands, weapons, accessories) and backface culling flags (`+0x44`, bit 0) to set `double_sided`.
  - Negates stored inward normals to align shading with outward CCW triangle strips, applies Y-up rotation and metric scaling (`0.005` = 1/200 game units).
- **`decode_type4_prop(prop_data, default_tex_id=None, available_tex_ids=None, ...)`**
  - Parses `PROP4_MAGIC = 0xFFF00000` static props (`embg*.dar`: barrels, cannons, treasure chests, chairs, barricades, chandeliers, collectible 3D icons).
  - Reads the exact `tex_id` from header offset `+0x14`.
  - Reconstructs 32-byte vertices and triangle strips, automatically aligning every triangle's winding with the average of its outward vertex normals (`dot(face_normal, na + nb + nc) >= 0`) to repair the ~50% CW inversion caused by Xbox 6-index padded strips (`k = 0, 6, 12, ...`).
- **`decode_anm(anm_data, y_up=True, z_forward=True, scale=0.005, fps=60.0)`**
  - Parses `ANM_MAGIC = 0xFF010001`, skeleton bone count/parent table, and all game track encodings:
    - Quaternions: `0x0D` (i16 linear), `0x0E` (i16 cubic), `0x01` (f32 linear), `0x02` (f32 cubic) — with hemisphere continuity checks to avoid slerp flipping.
    - Translations: `0x10`/`0x11` (i16/16), `0x04`/`0x05`/`0x07` (f32).
    - Scales: `0x14` (i16/4096), `0x0A` (f32).
  - Enforces strictly increasing keyframe timestamps as required by glTF 2.0.

### 2.6 Vertex Welding, glTF 2.0 (`.glb`) & Wavefront (`.obj`/`.mtl`) Exporters
- **`_weld_submeshes_by_material(submeshes, tex_info_by_id)`** & **`build_unified_parts(mdl_parsed, tex_info_by_id)`**
  - Groups submeshes by `part_id` (`0` = unified body, `1..N` = toggleable variants/accessories) and merges submeshes sharing `(tex_id, tex_idx, alpha_mode, double_sided)`, welding duplicate seam vertices with identical position, normal, UV, vertex color, joints, and weights.
- **`_BinBuilder`** & **`write_glb(glb_path, model_name, mdl_parsed, tex_info_by_id, animations)`**
  - Builds a spec-compliant glTF 2.0 binary container (`glTF` header, 4-byte-aligned `JSON` chunk, 4-byte-aligned `BIN\0` chunk).
  - Embeds deduplicated PNG textures, PBR materials, `POSITION`/`NORMAL`/`TEXCOORD_0`/`COLOR_0`/`JOINTS_0`/`WEIGHTS_0` accessors with exact `min`/`max` bounds, an `Armature` hierarchy with `inverseBindMatrices`, and all compatible `.anm` animation clips (matched by exact bone count or matching parent-hierarchy prefix).
- **`write_obj_and_mtl(obj_path, mtl_path, mdl_parsed, tex_id_to_png)`**
  - Exports static bind-pose Wavefront `.obj` + `.mtl` files with flipped V coordinates (`1.0 - v`) and per-submesh objects.

### 2.7 Full-Area Unified 3D Map Builder
- **`UNIFIED_AREA_ROOMS`** & **`_room_world_mat_game(tx, ty, tz, turn)`**
  - Stores verified 3D world placements `(room_id, dar_filename, tx, ty, tz, turn, floor, kind)` for all **12 interconnected areas** derived from `default.xbe` (`kRoomTable` at `0x55BA00` & door portals, following the `Placement` convention documented in [jmafort/CastlevaniaCOD-PC](https://github.com/jmafort/CastlevaniaCOD-PC) `minimap.cpp` / `minimap_model.h`).
- **`export_unified_area(area_code, data_dir, out_dir, export_format="both", scale=0.005, y_up=True, include_save_warp=True, ...)`**
  - Deduplicates textures across all rooms in the area by `tex_id`, transforms each room node into world space (`translation` + `rotation` quaternion in `.glb`, baked world coordinates in `.obj`), and exports a single unified `.glb` and/or `.obj`/`.mtl` map.

### 2.8 Asset Classification & Bilingual Metadata
- **`classify_dar(filename)`**: routes `.dar` files into 6 stable internal categories (`CATEGORY_CHARS_BOSSES`, `CATEGORY_ENEMIES_DEVILS`, `CATEGORY_WEAPONS_ITEMS`, `CATEGORY_MAPS_STAGES`, `CATEGORY_BESTIARY_TIPS`, `CATEGORY_OTHER`), keeping animation-only packs (`fmlrdevil2`, `enbscrazy`) out of 3D tabs.
- **`_EXACT_NAMES_I18N`**, **`get_dar_label(filename, lang="en")`**, **`get_category_label(cat, lang="en")`**, **`get_zone_label(code, lang="en")`**: provide verified English and Spanish names matched directly against `default.xbe` and `strdataue.dar`.

---

## 3. Desktop GUI Architecture (`castlevania_extractor_gui.py`)

- **Configuration Persistence (`load_config`, `save_config`)**: saves `language` (`"en"` default / `"es"`), `setup_completed`, `data_dir`, and `out_dir` to `extractor_config.json` next to the app.
- **Resource & Icon Resolution (`_get_resource_path`, `_apply_window_icon`, `_enable_hidpi`)**: resolves `castlevania.ico` from `sys._MEIPASS` (PyInstaller bundle), executable folder, or script directory, applying both `iconbitmap(default=...)` and `iconbitmap(...)` plus Windows AppUserModelID for taskbar consistency.
- **First-Run Setup Wizard (`IsoSetupDialog`)**: modal setup window shown once when `setup_completed` is `False` (and re-accessible anytime via **Extract ISO...**). Runs `core.extract_xbox_iso` on a background thread with a live message queue (`queue.Queue`), progress bar, cancellation, EN/ES language toggle, and an option to point to an already extracted `data/` folder.
- **Main Application (`ExtractorApp`)**:
  - Live **English / Español** translation via `STRINGS` + `set_language()` / `_apply_language()`, updating every widget, tab count, Treeview header, item label, zone dropdown, and unified area selector without restarting.
  - Category tab bar, real-time search, zone sub-filter (visible on Maps & Stages, auto-syncing the Unified Area selector), scrollable right-hand options panel (`tk.Canvas` + vertical `ttk.Scrollbar` + mousewheel binding so Unified Area controls and the bottom progress/log bar remain accessible at any screen height), multi-select batch extraction (`_worker_run`), full-area unification (`_worker_unify_area`), progress bar, cancellation (`threading.Event`), and color-coded log console.
  - Built-in CLI passthrough (`--cli`) and test flag (`--skip-setup`) in `main()`.
