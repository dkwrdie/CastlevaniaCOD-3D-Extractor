#!/usr/bin/env python3
"""
Castlevania: Curse of Darkness (Xbox) — 3D & Texture Extractor (Desktop Application)

Modern dark-themed Tkinter/ttk desktop app (Python stdlib only, zero external dependencies):
  - First-run Xbox ISO / XISO extraction wizard (runs once to unpack `data/*.dar` from the disc image)
  - English UI by default with live English / Español language switcher
  - Characters, Bosses, Enemies & Innocent Devils (.glb with Rig, Animations & Variants)
  - Weapons, Shields, Items & Type-4 3D Props (.glb + .obj/.mtl/.png)
  - Individual Rooms / Stages with Zone Sub-Filter (.glb + .obj/.mtl/.png)
  - Unified Full-Area 3D Maps (all interconnected rooms in 1 .glb / .obj)
  - Clean unswizzled textures (.png)
"""

import ctypes
import glob
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# Ensure access to extract_dar.py in standalone repo, workspace layout, or PyInstaller bundle
if not getattr(sys, "frozen", False):
    _HERE = os.path.dirname(os.path.abspath(__file__))
    for _cand in (
        _HERE,
        os.path.abspath(os.path.join(_HERE, "..", "CastlevaniaCOD-PC", "assets", "data")),
    ):
        if os.path.isfile(os.path.join(_cand, "extract_dar.py")) and _cand not in sys.path:
            sys.path.insert(0, _cand)

import extract_dar as core


APP_VERSION = "v2.2"
CONFIG_FILENAME = "extractor_config.json"

# Castlevania-inspired dark palette (Obsidian + Crimson + Soft Gold)
BG_MAIN = "#12141c"
BG_PANEL = "#1a1d29"
BG_INPUT = "#222636"
BG_LIST = "#171a24"
BG_LOG = "#0d0f15"
FG_TEXT = "#e8eaf0"
FG_MUTED = "#9aa1b4"
ACCENT = "#c93b4b"
ACCENT_HOVER = "#e04859"
GOLD = "#d8ad56"
GOLD_DARK = "#8c6b2a"
GOLD_HOVER = "#a88136"
BORDER = "#2d3247"
OK_GREEN = "#5cd68d"
ERR_RED = "#ff6b7a"
INFO_BLUE = "#7cb7ff"

TAB_ALL = "ALL"
TABS = (
    TAB_ALL,
    core.CATEGORY_CHARS_BOSSES,
    core.CATEGORY_ENEMIES_DEVILS,
    core.CATEGORY_WEAPONS_ITEMS,
    core.CATEGORY_MAPS_STAGES,
    core.CATEGORY_BESTIARY_TIPS,
    core.CATEGORY_OTHER,
)

LANG_OPTIONS = (
    ("en", "English"),
    ("es", "Español"),
)
LANG_LABEL_TO_CODE = {label: code for code, label in LANG_OPTIONS}
LANG_CODE_TO_LABEL = {code: label for code, label in LANG_OPTIONS}

# Complete UI translation dictionary (English default + Spanish)
STRINGS = {
    "en": {
        "app_title": "Castlevania: Curse of Darkness — 3D Extractor (.glb / .obj / .png)",
        "header_title": "CASTLEVANIA: CURSE OF DARKNESS — 3D EXTRACTOR",
        "header_sub": "Characters · Bosses · Enemies · Innocent Devils · Weapons · Stages · Unified Maps",
        "btn_extract_iso_top": "Extract ISO...",
        "lbl_language": "Language:",
        "lbl_data_dir": "Data folder (.dar):",
        "lbl_out_dir": "Output folder:",
        "btn_browse": "Browse...",
        "btn_reload": "Reload",
        "btn_open_out": "Open output",
        "tab_all": "All",
        "lbl_search": "Search (file or name):",
        "btn_sel_all": "Select all",
        "btn_clear_sel": "Clear sel.",
        "lbl_zone_filter": "Filter by zone:",
        "zone_all": "All zones",
        "btn_zone_all": "All",
        "col_file": "File .dar",
        "col_label": "Name / Description",
        "col_cat": "Category / Zone",
        "col_size": "Size",
        "count_fmt": "Showing {vis} of {tot} .dar files  (Ctrl/Shift for multi-select)",
        "sec_format": "Export Format",
        "fmt_glb": "GLB (Rig + Animations + PBR)",
        "fmt_obj": "OBJ + MTL + PNG (Static)",
        "fmt_both": "Both (GLB + OBJ + PNG)",
        "fmt_png": "Textures Only (.png)",
        "sec_scale": "Scale & Animation",
        "lbl_scale": "3D Scale:",
        "scale_vals": (
            "0.005 (Meters - Realistic)",
            "0.01 (Centimeters / 100)",
            "1.0 (Original game units)",
        ),
        "lbl_fps": "Animation FPS (.anm):",
        "chk_keep_raw": "Save raw unpacked files (raw/)",
        "btn_extract_sel": "Extract Selected",
        "btn_extract_cat": "Extract Current View (Batch)",
        "sec_unified": "Unified Area Map (3D)",
        "unified_desc": "Merges all rooms of an area into 1 single\ninterconnected map (.glb / .obj) with real coordinates.",
        "unified_rooms_fmt": "{zname} [{code}] ({n} rooms)",
        "chk_save_warp": "Include Save / Warp Rooms (mcmn002/003)",
        "btn_unify": "Unify Area into 1 3D Map",
        "btn_cancel": "Cancel Process",
        "btn_clear_log": "Clear log",
        "status_ready": "Ready. Select .dar files or unify a full 3D area.",
        "status_cancelling": "Cancelling after current file...",
        "dlg_data_title": "Select data folder containing .dar files",
        "dlg_out_title": "Select output folder",
        "msg_no_sel_title": "No Selection",
        "msg_no_sel": "Select one or more .dar files from the list first.",
        "msg_empty_title": "Empty List",
        "msg_empty": "There are no visible .dar files in the current category/search.",
        "msg_batch_title": "Confirm Batch Extraction",
        "msg_batch": "About to process {n} .dar files from the current view.\nDo you want to continue?",
        "msg_bad_data_title": "Invalid Folder",
        "msg_bad_data": "Select a valid data (.dar) folder first.",
        "msg_bad_out_title": "Invalid Output",
        "msg_bad_out": "Select a valid output folder.",
        "msg_bad_area_title": "Invalid Area",
        "msg_bad_area": "Select a valid area to unify.",
        "log_scanned": "[INFO] Scanned folder: {dir} -> {n} .dar files found.",
        "log_open_err": "[ERROR] Could not open folder: {err}",
        "log_start_batch": "=== Starting extraction of {label} | format={fmt} | scale={scale} | fps={fps} ===",
        "log_start_unify": "=== Unifying area '{area}' [{code}] ({n} rooms) | format={fmt} | scale={scale} ===",
        "log_cancelled": "[INFO] Extraction cancelled by user.",
        "status_proc": "Processing [{cur}/{tot}]: {name} — {label}",
        "status_unify": "Unifying {area} [{cur}/{tot}]: {msg}",
        "summary_batch": "[COMPLETED in {t:.1f}s] Exported={ok}, skipped={skip}, errors={err} | PNG={png}, Models={mdl} (GLB={glb}, ANM Clips={anm})",
        "summary_unify": "[UNIFIED MAP in {t:.1f}s] {area} ({code}): {rooms} rooms, {pngs} unique PNGs, {tris} triangles -> {out}",
        "unify_cancel_done": "Unification cancelled or produced no output.",
        "unify_err": "[ERROR] Failed to unify '{area}': {err}",
        "sel_label": "{n} selected",
        "view_label": "view '{tab}' ({n})",
        # First-run Xbox ISO setup dialog
        "setup_win_title": "First-Time Setup — Extract Xbox Game ISO",
        "setup_heading": "FIRST-TIME GAME SETUP (XBOX ISO)",
        "setup_desc": (
            "Before starting, select your Castlevania: Curse of Darkness (Original Xbox) disc image (.iso / .xiso)\n"
            "to extract the game's data/ folder (.dar archives). This setup only runs once.\n"
            "Your original ISO file is read-only and will NEVER be modified."
        ),
        "setup_lbl_iso": "Xbox ISO / XISO file:",
        "setup_lbl_dest": "Extract game files to:",
        "setup_btn_iso": "Select ISO...",
        "setup_btn_extract": "Extract ISO & Start",
        "setup_btn_existing": "I already have an extracted data/ folder...",
        "setup_btn_cancel_ext": "Cancel Extraction",
        "setup_status_idle": "Select an Xbox .iso / .xiso image or choose an existing data/ folder.",
        "setup_status_detected": "Detected existing data/ folder ({n} .dar files). You can extract an ISO or continue with it.",
        "setup_btn_use_detected": "Use detected data/ folder ({n} .dar)",
        "setup_dlg_iso": "Select Castlevania: Curse of Darkness (Xbox) ISO / XISO",
        "setup_dlg_dest": "Select folder where game files will be extracted",
        "setup_dlg_existing": "Select existing folder containing .dar files",
        "setup_err_no_iso": "Please select a valid Xbox .iso or .xiso file first.",
        "setup_err_no_dest": "Please select a valid destination folder.",
        "setup_err_no_dar": "No .dar files were found in the selected folder.\nPlease choose the 'data' folder containing .dar files.",
        "setup_extracting": "Extracting ISO: {files} files ({mb} MB) — {name}",
        "setup_done": "Extraction complete! {files} files ({mb} MB). Starting extractor...",
        "setup_cancelled": "ISO extraction cancelled.",
        "setup_failed": "ISO extraction failed:\n{err}",
        "setup_no_dar_after": "The ISO was extracted ({files} files), but no .dar files were found inside.\nMake sure this is a Castlevania: Curse of Darkness (Xbox) disc image.",
    },
    "es": {
        "app_title": "Castlevania: Curse of Darkness — Extractor 3D (.glb / .obj / .png)",
        "header_title": "CASTLEVANIA: CURSE OF DARKNESS — EXTRACTOR 3D",
        "header_sub": "Personajes · Jefes · Enemigos · Innocent Devils · Armas · Escenarios · Mapas Unificados",
        "btn_extract_iso_top": "Extraer ISO...",
        "lbl_language": "Idioma:",
        "lbl_data_dir": "Carpeta data (.dar):",
        "lbl_out_dir": "Carpeta de destino:",
        "btn_browse": "Examinar...",
        "btn_reload": "Recargar",
        "btn_open_out": "Abrir destino",
        "tab_all": "Todos",
        "lbl_search": "Buscar (archivo o nombre):",
        "btn_sel_all": "Sel. todo",
        "btn_clear_sel": "Limpiar sel.",
        "lbl_zone_filter": "Filtrar por zona:",
        "zone_all": "Todas las zonas",
        "btn_zone_all": "Todas",
        "col_file": "Archivo .dar",
        "col_label": "Nombre / Descripción",
        "col_cat": "Categoría / Zona",
        "col_size": "Tamaño",
        "count_fmt": "Mostrando {vis} de {tot} archivos .dar  (Ctrl/Shift para selección múltiple)",
        "sec_format": "Formato de exportación",
        "fmt_glb": "GLB (Rig + Animaciones + PBR)",
        "fmt_obj": "OBJ + MTL + PNG (Estático)",
        "fmt_both": "Ambos (GLB + OBJ + PNG)",
        "fmt_png": "Solo Texturas (.png)",
        "sec_scale": "Escala y Animación",
        "lbl_scale": "Escala 3D:",
        "scale_vals": (
            "0.005 (Metros - Realista)",
            "0.01 (Centímetros / 100)",
            "1.0 (Unidades originales)",
        ),
        "lbl_fps": "FPS de animaciones (.anm):",
        "chk_keep_raw": "Guardar subarchivos crudos (raw/)",
        "btn_extract_sel": "Extraer seleccionados",
        "btn_extract_cat": "Extraer vista actual (lote)",
        "sec_unified": "Mapa Unificado de Área (3D)",
        "unified_desc": "Une todas las salas de un área en 1 solo mapa\ninterconectado (.glb / .obj) con coordenadas reales.",
        "unified_rooms_fmt": "{zname} [{code}] ({n} salas)",
        "chk_save_warp": "Incluir Save / Warp Rooms (mcmn002/003)",
        "btn_unify": "Unificar Área en 1 Mapa 3D",
        "btn_cancel": "Cancelar proceso",
        "btn_clear_log": "Limpiar log",
        "status_ready": "Listo. Selecciona archivos .dar o unifica un área completa en 3D.",
        "status_cancelling": "Cancelando tras el archivo actual...",
        "dlg_data_title": "Seleccionar carpeta data con archivos .dar",
        "dlg_out_title": "Seleccionar carpeta de destino",
        "msg_no_sel_title": "Sin selección",
        "msg_no_sel": "Selecciona uno o más archivos .dar en la lista primero.",
        "msg_empty_title": "Lista vacía",
        "msg_empty": "No hay archivos .dar visibles en la categoría/búsqueda actual.",
        "msg_batch_title": "Confirmar extracción por lotes",
        "msg_batch": "Se van a procesar {n} archivos .dar de la vista actual.\n¿Deseas continuar?",
        "msg_bad_data_title": "Carpeta inválida",
        "msg_bad_data": "Selecciona una carpeta data (.dar) válida primero.",
        "msg_bad_out_title": "Destino inválido",
        "msg_bad_out": "Selecciona una carpeta de destino válida.",
        "msg_bad_area_title": "Área inválida",
        "msg_bad_area": "Selecciona un área válida para unificar.",
        "log_scanned": "[INFO] Carpeta escaneada: {dir} -> {n} archivos .dar detectados.",
        "log_open_err": "[ERROR] No se pudo abrir la carpeta: {err}",
        "log_start_batch": "=== Iniciando extracción de {label} | formato={fmt} | escala={scale} | fps={fps} ===",
        "log_start_unify": "=== Unificando área '{area}' [{code}] ({n} salas) | formato={fmt} | escala={scale} ===",
        "log_cancelled": "[INFO] Extracción cancelada por el usuario.",
        "status_proc": "Procesando [{cur}/{tot}]: {name} — {label}",
        "status_unify": "Unificando {area} [{cur}/{tot}]: {msg}",
        "summary_batch": "[COMPLETADO en {t:.1f}s] Exportados={ok}, omitidos={skip}, errores={err} | PNG={png}, Modelos={mdl} (GLB={glb}, Clips ANM={anm})",
        "summary_unify": "[MAPA UNIFICADO en {t:.1f}s] {area} ({code}): {rooms} salas, {pngs} PNG únicos, {tris} triángulos -> {out}",
        "unify_cancel_done": "Unificación cancelada o sin resultado.",
        "unify_err": "[ERROR] Al unificar '{area}': {err}",
        "sel_label": "{n} seleccionado(s)",
        "view_label": "vista '{tab}' ({n})",
        # Asistente de primer inicio (ISO Xbox)
        "setup_win_title": "Configuración Inicial — Extraer ISO de Xbox",
        "setup_heading": "CONFIGURACIÓN INICIAL DEL JUEGO (ISO XBOX)",
        "setup_desc": (
            "Antes de comenzar, selecciona la imagen de disco (.iso / .xiso) de Castlevania: Curse of Darkness (Xbox)\n"
            "para extraer la carpeta data/ con los archivos .dar. Este paso solo se ejecuta una vez.\n"
            "Tu archivo ISO original se abre en modo solo lectura y NUNCA será modificado."
        ),
        "setup_lbl_iso": "Archivo Xbox ISO / XISO:",
        "setup_lbl_dest": "Extraer archivos del juego en:",
        "setup_btn_iso": "Elegir ISO...",
        "setup_btn_extract": "Extraer ISO y Comenzar",
        "setup_btn_existing": "Ya tengo la carpeta data/ extraída...",
        "setup_btn_cancel_ext": "Cancelar Extracción",
        "setup_status_idle": "Selecciona una imagen Xbox .iso / .xiso o una carpeta data/ ya extraída.",
        "setup_status_detected": "Se detectó una carpeta data/ existente ({n} archivos .dar). Puedes extraer una ISO o usarla.",
        "setup_btn_use_detected": "Usar carpeta data/ detectada ({n} .dar)",
        "setup_dlg_iso": "Seleccionar ISO / XISO de Castlevania: Curse of Darkness (Xbox)",
        "setup_dlg_dest": "Seleccionar carpeta donde se extraerán los archivos del juego",
        "setup_dlg_existing": "Seleccionar carpeta existente que contiene los archivos .dar",
        "setup_err_no_iso": "Por favor selecciona un archivo Xbox .iso o .xiso válido primero.",
        "setup_err_no_dest": "Por favor selecciona una carpeta de destino válida.",
        "setup_err_no_dar": "No se encontraron archivos .dar en la carpeta seleccionada.\nElige la carpeta 'data' que contiene los .dar.",
        "setup_extracting": "Extrayendo ISO: {files} archivos ({mb} MB) — {name}",
        "setup_done": "¡Extracción completada! {files} archivos ({mb} MB). Iniciando extractor...",
        "setup_cancelled": "Extracción de ISO cancelada.",
        "setup_failed": "Error al extraer la ISO:\n{err}",
        "setup_no_dar_after": "La ISO se extrajo ({files} archivos), pero no se encontraron archivos .dar.\nAsegúrate de que sea una imagen de Castlevania: Curse of Darkness (Xbox).",
    },
}


def _enable_hidpi():
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CastlevaniaCOD.Extractor3D")
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _app_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _config_path() -> str:
    return os.path.join(_app_base_dir(), CONFIG_FILENAME)


def load_config() -> dict:
    cfg = {
        "language": "en",
        "setup_completed": False,
        "data_dir": "",
        "out_dir": "",
    }
    path = _config_path()
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    if cfg.get("language") not in ("en", "es"):
        cfg["language"] = "en"
    return cfg


def save_config(cfg: dict):
    path = _config_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def _get_resource_path(filename: str) -> str:
    """Resolves a bundled PyInstaller (_MEIPASS) resource or local file next to the app."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, filename))
    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), filename))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), filename))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return ""


def _apply_window_icon(win: tk.Misc) -> tuple:
    """Applies castlevania.ico to a Tk/Toplevel window. Returns (icon_path, loaded_bool)."""
    icon_path = _get_resource_path("castlevania.ico")
    loaded = False
    if icon_path:
        try:
            win.iconbitmap(default=icon_path)
            loaded = True
        except Exception:
            pass
        try:
            win.iconbitmap(icon_path)
            loaded = True
        except Exception:
            pass
    return icon_path, loaded


def _find_default_data_dir() -> str:
    """Automatically locates a local assets/data folder containing .dar archives, or ''."""
    base_dir = _app_base_dir()
    bases = [base_dir, os.path.dirname(base_dir), os.getcwd()]
    rel_candidates = (
        "",
        "data",
        os.path.join("Game_Assets", "data"),
        os.path.join("assets", "data"),
        os.path.join("CastlevaniaCOD-PC", "assets", "data"),
    )
    seen = set()
    for base in bases:
        for rel in rel_candidates:
            cand = os.path.abspath(os.path.join(base, rel)) if rel else os.path.abspath(base)
            if cand in seen or not os.path.isdir(cand):
                continue
            seen.add(cand)
            if glob.glob(os.path.join(cand, "*.dar")):
                return cand
    return ""


def _default_output_dir() -> str:
    return os.path.join(_app_base_dir(), "Exported_Assets")


def _default_iso_extract_dir() -> str:
    return os.path.join(_app_base_dir(), "Game_Assets")


def _fmt_size(n_bytes: int) -> str:
    if n_bytes >= 1024 * 1024:
        return f"{n_bytes / (1024 * 1024):.2f} MB"
    return f"{n_bytes / 1024:.1f} KB"


def _configure_dark_styles(widget: tk.Misc):
    style = ttk.Style(widget)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    style.configure("TFrame", background=BG_MAIN)
    style.configure("Panel.TFrame", background=BG_PANEL)
    style.configure("TLabel", background=BG_MAIN, foreground=FG_TEXT, font=("Segoe UI", 9))
    style.configure("Panel.TLabel", background=BG_PANEL, foreground=FG_TEXT, font=("Segoe UI", 9))
    style.configure("GoldPanel.TLabel", background=BG_PANEL, foreground=GOLD, font=("Segoe UI Semibold", 10))
    style.configure("Muted.TLabel", background=BG_PANEL, foreground=FG_MUTED, font=("Segoe UI", 8))
    style.configure("Header.TLabel", background=BG_MAIN, foreground=GOLD, font=("Segoe UI Semibold", 13))
    style.configure("SubHeader.TLabel", background=BG_MAIN, foreground=FG_MUTED, font=("Segoe UI", 9))

    style.configure(
        "Accent.TButton",
        background=ACCENT,
        foreground="#ffffff",
        font=("Segoe UI Semibold", 9),
        padding=(12, 6),
        borderwidth=0,
    )
    style.map(
        "Accent.TButton",
        background=[("active", ACCENT_HOVER), ("disabled", "#4a2a30")],
        foreground=[("disabled", "#999999")],
    )

    style.configure(
        "Gold.TButton",
        background=GOLD_DARK,
        foreground="#ffffff",
        font=("Segoe UI Semibold", 9),
        padding=(12, 6),
        borderwidth=0,
    )
    style.map(
        "Gold.TButton",
        background=[("active", GOLD_HOVER), ("disabled", "#3d3320")],
        foreground=[("disabled", "#888888")],
    )

    style.configure(
        "Dark.TButton",
        background=BG_INPUT,
        foreground=FG_TEXT,
        font=("Segoe UI", 9),
        padding=(10, 5),
        borderwidth=0,
    )
    style.map(
        "Dark.TButton",
        background=[("active", "#2e344a"), ("disabled", "#1c1f2b")],
        foreground=[("disabled", "#666c80")],
    )

    style.configure(
        "Tab.TButton",
        background=BG_PANEL,
        foreground=FG_MUTED,
        font=("Segoe UI", 9),
        padding=(8, 5),
        borderwidth=0,
    )
    style.map("Tab.TButton", background=[("active", "#262b3d")], foreground=[("active", FG_TEXT)])

    style.configure(
        "ActiveTab.TButton",
        background=ACCENT,
        foreground="#ffffff",
        font=("Segoe UI Semibold", 9),
        padding=(8, 5),
        borderwidth=0,
    )
    style.map("ActiveTab.TButton", background=[("active", ACCENT_HOVER)])

    style.configure("Dark.TRadiobutton", background=BG_PANEL, foreground=FG_TEXT, font=("Segoe UI", 9))
    style.map("Dark.TRadiobutton", background=[("active", BG_PANEL)])

    style.configure("Dark.TCheckbutton", background=BG_PANEL, foreground=FG_TEXT, font=("Segoe UI", 9))
    style.map("Dark.TCheckbutton", background=[("active", BG_PANEL)])

    style.configure(
        "TCombobox",
        fieldbackground=BG_INPUT,
        background=BG_INPUT,
        foreground=FG_TEXT,
        arrowcolor=GOLD,
        bordercolor=BORDER,
        selectbackground="#3c2330",
        selectforeground="#ffffff",
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", BG_INPUT)],
        foreground=[("readonly", FG_TEXT)],
    )

    style.configure(
        "Dark.Treeview",
        background=BG_LIST,
        foreground=FG_TEXT,
        fieldbackground=BG_LIST,
        borderwidth=0,
        rowheight=24,
        font=("Segoe UI", 9),
    )
    style.configure(
        "Dark.Treeview.Heading",
        background=BG_INPUT,
        foreground=GOLD,
        font=("Segoe UI Semibold", 9),
        borderwidth=0,
    )
    style.map(
        "Dark.Treeview",
        background=[("selected", "#3c2330")],
        foreground=[("selected", "#ffffff")],
    )

    style.configure(
        "Red.Horizontal.TProgressbar",
        troughcolor=BG_INPUT,
        background=ACCENT,
        borderwidth=0,
        thickness=10,
    )


class IsoSetupDialog(tk.Toplevel):
    """
    First-time setup dialog that asks for the original Xbox ISO/XISO image, extracts the
    game's files (including `data/*.dar`) via `core.extract_xbox_iso`, and saves the
    extracted path so the wizard only runs once.
    """

    def __init__(self, parent: tk.Misc, lang: str = "en", detected_data_dir: str = "", allow_cancel_close: bool = True):
        super().__init__(parent)
        self.lang = lang if lang in STRINGS else "en"
        self.detected_data_dir = detected_data_dir
        self.detected_dar_count = (
            len(glob.glob(os.path.join(detected_data_dir, "*.dar")))
            if detected_data_dir and os.path.isdir(detected_data_dir)
            else 0
        )
        self.result_data_dir = ""
        self.completed = False

        self.worker = None
        self.cancel_event = threading.Event()
        self.q = queue.Queue()

        self.configure(bg=BG_MAIN)
        self.resizable(False, False)
        self.icon_path, self.icon_loaded = _apply_window_icon(self)

        self.var_lang_disp = tk.StringVar(value=LANG_CODE_TO_LABEL[self.lang])
        self.var_iso = tk.StringVar(value="")
        self.var_dest = tk.StringVar(value=_default_iso_extract_dir())
        self.var_status = tk.StringVar(value="")

        self._build_ui()
        self._apply_texts()

        # Center on screen
        self.update_idletasks()
        w, h = max(690, self.winfo_reqwidth()), max(360, self.winfo_reqheight())
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

        if allow_cancel_close:
            self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._poll)

    def _tr(self, key: str, **kw) -> str:
        text = STRINGS[self.lang].get(key, STRINGS["en"].get(key, key))
        return text.format(**kw) if kw else text

    def _build_ui(self):
        # Top bar with heading + EN/ES selector
        top = ttk.Frame(self, padding=(16, 12, 16, 6))
        top.pack(fill=tk.X)
        self.lbl_heading = ttk.Label(top, text="", style="Header.TLabel")
        self.lbl_heading.pack(side=tk.LEFT)

        lang_box = ttk.Frame(top)
        lang_box.pack(side=tk.RIGHT)
        self.lbl_lang = ttk.Label(lang_box, text="", style="SubHeader.TLabel")
        self.lbl_lang.pack(side=tk.LEFT, padx=(0, 6))
        self.cb_lang = ttk.Combobox(
            lang_box,
            textvariable=self.var_lang_disp,
            state="readonly",
            width=10,
            values=[lbl for _, lbl in LANG_OPTIONS],
        )
        self.cb_lang.pack(side=tk.LEFT)
        self.cb_lang.bind("<<ComboboxSelected>>", self._on_lang_changed)

        # Main card
        card = ttk.Frame(self, style="Panel.TFrame", padding=16)
        card.pack(fill=tk.BOTH, expand=True, padx=16, pady=(0, 14))
        card.columnconfigure(1, weight=1)

        self.lbl_desc = ttk.Label(card, text="", style="Panel.TLabel", justify=tk.LEFT)
        self.lbl_desc.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        self.lbl_iso = ttk.Label(card, text="", style="Panel.TLabel")
        self.lbl_iso.grid(row=1, column=0, sticky="w", padx=(0, 8), pady=5)
        self.ent_iso = tk.Entry(
            card, textvariable=self.var_iso, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, font=("Consolas", 9),
        )
        self.ent_iso.grid(row=1, column=1, sticky="ew", ipady=5, padx=(0, 8), pady=5)
        self.btn_iso = ttk.Button(card, text="", style="Dark.TButton", command=self._browse_iso)
        self.btn_iso.grid(row=1, column=2, pady=5)

        self.lbl_dest = ttk.Label(card, text="", style="Panel.TLabel")
        self.lbl_dest.grid(row=2, column=0, sticky="w", padx=(0, 8), pady=5)
        self.ent_dest = tk.Entry(
            card, textvariable=self.var_dest, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, font=("Consolas", 9),
        )
        self.ent_dest.grid(row=2, column=1, sticky="ew", ipady=5, padx=(0, 8), pady=5)
        self.btn_dest = ttk.Button(card, text="", style="Dark.TButton", command=self._browse_dest)
        self.btn_dest.grid(row=2, column=2, pady=5)

        self.progress = ttk.Progressbar(card, mode="indeterminate", style="Red.Horizontal.TProgressbar")
        self.progress.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(14, 6))

        self.lbl_status = ttk.Label(card, textvariable=self.var_status, style="Muted.TLabel")
        self.lbl_status.grid(row=4, column=0, columnspan=3, sticky="w", pady=(0, 14))

        btn_row = ttk.Frame(card, style="Panel.TFrame")
        btn_row.grid(row=5, column=0, columnspan=3, sticky="ew")

        self.btn_extract = ttk.Button(btn_row, text="", style="Accent.TButton", command=self._start_extract)
        self.btn_extract.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_cancel = ttk.Button(
            btn_row, text="", style="Dark.TButton", command=self._cancel_extract, state=tk.DISABLED
        )
        self.btn_cancel.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_existing = ttk.Button(btn_row, text="", style="Dark.TButton", command=self._choose_existing)
        self.btn_existing.pack(side=tk.RIGHT)

        self.btn_use_detected = None
        if self.detected_dar_count > 0:
            self.btn_use_detected = ttk.Button(
                card, text="", style="Gold.TButton", command=self._use_detected
            )
            self.btn_use_detected.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(10, 0))

    def _apply_texts(self):
        self.title(f"{self._tr('setup_win_title')} ({APP_VERSION})")
        self.lbl_heading.configure(text=self._tr("setup_heading"))
        self.lbl_lang.configure(text=self._tr("lbl_language"))
        self.lbl_desc.configure(text=self._tr("setup_desc"))
        self.lbl_iso.configure(text=self._tr("setup_lbl_iso"))
        self.lbl_dest.configure(text=self._tr("setup_lbl_dest"))
        self.btn_iso.configure(text=self._tr("setup_btn_iso"))
        self.btn_dest.configure(text=self._tr("btn_browse"))
        self.btn_extract.configure(text=self._tr("setup_btn_extract"))
        self.btn_cancel.configure(text=self._tr("setup_btn_cancel_ext"))
        self.btn_existing.configure(text=self._tr("setup_btn_existing"))
        if self.btn_use_detected is not None:
            self.btn_use_detected.configure(text=self._tr("setup_btn_use_detected", n=self.detected_dar_count))
        if not (self.worker and self.worker.is_alive()):
            if self.detected_dar_count > 0:
                self.var_status.set(self._tr("setup_status_detected", n=self.detected_dar_count))
            else:
                self.var_status.set(self._tr("setup_status_idle"))

    def _on_lang_changed(self, _event=None):
        code = LANG_LABEL_TO_CODE.get(self.var_lang_disp.get(), "en")
        if code != self.lang:
            self.lang = code
            self._apply_texts()

    def _browse_iso(self):
        chosen = filedialog.askopenfilename(
            parent=self,
            title=self._tr("setup_dlg_iso"),
            filetypes=[("Xbox ISO / XISO", "*.iso *.xiso"), ("All files", "*.*")],
        )
        if chosen:
            self.var_iso.set(chosen)

    def _browse_dest(self):
        chosen = filedialog.askdirectory(
            parent=self,
            title=self._tr("setup_dlg_dest"),
            initialdir=self.var_dest.get() or _app_base_dir(),
        )
        if chosen:
            self.var_dest.set(chosen)

    def _use_detected(self):
        self.result_data_dir = self.detected_data_dir
        self.completed = True
        self.destroy()

    def _choose_existing(self):
        chosen = filedialog.askdirectory(
            parent=self,
            title=self._tr("setup_dlg_existing"),
            initialdir=self.detected_data_dir or _app_base_dir(),
        )
        if not chosen:
            return
        # Allow picking either the parent folder (containing data/) or data/ directly
        data_cand = chosen
        if not glob.glob(os.path.join(data_cand, "*.dar")):
            sub = os.path.join(chosen, "data")
            if os.path.isdir(sub) and glob.glob(os.path.join(sub, "*.dar")):
                data_cand = sub
        if not glob.glob(os.path.join(data_cand, "*.dar")):
            messagebox.showwarning(self._tr("msg_bad_data_title"), self._tr("setup_err_no_dar"), parent=self)
            return
        self.result_data_dir = os.path.abspath(data_cand)
        self.completed = True
        self.destroy()

    def _set_busy(self, busy: bool):
        st = tk.DISABLED if busy else tk.NORMAL
        self.btn_extract.configure(state=st)
        self.btn_iso.configure(state=st)
        self.btn_dest.configure(state=st)
        self.btn_existing.configure(state=st)
        if self.btn_use_detected is not None:
            self.btn_use_detected.configure(state=st)
        self.btn_cancel.configure(state=tk.NORMAL if busy else tk.DISABLED)
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _start_extract(self):
        iso_path = self.var_iso.get().strip()
        dest_dir = self.var_dest.get().strip()
        if not iso_path or not os.path.isfile(iso_path):
            messagebox.showerror(self._tr("msg_bad_data_title"), self._tr("setup_err_no_iso"), parent=self)
            return
        if not dest_dir:
            messagebox.showerror(self._tr("msg_bad_out_title"), self._tr("setup_err_no_dest"), parent=self)
            return

        self.cancel_event.clear()
        self._set_busy(True)
        self.worker = threading.Thread(
            target=self._worker_extract,
            args=(iso_path, dest_dir),
            daemon=True,
        )
        self.worker.start()

    def _cancel_extract(self):
        self.cancel_event.set()
        self.var_status.set(self._tr("status_cancelling"))

    def _worker_extract(self, iso_path: str, dest_dir: str):
        try:
            res = core.extract_xbox_iso(
                iso_path,
                dest_dir,
                progress_cb=lambda files, b, name: self.q.put(("prog", files, b, name)),
                cancel_event=self.cancel_event,
            )
            self.q.put(("done", res))
        except Exception as exc:
            self.q.put(("err", str(exc)))

    def _poll(self):
        try:
            while True:
                kind, *payload = self.q.get_nowait()
                if kind == "prog":
                    files, total_b, name = payload
                    self.var_status.set(
                        self._tr("setup_extracting", files=files, mb=total_b // (1024 * 1024), name=name)
                    )
                elif kind == "done":
                    self._set_busy(False)
                    res = payload[0]
                    if res.get("cancelled"):
                        self.var_status.set(self._tr("setup_cancelled"))
                    elif not res.get("data_dir"):
                        self.var_status.set(self._tr("setup_cancelled"))
                        messagebox.showerror(
                            self._tr("msg_bad_data_title"),
                            self._tr("setup_no_dar_after", files=res.get("files", 0)),
                            parent=self,
                        )
                    else:
                        self.var_status.set(
                            self._tr("setup_done", files=res["files"], mb=res["bytes"] // (1024 * 1024))
                        )
                        self.result_data_dir = res["data_dir"]
                        self.completed = True
                        self.after(250, self.destroy)
                        return
                elif kind == "err":
                    self._set_busy(False)
                    self.var_status.set(self._tr("setup_cancelled"))
                    messagebox.showerror(
                        self._tr("msg_bad_data_title"),
                        self._tr("setup_failed", err=payload[0]),
                        parent=self,
                    )
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(80, self._poll)

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            self.cancel_event.set()
        self.completed = False
        self.destroy()


class ExtractorApp(tk.Tk):
    def __init__(self, initial_config: dict = None, skip_first_run_setup: bool = False):
        super().__init__()
        self.cfg = dict(initial_config) if initial_config is not None else load_config()
        self.lang = self.cfg.get("language", "en")
        if self.lang not in STRINGS:
            self.lang = "en"

        self.geometry("1280x790")
        self.minsize(1140, 660)
        self.configure(bg=BG_MAIN)
        self.icon_path, self.icon_loaded = _apply_window_icon(self)
        _configure_dark_styles(self)

        # First-run Xbox ISO setup wizard (executes once before starting the main app)
        self.setup_aborted = False
        if not skip_first_run_setup and not self.cfg.get("setup_completed", False):
            self.withdraw()
            detected = _find_default_data_dir()
            dlg = IsoSetupDialog(self, lang=self.lang, detected_data_dir=detected)
            self.wait_window(dlg)
            self.lang = dlg.lang
            if not dlg.completed:
                self.setup_aborted = True
                return
            self.cfg["language"] = self.lang
            self.cfg["setup_completed"] = True
            self.cfg["data_dir"] = dlg.result_data_dir
            save_config(self.cfg)
            self.deiconify()

        self.all_dars = []          # dicts: {name, path, category, zone_code, size}
        self.visible_dars = []      # filtered view
        self.cat_counts = {t: 0 for t in TABS}
        self.zone_counts = {}
        self.active_tab = TAB_ALL
        self.active_zone_code = ""
        self.active_unified_code = core.UNIFIED_AREA_ORDER[0] if core.UNIFIED_AREA_ORDER else ""
        self.tab_buttons = {}
        self.zone_display_to_code = {}
        self.unified_display_to_code = {}
        self.unified_code_to_display = {}

        self.worker_thread = None
        self.cancel_event = threading.Event()
        self.msg_queue = queue.Queue()

        saved_data = self.cfg.get("data_dir", "")
        default_data = saved_data if (saved_data and os.path.isdir(saved_data)) else (_find_default_data_dir() or _app_base_dir())
        saved_out = self.cfg.get("out_dir", "")
        default_out = saved_out if saved_out else _default_output_dir()

        self.var_lang_disp = tk.StringVar(value=LANG_CODE_TO_LABEL[self.lang])
        self.var_data_dir = tk.StringVar(value=default_data)
        self.var_out_dir = tk.StringVar(value=default_out)
        self.var_search = tk.StringVar(value="")
        self.var_zone = tk.StringVar(value="")
        self.var_format = tk.StringVar(value="both")
        self.var_scale = tk.StringVar(value=STRINGS[self.lang]["scale_vals"][0])
        self.var_fps = tk.StringVar(value="60")
        self.var_keep_raw = tk.BooleanVar(value=False)
        self.var_unified_area = tk.StringVar(value="")
        self.var_include_save_warp = tk.BooleanVar(value=True)
        self.var_status = tk.StringVar(value=self._tr("status_ready"))

        self._build_ui()
        self._apply_language(initial=True)

        self.var_search.trace_add("write", lambda *_: self._refresh_list())
        self.scan_data_dir()
        self.after(80, self._poll_queue)

    def _tr(self, key: str, **kw) -> str:
        text = STRINGS[self.lang].get(key, STRINGS["en"].get(key, key))
        return text.format(**kw) if kw else text

    def _tab_label(self, tab_key: str) -> str:
        if tab_key == TAB_ALL:
            return self._tr("tab_all")
        return core.get_category_label(tab_key, self.lang)

    def _build_ui(self):
        # --- Header bar (title + Extract ISO + EN/ES language switcher) ---
        top = ttk.Frame(self, padding=(14, 10, 14, 6))
        top.pack(fill=tk.X)
        self.lbl_header = ttk.Label(top, text="", style="Header.TLabel")
        self.lbl_header.pack(side=tk.LEFT)

        right_hdr = ttk.Frame(top)
        right_hdr.pack(side=tk.RIGHT)
        self.btn_iso_top = ttk.Button(right_hdr, text="", style="Gold.TButton", command=self._open_iso_wizard)
        self.btn_iso_top.pack(side=tk.LEFT, padx=(0, 10))
        self.lbl_lang = ttk.Label(right_hdr, text="", style="SubHeader.TLabel")
        self.lbl_lang.pack(side=tk.LEFT, padx=(0, 6))
        self.cb_lang = ttk.Combobox(
            right_hdr,
            textvariable=self.var_lang_disp,
            state="readonly",
            width=10,
            values=[lbl for _, lbl in LANG_OPTIONS],
        )
        self.cb_lang.pack(side=tk.LEFT)
        self.cb_lang.bind("<<ComboboxSelected>>", self._on_language_selected)

        sub_bar = ttk.Frame(self, padding=(14, 0, 14, 6))
        sub_bar.pack(fill=tk.X)
        self.lbl_subheader = ttk.Label(sub_bar, text="", style="SubHeader.TLabel")
        self.lbl_subheader.pack(side=tk.LEFT)

        # --- Folder selectors ---
        paths = ttk.Frame(self, style="Panel.TFrame", padding=(12, 8))
        paths.pack(fill=tk.X, padx=14, pady=(0, 8))
        paths.columnconfigure(1, weight=1)

        self.lbl_data_dir = ttk.Label(paths, text="", style="Panel.TLabel")
        self.lbl_data_dir.grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        ent_data = tk.Entry(
            paths, textvariable=self.var_data_dir, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, font=("Consolas", 9),
        )
        ent_data.grid(row=0, column=1, sticky="ew", ipady=4, padx=(0, 8), pady=3)
        self.btn_browse_data = ttk.Button(paths, text="", style="Dark.TButton", command=self._browse_data)
        self.btn_browse_data.grid(row=0, column=2, padx=(0, 6), pady=3)
        self.btn_reload = ttk.Button(paths, text="", style="Dark.TButton", command=self.scan_data_dir)
        self.btn_reload.grid(row=0, column=3, pady=3)

        self.lbl_out_dir = ttk.Label(paths, text="", style="Panel.TLabel")
        self.lbl_out_dir.grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        ent_out = tk.Entry(
            paths, textvariable=self.var_out_dir, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, font=("Consolas", 9),
        )
        ent_out.grid(row=1, column=1, sticky="ew", ipady=4, padx=(0, 8), pady=3)
        self.btn_browse_out = ttk.Button(paths, text="", style="Dark.TButton", command=self._browse_out)
        self.btn_browse_out.grid(row=1, column=2, padx=(0, 6), pady=3)
        self.btn_open_out = ttk.Button(paths, text="", style="Dark.TButton", command=self._open_out_dir)
        self.btn_open_out.grid(row=1, column=3, pady=3)

        # --- Category tabs ---
        tab_bar = ttk.Frame(self, padding=(14, 0, 14, 6))
        tab_bar.pack(fill=tk.X)
        self.tab_bar = tab_bar
        for tkey in TABS:
            btn = ttk.Button(
                tab_bar,
                text=self._tab_label(tkey),
                style="ActiveTab.TButton" if tkey == self.active_tab else "Tab.TButton",
                command=lambda n=tkey: self._select_tab(n),
            )
            btn.pack(side=tk.LEFT, padx=(0, 4))
            self.tab_buttons[tkey] = btn

        # --- Main body: List (left) + Scrollable export options (right) ---
        mid = ttk.Frame(self, padding=(14, 0, 14, 8))
        mid.pack(fill=tk.BOTH, expand=True)
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=0, minsize=336)
        mid.rowconfigure(0, weight=1)

        # Left panel: Search + Zone filter (Maps tab) + Treeview
        left = ttk.Frame(mid, style="Panel.TFrame", padding=10)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.rowconfigure(2, weight=1)
        left.columnconfigure(0, weight=1)

        search_row = ttk.Frame(left, style="Panel.TFrame")
        search_row.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        search_row.columnconfigure(1, weight=1)
        self.lbl_search = ttk.Label(search_row, text="", style="Panel.TLabel")
        self.lbl_search.grid(row=0, column=0, padx=(0, 6))
        ent_search = tk.Entry(
            search_row, textvariable=self.var_search, bg=BG_INPUT, fg=FG_TEXT,
            insertbackground=FG_TEXT, relief=tk.FLAT, font=("Segoe UI", 9),
        )
        ent_search.grid(row=0, column=1, sticky="ew", ipady=4, padx=(0, 8))
        self.btn_sel_all = ttk.Button(search_row, text="", style="Dark.TButton", command=self._select_all_visible)
        self.btn_sel_all.grid(row=0, column=2, padx=(0, 4))
        self.btn_clear_sel = ttk.Button(search_row, text="", style="Dark.TButton", command=self._clear_selection)
        self.btn_clear_sel.grid(row=0, column=3)

        # Zone sub-filter (visible only on Maps & Stages tab)
        self.zone_bar = ttk.Frame(left, style="Panel.TFrame")
        self.zone_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.zone_bar.columnconfigure(1, weight=1)
        self.lbl_zone = ttk.Label(self.zone_bar, text="", style="GoldPanel.TLabel", font=("Segoe UI Semibold", 9))
        self.lbl_zone.grid(row=0, column=0, padx=(0, 8))
        self.cb_zone = ttk.Combobox(self.zone_bar, textvariable=self.var_zone, state="readonly")
        self.cb_zone.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.cb_zone.bind("<<ComboboxSelected>>", self._on_zone_selected)
        self.btn_zone_all = ttk.Button(self.zone_bar, text="", style="Dark.TButton", command=self._reset_zone_filter)
        self.btn_zone_all.grid(row=0, column=2)
        self.zone_bar.grid_remove()

        tree_frame = ttk.Frame(left, style="Panel.TFrame")
        tree_frame.grid(row=2, column=0, sticky="nsew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            tree_frame,
            columns=("file", "label", "category", "size"),
            show="headings",
            selectmode="extended",
            style="Dark.Treeview",
            height=6,
        )
        self.tree.column("file", width=185, minwidth=130, anchor="w")
        self.tree.column("label", width=330, minwidth=210, anchor="w")
        self.tree.column("category", width=195, minwidth=140, anchor="w")
        self.tree.column("size", width=85, minwidth=70, anchor="e")
        self.tree.grid(row=0, column=0, sticky="nsew")

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        vsb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=vsb.set)

        self.lbl_count = ttk.Label(left, text="", style="Muted.TLabel")
        self.lbl_count.grid(row=3, column=0, sticky="w", pady=(6, 0))

        # Right panel: Scrollable container (Export options + Individual/Batch + Unified Area Map)
        right_outer = ttk.Frame(mid, style="Panel.TFrame")
        right_outer.grid(row=0, column=1, sticky="nsew")
        right_outer.rowconfigure(0, weight=1)
        right_outer.columnconfigure(0, weight=1)

        self.right_canvas = tk.Canvas(
            right_outer,
            bg=BG_PANEL,
            highlightthickness=0,
            bd=0,
            width=318,
            height=1,
        )
        self.right_canvas.grid(row=0, column=0, sticky="nsew")

        right_vsb = ttk.Scrollbar(right_outer, orient="vertical", command=self.right_canvas.yview)
        right_vsb.grid(row=0, column=1, sticky="ns")
        self.right_canvas.configure(yscrollcommand=right_vsb.set)
        self.right_vsb = right_vsb

        right = ttk.Frame(self.right_canvas, style="Panel.TFrame", padding=12)
        self._right_win_id = self.right_canvas.create_window((0, 0), window=right, anchor="nw")

        def _sync_right_scrollregion(_event=None):
            self.right_canvas.configure(scrollregion=self.right_canvas.bbox("all"))

        def _sync_right_width(event):
            self.right_canvas.itemconfigure(self._right_win_id, width=event.width)

        def _on_right_mousewheel(event):
            bbox = self.right_canvas.bbox("all")
            if not bbox:
                return
            if bbox[3] - bbox[1] > self.right_canvas.winfo_height():
                step = -1 if event.delta > 0 else 1
                self.right_canvas.yview_scroll(step, "units")

        right.bind("<Configure>", _sync_right_scrollregion)
        self.right_canvas.bind("<Configure>", _sync_right_width)
        self._bind_right_mousewheel = lambda w: w.bind("<MouseWheel>", _on_right_mousewheel)
        self._bind_right_mousewheel(self.right_canvas)
        self._bind_right_mousewheel(right)

        self.lbl_sec_fmt = ttk.Label(right, text="", style="Panel.TLabel", font=("Segoe UI Semibold", 10))
        self.lbl_sec_fmt.pack(anchor="w", pady=(0, 4))
        self.rb_formats = {}
        for key, val in (("fmt_glb", "glb"), ("fmt_obj", "obj"), ("fmt_both", "both"), ("fmt_png", "png")):
            rb = ttk.Radiobutton(right, text="", value=val, variable=self.var_format, style="Dark.TRadiobutton")
            rb.pack(anchor="w", pady=1)
            self.rb_formats[key] = rb

        ttk.Separator(right, orient="horizontal").pack(fill=tk.X, pady=8)

        self.lbl_sec_scale = ttk.Label(right, text="", style="Panel.TLabel", font=("Segoe UI Semibold", 10))
        self.lbl_sec_scale.pack(anchor="w", pady=(0, 4))

        self.lbl_scale = ttk.Label(right, text="", style="Muted.TLabel")
        self.lbl_scale.pack(anchor="w")
        self.cb_scale = ttk.Combobox(right, textvariable=self.var_scale, state="readonly")
        self.cb_scale.pack(fill=tk.X, pady=(2, 6))

        self.lbl_fps = ttk.Label(right, text="", style="Muted.TLabel")
        self.lbl_fps.pack(anchor="w")
        cb_fps = ttk.Combobox(right, textvariable=self.var_fps, state="readonly", values=("60", "30"))
        cb_fps.pack(fill=tk.X, pady=(2, 6))

        self.chk_raw = ttk.Checkbutton(right, text="", variable=self.var_keep_raw, style="Dark.TCheckbutton")
        self.chk_raw.pack(anchor="w", pady=(2, 6))

        ttk.Separator(right, orient="horizontal").pack(fill=tk.X, pady=6)

        self.btn_extract_sel = ttk.Button(right, text="", style="Accent.TButton", command=self._extract_selected)
        self.btn_extract_sel.pack(fill=tk.X, pady=(0, 5))

        self.btn_extract_cat = ttk.Button(right, text="", style="Dark.TButton", command=self._extract_category)
        self.btn_extract_cat.pack(fill=tk.X, pady=(0, 8))

        # Unified Full-Area 3D Map section
        ttk.Separator(right, orient="horizontal").pack(fill=tk.X, pady=6)
        self.lbl_sec_unified = ttk.Label(right, text="", style="GoldPanel.TLabel")
        self.lbl_sec_unified.pack(anchor="w", pady=(0, 2))
        self.lbl_unified_desc = ttk.Label(right, text="", style="Muted.TLabel", justify=tk.LEFT)
        self.lbl_unified_desc.pack(anchor="w", pady=(0, 6))

        self.cb_unified = ttk.Combobox(right, textvariable=self.var_unified_area, state="readonly")
        self.cb_unified.pack(fill=tk.X, pady=(0, 5))
        self.cb_unified.bind("<<ComboboxSelected>>", self._on_unified_selected)

        self.chk_sw = ttk.Checkbutton(right, text="", variable=self.var_include_save_warp, style="Dark.TCheckbutton")
        self.chk_sw.pack(anchor="w", pady=(0, 6))

        self.btn_unify_area = ttk.Button(right, text="", style="Gold.TButton", command=self._unify_selected_area)
        self.btn_unify_area.pack(fill=tk.X, pady=(0, 8))

        self.btn_cancel = ttk.Button(
            right, text="", style="Dark.TButton", command=self._cancel_extraction, state=tk.DISABLED
        )
        self.btn_cancel.pack(fill=tk.X)

        # Bind mousewheel scrolling to all widgets inside the scrollable right panel
        for child in right.winfo_children():
            self._bind_right_mousewheel(child)

        # --- Progress bar & log console ---
        bottom = ttk.Frame(self, style="Panel.TFrame", padding=(12, 8))
        bottom.pack(fill=tk.BOTH, padx=14, pady=(0, 12))
        bottom.columnconfigure(0, weight=1)

        prog_row = ttk.Frame(bottom, style="Panel.TFrame")
        prog_row.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        prog_row.columnconfigure(0, weight=1)
        ttk.Label(prog_row, textvariable=self.var_status, style="Panel.TLabel").grid(row=0, column=0, sticky="w")
        self.btn_clear_log = ttk.Button(prog_row, text="", style="Dark.TButton", command=self._clear_log)
        self.btn_clear_log.grid(row=0, column=1)

        self.progress = ttk.Progressbar(bottom, mode="determinate", style="Red.Horizontal.TProgressbar")
        self.progress.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        log_frame = ttk.Frame(bottom, style="Panel.TFrame")
        log_frame.grid(row=2, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)

        self.txt_log = tk.Text(
            log_frame,
            height=5,
            bg=BG_LOG,
            fg=FG_TEXT,
            relief=tk.FLAT,
            font=("Consolas", 9),
            state=tk.DISABLED,
            wrap=tk.NONE,
        )
        self.txt_log.grid(row=0, column=0, sticky="ew")
        log_vsb = ttk.Scrollbar(log_frame, orient="vertical", command=self.txt_log.yview)
        log_vsb.grid(row=0, column=1, sticky="ns")
        self.txt_log.configure(yscrollcommand=log_vsb.set)

        self.txt_log.tag_configure("ok", foreground=OK_GREEN)
        self.txt_log.tag_configure("err", foreground=ERR_RED)
        self.txt_log.tag_configure("info", foreground=INFO_BLUE)
        self.txt_log.tag_configure("gold", foreground=GOLD)

    # --- Language switching (EN / ES) ---

    def _on_language_selected(self, _event=None):
        code = LANG_LABEL_TO_CODE.get(self.var_lang_disp.get(), "en")
        self.set_language(code)

    def set_language(self, lang_code: str):
        if lang_code not in STRINGS:
            return
        self.lang = lang_code
        self.var_lang_disp.set(LANG_CODE_TO_LABEL[lang_code])
        self.cfg["language"] = lang_code
        save_config(self.cfg)
        self._apply_language(initial=False)

    def _apply_language(self, initial: bool = False):
        self.title(f"{self._tr('app_title')} ({APP_VERSION})")
        self.lbl_header.configure(text=self._tr("header_title"))
        self.lbl_subheader.configure(text=self._tr("header_sub"))
        self.btn_iso_top.configure(text=self._tr("btn_extract_iso_top"))
        self.lbl_lang.configure(text=self._tr("lbl_language"))

        self.lbl_data_dir.configure(text=self._tr("lbl_data_dir"))
        self.btn_browse_data.configure(text=self._tr("btn_browse"))
        self.btn_reload.configure(text=self._tr("btn_reload"))
        self.lbl_out_dir.configure(text=self._tr("lbl_out_dir"))
        self.btn_browse_out.configure(text=self._tr("btn_browse"))
        self.btn_open_out.configure(text=self._tr("btn_open_out"))

        self.lbl_search.configure(text=self._tr("lbl_search"))
        self.btn_sel_all.configure(text=self._tr("btn_sel_all"))
        self.btn_clear_sel.configure(text=self._tr("btn_clear_sel"))
        self.lbl_zone.configure(text=self._tr("lbl_zone_filter"))
        self.btn_zone_all.configure(text=self._tr("btn_zone_all"))

        self.tree.heading("file", text=self._tr("col_file"))
        self.tree.heading("label", text=self._tr("col_label"))
        self.tree.heading("category", text=self._tr("col_cat"))
        self.tree.heading("size", text=self._tr("col_size"))

        self.lbl_sec_fmt.configure(text=self._tr("sec_format"))
        for key, rb in self.rb_formats.items():
            rb.configure(text=self._tr(key))

        self.lbl_sec_scale.configure(text=self._tr("sec_scale"))
        self.lbl_scale.configure(text=self._tr("lbl_scale"))
        cur_scale_num = self.var_scale.get().split()[0] if self.var_scale.get() else "0.005"
        scale_vals = STRINGS[self.lang]["scale_vals"]
        self.cb_scale.configure(values=scale_vals)
        matched_scale = next((v for v in scale_vals if v.startswith(cur_scale_num + " ")), scale_vals[0])
        self.var_scale.set(matched_scale)

        self.lbl_fps.configure(text=self._tr("lbl_fps"))
        self.chk_raw.configure(text=self._tr("chk_keep_raw"))
        self.btn_extract_sel.configure(text=self._tr("btn_extract_sel"))
        self.btn_extract_cat.configure(text=self._tr("btn_extract_cat"))

        self.lbl_sec_unified.configure(text=self._tr("sec_unified"))
        self.lbl_unified_desc.configure(text=self._tr("unified_desc"))
        self.chk_sw.configure(text=self._tr("chk_save_warp"))
        self.btn_unify_area.configure(text=self._tr("btn_unify"))
        self.btn_cancel.configure(text=self._tr("btn_cancel"))
        self.btn_clear_log.configure(text=self._tr("btn_clear_log"))

        self._rebuild_unified_combo()
        self._update_tab_texts()
        self._rebuild_zone_combo()

        if not initial:
            self._refresh_list()
            if not (self.worker_thread and self.worker_thread.is_alive()):
                self.var_status.set(self._tr("status_ready"))

    def _update_tab_texts(self):
        for tkey, btn in self.tab_buttons.items():
            btn.configure(text=f"{self._tab_label(tkey)} ({self.cat_counts.get(tkey, 0)})")

    def _rebuild_unified_combo(self):
        self.unified_display_to_code.clear()
        self.unified_code_to_display.clear()
        vals = []
        for acode in core.UNIFIED_AREA_ORDER:
            zname = core.get_zone_label(acode, self.lang)
            n_rooms = len(core.UNIFIED_AREA_ROOMS.get(acode, ()))
            disp = self._tr("unified_rooms_fmt", zname=zname, code=acode, n=n_rooms)
            vals.append(disp)
            self.unified_display_to_code[disp] = acode
            self.unified_code_to_display[acode] = disp
        self.cb_unified.configure(values=vals)
        if self.active_unified_code in self.unified_code_to_display:
            self.var_unified_area.set(self.unified_code_to_display[self.active_unified_code])
        elif vals:
            self.var_unified_area.set(vals[0])
            self.active_unified_code = self.unified_display_to_code[vals[0]]

    def _rebuild_zone_combo(self):
        total_maps = self.cat_counts.get(core.CATEGORY_MAPS_STAGES, 0)
        all_zone_label = f"{self._tr('zone_all')} ({total_maps})"
        self.zone_display_to_code = {all_zone_label: ""}
        zone_values = [all_zone_label]
        selected_disp = all_zone_label
        for zcode, _en, _es, _ in core.MAP_ZONES_I18N:
            cnt = self.zone_counts.get(zcode, 0)
            if cnt > 0:
                zlabel = core.get_zone_label(zcode, self.lang)
                disp = f"{zlabel} [{zcode}] ({cnt})"
                self.zone_display_to_code[disp] = zcode
                zone_values.append(disp)
                if zcode == self.active_zone_code:
                    selected_disp = disp
        self.cb_zone.configure(values=zone_values)
        self.var_zone.set(selected_disp)

    # --- ISO wizard from inside the main app ---

    def _open_iso_wizard(self):
        if self.worker_thread and self.worker_thread.is_alive():
            return
        cur_data = self.var_data_dir.get().strip()
        dlg = IsoSetupDialog(self, lang=self.lang, detected_data_dir=cur_data if os.path.isdir(cur_data) else "")
        dlg.transient(self)
        dlg.grab_set()
        self.wait_window(dlg)
        if dlg.lang != self.lang:
            self.set_language(dlg.lang)
        if dlg.completed and dlg.result_data_dir:
            self.var_data_dir.set(dlg.result_data_dir)
            self.cfg["data_dir"] = dlg.result_data_dir
            self.cfg["setup_completed"] = True
            save_config(self.cfg)
            self.scan_data_dir()

    # --- Folder actions & filters ---

    def _browse_data(self):
        chosen = filedialog.askdirectory(title=self._tr("dlg_data_title"), initialdir=self.var_data_dir.get())
        if chosen:
            self.var_data_dir.set(chosen)
            self.cfg["data_dir"] = chosen
            save_config(self.cfg)
            self.scan_data_dir()

    def _browse_out(self):
        chosen = filedialog.askdirectory(title=self._tr("dlg_out_title"), initialdir=self.var_out_dir.get())
        if chosen:
            self.var_out_dir.set(chosen)
            self.cfg["out_dir"] = chosen
            save_config(self.cfg)

    def _open_out_dir(self):
        out = self.var_out_dir.get().strip()
        if not out:
            return
        os.makedirs(out, exist_ok=True)
        try:
            os.startfile(out)
        except Exception as exc:
            self._append_log(self._tr("log_open_err", err=exc), "err")

    def scan_data_dir(self):
        data_dir = self.var_data_dir.get().strip()
        self.all_dars = []
        self.cat_counts = {t: 0 for t in TABS}
        self.zone_counts = {}

        if os.path.isdir(data_dir):
            for path in sorted(glob.glob(os.path.join(data_dir, "*.dar"))):
                name = os.path.basename(path)
                cat = core.classify_dar(name)
                zcode = core.get_dar_zone_code(name)
                try:
                    size = os.path.getsize(path)
                except OSError:
                    size = 0
                self.all_dars.append({
                    "name": name,
                    "path": path,
                    "category": cat,
                    "zone_code": zcode,
                    "size": size,
                })
                self.cat_counts[TAB_ALL] += 1
                self.cat_counts[cat] = self.cat_counts.get(cat, 0) + 1
                if cat == core.CATEGORY_MAPS_STAGES and zcode:
                    self.zone_counts[zcode] = self.zone_counts.get(zcode, 0) + 1

        self.active_zone_code = ""
        self._update_tab_texts()
        self._rebuild_zone_combo()
        self._refresh_list()
        self._append_log(self._tr("log_scanned", dir=data_dir, n=len(self.all_dars)), "info")

    def _select_tab(self, tab_key: str):
        self.active_tab = tab_key
        for tkey, btn in self.tab_buttons.items():
            btn.configure(style="ActiveTab.TButton" if tkey == tab_key else "Tab.TButton")
        if tab_key == core.CATEGORY_MAPS_STAGES:
            self.zone_bar.grid()
        else:
            self.zone_bar.grid_remove()
        self._refresh_list()

    def _on_zone_selected(self, _event=None):
        zcode = self.zone_display_to_code.get(self.var_zone.get(), "")
        self.active_zone_code = zcode
        if zcode in self.unified_code_to_display:
            self.active_unified_code = zcode
            self.var_unified_area.set(self.unified_code_to_display[zcode])
        self._refresh_list()

    def _on_unified_selected(self, _event=None):
        code = self.unified_display_to_code.get(self.var_unified_area.get(), "")
        if code:
            self.active_unified_code = code

    def _reset_zone_filter(self):
        self.active_zone_code = ""
        vals = self.cb_zone.cget("values")
        if vals:
            self.var_zone.set(vals[0])
        self._refresh_list()

    def _refresh_list(self):
        query = self.var_search.get().strip().lower()
        active_zone = self.active_zone_code if self.active_tab == core.CATEGORY_MAPS_STAGES else ""

        self.visible_dars = []
        rows_to_insert = []
        for item in self.all_dars:
            if self.active_tab != TAB_ALL and item["category"] != self.active_tab:
                continue
            if active_zone and item["zone_code"] != active_zone:
                continue
            label = core.get_dar_label(item["name"], lang=self.lang)
            zone_lbl = core.get_zone_label(item["zone_code"], self.lang) if item["zone_code"] else ""
            cat_lbl = core.get_category_label(item["category"], self.lang)
            if query:
                haystack = f"{item['name']} {label} {zone_lbl} {cat_lbl}".lower()
                if query not in haystack:
                    continue
            self.visible_dars.append({**item, "label": label})
            rows_to_insert.append((item["name"], label, zone_lbl or cat_lbl, _fmt_size(item["size"])))

        self.tree.delete(*self.tree.get_children())
        for idx, row in enumerate(rows_to_insert):
            self.tree.insert("", tk.END, iid=str(idx), values=row)
        self.lbl_count.configure(text=self._tr("count_fmt", vis=len(self.visible_dars), tot=len(self.all_dars)))

    def _select_all_visible(self):
        self.tree.selection_set(self.tree.get_children())

    def _clear_selection(self):
        self.tree.selection_remove(self.tree.selection())

    def _clear_log(self):
        self.txt_log.configure(state=tk.NORMAL)
        self.txt_log.delete("1.0", tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    def _append_log(self, text: str, tag: str = None):
        self.txt_log.configure(state=tk.NORMAL)
        if tag:
            self.txt_log.insert(tk.END, text + "\n", tag)
        else:
            self.txt_log.insert(tk.END, text + "\n")
        self.txt_log.see(tk.END)
        self.txt_log.configure(state=tk.DISABLED)

    # --- Extraction & Area Unification in background worker ---

    def _parse_scale(self) -> float:
        raw = self.var_scale.get().split()[0]
        try:
            return float(raw)
        except ValueError:
            return core.DEFAULT_SCALE

    def _parse_fps(self) -> float:
        try:
            return float(self.var_fps.get())
        except ValueError:
            return core.DEFAULT_FPS

    def _extract_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(self._tr("msg_no_sel_title"), self._tr("msg_no_sel"))
            return
        targets = [self.visible_dars[int(iid)] for iid in sel]
        self._start_batch(targets, self._tr("sel_label", n=len(targets)))

    def _extract_category(self):
        if not self.visible_dars:
            messagebox.showinfo(self._tr("msg_empty_title"), self._tr("msg_empty"))
            return
        if len(self.visible_dars) > 25:
            ok = messagebox.askyesno(
                self._tr("msg_batch_title"),
                self._tr("msg_batch", n=len(self.visible_dars)),
            )
            if not ok:
                return
        self._start_batch(
            list(self.visible_dars),
            self._tr("view_label", tab=self._tab_label(self.active_tab), n=len(self.visible_dars)),
        )

    def _unify_selected_area(self):
        if self.worker_thread and self.worker_thread.is_alive():
            return
        data_dir = self.var_data_dir.get().strip()
        out_root = self.var_out_dir.get().strip()
        if not os.path.isdir(data_dir):
            messagebox.showerror(self._tr("msg_bad_data_title"), self._tr("msg_bad_data"))
            return
        if not out_root:
            messagebox.showerror(self._tr("msg_bad_out_title"), self._tr("msg_bad_out"))
            return

        area_code = self.unified_display_to_code.get(self.var_unified_area.get())
        if not area_code:
            messagebox.showerror(self._tr("msg_bad_area_title"), self._tr("msg_bad_area"))
            return

        fmt = self.var_format.get()
        scale = self._parse_scale()
        include_sw = self.var_include_save_warp.get()
        area_label = core.get_zone_label(area_code, self.lang)
        total_rooms = sum(
            1 for spec in core.UNIFIED_AREA_ROOMS.get(area_code, ())
            if include_sw or spec[7] == "room"
        )

        self.cancel_event.clear()
        self._set_running_ui(True)
        self.progress.configure(maximum=max(1, total_rooms), value=0)
        self._append_log(
            self._tr("log_start_unify", area=area_label, code=area_code, n=total_rooms, fmt=fmt, scale=scale),
            "gold",
        )

        self.worker_thread = threading.Thread(
            target=self._worker_unify_area,
            args=(area_code, area_label, data_dir, out_root, fmt, scale, include_sw),
            daemon=True,
        )
        self.worker_thread.start()

    def _cancel_extraction(self):
        if self.worker_thread and self.worker_thread.is_alive():
            self.cancel_event.set()
            self.var_status.set(self._tr("status_cancelling"))

    def _set_running_ui(self, running: bool):
        st_run = tk.DISABLED if running else tk.NORMAL
        self.btn_extract_sel.configure(state=st_run)
        self.btn_extract_cat.configure(state=st_run)
        self.btn_unify_area.configure(state=st_run)
        self.btn_iso_top.configure(state=st_run)
        self.btn_cancel.configure(state=tk.NORMAL if running else tk.DISABLED)

    def _start_batch(self, targets: list, label: str):
        if self.worker_thread and self.worker_thread.is_alive():
            return
        out_root = self.var_out_dir.get().strip()
        if not out_root:
            messagebox.showerror(self._tr("msg_bad_out_title"), self._tr("msg_bad_out"))
            return

        fmt = self.var_format.get()
        scale = self._parse_scale()
        fps = self._parse_fps()
        keep_raw = self.var_keep_raw.get()

        self.cancel_event.clear()
        self._set_running_ui(True)
        self.progress.configure(maximum=max(1, len(targets)), value=0)
        self._append_log(
            self._tr("log_start_batch", label=label, fmt=fmt, scale=scale, fps=fps),
            "gold",
        )

        self.worker_thread = threading.Thread(
            target=self._worker_run,
            args=(targets, out_root, fmt, scale, fps, keep_raw),
            daemon=True,
        )
        self.worker_thread.start()

    def _worker_run(self, targets, out_root, fmt, scale, fps, keep_raw):
        os.makedirs(out_root, exist_ok=True)
        t0 = time.time()
        ok_count = skip_count = err_count = 0
        total_png = total_glb = total_mdl = total_anm = 0

        for idx, item in enumerate(targets, 1):
            if self.cancel_event.is_set():
                self.msg_queue.put(("log", self._tr("log_cancelled"), "info"))
                break

            dar_path = item["path"]
            base_name = os.path.splitext(item["name"])[0]
            sub_out = os.path.join(out_root, base_name)
            self.msg_queue.put(("status", self._tr("status_proc", cur=idx, tot=len(targets), name=item["name"], label=item["label"])))

            try:
                st = core.extract_dar(
                    dar_path,
                    out_dir=sub_out,
                    export_format=fmt,
                    keep_raw=keep_raw,
                    scale=scale,
                    fps=fps,
                    skip_empty=(len(targets) > 1),
                    verbose=False,
                    log_cb=lambda m: self.msg_queue.put(("log", m, "ok" if m.startswith("[OK]") else "err")),
                )
                if st is None:
                    err_count += 1
                elif st.get("skipped"):
                    skip_count += 1
                else:
                    ok_count += 1
                    total_png += st.get("pngs", 0)
                    total_glb += st.get("glbs", 0)
                    total_mdl += st.get("models", 0)
                    total_anm += st.get("animations", 0)
            except Exception as exc:
                err_count += 1
                self.msg_queue.put(("log", f"[ERROR] {item['name']}: {exc}", "err"))

            self.msg_queue.put(("progress", idx))

        elapsed = time.time() - t0
        summary = self._tr(
            "summary_batch",
            t=elapsed, ok=ok_count, skip=skip_count, err=err_count,
            png=total_png, mdl=total_mdl, glb=total_glb, anm=total_anm,
        )
        self.msg_queue.put(("log", summary, "gold" if err_count == 0 else "err"))
        self.msg_queue.put(("done", summary))

    def _worker_unify_area(self, area_code, area_label, data_dir, out_root, fmt, scale, include_sw):
        t0 = time.time()
        safe_area = core._safe_filename(area_label)
        area_out = os.path.join(out_root, "Unified_Areas", f"{area_code}_{safe_area}")
        try:
            st = core.export_unified_area(
                area_code=area_code,
                data_dir=data_dir,
                out_dir=area_out,
                export_format=fmt,
                scale=scale,
                y_up=True,
                include_save_warp=include_sw,
                progress_cb=lambda cur, tot, msg: (
                    self.msg_queue.put(("status", self._tr("status_unify", area=area_label, cur=cur, tot=tot, msg=msg))),
                    self.msg_queue.put(("progress", cur)),
                ),
                log_cb=lambda m: self.msg_queue.put(
                    ("log", m, "ok" if m.startswith("[OK]") else ("info" if m.startswith("[INFO]") else "err"))
                ),
                cancel_event=self.cancel_event,
            )
            elapsed = time.time() - t0
            if st:
                summary = self._tr(
                    "summary_unify",
                    t=elapsed, area=area_label, code=area_code,
                    rooms=st["rooms"], pngs=st["pngs"], tris=st["tris"], out=area_out,
                )
                self.msg_queue.put(("log", summary, "gold"))
                self.msg_queue.put(("done", summary))
            else:
                self.msg_queue.put(("done", self._tr("unify_cancel_done")))
        except Exception as exc:
            err_msg = self._tr("unify_err", area=area_label, err=exc)
            self.msg_queue.put(("log", err_msg, "err"))
            self.msg_queue.put(("done", err_msg))

    def _poll_queue(self):
        try:
            while True:
                kind, *payload = self.msg_queue.get_nowait()
                if kind == "log":
                    self._append_log(payload[0], payload[1])
                elif kind == "status":
                    self.var_status.set(payload[0])
                elif kind == "progress":
                    self.progress.configure(value=payload[0])
                elif kind == "done":
                    self.var_status.set(payload[0])
                    self._set_running_ui(False)
        except queue.Empty:
            pass
        self.after(80, self._poll_queue)


def main():
    # Optional CLI mode (allows automation / direct CLI usage from the .exe)
    if "--cli" in sys.argv:
        sys.argv.remove("--cli")
        core.main()
        return

    skip_setup = "--skip-setup" in sys.argv
    if skip_setup:
        sys.argv.remove("--skip-setup")

    _enable_hidpi()
    app = ExtractorApp(skip_first_run_setup=skip_setup)
    if getattr(app, "setup_aborted", False):
        app.destroy()
        return
    app.mainloop()


if __name__ == "__main__":
    main()
