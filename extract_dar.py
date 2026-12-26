#!/usr/bin/env python3
"""
Extractor completo para archivos .dar de Castlevania: Curse of Darkness (Xbox).

Características:
  - Desempaqueta contenedores .dar (firma 0x82734927) usando los offsets relativos reales.
  - Decodifica texturas internas (.tex, tipo 2, firma 0x29857294, formato Xbox D3DFMT_P8 0x0B)
    desaplicando el swizzling NV2A (orden Morton 2D) y aplicando la paleta BGRA de 256 colores
    a PNG RGBA limpios (sin dependencias externas, usando zlib/struct de la stdlib).
  - Decodifica mallas 3D (.mdl, tipo 14, firma 0xFFFF0003), esqueletos (.skl, tipo 15) y
    clips de animación (.anm, tipo 18, firma 0xFF010001):
      * Skinning exacto con huesos normales + matrices extra de enlace entre pares (b0, b1).
      * Unificación en una malla continua separada solo por material/textura y soldadura
        de vértices duplicados en bordes/costuras (posición, normal, UV y pesos idénticos).
      * Exportación a glTF 2.0 binario (.glb) con Armature completo, pesos/joints, texturas
        PNG incrustadas, materiales PBR (Roughness=1.0, Metallic=0.0, alpha MASK/BLEND),
        escala normalizada a metros (por defecto 1/200 = 0.005 -> Hector ≈ 1.85 m) y todos
        los clips .anm del .dar embebidos.
      * Conserva la exportación estática .obj + .mtl + .png en pose base.
  - Modo por lotes (--all) para exportar todos los .dar de una carpeta de forma ordenada.

Uso:
  python extract_dar.py enbscrazy01.dar
  python extract_dar.py playhector.dar
  python extract_dar.py enbscrazy01.dar --format glb --scale 0.005
  python extract_dar.py --all --data-dir "CastlevaniaCOD-PC/assets/data" -o "extracted_all"
"""

import argparse
import glob
import json
import math
import os
import struct
import sys
import zlib


DAR_MAGIC = 0x82734927
TEX_MAGIC = 0x29857294
MDL_MAGIC = 0xFFFF0003
PROP4_MAGIC = 0xFFF00000
SKL_MAGIC = 0xFFEF0000
ANM_MAGIC = 0xFF010001

DEFAULT_SCALE = 0.005  # 1 m = 200 unidades del juego (Hector ≈ 1.85 m, Crazy Armor ≈ 6.27 m)
DEFAULT_FPS = 60.0

TYPE_EXT = {
    0: "bin0",
    2: "tex",
    3: "stg",
    4: "prp",
    5: "bin5",
    7: "bin7",
    8: "bin8",
    14: "mdl",
    15: "skl",
    17: "bin17",
    18: "anm",
}

# Categorías para clasificación inteligente de archivos .dar (claves estables)
CATEGORY_CHARS_BOSSES = "Personajes y Jefes"
CATEGORY_ENEMIES_DEVILS = "Enemigos e Innocent Devils"
CATEGORY_WEAPONS_ITEMS = "Armas, Escudos y Objetos 3D"
CATEGORY_MAPS_STAGES = "Mapas y Escenarios"
CATEGORY_BESTIARY_TIPS = "Bestiario, Consejos y 2D"
CATEGORY_OTHER = "Otros"

ALL_CATEGORIES = (
    CATEGORY_CHARS_BOSSES,
    CATEGORY_ENEMIES_DEVILS,
    CATEGORY_WEAPONS_ITEMS,
    CATEGORY_MAPS_STAGES,
    CATEGORY_BESTIARY_TIPS,
    CATEGORY_OTHER,
)

CATEGORY_LABELS = {
    "en": {
        CATEGORY_CHARS_BOSSES: "Characters & Bosses",
        CATEGORY_ENEMIES_DEVILS: "Enemies & Innocent Devils",
        CATEGORY_WEAPONS_ITEMS: "Weapons, Shields & 3D Props",
        CATEGORY_MAPS_STAGES: "Maps & Stages",
        CATEGORY_BESTIARY_TIPS: "Bestiary, Tips & 2D",
        CATEGORY_OTHER: "Other",
    },
    "es": {
        CATEGORY_CHARS_BOSSES: "Personajes y Jefes",
        CATEGORY_ENEMIES_DEVILS: "Enemigos e Innocent Devils",
        CATEGORY_WEAPONS_ITEMS: "Armas, Escudos y Objetos 3D",
        CATEGORY_MAPS_STAGES: "Mapas y Escenarios",
        CATEGORY_BESTIARY_TIPS: "Bestiario, Consejos y 2D",
        CATEGORY_OTHER: "Otros",
    },
}


def get_category_label(category_key: str, lang: str = "en") -> str:
    """Devuelve el nombre visible de una categoría en inglés ('en') o español ('es')."""
    table = CATEGORY_LABELS.get(lang, CATEGORY_LABELS["en"])
    return table.get(category_key, category_key)


_STAGE_PREFIXES = (
    "chra", "clka", "yama", "mora", "roma", "gara", "twna", "wala",
    "muga", "kepa", "kepb", "kepc", "exta", "extb", "extc", "mtst",
    "mcmn", "bg", "map",
)

_PLAYER_CHAR_EXACT = (
    "playhector", "playhectermodel", "playhector_shadow",
    "playralph", "playtest",
)

# Archivos que solo contienen clips .anm (sin malla 3D ni texturas) -> mover a Otros
_ANIM_ONLY_NO_3D = {
    "fmlrdevil2",
    "enbscrazy",
}

# Zonas de mapas en orden de progresión del juego: (código, nombre_en, nombre_es, unificable_3d)
MAP_ZONES_I18N = (
    ("kepa", "Abandoned Castle", "Abandoned Castle", True),
    ("yama", "Baljhet Mountains", "Baljhet Mountains", True),
    ("chra", "Garibaldi Temple", "Garibaldi Temple", True),
    ("roma", "Mortvia Aqueduct", "Mortvia Aqueduct", True),
    ("mora", "Forest of Jigramunt", "Forest of Jigramunt", True),
    ("twna", "Cordova Town", "Cordova Town", True),
    ("clka", "Eneomaos Machine Tower", "Eneomaos Machine Tower", True),
    ("gara", "Aiolon Ruins", "Aiolon Ruins", True),
    ("muga", "Infinite Corridor", "Infinite Corridor", True),
    ("wala", "Dracula's Castle — Exterior", "Dracula's Castle — Exterior", True),
    ("kepb", "Dracula's Castle — Main Keep", "Dracula's Castle — Main Keep", True),
    ("kepc", "Dracula's Castle — Throne", "Dracula's Castle — Throne", True),
    ("exta", "Tower of Eternity", "Tower of Eternity", False),
    ("extb", "Tower of Evermore", "Tower of Evermore", False),
    ("extc", "Boss Rush / Extra Stages", "Boss Rush / Escenarios Extra", False),
    ("mcmn", "Common Rooms (Save / Warp)", "Salas Comunes (Save / Warp)", False),
    ("mtst", "Test Maps (Debug)", "Mapas de Prueba (Debug)", False),
)

MAP_ZONES = tuple((code, en, unif) for code, en, _es, unif in MAP_ZONES_I18N)
MAP_ZONE_NAMES = {code: en for code, en, _es, _ in MAP_ZONES_I18N}
MAP_ZONE_NAMES_I18N = {
    "en": {code: en for code, en, _es, _ in MAP_ZONES_I18N},
    "es": {code: es for code, _en, es, _ in MAP_ZONES_I18N},
}
UNIFIED_AREA_ORDER = tuple(code for code, _en, _es, unif in MAP_ZONES_I18N if unif)


def get_zone_label(zone_code: str, lang: str = "en") -> str:
    table = MAP_ZONE_NAMES_I18N.get(lang, MAP_ZONE_NAMES_I18N["en"])
    return table.get(zone_code, zone_code)


# Nombres exactos verificados 1 a 1 con las tablas internas de default.xbe y strdataue.dar:
#   clave -> (etiqueta_en, etiqueta_es)
_EXACT_NAMES_I18N = {
    # Personajes jugables y pruebas
    "playhector": ("Hector (Protagonist)", "Hector (Protagonista)"),
    "playhectermodel": ("Hector — Base Model", "Hector — Modelo Base"),
    "playhector_shadow": ("Hector — Shadow", "Hector — Sombra"),
    "playralph": ("Trevor Belmont (Playable)", "Trevor Belmont (Jugable)"),
    "playtest00": ("Test Character 00", "Personaje de Prueba 00"),
    "playtest01": ("Test Character 01", "Personaje de Prueba 01"),
    "playtest02": ("Test Character 02", "Personaje de Prueba 02"),
    # Jefes (enbs*)
    "enbscrazy": ("Crazy Armor — Animation Only (No 3D)", "Crazy Armor — Solo Animación (Sin 3D)"),
    "enbscrazy00": ("Crazy Armor (Boss — Variant 00)", "Crazy Armor (Jefe — Variante 00)"),
    "enbscrazy01": ("Crazy Armor (Boss)", "Crazy Armor (Jefe)"),
    "enbscrazy01_shadow": ("Crazy Armor (Boss — Shadow 01)", "Crazy Armor (Jefe — Sombra 01)"),
    "enbscrazy02": ("Crazy Armor (Boss — Phase 2)", "Crazy Armor (Jefe — Fase 2)"),
    "enbscrazy02_shadow": ("Crazy Armor (Boss — Shadow 02)", "Crazy Armor (Jefe — Sombra 02)"),
    "enbswyvern01": ("Wyvern (Boss)", "Wyvern (Jefe)"),
    "enbswyvern01_shadow": ("Wyvern (Boss — Shadow)", "Wyvern (Jefe — Sombra)"),
    "enbsralph": ("Trevor Belmont (Boss — Textures Only, No 3D)", "Trevor Belmont (Jefe — Solo Texturas, Sin 3D)"),
    "enbsralph_shadow": ("Trevor Belmont (Boss — Shadow)", "Trevor Belmont (Jefe — Sombra)"),
    "enbsralph2": ("Trevor Belmont (Boss)", "Trevor Belmont (Jefe)"),
    "enbsralph2_shadow": ("Trevor Belmont (Boss — Shadow 2)", "Trevor Belmont (Jefe — Sombra 2)"),
    "enbsralph3": ("Trevor Doppelganger (Boss)", "Trevor Doppelganger (Jefe)"),
    "enbsminotaur01": ("Minotaurus (Boss)", "Minotaurus (Jefe)"),
    "enbsminotaur01_shadow": ("Minotaurus (Boss — Shadow)", "Minotaurus (Jefe — Sombra)"),
    "enbsminokage": ("Minotaurus — Battle Shadow", "Minotaurus — Sombra de Batalla"),
    "enbslegion01": ("Legion (Boss — Corpse Shell)", "Legion (Jefe — Esfera de Cadáveres)"),
    "enbslegion02": ("Nuculais (Boss — Inner Form)", "Nuculais (Jefe — Forma Interior)"),
    "enbslegion02_shadow": ("Nuculais (Boss — Shadow)", "Nuculais (Jefe — Sombra)"),
    "enbslegioncore": ("Legion — Core", "Legion — Núcleo"),
    "enbsclock01": ("Saint Germain (Boss)", "Saint Germain (Jefe)"),
    "enbsclock01_shadow": ("Saint Germain (Boss — Shadow)", "Saint Germain (Jefe — Sombra)"),
    "enbsisac": ("Isaac (Boss — 1st Encounter)", "Isaac (Jefe — 1er Encuentro)"),
    "enbsisac_shadow": ("Isaac (Boss — Shadow)", "Isaac (Jefe — Sombra)"),
    "enbsisac2": ("Isaac (Boss — 2nd Encounter)", "Isaac (Jefe — 2do Encuentro)"),
    "enbsdullahan01": ("Dullahan (Boss)", "Dullahan (Jefe)"),
    "enbsdullahan01_shadow": ("Dullahan (Boss — Shadow)", "Dullahan (Jefe — Sombra)"),
    "enbsdeath01": ("Death (Boss — Form 1)", "Death / La Muerte (Jefe — Forma 1)"),
    "enbsdeath02": ("Death (Boss — Form 2)", "Death / La Muerte (Jefe — Forma 2)"),
    "enbsdeath03": ("Death (Boss — Cutscene)", "Death / La Muerte (Jefe — Cinemática)"),
    "enbsdeath04": ("Death (Boss — Variant 4)", "Death / La Muerte (Jefe — Variante 4)"),
    "enbsvampire01": ("Dracula — Form 1 (Boss)", "Dracula — Forma 1 (Jefe)"),
    "enbsvampire01_shadow": ("Dracula — Form 1 (Shadow)", "Dracula — Forma 1 (Sombra)"),
    "enbsvampire01bat": ("Dracula — Bat Form (Boss)", "Dracula — Forma Murciélago (Jefe)"),
    "enbsvampire02": ("Dracula — Form 2 / Demon (Boss)", "Dracula — Forma 2 / Demonio (Jefe)"),
    "enbsvampire03": ("Dracula — Form 3 / Final (Boss)", "Dracula — Forma 3 / Final (Jefe)"),
    "enbsfish01": ("Skull Fish (Special Boss)", "Skull Fish (Jefe Especial)"),
    "enbsfish01_shadow": ("Skull Fish (Shadow)", "Skull Fish (Sombra)"),
    "enbsdiver01": ("Skeleton Diver (Special Boss)", "Skeleton Diver (Jefe Especial)"),
    "enbstestdiver": ("Skeleton Diver (Test Boss)", "Skeleton Diver (Jefe — Prueba)"),
    # Enemigos comunes (encm*)
    "encmacher01": ("Orc (Enemy)", "Orc (Enemigo)"),
    "encmacher02": ("Sniper Orc (Enemy)", "Sniper Orc (Enemigo)"),
    "encmacher03": ("Rapid Sniper (Enemy)", "Rapid Sniper (Enemigo)"),
    "encmarmor00": ("Armor Knight — Base (Enemy)", "Armor Knight — Base (Enemigo)"),
    "encmarmor1": ("Armor Knight (Enemy)", "Armor Knight (Enemigo)"),
    "encmarmor2": ("Great Armor (Enemy)", "Great Armor (Enemigo)"),
    "encmarmor3": ("Final Guard (Enemy)", "Final Guard (Enemigo)"),
    "encmblads01": ("Skeleton Blaze (Enemy)", "Skeleton Blaze (Enemigo)"),
    "encmblads02": ("Blaze Master (Enemy)", "Blaze Master (Enemigo)"),
    "encmblads03": ("Blaze Phantom (Enemy)", "Blaze Phantom (Enemigo)"),
    "encmelement01": ("Efreet (Enemy)", "Efreet (Enemigo)"),
    "encmfenrir01": ("Fenrir (Enemy)", "Fenrir (Enemigo)"),
    "encmfenrir02": ("Wolf Skeleton (Enemy)", "Wolf Skeleton (Enemigo)"),
    "encmfenrir03": ("Armored Sprinter (Enemy)", "Armored Sprinter (Enemigo)"),
    "encmfishman1": ("Merman (Enemy)", "Merman (Enemigo)"),
    "encmfishman2": ("Fishman (Enemy)", "Fishman (Enemigo)"),
    "encmghost01": ("Ghost (Enemy)", "Ghost (Enemigo)"),
    "encmghost02": ("Vassago (Enemy)", "Vassago (Enemigo)"),
    "encmghost03": ("Wight (Enemy)", "Wight (Enemigo)"),
    "encmlizard01": ("Lizardman (Enemy)", "Lizardman (Enemigo)"),
    "encmlizard02": ("White Gravial (Enemy)", "White Gravial (Enemigo)"),
    "encmlizard03": ("Lizard Shaman (Enemy)", "Lizard Shaman (Enemigo)"),
    "encmskeleton01": ("Skeleton — Base (Enemy)", "Skeleton — Base (Enemigo)"),
    "encmskeleton1": ("Skeleton (Enemy)", "Skeleton (Enemigo)"),
    "encmskeleton2": ("Bone Soldier (Enemy)", "Bone Soldier (Enemigo)"),
    "encmskeleton3": ("Undead Lord (Enemy)", "Undead Lord (Enemigo)"),
    "encmskeleton4": ("Blood Skeleton (Enemy)", "Blood Skeleton (Enemigo)"),
    "encmskeleton5": ("Golden Bones (Enemy)", "Golden Bones (Enemigo)"),
    "encmspirit01": ("Spirit (Enemy)", "Spirit (Enemigo)"),
    "encmspirit02": ("Ectoplasm (Enemy)", "Ectoplasm (Enemigo)"),
    "encmspirit03": ("Evil Core (Enemy)", "Evil Core (Enemigo)"),
    "encmvumpire1": ("Vampire / Demon (Enemy)", "Vampire / Demon (Enemigo)"),
    "encmwizard00": ("Wizard — Base (Enemy)", "Wizard — Base (Enemigo)"),
    "encmwizard01": ("Wizard (Enemy)", "Wizard (Enemigo)"),
    "encmwizard02": ("Dark Warlock (Enemy)", "Dark Warlock (Enemigo)"),
    "encmwizard03": ("Necromancer (Enemy)", "Necromancer (Enemigo)"),
    "encmwizard10": ("Wizard — Variant (Enemy)", "Wizard — Variante (Enemigo)"),
    "encmwolf01": ("Wolf (Enemy)", "Wolf (Enemigo)"),
    "encmwolf02": ("Black Wolf (Enemy)", "Black Wolf (Enemigo)"),
    "encmwolf03": ("Warg (Enemy)", "Warg (Enemigo)"),
    "encmwolf1": ("Wolf — Variant (Enemy)", "Wolf — Variante (Enemigo)"),
    "encmwyvern1": ("Wyvern (Enemy)", "Wyvern (Enemigo)"),
    # Enemigos normales/élite (ennm*)
    "ennmbaron01": ("Dead Fencer (Enemy)", "Dead Fencer (Enemigo)"),
    "ennmbaron02": ("Dead Baron (Enemy)", "Dead Baron (Enemigo)"),
    "ennmbaron03": ("Duke Mirage (Enemy)", "Duke Mirage (Enemigo)"),
    "ennmburo01": ("Phantom Sword — Var. 01 (Enemy)", "Phantom Sword — Var. 01 (Enemigo)"),
    "ennmburo02": ("Spectral Sword — Var. 02 (Enemy)", "Spectral Sword — Var. 02 (Enemigo)"),
    "ennmburo03": ("Spectral Sword — Var. 03 (Enemy)", "Spectral Sword — Var. 03 (Enemigo)"),
    "ennmburo1": ("Phantom Sword (Enemy)", "Phantom Sword (Enemigo)"),
    "ennmburo2": ("Spectral Sword (Enemy)", "Spectral Sword (Enemigo)"),
    "ennmcyclops01": ("Cyclops (Enemy)", "Cyclops (Enemigo)"),
    "ennmcyclops02": ("Red Ogre (Enemy)", "Red Ogre (Enemigo)"),
    "ennmelement01": ("Efreet (Enemy)", "Efreet (Enemigo)"),
    "ennmelement02": ("Jin (Enemy)", "Jin (Enemigo)"),
    "ennmflea01": ("Flea Man (Enemy)", "Flea Man (Enemigo)"),
    "ennmflea02": ("Death Ripper (Enemy)", "Death Ripper (Enemigo)"),
    "ennmlesser01": ("Flame Demon (Enemy)", "Flame Demon (Enemigo)"),
    "ennmlesser02": ("Thunder Demon (Enemy)", "Thunder Demon (Enemigo)"),
    "ennmlesser03": ("Frost Demon (Enemy)", "Frost Demon (Enemigo)"),
    "ennmlesser04": ("Lesser Demon (Enemy)", "Lesser Demon (Enemigo)"),
    "ennmrider01": ("Skeleton Rider (Enemy)", "Skeleton Rider (Enemigo)"),
    "ennmrider02": ("Skeleton Trooper (Enemy)", "Skeleton Trooper (Enemigo)"),
    "ennmtekkyuu01": ("Executioner (Enemy)", "Executioner (Enemigo)"),
    "ennmtekkyuu02": ("Iron Gladiator (Enemy)", "Iron Gladiator (Enemigo)"),
    "ennmthief01": ("Thief (Enemy)", "Thief (Enemigo)"),
    "ennmthief02": ("Gi-Lee (Enemy)", "Gi-Lee (Enemigo)"),
    "ennmthief03": ("Thief — Var. 3 (Enemy)", "Thief — Var. 3 (Enemigo)"),
    "ennmuma01": ("Unicorn (Enemy)", "Unicorn (Enemigo)"),
    "ennmuma02": ("Amduscias (Enemy)", "Amduscias (Enemigo)"),
    "ennmwdragon1": ("White Dragon (Enemy)", "White Dragon (Enemigo)"),
    "ennmwdragon2": ("Frost Dragon (Enemy)", "Frost Dragon (Enemigo)"),
    "ennmwdragon3": ("Thunder Dragon (Enemy)", "Thunder Dragon (Enemigo)"),
    "ennmzombie01": ("Zombie (Enemy)", "Zombie (Enemigo)"),
    "ennmzombie02": ("Ghoul (Enemy)", "Ghoul (Enemigo)"),
    # Enemigos especiales (ensp*)
    "enspassassin01": ("Assassin Zombie (Enemy)", "Assassin Zombie (Enemigo)"),
    "enspberigan01": ("Slogra (Enemy)", "Slogra (Enemigo)"),
    "enspcannon01": ("Cannon Turret (Enemy)", "Cannon Turret (Enemigo)"),
    "enspgyaibon01": ("Gaibon (Enemy)", "Gaibon (Enemigo)"),
    "enspharpy01": ("Harpy (Enemy)", "Harpy (Enemigo)"),
    "enspkoka01": ("Cockatrice (Enemy)", "Cockatrice (Enemigo)"),
    "enspkoka02": ("Basilisk (Enemy)", "Basilisk (Enemigo)"),
    "ensplegionzombie01": ("Legion Zombie (Enemy)", "Legion Zombie (Enemigo)"),
    # Innocent Devils — Bird Type (verificado 1:1 con default.xbe 0x42c458..0x42c4a0 + strdataue)
    "fmlrcrow": ("Crow (Bird I.D.)", "Crow (I.D. Ave)"),
    "fmlrcrowshop": ("Crow — Shop Preview (Bird I.D.)", "Crow — Vista Tienda (I.D. Ave)"),
    "fmlrgfinch": ("Goldfinch (Bird I.D.)", "Goldfinch (I.D. Ave)"),
    "fmlrbonebird": ("Skull Wing (Bird I.D.)", "Skull Wing (I.D. Ave)"),
    "fmlrchimera": ("Khaos (Bird I.D.)", "Khaos (I.D. Ave)"),
    "fmlrpteranodon": ("Wingosaurus (Bird I.D.)", "Wingosaurus (I.D. Ave)"),
    "fmlrphoenix": ("Phoenix (Bird I.D.)", "Phoenix (I.D. Ave)"),
    "fmlrharpy": ("Blagsdeath (Bird I.D.)", "Blagsdeath (I.D. Ave)"),
    "fmlrlesser": ("Gargoyle (Bird I.D.)", "Gargoyle (I.D. Ave)"),
    "fmlrwyvern": ("Indigo (Bird I.D.)", "Indigo (I.D. Ave)"),
    "fmlrdragon": ("Crimson (Bird I.D.)", "Crimson (I.D. Ave)"),
    "fmlrdragon2": ("Black Dragon (Isaac's Bird I.D.)", "Black Dragon (I.D. Ave de Isaac)"),
    "fmlrbird01": ("Bird — Unused Prototype (I.D.)", "Ave — Prototipo Base (I.D.)"),
    "fmlrbat": ("Bat (I.D. / Effect)", "Bat / Murciélago (I.D.)"),
    # Innocent Devils — Fairy Type (verificado 1:1 con default.xbe 0x42c360..0x42c3a8)
    "fmlrfairy1a": ("Infant Fairy (Fairy I.D.)", "Infant Fairy (I.D. Hada)"),
    "fmlrfairy1ashop": ("Infant Fairy — Shop Preview (Fairy I.D.)", "Infant Fairy — Vista Tienda (I.D. Hada)"),
    "fmlrfairy2a": ("Leaffle (Fairy I.D.)", "Leaffle (I.D. Hada)"),
    "fmlrfairy2b": ("Herbest (Fairy I.D.)", "Herbest (I.D. Hada)"),
    "fmlrfairy3a": ("Honey Bee (Fairy I.D.)", "Honey Bee (I.D. Hada)"),
    "fmlrfairy3b": ("Killer Bee (Fairy I.D.)", "Killer Bee (I.D. Hada)"),
    "fmlrfairy3c": ("Hornet (Fairy I.D.)", "Hornet (I.D. Hada)"),
    "fmlrfairy4a": ("Proboscis Fairy (Fairy I.D.)", "Proboscis Fairy (I.D. Hada)"),
    "fmlrfairy4b": ("Tiramisu (Fairy I.D.)", "Tiramisu (I.D. Hada)"),
    "fmlrfairy4c": ("Tiara (Fairy I.D.)", "Tiara (I.D. Hada)"),
    "fmlrfairy4d": ("Comet Star (Fairy I.D.)", "Comet Star (I.D. Hada)"),
    # Innocent Devils — Mage Type (verificado 1:1 con default.xbe 0x42c3b0..0x42c3f8)
    "fmlrwizard1a": ("Wood Rod (Mage I.D.)", "Wood Rod (I.D. Mago)"),
    "fmlrwizard1ashop": ("Wood Rod — Shop Preview (Mage I.D.)", "Wood Rod — Vista Tienda (I.D. Mago)"),
    "fmlrwizard2a": ("Scissor Rod (Mage I.D.)", "Scissor Rod (I.D. Mago)"),
    "fmlrwizard2b": ("Talon Rod (Mage I.D.)", "Talon Rod (I.D. Mago)"),
    "fmlrwizard3a": ("Nautilus Rod (Mage I.D.)", "Nautilus Rod (I.D. Mago)"),
    "fmlrwizard3b": ("Ogre Rod (Mage I.D.)", "Ogre Rod (I.D. Mago)"),
    "fmlrwizard3c": ("Goat Head (Mage I.D.)", "Goat Head (I.D. Mago)"),
    "fmlrwizard4a": ("Eyeball Rod (Mage I.D.)", "Eyeball Rod (I.D. Mago)"),
    "fmlrwizard4b": ("Embryo Rod (Mage I.D.)", "Embryo Rod (I.D. Mago)"),
    "fmlrwizard4c": ("Crystal Rod (Mage I.D.)", "Crystal Rod (I.D. Mago)"),
    "fmlrwizard4d": ("Twinkle Rod (Mage I.D.)", "Twinkle Rod (I.D. Mago)"),
    # Innocent Devils — Battle Type (verificado 1:1 con default.xbe 0x42c400..0x42c450)
    "fmlrjuvenile": ("Magmard (Battle I.D.)", "Magmard (I.D. Batalla)"),
    "fmlrjuvenileshop": ("Magmard — Shop Preview (Battle I.D.)", "Magmard — Vista Tienda (I.D. Batalla)"),
    "fmlryoroi": ("Speed Mail (Battle I.D.)", "Speed Mail (I.D. Batalla)"),
    "fmlrgolem": ("Golem (Battle I.D.)", "Golem (I.D. Batalla)"),
    "fmlryeti": ("Iytei (Battle I.D.)", "Iytei (I.D. Batalla)"),
    "fmlryeti2": ("Black Yeti (Isaac's Battle I.D.)", "Black Yeti (I.D. Batalla de Isaac)"),
    "fmlrhyakume": ("Juggernaut (Battle I.D.)", "Juggernaut (I.D. Batalla)"),
    "fmlrmusya": ("Rasetz (Battle I.D.)", "Rasetz (I.D. Batalla)"),
    "fmlrmusya2": ("Black Rasetz (Isaac's Battle I.D.)", "Black Rasetz (I.D. Batalla de Isaac)"),
    "fmlrskeleton": ("Corpsey (Battle I.D.)", "Corpsey (I.D. Batalla)"),
    "fmlrtetsujin": ("Ironside (Battle I.D.)", "Ironside (I.D. Batalla)"),
    "fmlrtetsujinpunchl": ("Ironside — Left Fist (Battle I.D.)", "Ironside — Puño Izq. (I.D. Batalla)"),
    "fmlrtetsujinpunchr": ("Ironside — Right Fist (Battle I.D.)", "Ironside — Puño Der. (I.D. Batalla)"),
    "fmlrsuigin": ("Liquid Golem (Battle I.D.)", "Liquid Golem (I.D. Batalla)"),
    "fmlrsuiginkyu": ("Liquid Golem — Sphere (Battle I.D.)", "Liquid Golem — Esfera (I.D. Batalla)"),
    # Innocent Devils — Devil Type (verificado 1:1 con default.xbe 0x42c348..0x42c358 + str[254])
    "fmlrpdevil1": ("Gale (Devil I.D.)", "Gale (I.D. Demonio)"),
    "fmlrpdevil1shop": ("Gale — Shop Preview (Devil I.D.)", "Gale — Vista Tienda (I.D. Demonio)"),
    "fmlrpdevil2": ("Brow (Devil I.D.)", "Brow (I.D. Demonio)"),
    "fmlrdevilman": ("The End (Devil I.D.)", "The End (I.D. Demonio)"),
    "fmlrdevilman2": ("Abel (Isaac's Devil I.D.)", "Abel (I.D. Demonio de Isaac)"),
    "fmlrdevil2": ("Devil I.D. — Animation Pack Only (42 .anm, No 3D)", "I.D. Demonio — Solo Animaciones (42 .anm, Sin 3D)"),
    # Prototipos / No usados (I.D.)
    "fmlrmacho": ("Macho — Unused Prototype (Battle I.D.)", "Macho — Prototipo Sin Usar (I.D. Batalla)"),
    "fmlrnyoroi": ("Nyoroi — Unused Armor Prototype (I.D.)", "Nyoroi — Prototipo Armadura (I.D.)"),
    "fmlrhachi": ("Hachi — Unused Bee Prototype (I.D.)", "Hachi — Prototipo Abeja (I.D.)"),
    "fmlrride01": ("Ride — Unused Mount Prototype (I.D.)", "Montura — Prototipo Sin Usar (I.D.)"),
    # Innocent Devils — Pumpkin Type (verificado 1:1 con default.xbe 0x42c4a8..0x42c4e8)
    "fmlrpumpkina": ("Pumpkin (Pumpkin I.D.)", "Pumpkin (I.D. Calabaza)"),
    "fmlrpumpkinashop": ("Pumpkin — Shop Preview (Pumpkin I.D.)", "Pumpkin — Vista Tienda (I.D. Calabaza)"),
    "fmlrpumpkinf": ("Pumpkin — Queen (Pumpkin I.D.)", "Pumpkin — Queen (I.D. Calabaza)"),
    "fmlrpumpkinb": ("Pumpkin — Bloody (Pumpkin I.D.)", "Pumpkin — Bloody (I.D. Calabaza)"),
    "fmlrpumpking": ("Pumpkin — Tiny King (Pumpkin I.D.)", "Pumpkin — Tiny King (I.D. Calabaza)"),
    "fmlrpumpkind": ("Pumpkin — Clown Nose (Pumpkin I.D.)", "Pumpkin — Clown Nose (I.D. Calabaza)"),
    "fmlrpumpkini": ("Pumpkin — New Deli (Pumpkin I.D.)", "Pumpkin — New Deli (I.D. Calabaza)"),
    "fmlrpumpkine": ("Pumpkin — Cursed Pumpkin (Pumpkin I.D.)", "Pumpkin — Cursed Pumpkin (I.D. Calabaza)"),
    "fmlrpumpkinc": ("Pumpkin — Whimsical Angel (Pumpkin I.D.)", "Pumpkin — Whimsical Angel (I.D. Calabaza)"),
    "fmlrpumpkinh": ("Pumpkin — Genius Chef (Pumpkin I.D.)", "Pumpkin — Genius Chef (I.D. Calabaza)"),
    # Armas y Escudos de Hector / Trevor (play*00, verificado con strdataue 1448..1526)
    "playada00": ("Ada (Knuckles)", "Ada (Puños / Nudillos)"),
    "playamericansack00": ("Punch Rings (Knuckles)", "Punch Rings (Puños)"),
    "playbaghnakh00": ("Baghnakhs (Knuckles)", "Baghnakhs (Garras)"),
    "playbamboospear00": ("Bamboo Lance (Spear)", "Bamboo Lance (Lanza)"),
    "playbanboosword00": ("Bamboo Sword (Sword)", "Bamboo Sword (Espada)"),
    "playbastardsword00": ("Bastard Sword (Sword)", "Bastard Sword (Espada)"),
    "playbat00": ("Bat (Special Weapon)", "Bat / Bate (Arma Especial)"),
    "playbattleaxe00": ("Battle Axe (Axe)", "Battle Axe (Hacha)"),
    "playberdiche00": ("Bardiche (Axe)", "Bardiche (Hacha)"),
    "playbomb00": ("Bomb (Special Weapon)", "Bomb (Arma Especial)"),
    "playboomerang00": ("Boomerang (Special Weapon)", "Boomerang (Arma Especial)"),
    "playbroadsword00": ("Broad Sword (Sword)", "Broad Sword (Espada)"),
    "playbullova00": ("Bullova (Axe)", "Bullova (Hacha)"),
    "playchampionglove00": ("Champion Glove (Knuckles)", "Champion Glove (Puños)"),
    "playchauvesouris00": ("Chauve-souris (Spear)", "Chauve-souris (Lanza)"),
    "playclaymore00": ("Claymore (Sword)", "Claymore (Espada)"),
    "playclub00": ("Club (Axe / Blunt)", "Club / Garrote (Hacha)"),
    "playcolichemarde00": ("Colichemarde (Sword)", "Colichemarde (Espada)"),
    "playdamascus00": ("Damascus Sword (Sword)", "Damascus Sword (Espada)"),
    "playdeathscythe00": ("Death's Scythe (Special Weapon)", "Death's Scythe (Guadaña)"),
    "playdeckbrush00": ("Deck Brush (Special Weapon)", "Deck Brush (Arma Especial)"),
    "playdosanga00": ("Do Sanga (Spear)", "Do Sanga (Lanza)"),
    "playdragonslayer00": ("Dragon Killer (Sword)", "Dragon Killer (Espada)"),
    "playdung00": ("Dung (Special Weapon)", "Dung (Arma Especial)"),
    "playelectricguitar00": ("Electric Guitar (Special Weapon)", "Electric Guitar (Arma Especial)"),
    "playestoc00": ("Estoc (Sword)", "Estoc (Espada)"),
    "playflamberge00": ("Flamberge (Sword)", "Flamberge (Espada)"),
    "playfleuret00": ("Foil (Sword)", "Foil / Fleuret (Espada)"),
    "playflypan00": ("Frying Pan (Special Weapon)", "Frying Pan (Arma Especial)"),
    "playgano00": ("Gano (Special Weapon)", "Gano (Arma Especial)"),
    "playgutlinggun00": ("Gatling Gun (Special Weapon)", "Gatling Gun (Arma Especial)"),
    "playhandknife00": ("Pata (Knuckles)", "Pata / Hand Knife (Puños)"),
    "playharbert00": ("Halberd (Spear)", "Halberd (Lanza)"),
    "playhora00": ("Hora (Knuckles)", "Hora (Puños)"),
    "playhotengeki00": ("Versatile Spear (Spear)", "Versatile Spear / Hotengeki (Lanza)"),
    "playjur00": ("Jur (Knuckles)", "Jur (Puños)"),
    "playkagizume00": ("Claws (Knuckles)", "Claws / Kagizume (Puños)"),
    "playken00": ("Ring (Knuckles)", "Ring / Ken (Puños)"),
    "playkirisnaga00": ("Kris Naga (Sword)", "Kris Naga (Espada)"),
    "playknuckleduster00": ("Knuckle Duster (Knuckles)", "Knuckle Duster (Puños)"),
    "playlance00": ("Lance (Spear)", "Lance (Lanza)"),
    "playlaserblade00": ("Laser Blade (Sword)", "Laser Blade (Espada)"),
    "playlongspear00": ("Long Spear (Spear)", "Long Spear (Lanza)"),
    "playmace00": ("Mace (Axe / Mace)", "Mace (Hacha / Maza)"),
    "playmaingauche00": ("Main Gauche (Sword)", "Main Gauche (Espada)"),
    "playmetalglove00": ("Metal Glove (Knuckles)", "Metal Glove (Puños)"),
    "playmorgenstern00": ("Morgenstern (Axe / Mace)", "Morgenstern (Hacha / Maza)"),
    "playmuramasa00": ("Muramasa (Sword)", "Muramasa (Espada)"),
    "playnaginata00": ("Naginata (Spear)", "Naginata (Lanza)"),
    "playnodachi00": ("Nodachi (Sword)", "Nodachi (Espada)"),
    "playnyoiboh00": ("Nyoi-Bo (Spear)", "Nyoi-Bo (Lanza)"),
    "playpetrolbomb00": ("Fire Flask (Special Weapon)", "Fire Flask (Arma Especial)"),
    "playpikopikohammer00": ("Piko Piko Hammer (Special Weapon)", "Piko Piko Hammer (Arma Especial)"),
    "playpowerglove00": ("Force Glove (Knuckles)", "Force Glove (Puños)"),
    "playpumpkinmace00": ("Pumpkin Mace (Mace)", "Pumpkin Mace (Maza)"),
    "playrapier00": ("Rapier (Sword)", "Rapier (Espada)"),
    "playsasumata00": ("Sasumata (Spear)", "Sasumata (Lanza)"),
    "playschiavona00": ("Schiavona (Sword)", "Schiavona (Espada)"),
    "playsevenbranch00": ("7 Bladed Sword (Sword)", "7 Bladed Sword (Espada)"),
    "playshortsword00": ("Short Sword (Sword)", "Short Sword (Espada)"),
    "playspikeshield00": ("Spike Shield (Knuckles / Shield)", "Spike Shield (Puños / Escudo)"),
    "playswordbreaker00": ("Sword Breaker (Sword)", "Sword Breaker (Espada)"),
    "playsypher00": ("Hien (Sword)", "Hien (Espada)"),
    "playsyuriken00": ("Shuriken (Special Weapon)", "Shuriken (Arma Especial)"),
    "playtabar00": ("Tabar (Axe)", "Tabar (Hacha)"),
    "playtekkoukagi00": ("Iron Shell Fists (Knuckles)", "Iron Shell Fists (Puños)"),
    "playtrident00": ("Trident (Spear)", "Trident (Lanza)"),
    "playwarhammer00": ("War Hammer (Axe / Hammer)", "War Hammer (Hacha / Martillo)"),
    "playzaghnol00": ("Zaghnol (Axe)", "Zaghnol (Hacha)"),
    "playzweihander00": ("Zweihander (Sword)", "Zweihander (Espada)"),
    "playwhip01": ("Vampire Killer — Whip (Trevor)", "Vampire Killer — Látigo (Trevor)"),
    "playwhip02": ("Vampire Killer — Whip 2 (Trevor)", "Vampire Killer — Látigo 2 (Trevor)"),
    "playaxe01": ("Axe (Sub-weapon / Base)", "Hacha (Sub-arma / Base)"),
    "playaxe02": ("Axe 02 (Base)", "Hacha 02 (Base)"),
    "playclaw01": ("Claws 01 (Base)", "Garras 01 (Base)"),
    "playmaul01": ("Maul 01 (Base)", "Maza 01 (Base)"),
    "playshot01": ("Projectile 01", "Proyectil 01"),
    "playsper01": ("Spear 01 (Base)", "Lanza 01 (Base)"),
    "playsword01": ("Sword 01 (Base)", "Espada 01 (Base)"),
    "playsword02": ("Sword 02 (Base)", "Espada 02 (Base)"),
    # Objetos interactivos de escenario (bgob* / embg*)
    "bgobclpspillar": ("Collapsible Pillar (Stage Object)", "Columna Derrumbable (Escenario)"),
    "bgobgrwheel0": ("Giant Gear 0 (Machine Tower)", "Engranaje Gigante 0 (Torre)"),
    "bgobgrwheel1": ("Giant Gear 1 (Machine Tower)", "Engranaje Gigante 1 (Torre)"),
    "bgobgrwheel2": ("Giant Gear 2 (Machine Tower)", "Engranaje Gigante 2 (Torre)"),
    "bgobisucomp": ("Complete Chair (Collection)", "Silla Completa (Colección)"),
    "bgobisuwarp": ("Warp Chair (Teleport)", "Silla de Teletransporte"),
    "bgobivy": ("Ivy / Vines (Stage Object)", "Enredadera / Hiedra (Escenario)"),
    "bgobjulia": ("Julia's Shop (Stage Object)", "Tienda de Julia (Escenario)"),
    "bgobpochibomb": ("Bomb / Switch (Stage Object)", "Bomba / Interruptor (Escenario)"),
    "bgobsavezou": ("Save Room Statue", "Estatua de Guardado (Save Room)"),
    "bgobsavezou2": ("Save Room Statue 2", "Estatua de Guardado 2"),
    "bgobwarpyane0": ("Warp Room Roof 0", "Techo de Sala Warp 0"),
    "bgobwarpyane1": ("Warp Room Roof 1", "Techo de Sala Warp 1"),
    "embgbarrel": ("Destructible Barrel (3D Prop)", "Barril Destructible (Prop 3D)"),
    "embgbarricade": ("Destructible Barricade (3D Prop)", "Barricada Destructible (Prop 3D)"),
    "embgbonepillar0": ("Bone Pillar (3D Prop)", "Pilar de Huesos (Prop 3D)"),
    "embgcannon0": ("Cannon (3D Prop)", "Cañón (Prop 3D)"),
    "embgcannonb0": ("Cannon Variant B (3D Prop)", "Cañón Variante B (Prop 3D)"),
    "embgcannonc0": ("Cannon Variant C (3D Prop)", "Cañón Variante C (Prop 3D)"),
    "embgcannond0": ("Cannon Variant D (3D Prop)", "Cañón Variante D (Prop 3D)"),
    "embggondola0": ("Gondola (3D Prop)", "Góndola (Prop 3D)"),
    "embgjewelbox0": ("Treasure Chest (3D Prop)", "Cofre de Tesoro (Prop 3D)"),
    "embgrenga": ("Brick / Block (3D Prop)", "Ladrillo / Bloque (Prop 3D)"),
    "embgtorch": ("Torch (3D Prop)", "Antorcha (Prop 3D)"),
    "embgisukoutei": ("Emperor's Chair (Collection)", "Silla del Emperador (Colección)"),
    "embgisucannon": ("Cannon Chair (Collection)", "Silla Cañón (Colección)"),
    "embgisugondola": ("Gondola Chair (Collection)", "Silla Góndola (Colección)"),
    # Salas comunes (mcmn*)
    "mcmn002": ("Save Room", "Save Room — Sala de Guardado"),
    "mcmn003": ("Warp Room", "Warp Room — Sala de Teletransporte"),
    "mcmn004": ("Common Room 04 (Transition)", "Sala Común 04 (Transición)"),
    "mcmn005": ("Common Room 05 (Transition)", "Sala Común 05 (Transición)"),
    "mcmn006": ("Common Room 06 (Shop / Special)", "Sala Común 06 (Tienda / Especial)"),
    "mcmn007": ("Common Room 07 (Chair Room)", "Sala Común 07 (Chair Room)"),
    "mcmn008": ("Common Room 08 (Corridor)", "Sala Común 08 (Pasillo)"),
    "mcmn009": ("Common Room 09 (Corridor)", "Sala Común 09 (Pasillo)"),
    "mcmn010": ("Common Room 10 (Corridor)", "Sala Común 10 (Pasillo)"),
}

# Alias de compatibilidad (etiquetas en inglés por defecto)
_EXACT_NAMES = {k: v[0] for k, v in _EXACT_NAMES_I18N.items()}


def classify_dar(filename: str) -> str:
    """Clasifica un nombre de archivo .dar en una de las categorías de la GUI."""
    name = os.path.splitext(os.path.basename(filename))[0].lower()

    # 0. Paquetes de solo animaciones sin malla 3D ni texturas
    if name in _ANIM_ONLY_NO_3D:
        return CATEGORY_OTHER

    # 1. Personajes jugables y Jefes
    if name.startswith("enbs") or any(name.startswith(p) for p in _PLAYER_CHAR_EXACT):
        return CATEGORY_CHARS_BOSSES
    if name.startswith("pl") and not name.startswith("play"):
        return CATEGORY_CHARS_BOSSES

    # 2. Armas, Escudos, Ítems y Objetos 3D interactivos
    if name.startswith(("wp", "it", "ot", "ob", "bgob", "embg", "play")):
        return CATEGORY_WEAPONS_ITEMS

    # 3. Bestiario, Enciclopedia I.D. y Tarjetas de Consejos (solo texturas 2D/UI)
    if name.startswith(("book", "encmtips")):
        return CATEGORY_BESTIARY_TIPS

    # 4. Enemigos e Innocent Devils (modelos 3D reales)
    if name.startswith(("en", "fmlr", "inu")):
        return CATEGORY_ENEMIES_DEVILS

    # 5. Mapas y Escenarios (salas, áreas y salas comunes mcmn002..010)
    if name.startswith("mcmn"):
        if len(name) >= 7 and name[4:7].isdigit() and int(name[4:7]) >= 2:
            return CATEGORY_MAPS_STAGES
        return CATEGORY_OTHER
    if any(name.startswith(p) for p in _STAGE_PREFIXES):
        return CATEGORY_MAPS_STAGES

    return CATEGORY_OTHER


def get_dar_zone(filename: str, lang: str = "en") -> str:
    """Devuelve el nombre legible de la zona de mapa si el .dar pertenece a un escenario, o ''."""
    zcode = get_dar_zone_code(filename)
    return get_zone_label(zcode, lang) if zcode else ""


def get_dar_zone_code(filename: str) -> str:
    """Devuelve el código de 4 letras de la zona de mapa (p.ej. 'kepa', 'yama') o ''."""
    name = os.path.splitext(os.path.basename(filename))[0].lower()
    for code, _en, _es, _ in MAP_ZONES_I18N:
        if name.startswith(code):
            if code == "mcmn" and not (len(name) >= 7 and name[4:7].isdigit() and int(name[4:7]) >= 2):
                return ""
            return code
    return ""


def get_dar_label(filename: str, lang: str = "en") -> str:
    """Devuelve un nombre legible humano para cualquier archivo .dar en inglés ('en') o español ('es')."""
    is_es = (lang == "es")
    name = os.path.splitext(os.path.basename(filename))[0].lower()
    if name in _EXACT_NAMES_I18N:
        return _EXACT_NAMES_I18N[name][1 if is_es else 0]

    # Mapas y Escenarios por zona + número de sala/piso
    for code, en_z, es_z, _ in MAP_ZONES_I18N:
        if name.startswith(code):
            zlabel = es_z if is_es else en_z
            rest = name[len(code):]
            if rest.isdigit():
                num = int(rest)
                if code in ("exta", "extb"):
                    return f"{zlabel} — {'Piso' if is_es else 'Floor'} {num:02d}"
                return f"{zlabel} — {'Sala' if is_es else 'Room'} {num:02d}"
            return f"{zlabel} ({rest})" if rest else zlabel

    # Tarjetas de tutorial / tips
    if name.startswith("encmtips"):
        sfx = name[8:] or "base"
        return f"Tarjeta de Consejos ({sfx})" if is_es else f"Tip Card ({sfx})"

    # Bestiario / Enciclopedia (book*)
    if name.startswith("book"):
        rest = name[4:]
        if rest.startswith("2"):
            sub = rest[1:]
            fmlr_key = "fmlr" + sub
            if fmlr_key in _EXACT_NAMES_I18N:
                fname = _EXACT_NAMES_I18N[fmlr_key][1 if is_es else 0]
                return f"Enciclopedia I.D. — {fname}" if is_es else f"I.D. Encyclopedia — {fname}"
            return f"Enciclopedia I.D. — {sub.title()}" if is_es else f"I.D. Encyclopedia — {sub.title()}"
        return f"Bestiario / Enciclopedia — {rest.title()}" if is_es else f"Bestiary / Encyclopedia — {rest.title()}"

    # Íconos 3D coleccionables (embgicon*)
    if name.startswith("embgicon"):
        sub = name[8:].replace("_", " ").title()
        return f"Ícono 3D — {sub}" if is_es else f"3D Icon — {sub}"

    # Sillas coleccionables y candelabros
    if name.startswith("embgisugmk"):
        return f"Silla Especial {name[10:]} (Colección)" if is_es else f"Special Chair {name[10:]} (Collection)"
    if name.startswith("embgisu"):
        return f"Silla Coleccionable {name[7:]}" if is_es else f"Collectible Chair {name[7:]}"
    if name.startswith("embgsyoku"):
        return f"Candelabro {name[9:]} (Prop 3D)" if is_es else f"Candelabra {name[9:]} (3D Prop)"

    # Objetos de escena / eventos
    if name.startswith("otst"):
        return f"Objeto / Evento de Escena {name[4:]}" if is_es else f"Stage Event Object {name[4:]}"

    # UI / Textos / Carteles de área
    if name.startswith("etcarea"):
        for code, en_z, es_z, _ in MAP_ZONES_I18N:
            if code in name:
                zlabel = es_z if is_es else en_z
                return f"Cartel de Zona — {zlabel}" if is_es else f"Area Banner — {zlabel}"
        return f"Cartel de Zona ({name[7:]})" if is_es else f"Area Banner ({name[7:]})"
    if name.startswith("strdata"):
        sfx = name[7:] or "base"
        return f"Tabla de Textos ({sfx})" if is_es else f"String Table ({sfx})"
    if name.startswith("stmap_"):
        zcode = name[6:]
        zlabel = get_zone_label(zcode, lang)
        return f"Minimapa HUD — {zlabel}" if is_es else f"HUD Minimap — {zlabel}"

    return name


def get_dar_info(filename: str, lang: str = "en") -> dict:
    """Devuelve {category, label, zone, zone_code} para un archivo .dar."""
    return {
        "category": classify_dar(filename),
        "label": get_dar_label(filename, lang=lang),
        "zone": get_dar_zone(filename, lang=lang),
        "zone_code": get_dar_zone_code(filename),
    }


def _floor_tag(floor: int) -> str:
    return f"B{-floor}" if floor < 0 else f"{floor + 1}F"


# Coordenadas 3D verificadas de todas las salas de las 12 áreas interconectadas:
#   (room_id, dar_filename, tx, ty, tz, turn, floor, kind)
# - XZ y rotación `turn` (0..3) provienen de `kRoomTable` (0x55BA00 en default.xbe) siguiendo
#   exactamente `minimap_model.h::Placement` (escala 1/0.08 = 12.5 -> 200 u/celda, 4000 u/offset).
# - Elevación Y y encaje de Save/Warp Rooms (mcmn002/003) verificados mediante los portales
#   `GMAD sec 0xA` y el grafo de puertas `kAreas` (0x5497E8).
UNIFIED_AREA_ROOMS = {
    "kepa": [
        (0, "kepa000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "kepa001.dar", 4000.0, 0.0, 16000.0, 0, 0, "room"),
        (2, "kepa002.dar", 16000.0, -440.0, 42000.0, 0, 0, "room"),
        (3, "kepa003.dar", -16000.0, -440.0, 48000.0, 0, 0, "room"),
        (4, "kepa004.dar", 20000.0, -440.0, 48000.0, 0, 0, "room"),
        (5, "kepa005.dar", 12000.0, 6860.0, 48000.0, 0, 0, "room"),
        (6, "kepa006.dar", 12000.0, 10460.0, 48000.0, 0, -1, "room"),
        (7, "kepa007.dar", -16000.0, -4040.0, 46000.0, 0, 1, "room"),
        (8, "kepa008.dar", 14000.0, -4040.0, 24000.0, 0, 1, "room"),
        (9, "kepa009.dar", 20000.0, -4040.0, 54000.0, 0, 1, "room"),
        (10, "kepa010.dar", 20000.0, -4040.0, 66000.0, 0, 1, "room"),
        (11, "kepa011.dar", 19000.0, -4540.0, 70000.0, 0, 1, "room"),
        (12, "kepa012.dar", 12000.0, 3260.0, 48000.0, 0, 1, "room"),
        (13, "kepa013.dar", 12000.0, -340.0, 48000.0, 0, 2, "room"),
        (14, "kepa014.dar", 6000.0, -340.0, 42000.0, 0, 2, "room"),
        (15, "kepa015.dar", 28000.0, -3240.8, 42000.0, 0, 3, "room"),
        (16, "kepa016.dar", 30000.0, 3160.0, 52000.0, 0, -1, "room"),
        (17, "kepa017.dar", 14000.0, 12060.0, 58000.0, 0, -1, "room"),
        (18, "kepa018.dar", 36000.0, 5060.0, 58000.0, 0, -1, "room"),
        (19, "kepa019.dar", 14000.0, 12060.0, 58000.0, 0, -1, "room"),
        (20, "kepa020.dar", 36000.0, 5108.8, 58000.0, 0, -1, "room"),
        (21, "kepa021.dar", 30000.0, 3160.0, 52000.0, 0, -1, "room"),
        (22, "kepa022.dar", 12000.0, 6860.0, 48000.0, 0, 0, "room"),
        (23, "kepa023.dar", 12000.0, 10460.0, 48000.0, 0, -1, "room"),
        (24, "kepa024.dar", 26000.0, -3840.8, 42000.0, 0, 4, "room"),
        (25, "kepa025.dar", 16000.0, -440.0, 42000.0, 0, 0, "room"),
        (27, "mcmn002.dar", -1000.0, -440.0, 28766.0, 1, 0, "save"),
        (28, "mcmn002.dar", -1000.0, -4040.0, 26826.0, 1, 1, "save"),
        (29, "mcmn002.dar", -7280.8, 3260.0, 39000.0, 2, 1, "save"),
        (30, "mcmn002.dar", 14000.0, -3240.8, 42673.9, 1, 3, "save"),
        (31, "mcmn002.dar", 21002.0, 7056.9, 26726.0, 1, -1, "save"),
    ],
    "yama": [
        (0, "yama000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "yama001.dar", 24000.0, 0.0, 22000.0, 0, 0, "room"),
        (3, "yama003.dar", 51600.0, -5034.0, 10600.0, 0, 0, "room"),
        (4, "yama004.dar", 43000.0, -5034.0, -600.0, 0, 0, "room"),
        (5, "yama005.dar", 21000.0, -10571.6, -2600.0, 0, 0, "room"),
        (6, "yama006.dar", 53000.0, -18431.6, -16400.0, 0, 0, "room"),
        (7, "yama007.dar", 59000.0, -18431.6, 3600.0, 0, 0, "room"),
        (8, "yama008.dar", 65000.0, -18111.6, 11600.0, 0, 0, "room"),
        (9, "yama009.dar", 89000.0, -19077.2, 11600.0, 0, 0, "room"),
        (10, "yama010.dar", 95000.0, -21077.2, -14400.0, 0, 0, "room"),
        (11, "yama011.dar", 103000.0, -21077.2, -14400.0, 0, 0, "room"),
        (12, "yama012.dar", 113000.0, -24077.2, -19200.0, 0, 0, "room"),
        (13, "yama013.dar", 12000.0, 466.0, 7600.0, 0, 0, "room"),
        (14, "yama014.dar", 53000.0, -25231.6, -29400.0, 0, 0, "room"),
        (15, "yama015.dar", 65000.0, -17995.2, -22400.0, 0, 0, "room"),
        (16, "yama016.dar", 71000.0, -17995.2, -12400.0, 0, 0, "room"),
        (17, "yama017.dar", 71000.0, -17995.2, -6400.0, 0, 0, "room"),
        (18, "yama018.dar", 55200.0, -5034.0, 1600.0, 0, 0, "room"),
        (19, "yama019.dar", 73000.0, -17995.2, 3600.0, 0, 0, "room"),
        (20, "yama020.dar", 38000.0, 448.0, 16000.0, 0, 0, "room"),
        (21, "yama021.dar", 21200.0, 0.0, 23200.0, 0, 0, "room"),
        (22, "yama022.dar", 53000.0, -10571.6, -16400.0, 0, 0, "room"),
        (23, "yama023.dar", 89000.0, -19077.2, 11600.0, 0, 0, "room"),
        (24, "yama024.dar", 38000.0, -1020.0, 16600.0, 0, 0, "room"),
        (25, "yama025.dar", 38000.0, 466.0, 16600.0, 0, 0, "room"),
        (26, "yama026.dar", 89000.0, -19077.2, 11600.0, 0, 0, "room"),
        (27, "yama027.dar", -8400.0, 0.0, -16200.0, 0, 0, "room"),
        (28, "mcmn003.dar", 54333.1, -5034.0, 7376.0, 2, 0, "warp"),
        (29, "mcmn002.dar", 45016.0, -5034.0, -426.0, 0, 0, "save"),
        (30, "mcmn002.dar", 88000.0, -21077.2, -25676.0, 1, 0, "save"),
        (31, "mcmn002.dar", 12000.0, -11621.6, -27034.9, 3, 0, "save"),
    ],
    "chra": [
        (0, "chra000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "chra001.dar", -2000.0, 3000.0, -14000.0, 0, 0, "room"),
        (2, "chra002.dar", 18000.0, 3000.0, -2000.0, 0, 0, "room"),
        (3, "chra003.dar", 40000.0, 2760.0, 4000.0, 0, 0, "room"),
        (4, "chra004.dar", 62000.0, 2754.4, -2000.0, 0, 0, "room"),
        (5, "chra005.dar", 56000.0, 2760.0, 10000.0, 0, 0, "room"),
        (6, "chra006.dar", 56000.0, 2760.0, -30000.0, 0, 0, "room"),
        (7, "chra007.dar", 48000.0, 1960.0, -35000.0, 0, 0, "room"),
        (8, "chra008.dar", 54200.0, 1960.0, -44000.0, 0, 0, "room"),
        (9, "chra009.dar", 80000.0, 2760.0, -2000.0, 0, 0, "room"),
        (10, "chra010.dar", 62000.0, -840.0, -10000.0, 0, 1, "room"),
        (11, "chra011.dar", 88000.0, 2760.0, 10000.0, 0, 0, "room"),
        (12, "chra012.dar", 92000.0, 2760.0, -18000.0, 0, 0, "room"),
        (13, "chra013.dar", 88000.0, 1960.0, -28000.0, 0, 0, "room"),
        (14, "chra014.dar", 62000.0, 1960.0, -48400.0, 0, 0, "room"),
        (15, "chra015.dar", 85000.0, 1960.0, -38800.0, 0, 0, "room"),
        (16, "chra016.dar", 72400.0, 16682.0, -13000.0, 0, -1, "room"),
        (17, "chra017.dar", 78000.0, 2520.0, -16000.0, 0, -1, "room"),
        (18, "chra018.dar", 88000.0, 4520.0, 12000.0, 0, -1, "room"),
        (19, "chra019.dar", 84000.0, 12880.0, 8000.0, 0, -1, "room"),
        (20, "chra020.dar", 75800.0, 21680.0, -1000.0, 0, -1, "room"),
        (21, "chra021.dar", 40000.0, 2754.4, 4000.0, 0, 0, "room"),
        (22, "chra022.dar", 40000.0, 2760.0, 4000.0, 0, 0, "room"),
        (23, "chra023.dar", 62000.0, 2760.0, -2000.0, 0, 0, "room"),
        (24, "chra024.dar", 80000.0, 2760.0, -2000.0, 0, 0, "room"),
        (25, "chra025.dar", 92000.0, 2760.0, -18000.0, 0, 0, "room"),
        (26, "chra026.dar", 88000.0, 1960.0, -28000.0, 0, 0, "room"),
        (27, "chra027.dar", 88000.0, 10876.0, 12000.0, 0, -1, "room"),
        (28, "chra028.dar", 84000.0, 6360.0, 8000.0, 0, -1, "room"),
        (29, "mcmn002.dar", 43000.0, 1960.0, -50916.0, 3, 0, "save"),
        (30, "mcmn003.dar", 71000.0, 1960.0, -50733.1, 3, 0, "warp"),
        (31, "mcmn002.dar", 70980.0, 17380.0, 6686.0, 1, -1, "save"),
        (32, "mcmn002.dar", 59000.0, 2760.0, -7274.0, 1, 0, "save"),
        (33, "mcmn002.dar", 60666.0, 2760.0, -34000.0, 2, 0, "save"),
    ],
    "roma": [
        (0, "roma000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "roma001.dar", 2000.0, 0.0, 16000.0, 0, 0, "room"),
        (2, "roma002.dar", -20000.0, 40.0, 22000.0, 0, 0, "room"),
        (3, "roma003.dar", -6000.0, 340.0, 40000.0, 0, 0, "room"),
        (4, "roma004.dar", 4000.0, 2340.0, 66000.0, 0, 0, "room"),
        (5, "roma005.dar", -3000.0, 1287.2, 59000.0, 0, 0, "room"),
        (6, "roma006.dar", 18000.0, 1949.8, 74000.0, 0, 0, "room"),
        (7, "roma007.dar", 11000.0, -2312.8, 60000.0, 0, 1, "room"),
        (8, "roma008.dar", 18000.0, 938.0, 54000.0, 0, 0, "room"),
        (9, "roma009.dar", 18000.0, -1260.0, 66000.0, 0, 1, "room"),
        (10, "roma010.dar", 2000.0, -2260.0, 64000.0, 0, 1, "room"),
        (11, "roma011.dar", 9000.0, -2312.8, 54000.0, 0, 1, "room"),
        (12, "roma012.dar", 11000.0, -2312.8, 74000.0, 0, 1, "room"),
        (13, "roma013.dar", 11000.0, -4312.8, 74000.0, 0, 2, "room"),
        (14, "roma014.dar", 11000.0, -4312.8, 54000.0, 0, 2, "room"),
        (15, "roma015.dar", -18000.0, 3087.2, 85000.0, 0, 0, "room"),
        (16, "roma016.dar", -38000.0, 3487.2, 64000.0, 0, 0, "room"),
        (17, "roma017.dar", -54000.0, 1287.2, 55000.0, 0, 0, "room"),
        (18, "roma018.dar", 11000.0, 1937.4, 60000.0, 0, 0, "room"),
        (19, "roma019.dar", 12000.0, -220.0, 14000.0, 0, 0, "room"),
        (20, "roma020.dar", 2000.0, 40.0, 26000.0, 0, 0, "room"),
        (21, "roma021.dar", 18000.0, 1948.1, 74000.0, 0, 0, "room"),
        (22, "roma022.dar", 18000.0, 941.4, 54000.0, 0, 0, "room"),
        (23, "roma023.dar", 18000.0, -1257.0, 66000.0, 0, 1, "room"),
        (24, "roma024.dar", 11000.0, -4312.8, 74000.0, 0, 2, "room"),
        (26, "mcmn002.dar", -9304.2, 340.0, 43000.0, 2, 0, "save"),
        (27, "mcmn002.dar", 11771.1, -4312.8, 64000.0, 2, 2, "save"),
        (28, "mcmn003.dar", -28000.0, 1287.2, 52226.9, 3, 0, "warp"),
        (29, "mcmn002.dar", -36000.0, 1287.2, 52234.0, 3, 0, "save"),
    ],
    "mora": [
        (0, "mora000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "mora001.dar", -20000.0, -1000.0, 12000.0, 0, 0, "room"),
        (2, "mora002.dar", -40000.0, -20.0, 24000.0, 0, 0, "room"),
        (3, "mora003.dar", -56000.0, -20.0, 24000.0, 0, 0, "room"),
        (4, "mora004.dar", -70000.0, -20.0, 24000.0, 0, 0, "room"),
        (5, "mora005.dar", -58000.0, -20.0, -6000.0, 0, 0, "room"),
        (6, "mora006.dar", -92000.0, -20.0, -800.0, 0, 0, "room"),
        (7, "mora007.dar", -50000.0, 2080.0, 60000.0, 0, 0, "room"),
        (8, "mora008.dar", -60000.0, 6080.0, 58000.0, 0, 0, "room"),
        (9, "mora009.dar", -70000.0, 2080.0, 60000.0, 0, 0, "room"),
        (10, "mora010.dar", -92000.0, 2080.0, 44000.0, 0, 0, "room"),
        (11, "mora011.dar", -80000.0, 980.0, 46000.0, 0, 0, "room"),
        (12, "mora012.dar", -106000.0, 2080.0, 35000.0, 0, 0, "room"),
        (13, "mora013.dar", -56400.0, 2080.0, 54000.0, 0, 0, "room"),
        (14, "mora014.dar", -64000.0, 6080.0, 40000.0, 0, 0, "room"),
        (15, "mora015.dar", -68400.0, 6080.0, 56000.0, 0, 0, "room"),
        (16, "mora016.dar", -82000.0, 980.0, 46000.0, 0, 0, "room"),
        (17, "mora017.dar", -88000.0, 980.0, 41000.0, 0, 0, "room"),
        (18, "mora018.dar", -58000.0, -2020.0, -16000.0, 0, 0, "room"),
        (19, "mora019.dar", -44000.0, -2020.0, -30000.0, 0, 0, "room"),
        (20, "mora020.dar", -20000.0, -1000.0, 12000.0, 0, 0, "room"),
        (21, "mora021.dar", -40000.0, -20.0, 24000.0, 0, 0, "room"),
        (22, "mora022.dar", -70000.0, -20.0, 24000.0, 0, 0, "room"),
        (23, "mora023.dar", -50000.0, 2080.0, 60000.0, 0, 0, "room"),
        (24, "mcmn002.dar", -34000.0, -2000.0, 12281.5, 1, 0, "save"),
        (25, "mcmn003.dar", -66000.0, -20.0, 17266.9, 3, 0, "warp"),
        (26, "mcmn002.dar", -89000.0, -20.0, -8726.0, 3, 0, "save"),
        (27, "mcmn002.dar", -53474.0, 2080.0, 32500.0, 2, 0, "save"),
        (28, "mcmn002.dar", -104625.8, 2080.0, 40000.0, 0, 0, "save"),
    ],
    "twna": [
        (0, "twna000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "twna001.dar", 6000.0, -0.2, -22000.0, 0, 0, "room"),
        (2, "twna002.dar", 14000.0, 15.8, -20000.0, 0, 0, "room"),
        (3, "twna003.dar", 6000.0, -1.2, -40000.0, 0, 0, "room"),
        (4, "twna004.dar", 28000.0, -1.2, -56000.0, 0, 0, "room"),
        (5, "twna005.dar", 30000.0, -11101.2, -78000.0, 0, 0, "room"),
        (6, "twna006.dar", 30000.0, -11221.2, -92000.0, 0, 0, "room"),
        (7, "twna007.dar", 48000.0, -1.2, -56000.0, 0, 0, "room"),
        (8, "twna008.dar", 68000.0, -7501.2, -68000.0, 0, 0, "room"),
        (9, "twna009.dar", 80000.0, -11001.2, -78000.0, 0, 0, "room"),
        (10, "twna010.dar", 32000.0, -7601.2, -72000.0, 0, 0, "room"),
        (11, "twna011.dar", 6000.0, 15.8, -40000.0, 0, 0, "room"),
        (12, "twna012.dar", 32000.0, -11101.2, -88000.0, 0, 0, "room"),
        (13, "twna013.dar", 28000.0, -11221.2, -100400.0, 0, 0, "room"),
        (14, "twna014.dar", 80000.0, -14001.2, -86000.0, 0, -1, "room"),
        (15, "twna015.dar", 0.0, -14001.2, 0.0, 0, -1, "room"),
        (16, "twna016.dar", 0.0, -3.4, 0.0, 0, 0, "room"),
        (17, "twna017.dar", 6000.0, 0.7, -22000.0, 0, 0, "room"),
        (18, "twna018.dar", 6000.0, -1.2, -40000.0, 0, 0, "room"),
        (20, "twna020.dar", 48000.0, -1.2, -56000.0, 0, 0, "room"),
        (21, "twna021.dar", 32000.0, -7501.2, -72000.0, 0, 0, "room"),
        (22, "mcmn003.dar", 8000.0, 15.8, -38752.2, 3, 0, "warp"),
        (23, "mcmn002.dar", -8000.0, -1.2, -76726.0, 3, 0, "save"),
        (24, "mcmn003.dar", 2000.0, -11101.2, -90833.1, 3, 0, "warp"),
        (25, "mcmn002.dar", 25000.0, -11101.2, -82726.0, 3, 0, "save"),
    ],
    "clka": [
        (0, "clka000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "clka001.dar", -14000.0, -2450.0, -30000.0, 0, 0, "room"),
        (2, "clka002.dar", -26000.0, -4198.0, -28000.0, 0, 0, "room"),
        (4, "clka004.dar", -6000.0, -4198.0, -36000.0, 0, 0, "room"),
        (5, "clka005.dar", -6000.0, -10198.0, -34000.0, 0, 1, "room"),
        (6, "clka006.dar", -34000.0, -10198.0, -28000.0, 0, 1, "room"),
        (7, "clka007.dar", -6000.0, -10198.0, -36000.0, 0, 1, "room"),
        (8, "clka008.dar", -34000.0, -16198.0, -28000.0, 0, 2, "room"),
        (9, "clka009.dar", -20000.0, -16198.0, -28000.0, 0, 2, "room"),
        (10, "clka010.dar", -6000.0, -13798.0, -42000.0, 0, 2, "room"),
        (11, "clka011.dar", -4000.0, -10198.0, -40000.0, 0, 1, "room"),
        (12, "clka012.dar", -20000.0, -4198.0, -34000.0, 0, 0, "room"),
        (13, "clka013.dar", -48000.0, -10198.0, -56000.0, 0, 1, "room"),
        (14, "clka014.dar", -22000.0, -17398.0, -30000.0, 0, 3, "room"),
        (15, "clka015.dar", -28000.0, -18648.0, -48000.0, 0, 3, "room"),
        (16, "clka016.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (17, "clka017.dar", -26000.0, -4198.0, -28000.0, 0, 0, "room"),
        (18, "clka018.dar", -6000.0, -10198.0, -34000.0, 0, 1, "room"),
        (20, "clka020.dar", -4000.0, -10198.0, -40000.0, 0, 1, "room"),
        (21, "clka021.dar", -22000.0, -19798.0, -30000.0, 0, 3, "room"),
        (22, "clka022.dar", -22000.0, -17398.0, -30000.0, 0, 3, "room"),
        (23, "clka023.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (24, "clka024.dar", -20000.0, -16198.0, -28000.0, 0, 2, "room"),
        (25, "mcmn002.dar", -30000.5, -4198.0, -48713.7, 3, 0, "save"),
        (26, "mcmn003.dar", -52000.0, -10198.0, -45506.9, 1, 1, "warp"),
        (27, "mcmn002.dar", -37000.0, -16198.0, -36726.0, 3, 2, "save"),
    ],
    "gara": [
        (0, "gara000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "gara001.dar", -6000.0, 0.0, -38000.0, 0, 0, "room"),
        (2, "gara002.dar", -14000.0, 0.0, -72000.0, 0, 0, "room"),
        (4, "gara004.dar", 20000.0, 0.0, -50000.0, 0, 0, "room"),
        (6, "gara006.dar", 20000.0, -0.8, -103000.0, 0, 0, "room"),
        (7, "gara007.dar", 22000.0, 0.0, -82000.0, 0, 0, "room"),
        (8, "gara008.dar", 20000.0, -956.6, -114000.0, 0, 0, "room"),
        (10, "gara010.dar", 30000.0, 1543.4, -132000.0, 0, 0, "room"),
        (11, "gara011.dar", 30000.0, 1543.4, -146000.0, 0, 0, "room"),
        (12, "gara012.dar", 16000.0, 1540.2, -152000.0, 0, 0, "room"),
        (13, "gara013.dar", 54000.0, 6543.4, -142000.0, 0, 0, "room"),
        (14, "gara014.dar", 64000.0, 8050.2, -148000.0, 0, 0, "room"),
        (15, "gara015.dar", 72000.0, 8057.1, -154000.0, 0, 0, "room"),
        (17, "gara017.dar", 24000.0, 1540.0, -149000.0, 0, 0, "room"),
        (18, "gara018.dar", 48000.0, 4543.4, -158000.0, 0, 0, "room"),
        (19, "gara019.dar", 54000.0, 4543.4, -161000.0, 0, 0, "room"),
        (20, "gara020.dar", 50000.0, 6543.4, -126000.0, 0, 0, "room"),
        (21, "gara021.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (22, "gara022.dar", -6000.0, 0.0, -38000.0, 0, 0, "room"),
        (23, "gara023.dar", 8000.0, 0.0, -48000.0, 0, 0, "room"),
        (25, "gara025.dar", 35000.0, 4543.4, -158000.0, 0, 0, "room"),
        (26, "gara026.dar", 44000.0, 4543.4, -166000.0, 0, 0, "room"),
        (27, "gara027.dar", 52000.0, 4543.4, -161000.0, 0, 0, "room"),
        (28, "mcmn002.dar", 14000.0, 0.0, -78712.0, 3, 0, "save"),
        (29, "mcmn002.dar", 22200.0, 1543.4, -136568.6, 3, 0, "save"),
        (30, "mcmn003.dar", 27000.0, 1543.4, -164353.7, 3, 0, "warp"),
        (31, "mcmn002.dar", 58000.0, 8050.2, -161412.0, 3, 0, "save"),
    ],
    "muga": [
        (0, "muga000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "muga001.dar", -54000.0, -9008.4, 24000.0, 0, 0, "room"),
        (2, "muga002.dar", -2000.0, -3600.0, -2000.0, 0, 1, "room"),
        (3, "muga003.dar", -46000.0, -1810.0, 14000.0, 0, 1, "room"),
        (4, "muga004.dar", -16000.0, -12150.0, 2000.0, 0, 1, "room"),
        (5, "muga005.dar", -16000.0, -9310.5, -8000.0, 0, 1, "room"),
        (6, "muga006.dar", -16000.0, -11376.9, 16000.0, 0, 1, "room"),
        (7, "muga007.dar", -64000.0, -10889.1, 24000.0, 0, 1, "room"),
        (8, "muga008.dar", 8000.0, -9310.5, -2000.0, 0, 1, "room"),
        (9, "muga009.dar", -42000.0, -12989.1, 6000.0, 0, 2, "room"),
        (10, "muga010.dar", 8000.0, -12910.5, -2000.0, 0, 2, "room"),
        (11, "muga011.dar", -28000.0, -12910.5, -16000.0, 0, 2, "room"),
        (12, "muga012.dar", -28000.0, -12910.5, 14000.0, 0, 2, "room"),
        (13, "muga013.dar", -20000.0, -12910.5, 6000.0, 0, 2, "room"),
        (14, "muga014.dar", 8000.0, -7810.5, -28000.0, 0, 1, "room"),
        (15, "muga015.dar", -16000.0, -10360.0, 2000.0, 0, 1, "room"),
        (16, "muga016.dar", -16000.0, -9310.5, -8000.0, 0, 1, "room"),
        (17, "muga017.dar", -16000.0, -11376.9, 16000.0, 0, 1, "room"),
        (18, "muga018.dar", -42000.0, -14489.1, 6000.0, 0, 2, "room"),
        (19, "muga019.dar", 8000.0, -12910.5, -2000.0, 0, 2, "room"),
        (20, "mcmn002.dar", -12000.0, -12150.0, -8726.0, 3, 1, "save"),
        (21, "mcmn002.dar", -31000.0, -10660.5, -30726.0, 3, 1, "save"),
        (22, "mcmn002.dar", -31000.0, -12716.9, 18726.0, 1, 1, "save"),
        (23, "mcmn002.dar", 8529.7, -7810.5, -24100.0, 2, 1, "save"),
        (24, "mcmn003.dar", -53000.0, -12989.1, -2546.5, 3, 2, "warp"),
    ],
    "wala": [
        (0, "wala000.dar", 0.0, 0.0, 0.0, 0, 0, "room"),
        (1, "wala001.dar", -13000.0, -2900.0, 28000.0, 0, 0, "room"),
        (2, "wala002.dar", 17000.0, -2900.0, 28000.0, 0, 0, "room"),
        (3, "wala003.dar", 21000.0, -2900.0, 20000.0, 0, 0, "room"),
        (4, "wala004.dar", 13000.0, -1900.0, 4000.0, 0, 0, "room"),
        (5, "wala005.dar", 9000.0, -1900.0, 24000.0, 0, 0, "room"),
        (6, "wala006.dar", 11000.0, -1900.0, 24000.0, 0, 0, "room"),
    ],
    "kepb": [
        (0, "kepb000.dar", 0.0, 0.0, 0.0, 0, -1, "room"),
        (1, "kepb001.dar", -28000.0, 0.0, -10000.0, 0, -1, "room"),
        (2, "kepb002.dar", 6000.0, 0.0, -34000.0, 0, -1, "room"),
        (3, "kepb003.dar", 8000.0, 0.0, 8000.0, 0, -1, "room"),
        (4, "kepb004.dar", 8000.0, -3600.0, 16000.0, 0, 0, "room"),
        (5, "kepb005.dar", -11000.0, 0.0, 8000.0, 0, -1, "room"),
        (6, "kepb006.dar", -11000.0, -7200.0, 32000.0, 0, 1, "room"),
        (7, "kepb007.dar", 4000.0, -7200.0, 32000.0, 0, 1, "room"),
        (8, "kepb008.dar", 4000.0, -10800.0, 32000.0, 0, 2, "room"),
        (9, "kepb009.dar", -11000.0, -10800.0, 32000.0, 0, 2, "room"),
        (10, "kepb010.dar", -11000.0, -14400.0, 32000.0, 0, 3, "room"),
        (11, "kepb011.dar", -26000.0, -14400.0, 26000.0, 0, 3, "room"),
        (12, "kepb012.dar", -17000.0, -18000.0, 32000.0, 0, 4, "room"),
        (13, "kepb013.dar", 4000.0, -18000.0, 32000.0, 0, 4, "room"),
        (14, "kepb014.dar", 4000.0, -14400.0, 32000.0, 0, 3, "room"),
        (15, "kepb015.dar", 4000.0, -18000.0, 22000.0, 0, 4, "room"),
        (16, "kepb016.dar", -11000.0, -21600.0, 32000.0, 0, 5, "room"),
        (17, "kepb017.dar", 4000.0, -21600.0, 16000.0, 0, 5, "room"),
        (18, "kepb018.dar", 4000.0, -21600.0, 32000.0, 0, 5, "room"),
        (19, "kepb019.dar", 4000.0, -25200.0, 32000.0, 0, 6, "room"),
        (27, "kepb027.dar", -27000.0, -21600.0, 2000.0, 0, 5, "room"),
        (28, "kepb028.dar", -28000.0, -21600.0, 10000.0, 0, 5, "room"),
        (29, "mcmn002.dar", -13900.0, 0.0, 726.0, 1, -1, "save"),
        (30, "mcmn002.dar", -14000.0, -7200.0, 32591.9, 1, 1, "save"),
        (31, "mcmn002.dar", -21000.0, -14400.0, 32552.8, 1, 3, "save"),
        (32, "mcmn003.dar", -6000.0, -25200.0, 25266.9, 3, 6, "warp"),
        (33, "mcmn002.dar", -22000.0, -25200.0, 25274.0, 3, 6, "save"),
    ],
    "kepc": [
        (0, "kepc000.dar", 0.0, 0.0, 0.0, 0, 6, "room"),
        (1, "kepc001.dar", 8000.0, -7000.0, -8000.0, 0, 6, "room"),
        (3, "kepc003.dar", 28000.0, -7000.0, -11000.0, 0, 6, "room"),
        (4, "kepc004.dar", 36000.0, -10500.0, -8000.0, 0, 6, "room"),
        (6, "mcmn002.dar", 10000.0, -7000.0, -15726.0, 3, 6, "save"),
    ],
}

# Caché de tablas LUT para unswizzling Morton por dimensiones (w, h)
_SWIZZLE_LUT_CACHE = {}

# Matriz S_obj = diag(1, -1, -1, 1): rotación 180° en X -> Y-arriba, -Z frente (estándar Wavefront OBJ en Blender)
_MAT_FLIP_YZ = (
    1.0, 0.0, 0.0, 0.0,
    0.0, -1.0, 0.0, 0.0,
    0.0, 0.0, -1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)

# Matriz S_glb = diag(-1, -1, 1, 1): rotación 180° en Z -> Y-arriba, +Z frente (estándar glTF 2.0 en Blender)
_MAT_FLIP_XY = (
    -1.0, 0.0, 0.0, 0.0,
    0.0, -1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)


# ---------------------------------------------------------------------------
# Utilidades matemáticas (matrices 4x4 row-major y cuaterniones xyzw)
# ---------------------------------------------------------------------------

def _mul_mat4(a, b):
    """Multiplica dos matrices 4x4 row-major almacenadas como tuplas de 16 floats."""
    return tuple(
        a[r * 4 + 0] * b[0 * 4 + c]
        + a[r * 4 + 1] * b[1 * 4 + c]
        + a[r * 4 + 2] * b[2 * 4 + c]
        + a[r * 4 + 3] * b[3 * 4 + c]
        for r in range(4)
        for c in range(4)
    )


def _inv_rigid(m):
    """Invierte una matriz 4x4 rígida (rotación ortonormal 3x3 + traslación en fila 3)."""
    r00, r01, r02 = m[0], m[4], m[8]
    r10, r11, r12 = m[1], m[5], m[9]
    r20, r21, r22 = m[2], m[6], m[10]
    tx, ty, tz = m[12], m[13], m[14]
    itx = -(tx * r00 + ty * r10 + tz * r20)
    ity = -(tx * r01 + ty * r11 + tz * r21)
    itz = -(tx * r02 + ty * r12 + tz * r22)
    return (
        r00, r01, r02, 0.0,
        r10, r11, r12, 0.0,
        r20, r21, r22, 0.0,
        itx, ity, itz, 1.0,
    )


def _norm_quat(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-8:
        return (0.0, 0.0, 0.0, 1.0)
    inv = 1.0 / n
    return (x * inv, y * inv, z * inv, w * inv)


def _mat_row_to_quat(m):
    """Convierte la parte 3x3 de una matriz row-major (v' = v * M) a cuaternión unitario (x, y, z, w)."""
    # M_col = M_row^T, donde m00..m22 son las filas de M_col
    m00, m01, m02 = m[0], m[4], m[8]
    m10, m11, m12 = m[1], m[5], m[9]
    m20, m21, m22 = m[2], m[6], m[10]
    tr = m00 + m11 + m22
    if tr > 0.0:
        s = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(max(1e-12, 1.0 + m00 - m11 - m22)) * 2.0
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(max(1e-12, 1.0 + m11 - m00 - m22)) * 2.0
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = math.sqrt(max(1e-12, 1.0 + m22 - m00 - m11)) * 2.0
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    return _norm_quat((x, y, z, w))


def _transform_pos(v, m):
    x, y, z = v
    return (
        x * m[0] + y * m[4] + z * m[8] + m[12],
        x * m[1] + y * m[5] + z * m[9] + m[13],
        x * m[2] + y * m[6] + z * m[10] + m[14],
    )


def _transform_nrm(n, m):
    nx, ny, nz = n
    return (
        nx * m[0] + ny * m[4] + nz * m[8],
        nx * m[1] + ny * m[5] + nz * m[9],
        nx * m[2] + ny * m[6] + nz * m[10],
    )


# ---------------------------------------------------------------------------
# Texturas (.tex tipo 2) y codificador PNG puro Python
# ---------------------------------------------------------------------------

def _swizzle_masks(width: int, height: int):
    """Calcula las máscaras de bits X/Y del swizzling Morton 2D de Xbox NV2A."""
    mx = 0
    my = 0
    bit = 1
    w, h = width, height
    while w > 1 or h > 1:
        if w > 1:
            mx |= bit
            bit <<= 1
            w >>= 1
        if h > 1:
            my |= bit
            bit <<= 1
            h >>= 1
    return mx, my


def _deposit(val: int, mask: int) -> int:
    """Deposita los bits de `val` en las posiciones activas de `mask` (PDEP)."""
    res = 0
    bit = 1
    while mask:
        lsb = mask & -mask
        if val & bit:
            res |= lsb
        mask ^= lsb
        bit <<= 1
    return res


def _get_swizzle_lut(width: int, height: int):
    key = (width, height)
    lut = _SWIZZLE_LUT_CACHE.get(key)
    if lut is None:
        mx, my = _swizzle_masks(width, height)
        row_lut = [_deposit(y, my) for y in range(height)]
        col_lut = [_deposit(x, mx) for x in range(width)]
        lut = (row_lut, col_lut)
        _SWIZZLE_LUT_CACHE[key] = lut
    return lut


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag)
    crc = zlib.crc32(payload, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def encode_png_rgba(width: int, height: int, rgba_rows: list) -> bytes:
    """Codifica un PNG RGBA de 8 bits por canal en memoria sin dependencias externas."""
    raw = bytearray()
    for row in rgba_rows:
        raw.append(0)  # Filter type 0 (None)
        raw.extend(row)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def write_png_rgba(path: str, width: int, height: int, rgba_rows: list) -> bytes:
    png_bytes = encode_png_rgba(width, height, rgba_rows)
    with open(path, "wb") as f:
        f.write(png_bytes)
    return png_bytes


def decode_tex(tex_data: bytes):
    """
    Decodifica un bloque .tex (tipo 2, firma 0x29857294).

    Retorna dict con:
      - kind: "image" | "palette_only" | "unsupported"
      - tex_id, width, height, rgba_rows, alpha_kind ("OPAQUE" | "MASK" | "BLEND")
    """
    if len(tex_data) < 0x80:
        return {"kind": "unsupported", "reason": "too_short"}

    magic, count, data_sz, tex_id = struct.unpack_from("<4I", tex_data, 0x00)
    if magic != TEX_MAGIC:
        return {"kind": "unsupported", "reason": f"bad_magic_{magic:#x}"}

    tex_struct_off, pal_struct_off = struct.unpack_from("<HH", tex_data, 0x10)
    width, height = struct.unpack_from("<HH", tex_data, 0x14)

    if tex_struct_off + 0x2C > len(tex_data) or pal_struct_off + 0x08 > len(tex_data):
        return {"kind": "unsupported", "tex_id": tex_id, "reason": "bad_struct_offsets"}

    tex_common, tex_data_rel = struct.unpack_from("<II", tex_data, tex_struct_off)
    d3d_fmt = struct.unpack_from("<I", tex_data, tex_struct_off + 0x28)[0]
    pal_common, pal_data_rel = struct.unpack_from("<II", tex_data, pal_struct_off)

    if tex_common == 0 and pal_common != 0:
        return {
            "kind": "palette_only",
            "tex_id": tex_id,
            "width": width,
            "height": height,
        }

    if d3d_fmt != 0x0B:
        return {
            "kind": "unsupported",
            "tex_id": tex_id,
            "reason": f"unsupported_fmt_{d3d_fmt:#x}",
        }

    px_off = tex_struct_off + tex_data_rel
    pal_off = pal_struct_off + pal_data_rel
    px_size = width * height

    if px_off + px_size > len(tex_data) or pal_off + 1024 > len(tex_data):
        return {"kind": "unsupported", "tex_id": tex_id, "reason": "data_oob"}

    pal_bytes = tex_data[pal_off:pal_off + 1024]
    max_alpha = max(pal_bytes[3::4])
    force_opaque = (max_alpha == 0)

    pal_rgba = [None] * 256
    pal_alpha = [255] * 256
    for i in range(256):
        o = i * 4
        b = pal_bytes[o]
        g = pal_bytes[o + 1]
        r = pal_bytes[o + 2]
        a = 255 if force_opaque else pal_bytes[o + 3]
        pal_rgba[i] = bytes((r, g, b, a))
        pal_alpha[i] = a

    swizzled = tex_data[px_off:px_off + px_size]
    row_lut, col_lut = _get_swizzle_lut(width, height)
    rgba_rows = []
    a_zero = 0
    a_mid = 0
    for y in range(height):
        ry = row_lut[y]
        row_parts = []
        for x in range(width):
            ci = swizzled[ry | col_lut[x]]
            row_parts.append(pal_rgba[ci])
            av = pal_alpha[ci]
            if av <= 8:
                a_zero += 1
            elif av < 247:
                a_mid += 1
        rgba_rows.append(b"".join(row_parts))

    total_px = max(1, width * height)
    if a_mid > total_px * 0.02:
        alpha_kind = "BLEND"
    elif a_zero > 0 or a_mid > 0:
        alpha_kind = "MASK"
    else:
        alpha_kind = "OPAQUE"

    return {
        "kind": "image",
        "tex_id": tex_id,
        "width": width,
        "height": height,
        "rgba_rows": rgba_rows,
        "force_opaque": force_opaque,
        "alpha_kind": alpha_kind,
    }


# ---------------------------------------------------------------------------
# Esqueleto (.skl tipo 15), Modelos (.mdl tipo 14) y Animaciones (.anm tipo 18)
# ---------------------------------------------------------------------------

def decode_skl(skl_data: bytes):
    """Decodifica las matrices de bind-pose y jerarquía de padres de un bloque .skl (tipo 15)."""
    if len(skl_data) < 0x20:
        return None
    magic = struct.unpack_from("<I", skl_data, 0x00)[0]
    if magic != SKL_MAGIC:
        return None
    mat_off, mat_cnt, parent_off = struct.unpack_from("<3I", skl_data, 0x0C)
    if mat_cnt == 0 or mat_off + mat_cnt * 64 > len(skl_data):
        return None
    matrices = [struct.unpack_from("<16f", skl_data, mat_off + i * 64) for i in range(mat_cnt)]
    parents = ()
    if parent_off + mat_cnt * 2 <= len(skl_data):
        parents = struct.unpack_from(f"<{mat_cnt}H", skl_data, parent_off)
    return {
        "matrices": matrices,
        "parents": parents,
    }


def decode_mdl(
    mdl_data: bytes,
    apply_skinning: bool = True,
    y_up: bool = True,
    z_forward: bool = False,
    scale: float = DEFAULT_SCALE,
    skl_override: dict = None,
):
    """
    Decodifica un modelo .mdl (tipo 14, firma 0xFFFF0003).

    Calcula para cada vértice:
      - Posición y normal en bind-pose (Y-arriba opcional y escalado a metros).
      - UVs en convención D3D/glTF (v=0 arriba) y OBJ (1-v).
      - Joints (4 índices de hueso real en [0..mat_cnt-1]) y Weights (4 floats normalizados)
        equivalentes algebraicamente al skinning del juego (incluyendo matrices extra de pares).
    """
    if len(mdl_data) < 0x40:
        return None

    magic = struct.unpack_from("<I", mdl_data, 0x00)[0]
    if magic != MDL_MAGIC:
        return None

    mat_off, mat_cnt = struct.unpack_from("<2I", mdl_data, 0x08)
    parent_off = struct.unpack_from("<I", mdl_data, 0x10)[0]
    extra_cnt, extra_tbl_off, extra_off = struct.unpack_from("<3I", mdl_data, 0x14)
    tex_cnt, tex_off = struct.unpack_from("<2I", mdl_data, 0x38)

    matrices = []
    for i in range(mat_cnt):
        off = mat_off + i * 64
        if off + 64 <= len(mdl_data):
            matrices.append(struct.unpack_from("<16f", mdl_data, off))

    parents = ()
    if mat_cnt > 0 and parent_off + mat_cnt * 2 <= len(mdl_data):
        parents = struct.unpack_from(f"<{mat_cnt}H", mdl_data, parent_off)

    # Si existe un .skl con el mismo número de huesos, utilizar su jerarquía/matrices si faltaran
    if skl_override and len(skl_override.get("matrices", ())) == len(matrices):
        if not parents and skl_override.get("parents"):
            parents = skl_override["parents"]

    # Detectar huesos raíz estacionados en el origen (proyectiles/accesorios animados)
    has_non_origin_bone = any(
        (m[12] * m[12] + m[13] * m[13] + m[14] * m[14]) > 1e-4 for m in matrices
    )
    origin_bones = set()
    if has_non_origin_bone:
        for i, m in enumerate(matrices):
            dist2 = m[12] * m[12] + m[13] * m[13] + m[14] * m[14]
            is_root = (i >= len(parents)) or (parents[i] == 0xFFFF)
            if is_root and dist2 <= 1e-4:
                origin_bones.add(i)

    # Matrices extra de enlace (b0, b1): extra_mat[e] * M[b1] en bind-pose; su joint real es b1
    extra_bind_mats = []
    extra_pairs = []
    for ei in range(extra_cnt):
        m_off = extra_off + ei * 64
        p_off = extra_tbl_off + ei * 4
        if m_off + 64 > len(mdl_data):
            break
        em = struct.unpack_from("<16f", mdl_data, m_off)
        if p_off + 4 <= len(mdl_data):
            b0, b1 = struct.unpack_from("<2H", mdl_data, p_off)
            extra_pairs.append((b0, b1))
            if b1 < len(matrices):
                extra_bind_mats.append(_mul_mat4(em, matrices[b1]))
            else:
                extra_bind_mats.append(em)
        else:
            extra_pairs.append((0, 0))
            extra_bind_mats.append(em)

    tex_ids = []
    if tex_cnt > 0 and tex_off + tex_cnt * 4 <= len(mdl_data):
        tex_ids = list(struct.unpack_from(f"<{tex_cnt}I", mdl_data, tex_off))

    submeshes = []
    sub_global_idx = 0

    # Solo listas 0 (+0x20, opaca) y 1 (+0x28, translúcida); +0x30 en escenarios tipo 3 es tabla de culling espacial
    for pass_idx in (0, 1):
        sub_cnt, sub_off = struct.unpack_from("<2I", mdl_data, 0x20 + pass_idx * 8)
        if sub_cnt == 0 or sub_off == 0 or sub_off >= len(mdl_data):
            continue

        pos = sub_off
        for _ in range(sub_cnt):
            if pos + 0xB0 > len(mdl_data):
                break
            sub_sz = struct.unpack_from("<I", mdl_data, pos)[0]
            if sub_sz == 0 or pos + sub_sz > len(mdl_data):
                break

            b0_off = struct.unpack_from("<I", mdl_data, pos + 0x08)[0]
            n_norm, off_norm = struct.unpack_from("<2I", mdl_data, pos + 0x1C)
            n_ext, off_ext = struct.unpack_from("<2I", mdl_data, pos + 0x24)
            tex_idx = struct.unpack_from("<I", mdl_data, pos + 0x34)[0]
            tex_id = tex_ids[tex_idx] if tex_idx < len(tex_ids) else None
            # +0x43: part_id (0 = cuerpo base; 1..N = manos intercambiables, accesorios, proyectiles)
            # +0x44: bit 0 = backface culling (0 = doble cara como tela/cabello/vegetación, 1 = una cara)
            part_id = mdl_data[pos + 0x43]
            cull_flag = struct.unpack_from("<I", mdl_data, pos + 0x44)[0]
            double_sided = ((cull_flag & 1) == 0)

            dr, dg, db, da = struct.unpack_from("<4f", mdl_data, pos + 0x60)
            diffuse = (
                max(0.0, min(1.0, dr / 128.0)) if dr > 0 else 1.0,
                max(0.0, min(1.0, dg / 128.0)) if dg > 0 else 1.0,
                max(0.0, min(1.0, db / 128.0)) if db > 0 else 1.0,
                max(0.0, min(1.0, da / 128.0)) if da > 0 else 1.0,
            )

            norm_bones = ()
            if n_norm > 0 and pos + off_norm + n_norm * 2 <= pos + sub_sz:
                norm_bones = struct.unpack_from(f"<{n_norm}H", mdl_data, pos + off_norm)

            ext_bones = ()
            if n_ext > 0 and pos + off_ext + n_ext * 2 <= pos + sub_sz:
                ext_bones = struct.unpack_from(f"<{n_ext}H", mdl_data, pos + off_ext)

            b0 = pos + b0_off
            if b0 + 0x0C > pos + sub_sz:
                pos += sub_sz
                continue

            b0_u0, b0_u1, b0_u2 = struct.unpack_from("<3I", mdl_data, b0)

            sub_verts = []
            sub_nrms = []
            sub_uvs_d3d = []
            sub_colors = []
            sub_joints = []
            sub_weights = []
            sub_tris = []
            used_bones = set()
            has_vcolor = False

            # Caso A: Submalla estática de escenario/sala (tipo 3, b0_u1 == 0x30 y b0_u2 == 0, vértices de 36 bytes)
            if b0_u2 == 0 and b0_u1 == 0x30 and b0 + 0x30 <= pos + sub_sz:
                u = struct.unpack_from("<12I", mdl_data, b0)
                vtx_cnt = u[3]
                ib_rel = u[5]
                idx_cnt = u[7]
                vb_off = b0 + 0x30
                ib_off = b0 + 0x10 + ib_rel
                stride = (ib_off - vb_off) // vtx_cnt if vtx_cnt > 0 else 0
                if stride == 36 and vb_off + vtx_cnt * 36 <= pos + sub_sz and ib_off + idx_cnt * 2 <= pos + sub_sz:
                    has_vcolor = True
                    # Si la sala tiene matriz raíz != identidad en M[0], aplicarla opcionalmente
                    m_root = matrices[0] if (apply_skinning and matrices) else None
                    for vi in range(vtx_cnt):
                        vo = vb_off + vi * 36
                        px, py, pz = struct.unpack_from("<3f", mdl_data, vo)
                        cb, cg, cr, ca = mdl_data[vo + 12], mdl_data[vo + 13], mdl_data[vo + 14], mdl_data[vo + 15]
                        u_tc, v_tc = struct.unpack_from("<2f", mdl_data, vo + 16)
                        nx, ny, nz = struct.unpack_from("<3f", mdl_data, vo + 24)

                        if m_root is not None:
                            px, py, pz = _transform_pos((px, py, pz), m_root)
                            nx, ny, nz = _transform_nrm((nx, ny, nz), m_root)

                        # Negar normales para alinearlas con winding CCW hacia afuera
                        nx, ny, nz = -nx, -ny, -nz

                        if y_up:
                            if z_forward:
                                px, py = -px, -py
                                nx, ny = -nx, -ny
                            else:
                                py, pz = -py, -pz
                                ny, nz = -ny, -nz

                        if scale != 1.0:
                            px *= scale
                            py *= scale
                            pz *= scale

                        nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
                        if nlen > 1e-6:
                            nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
                        else:
                            nx, ny, nz = 0.0, 1.0, 0.0

                        sub_verts.append((px, py, pz))
                        sub_nrms.append((nx, ny, nz))
                        sub_uvs_d3d.append((u_tc, v_tc))
                        sub_colors.append((cr, cg, cb, ca))
                        sub_joints.append((0, 0, 0, 0))
                        sub_weights.append((1.0, 0.0, 0.0, 0.0))

                    idxs = struct.unpack_from(f"<{idx_cnt}H", mdl_data, ib_off)
                    for k in range(idx_cnt - 2):
                        a, b, c = idxs[k], idxs[k + 1], idxs[k + 2]
                        if a == b or b == c or a == c:
                            continue
                        if a >= vtx_cnt or b >= vtx_cnt or c >= vtx_cnt:
                            continue
                        if (k & 1) == 1:
                            b, c = c, b
                        sub_tris.append((a, b, c))
            else:
                # Caso B: Submalla con batches de skinning (64 o 68 bytes por vértice)
                nbatch = b0_u0
                for bi in range(nbatch):
                    h_off = b0 + 0x0C + bi * 0x34
                    if h_off + 0x34 > pos + sub_sz:
                        break
                    h = struct.unpack_from("<13I", mdl_data, h_off)
                    idx_cnt = h[6]
                    vtx_cnt = h[7]
                    stride = h[8]
                    ib_off = h_off + h[10]
                    vb_off = h_off + 0x0C + h[11]
                    tail_off = h_off + h[12]

                    if stride not in (64, 68):
                        continue
                    if vb_off + vtx_cnt * stride > pos + sub_sz or ib_off + idx_cnt * 2 > pos + sub_sz:
                        continue

                    tmap = ()
                    if tail_off + 80 <= pos + sub_sz:
                        tmap = struct.unpack_from("<20I", mdl_data, tail_off)

                    base_v = len(sub_verts)

                    for vi in range(vtx_cnt):
                        vo = vb_off + vi * stride
                        if stride == 64:
                            px, py, pz, nx, ny, nz, u_tc, v_tc = struct.unpack_from("<8f", mdl_data, vo)
                            bregs = struct.unpack_from("<4f", mdl_data, vo + 32)
                            bws = struct.unpack_from("<4f", mdl_data, vo + 48)
                            vcol = (255, 255, 255, 255)
                        else:
                            px, py, pz = struct.unpack_from("<3f", mdl_data, vo)
                            cb, cg, cr, ca = mdl_data[vo + 12], mdl_data[vo + 13], mdl_data[vo + 14], mdl_data[vo + 15]
                            vcol = (cr, cg, cb, ca)
                            has_vcolor = True
                            u_tc, v_tc = struct.unpack_from("<2f", mdl_data, vo + 16)
                            nx, ny, nz = struct.unpack_from("<3f", mdl_data, vo + 24)
                            bregs = struct.unpack_from("<4f", mdl_data, vo + 36)
                            bws = struct.unpack_from("<4f", mdl_data, vo + 52)

                        joint_w = {}
                        if matrices and tmap and (norm_bones or ext_bones):
                            wx = wy = wz = 0.0
                            wnx = wny = wnz = 0.0
                            wsum = 0.0
                            for k in range(4):
                                w = bws[k]
                                if w <= 1e-6:
                                    continue
                                slot = int(round(bregs[k] / 3.0))
                                if 0 <= slot < len(tmap):
                                    local_idx = tmap[slot]
                                    m = None
                                    real_joint = None
                                    if local_idx < len(norm_bones):
                                        bone_id = norm_bones[local_idx]
                                        if bone_id < len(matrices):
                                            m = matrices[bone_id]
                                            real_joint = bone_id
                                            used_bones.add(bone_id)
                                    else:
                                        ext_pos = local_idx - len(norm_bones)
                                        if 0 <= ext_pos < len(ext_bones):
                                            ex_id = ext_bones[ext_pos]
                                            if ex_id < len(extra_bind_mats):
                                                m = extra_bind_mats[ex_id]
                                                if ex_id < len(extra_pairs):
                                                    b0_p, b1_p = extra_pairs[ex_id]
                                                    real_joint = b1_p if b1_p < len(matrices) else b0_p
                                                    used_bones.add(b0_p)
                                    if m is not None and real_joint is not None:
                                        joint_w[real_joint] = joint_w.get(real_joint, 0.0) + w
                                        if apply_skinning:
                                            tx, ty, tz = _transform_pos((px, py, pz), m)
                                            tnx, tny, tnz = _transform_nrm((nx, ny, nz), m)
                                            wx += w * tx
                                            wy += w * ty
                                            wz += w * tz
                                            wnx += w * tnx
                                            wny += w * tny
                                            wnz += w * tnz
                                        wsum += w
                            if apply_skinning and wsum > 1e-6:
                                if abs(wsum - 1.0) > 1e-3:
                                    inv_w = 1.0 / wsum
                                    wx *= inv_w
                                    wy *= inv_w
                                    wz *= inv_w
                                px, py, pz = wx, wy, wz
                                nlen = math.sqrt(wnx * wnx + wny * wny + wnz * wnz)
                                if nlen > 1e-6:
                                    nx, ny, nz = wnx / nlen, wny / nlen, wnz / nlen

                        if joint_w:
                            items = sorted(joint_w.items(), key=lambda kv: -kv[1])[:4]
                            s_w = sum(w for _, w in items) or 1.0
                            j_list = [j for j, _ in items] + [0] * (4 - len(items))
                            w_list = [w / s_w for _, w in items] + [0.0] * (4 - len(items))
                        else:
                            j_list = [0, 0, 0, 0]
                            w_list = [1.0, 0.0, 0.0, 0.0]

                        # Las normales almacenadas en el .mdl de Castlevania COD apuntan hacia adentro;
                        # negarlas aquí alinea el sombreado con el winding CCW hacia afuera en Blender/glTF/OBJ.
                        nx, ny, nz = -nx, -ny, -nz

                        if y_up:
                            if z_forward:
                                px = -px
                                py = -py
                                nx = -nx
                                ny = -ny
                            else:
                                py = -py
                                pz = -pz
                                ny = -ny
                                nz = -nz

                        if scale != 1.0:
                            px *= scale
                            py *= scale
                            pz *= scale

                        nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
                        if nlen > 1e-6:
                            nx /= nlen
                            ny /= nlen
                            nz /= nlen
                        else:
                            nx, ny, nz = 0.0, 1.0, 0.0

                        sub_verts.append((px, py, pz))
                        sub_nrms.append((nx, ny, nz))
                        sub_uvs_d3d.append((u_tc, v_tc))
                        sub_colors.append(vcol)
                        sub_joints.append(tuple(j_list))
                        sub_weights.append(tuple(w_list))

                    idxs = struct.unpack_from(f"<{idx_cnt}H", mdl_data, ib_off)
                    for k in range(idx_cnt - 2):
                        a = idxs[k]
                        b = idxs[k + 1]
                        c = idxs[k + 2]
                        if a == b or b == c or a == c:
                            continue
                        if a >= vtx_cnt or b >= vtx_cnt or c >= vtx_cnt:
                            continue
                        if (k & 1) == 1:
                            b, c = c, b
                        sub_tris.append((base_v + a, base_v + b, base_v + c))

            if sub_tris:
                bones_sorted = sorted(used_bones) if used_bones else list(norm_bones)
                is_origin_part = bool(bones_sorted) and all(b in origin_bones for b in bones_sorted)
                submeshes.append({
                    "index": sub_global_idx,
                    "pass_idx": pass_idx,
                    "part_id": part_id,
                    "double_sided": double_sided,
                    "has_vcolor": has_vcolor,
                    "tex_idx": tex_idx,
                    "tex_id": tex_id,
                    "bones": bones_sorted,
                    "is_origin_part": is_origin_part,
                    "diffuse": diffuse,
                    "verts": sub_verts,
                    "nrms": sub_nrms,
                    "uvs_d3d": sub_uvs_d3d,
                    "colors": sub_colors,
                    "joints": sub_joints,
                    "weights": sub_weights,
                    "tris": sub_tris,
                })
            sub_global_idx += 1
            pos += sub_sz

    return {
        "matrices": matrices,
        "parents": parents,
        "origin_bones": origin_bones,
        "tex_ids": tex_ids,
        "submeshes": submeshes,
        "y_up": y_up,
        "z_forward": z_forward,
        "scale": scale,
    }


def decode_type4_prop(
    prop_data: bytes,
    default_tex_id=None,
    available_tex_ids=None,
    y_up: bool = True,
    z_forward: bool = False,
    scale: float = DEFAULT_SCALE,
):
    """
    Decodifica objetos 3D estáticos de escenario tipo 4 (firma 0xFFF00000: barriles, sillas,
    cañones, barricadas, candelabros, góndolas en archivos embg*.dar).
    """
    if len(prop_data) < 0x20:
        return None
    magic = struct.unpack_from("<I", prop_data, 0x00)[0]
    if magic != PROP4_MAGIC:
        return None

    tbl_off = struct.unpack_from("<I", prop_data, 0x08)[0]
    hdr_tex_id = struct.unpack_from("<I", prop_data, 0x14)[0]
    chunk_cnt = struct.unpack_from("<I", prop_data, 0x18)[0]
    if chunk_cnt == 0 or tbl_off + chunk_cnt * 0x30 > len(prop_data):
        return None

    # El offset +0x14 del header PROP4 almacena el tex_id exacto que usa el objeto
    if hdr_tex_id and (available_tex_ids is None or hdr_tex_id in available_tex_ids):
        prop_tex_id = hdr_tex_id
    else:
        prop_tex_id = default_tex_id

    submeshes = []
    for ci in range(chunk_cnt):
        co = tbl_off + ci * 0x30
        u = struct.unpack_from("<12I", prop_data, co)
        vb_off = co + u[1]
        vtx_cnt = u[3]
        ib_off = co + 0x10 + u[5]
        idx_cnt = u[7]
        if vtx_cnt == 0 or idx_cnt < 3:
            continue
        stride = (ib_off - vb_off) // vtx_cnt
        if stride != 32:
            continue
        if vb_off + vtx_cnt * 32 > len(prop_data) or ib_off + idx_cnt * 2 > len(prop_data):
            continue

        verts, nrms, uvs, colors, joints, weights, tris = [], [], [], [], [], [], []
        for vi in range(vtx_cnt):
            vo = vb_off + vi * 32
            px, py, pz, nx, ny, nz, u_tc, v_tc = struct.unpack_from("<8f", prop_data, vo)
            nx, ny, nz = -nx, -ny, -nz
            if y_up:
                if z_forward:
                    px, py = -px, -py
                    nx, ny = -nx, -ny
                else:
                    py, pz = -py, -pz
                    ny, nz = -ny, -nz
            if scale != 1.0:
                px *= scale
                py *= scale
                pz *= scale
            nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
            if nlen > 1e-6:
                nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
            else:
                nx, ny, nz = 0.0, 1.0, 0.0
            verts.append((px, py, pz))
            nrms.append((nx, ny, nz))
            uvs.append((u_tc, v_tc))
            colors.append((255, 255, 255, 255))
            joints.append((0, 0, 0, 0))
            weights.append((1.0, 0.0, 0.0, 0.0))

        idxs = struct.unpack_from(f"<{idx_cnt}H", prop_data, ib_off)
        for k in range(idx_cnt - 2):
            a, b, c = idxs[k], idxs[k + 1], idxs[k + 2]
            if a == b or b == c or a == c:
                continue
            if a >= vtx_cnt or b >= vtx_cnt or c >= vtx_cnt:
                continue
            if (k & 1) == 1:
                b, c = c, b
            # Los props tipo 4 de Xbox empaquetan cada triángulo de strip con padding de 6 índices
            # (k siempre par), perdiendo la alternancia de paridad en ~50% de las caras.
            # Alinear cada cara con el promedio de sus normales exteriores restaura el winding CCW.
            va, vb, vc = verts[a], verts[b], verts[c]
            ux, uy, uz = vb[0] - va[0], vb[1] - va[1], vb[2] - va[2]
            vx, vy, vz = vc[0] - va[0], vc[1] - va[1], vc[2] - va[2]
            fx = uy * vz - uz * vy
            fy = uz * vx - ux * vz
            fz = ux * vy - uy * vx
            na, nb, nc = nrms[a], nrms[b], nrms[c]
            if (
                fx * (na[0] + nb[0] + nc[0])
                + fy * (na[1] + nb[1] + nc[1])
                + fz * (na[2] + nb[2] + nc[2])
                < 0.0
            ):
                b, c = c, b
            tris.append((a, b, c))

        if tris:
            submeshes.append({
                "index": ci,
                "pass_idx": 0,
                "part_id": 0,
                "double_sided": False,
                "has_vcolor": False,
                "tex_idx": 0,
                "tex_id": prop_tex_id,
                "bones": [],
                "is_origin_part": False,
                "diffuse": (1.0, 1.0, 1.0, 1.0),
                "verts": verts,
                "nrms": nrms,
                "uvs_d3d": uvs,
                "colors": colors,
                "joints": joints,
                "weights": weights,
                "tris": tris,
            })

    if not submeshes:
        return None
    return {
        "matrices": [],
        "parents": (),
        "origin_bones": set(),
        "tex_ids": [prop_tex_id] if prop_tex_id is not None else [],
        "submeshes": submeshes,
        "y_up": y_up,
        "z_forward": z_forward,
        "scale": scale,
    }


def decode_anm(
    anm_data: bytes,
    y_up: bool = True,
    z_forward: bool = True,
    scale: float = DEFAULT_SCALE,
    fps: float = DEFAULT_FPS,
):
    """
    Decodifica un clip de animación .anm (tipo 18, firma 0xFF010001).

    Soporta todos los formatos de pistas del juego:
      - Rotación (cuaternión xyzw): 0x0D (i16 linear), 0x0E (i16 cubic), 0x01 (f32 linear), 0x02 (f32 cubic)
      - Traslación (xyz):           0x10 (i16/16 linear), 0x11 (i16/16 cubic), 0x04 (f32 linear), 0x05 (f32 cubic), 0x07 (f32 bezier)
      - Escala (xyz):               0x14 (i16/4096 linear), 0x0A (f32 linear)
    Tiempos de keyframes:
      - flg == 1 -> uint8, flg == 0 -> uint16 (en frames a `fps`).
    """
    if len(anm_data) < 0x20:
        return None
    magic, frame_count = struct.unpack_from("<2I", anm_data, 0x00)
    if magic != ANM_MAGIC:
        return None

    skl_off, ch_off = struct.unpack_from("<2I", anm_data, 0x10)
    if ch_off + 8 > len(anm_data):
        return None

    bone_count = 0
    bone_parents = ()
    if skl_off + 8 <= len(anm_data):
        bone_count = struct.unpack_from("<H", anm_data, skl_off + 4)[0]
        if bone_count > 0 and skl_off + 10 <= len(anm_data):
            table_rel = struct.unpack_from("<H", anm_data, skl_off + 8)[0]
            tbl_abs = skl_off + table_rel
            if tbl_abs + bone_count * 2 <= len(anm_data):
                pars = []
                for bi in range(bone_count):
                    _bid, par_b = struct.unpack_from("<BB", anm_data, tbl_abs + bi * 2)
                    pars.append(0xFFFF if par_b == 0xFF else par_b)
                bone_parents = tuple(pars)

    # Leer lista de offsets relativos de pistas en ch_off + 8 (terminada en 0)
    track_offs = []
    pos = ch_off + 8
    while pos + 4 <= len(anm_data):
        rel = struct.unpack_from("<I", anm_data, pos)[0]
        pos += 4
        if rel == 0:
            break
        track_offs.append(ch_off + rel)

    tracks = []
    inv_fps = 1.0 / max(1.0, float(fps))

    for ti, to in enumerate(track_offs):
        if to + 16 > len(anm_data):
            continue
        ttype = struct.unpack_from("<I", anm_data, to)[0]
        kcnt, bid, flg = struct.unpack_from("<HBB", anm_data, to + 4)
        t_off, v_off = struct.unpack_from("<2I", anm_data, to + 8)
        if kcnt == 0:
            continue

        t_abs = to + t_off
        v_abs = to + v_off

        # Leer tiempos de keyframes
        if flg == 1:
            if t_abs + kcnt > len(anm_data):
                continue
            raw_frames = struct.unpack_from(f"<{kcnt}B", anm_data, t_abs)
        else:
            if t_abs + kcnt * 2 > len(anm_data):
                continue
            raw_frames = struct.unpack_from(f"<{kcnt}H", anm_data, t_abs)

        # Determinar propiedad y stride de valores
        if ttype in (0x0D, 0x0E):
            path = "rotation"
            v_stride = 8 if ttype == 0x0D else 16
            fmt = "i16_quat"
        elif ttype in (0x01, 0x02):
            path = "rotation"
            v_stride = 16 if ttype == 0x01 else 32
            fmt = "f32_quat"
        elif ttype in (0x10, 0x11):
            path = "translation"
            v_stride = 8 if ttype == 0x10 else 24
            fmt = "i16_pos"
        elif ttype in (0x04, 0x05, 0x07):
            path = "translation"
            v_stride = 16 if ttype == 0x04 else (48 if ttype == 0x05 else 32)
            fmt = "f32_pos"
        elif ttype == 0x14:
            path = "scale"
            v_stride = 8
            fmt = "i16_scl"
        elif ttype == 0x0A:
            path = "scale"
            v_stride = 16
            fmt = "f32_scl"
        else:
            continue

        if v_abs + kcnt * v_stride > len(anm_data):
            # Recortar si el stride cubic excede el bloque final
            avail = (len(anm_data) - v_abs) // v_stride
            if avail <= 0:
                continue
            kcnt = min(kcnt, avail)
            raw_frames = raw_frames[:kcnt]

        # Decodificar valores y asegurar tiempos estrictamente crecientes (requerido por glTF 2.0)
        dedup_times = []
        dedup_vals = []
        prev_q = None

        for ki in range(kcnt):
            t_sec = raw_frames[ki] * inv_fps
            vo = v_abs + ki * v_stride
            if fmt == "i16_quat":
                qx, qy, qz, qw = struct.unpack_from("<4h", anm_data, vo)
                q = _norm_quat((qx / 32767.0, qy / 32767.0, qz / 32767.0, qw / 32767.0))
                if y_up:
                    q = (-q[0], -q[1], q[2], q[3]) if z_forward else (q[0], -q[1], -q[2], q[3])
                if prev_q is not None and (q[0]*prev_q[0] + q[1]*prev_q[1] + q[2]*prev_q[2] + q[3]*prev_q[3]) < 0.0:
                    q = (-q[0], -q[1], -q[2], -q[3])
                prev_q = q
                val = q
            elif fmt == "f32_quat":
                qx, qy, qz, qw = struct.unpack_from("<4f", anm_data, vo)
                q = _norm_quat((qx, qy, qz, qw))
                if y_up:
                    q = (-q[0], -q[1], q[2], q[3]) if z_forward else (q[0], -q[1], -q[2], q[3])
                if prev_q is not None and (q[0]*prev_q[0] + q[1]*prev_q[1] + q[2]*prev_q[2] + q[3]*prev_q[3]) < 0.0:
                    q = (-q[0], -q[1], -q[2], -q[3])
                prev_q = q
                val = q
            elif fmt == "i16_pos":
                tx, ty, tz, _ = struct.unpack_from("<4h", anm_data, vo)
                tx /= 16.0
                ty /= 16.0
                tz /= 16.0
                if y_up:
                    if z_forward:
                        tx = -tx
                        ty = -ty
                    else:
                        ty = -ty
                        tz = -tz
                val = (tx * scale, ty * scale, tz * scale)
            elif fmt == "f32_pos":
                tx, ty, tz = struct.unpack_from("<3f", anm_data, vo)
                if y_up:
                    if z_forward:
                        tx = -tx
                        ty = -ty
                    else:
                        ty = -ty
                        tz = -tz
                val = (tx * scale, ty * scale, tz * scale)
            elif fmt == "i16_scl":
                sx, sy, sz, _ = struct.unpack_from("<4h", anm_data, vo)
                val = (sx / 4096.0, sy / 4096.0, sz / 4096.0)
            else:  # f32_scl
                sx, sy, sz = struct.unpack_from("<3f", anm_data, vo)
                val = (sx, sy, sz)

            if dedup_times and t_sec <= dedup_times[-1]:
                dedup_vals[-1] = val
            else:
                dedup_times.append(t_sec)
                dedup_vals.append(val)

        if dedup_times:
            tracks.append({
                "bone_id": bid,
                "path": path,
                "times": dedup_times,
                "values": dedup_vals,
            })

    return {
        "frame_count": frame_count,
        "bone_count": bone_count,
        "bone_parents": bone_parents,
        "tracks": tracks,
    }


# ---------------------------------------------------------------------------
# Unificación de malla y soldadura de vértices (sin costuras)
# ---------------------------------------------------------------------------

def _weld_submeshes_by_material(submeshes: list, tex_info_by_id: dict):
    """
    Une una lista de submallas por material/textura y suelda vértices duplicados en bordes
    (misma posición, normal, UV y pesos de skinning).
    """
    groups = {}
    group_order = []
    raw_v_total = 0
    welded_v_total = 0

    for sm in submeshes:
        tid = sm["tex_id"]
        tidx = sm["tex_idx"]
        tinfo = tex_info_by_id.get(tid) if tid is not None else None
        alpha_mode = tinfo["alpha_kind"] if tinfo else "OPAQUE"
        if sm["pass_idx"] > 0 and alpha_mode == "OPAQUE":
            alpha_mode = "BLEND"
        double_sided = bool(sm.get("double_sided")) or (alpha_mode != "OPAQUE")

        mat_key = (tid, tidx, alpha_mode, double_sided)
        if mat_key not in groups:
            groups[mat_key] = {
                "tex_id": tid,
                "tex_idx": tidx,
                "alpha_mode": alpha_mode,
                "double_sided": double_sided,
                "has_vcolor": False,
                "diffuse": sm["diffuse"],
                "verts": [],
                "nrms": [],
                "uvs_d3d": [],
                "colors": [],
                "joints": [],
                "weights": [],
                "tris": [],
                "vmap": {},
            }
            group_order.append(mat_key)

        g = groups[mat_key]
        if sm.get("has_vcolor"):
            g["has_vcolor"] = True
        vmap = g["vmap"]
        g_verts = g["verts"]
        g_nrms = g["nrms"]
        g_uvs = g["uvs_d3d"]
        g_cols = g["colors"]
        g_joints = g["joints"]
        g_weights = g["weights"]
        sm_cols = sm.get("colors")

        local_to_global = [0] * len(sm["verts"])
        raw_v_total += len(sm["verts"])

        for i in range(len(sm["verts"])):
            p = sm["verts"][i]
            n = sm["nrms"][i]
            uv = sm["uvs_d3d"][i]
            col = sm_cols[i] if sm_cols else (255, 255, 255, 255)
            j = sm["joints"][i]
            w = sm["weights"][i]

            key = (
                round(p[0], 5), round(p[1], 5), round(p[2], 5),
                round(n[0], 4), round(n[1], 4), round(n[2], 4),
                round(uv[0], 5), round(uv[1], 5),
                col if g["has_vcolor"] else None,
                j,
                round(w[0], 4), round(w[1], 4), round(w[2], 4), round(w[3], 4),
            )
            gi = vmap.get(key)
            if gi is None:
                gi = len(g_verts)
                vmap[key] = gi
                g_verts.append(p)
                g_nrms.append(n)
                g_uvs.append(uv)
                g_cols.append(col)
                g_joints.append(j)
                g_weights.append(w)
            local_to_global[i] = gi

        g_tris = g["tris"]
        for a, b, c in sm["tris"]:
            ga = local_to_global[a]
            gb = local_to_global[b]
            gc = local_to_global[c]
            if ga != gb and gb != gc and ga != gc:
                g_tris.append((ga, gb, gc))

    primitives = []
    for mk in group_order:
        g = groups[mk]
        if not g["tris"]:
            continue
        del g["vmap"]
        welded_v_total += len(g["verts"])
        primitives.append(g)

    return primitives, raw_v_total, welded_v_total


def build_unified_parts(mdl_parsed: dict, tex_info_by_id: dict):
    """
    Agrupa las submallas por `part_id` (+0x43 del .mdl):
      - part_id == 0: cuerpo base unificado y soldado sin costuras.
      - part_id >= 1: cada variante/accesorio intercambiable (manos abiertas/cerradas/guardia,
        piezas faciales, accesorios o engranajes en el origen) como malla independiente soldada,
        vinculada al mismo Armature para poder ocultarse/mostrarse libremente en Blender.
    """
    by_part = {}
    for sm in mdl_parsed["submeshes"]:
        pid = sm.get("part_id", 0)
        by_part.setdefault(pid, []).append(sm)

    parts = []
    raw_total = 0
    welded_total = 0
    for pid in sorted(by_part.keys()):
        sms = by_part[pid]
        prims, r_v, w_v = _weld_submeshes_by_material(sms, tex_info_by_id)
        if not prims:
            continue
        raw_total += r_v
        welded_total += w_v
        all_origin = all(sm.get("is_origin_part") for sm in sms)
        bones = sorted({b for sm in sms for b in sm.get("bones", ())})
        parts.append({
            "part_id": pid,
            "is_origin": all_origin,
            "bones": bones,
            "primitives": prims,
        })

    return {
        "parts": parts,
        "raw_verts": raw_total,
        "welded_verts": welded_total,
    }


# ---------------------------------------------------------------------------
# Exportador glTF 2.0 binario (.glb) sin dependencias externas
# ---------------------------------------------------------------------------

class _BinBuilder:
    """Acumula bloques alineados a 4 bytes para el chunk BIN de un archivo .glb."""
    def __init__(self):
        self.buf = bytearray()
        self.buffer_views = []
        self.accessors = []

    def _align4(self):
        rem = len(self.buf) & 3
        if rem:
            self.buf.extend(b"\x00" * (4 - rem))

    def add_bytes(self, data: bytes, target: int = None) -> int:
        self._align4()
        offset = len(self.buf)
        self.buf.extend(data)
        bv = {
            "buffer": 0,
            "byteOffset": offset,
            "byteLength": len(data),
        }
        if target is not None:
            bv["target"] = target
        idx = len(self.buffer_views)
        self.buffer_views.append(bv)
        return idx

    def add_accessor(
        self,
        data: bytes,
        component_type: int,
        count: int,
        acc_type: str,
        target: int = None,
        min_vals=None,
        max_vals=None,
        normalized: bool = False,
    ) -> int:
        bv_idx = self.add_bytes(data, target=target)
        acc = {
            "bufferView": bv_idx,
            "byteOffset": 0,
            "componentType": component_type,
            "count": count,
            "type": acc_type,
        }
        if normalized:
            acc["normalized"] = True
        if min_vals is not None:
            acc["min"] = list(min_vals)
        if max_vals is not None:
            acc["max"] = list(max_vals)
        idx = len(self.accessors)
        self.accessors.append(acc)
        return idx


def write_glb(
    glb_path: str,
    model_name: str,
    mdl_parsed: dict,
    tex_info_by_id: dict,
    animations: list,
):
    """
    Exporta un personaje/jefe/enemigo a glTF 2.0 binario (.glb) con:
      - Cuerpo base unificado y soldado (part_00) + mallas independientes para variantes/accesorios
        (part_01, part_02, ... como manos intercambiables, piezas faciales o proyectiles en origen),
        todas vinculadas al mismo Armature.
      - Caras con winding CCW hacia afuera y normales consistentes hacia el exterior.
      - Texturas PNG incrustadas y materiales PBR (Roughness=1.0, Metallic=0.0, alpha MASK/BLEND).
      - Todos los clips .anm embebidos.
    """
    unified = build_unified_parts(mdl_parsed, tex_info_by_id)
    parts_data = unified["parts"]
    if not parts_data:
        return None

    matrices = mdl_parsed["matrices"]
    parents = mdl_parsed["parents"]
    y_up = mdl_parsed["y_up"]
    z_forward = mdl_parsed.get("z_forward", True)
    scale = mdl_parsed["scale"]
    mat_cnt = len(matrices)
    has_skin = mat_cnt > 0
    flip_mat = _MAT_FLIP_XY if z_forward else _MAT_FLIP_YZ

    bb = _BinBuilder()

    # 1. Texturas PNG incrustadas y materiales PBR compartidos entre todas las partes
    gltf_images = []
    gltf_textures = []
    gltf_samplers = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
    gltf_materials = []
    tex_id_to_gltf_tex = {}
    mat_key_to_idx = {}

    def get_material_index(prim):
        tid = prim["tex_id"]
        tidx = prim["tex_idx"]
        alpha_mode = prim["alpha_mode"]
        double_sided = prim["double_sided"]
        mkey = (tid, tidx, alpha_mode, double_sided)
        if mkey in mat_key_to_idx:
            return mat_key_to_idx[mkey]

        tex_index = None
        if tid is not None and tid in tex_info_by_id:
            if tid not in tex_id_to_gltf_tex:
                tinfo = tex_info_by_id[tid]
                png_bytes = tinfo["png_bytes"]
                bv_idx = bb.add_bytes(png_bytes)
                img_idx = len(gltf_images)
                gltf_images.append({
                    "name": f"tex_{tid:04x}",
                    "bufferView": bv_idx,
                    "mimeType": "image/png",
                })
                tex_index = len(gltf_textures)
                gltf_textures.append({
                    "sampler": 0,
                    "source": img_idx,
                })
                tex_id_to_gltf_tex[tid] = tex_index
            else:
                tex_index = tex_id_to_gltf_tex[tid]

        mat_name = f"mat_tex_{tid:04x}" if tid is not None else f"mat_idx_{tidx:02d}"
        if alpha_mode != "OPAQUE":
            mat_name += f"_{alpha_mode.lower()}"
        elif double_sided:
            mat_name += "_2sided"

        base_color = [1.0, 1.0, 1.0, 1.0] if tex_index is not None else [float(c) for c in prim["diffuse"]]
        pbr = {
            "baseColorFactor": base_color,
            "metallicFactor": 0.0,
            "roughnessFactor": 1.0,
        }
        if tex_index is not None:
            pbr["baseColorTexture"] = {"index": tex_index}

        mat_obj = {
            "name": mat_name,
            "pbrMetallicRoughness": pbr,
            "alphaMode": alpha_mode,
        }
        if alpha_mode == "MASK":
            mat_obj["alphaCutoff"] = 0.5
        if double_sided:
            mat_obj["doubleSided"] = True

        midx = len(gltf_materials)
        gltf_materials.append(mat_obj)
        mat_key_to_idx[mkey] = midx
        return midx

    # 2. Construir 1 glTF mesh por parte (part_00 = body; part_01.. = variantes/accesorios)
    gltf_meshes = []
    mesh_part_names = []
    total_tris = 0

    for part in parts_data:
        pid = part["part_id"]
        if pid == 0:
            part_label = f"{model_name}_body"
        else:
            origin_sfx = "_origin" if part["is_origin"] else ""
            bone_sfx = f"_bone{part['bones'][0]:02d}" if len(part["bones"]) == 1 else ""
            part_label = f"{model_name}_part_{pid:02d}{bone_sfx}{origin_sfx}"

        gltf_primitives = []
        for prim in part["primitives"]:
            mat_idx = get_material_index(prim)
            verts = prim["verts"]
            nrms = prim["nrms"]
            uvs = prim["uvs_d3d"]
            joints = prim["joints"]
            weights = prim["weights"]
            tris = prim["tris"]
            v_cnt = len(verts)
            i_cnt = len(tris) * 3
            total_tris += len(tris)

            xs = [p[0] for p in verts]
            ys = [p[1] for p in verts]
            zs = [p[2] for p in verts]

            pos_bytes = b"".join(struct.pack("<3f", *p) for p in verts)
            nrm_bytes = b"".join(struct.pack("<3f", *n) for n in nrms)
            uv_bytes = b"".join(struct.pack("<2f", *uv) for uv in uvs)

            pos_acc = bb.add_accessor(
                pos_bytes, 5126, v_cnt, "VEC3", target=34962,
                min_vals=[min(xs), min(ys), min(zs)],
                max_vals=[max(xs), max(ys), max(zs)],
            )
            nrm_acc = bb.add_accessor(nrm_bytes, 5126, v_cnt, "VEC3", target=34962)
            uv_acc = bb.add_accessor(uv_bytes, 5126, v_cnt, "VEC2", target=34962)

            attrs = {
                "POSITION": pos_acc,
                "NORMAL": nrm_acc,
                "TEXCOORD_0": uv_acc,
            }

            if prim.get("has_vcolor") and prim.get("colors"):
                col_bytes = b"".join(struct.pack("<4B", *c) for c in prim["colors"])
                attrs["COLOR_0"] = bb.add_accessor(
                    col_bytes, 5121, v_cnt, "VEC4", target=34962, normalized=True
                )

            if has_skin:
                jnt_bytes = b"".join(struct.pack("<4H", *j) for j in joints)
                wgt_bytes = b"".join(struct.pack("<4f", *w) for w in weights)
                attrs["JOINTS_0"] = bb.add_accessor(jnt_bytes, 5123, v_cnt, "VEC4", target=34962)
                attrs["WEIGHTS_0"] = bb.add_accessor(wgt_bytes, 5126, v_cnt, "VEC4", target=34962)

            if v_cnt <= 65535:
                idx_bytes = b"".join(struct.pack("<3H", a, b, c) for a, b, c in tris)
                idx_acc = bb.add_accessor(idx_bytes, 5123, i_cnt, "SCALAR", target=34963)
            else:
                idx_bytes = b"".join(struct.pack("<3I", a, b, c) for a, b, c in tris)
                idx_acc = bb.add_accessor(idx_bytes, 5125, i_cnt, "SCALAR", target=34963)

            gltf_primitives.append({
                "attributes": attrs,
                "indices": idx_acc,
                "material": mat_idx,
                "mode": 4,  # TRIANGLES
            })

        gltf_meshes.append({
            "name": part_label,
            "primitives": gltf_primitives,
        })
        mesh_part_names.append(part_label)

    # 3. Jerarquía de nodos: Armature único + huesos + todas las mallas vinculadas al mismo skin
    gltf_nodes = []
    gltf_skins = []
    scene_roots = []
    bone_node_indices = []

    if has_skin:
        armature_node_idx = 0
        gltf_nodes.append({
            "name": f"{model_name}_armature",
            "children": [],
        })
        scene_roots.append(armature_node_idx)

        children_of = {i: [] for i in range(mat_cnt)}
        root_bones = []
        for b in range(mat_cnt):
            par = parents[b] if b < len(parents) else 0xFFFF
            if par == 0xFFFF or par >= mat_cnt or par == b:
                root_bones.append(b)
            else:
                children_of[par].append(b)

        ibm_chunks = []
        for b in range(mat_cnt):
            par = parents[b] if b < len(parents) else 0xFFFF
            if par == 0xFFFF or par >= mat_cnt or par == b:
                m_loc_game = matrices[b]
            else:
                m_loc_game = _mul_mat4(matrices[b], _inv_rigid(matrices[par]))

            if y_up:
                m_loc = _mul_mat4(flip_mat, _mul_mat4(m_loc_game, flip_mat))
                m_inv = _mul_mat4(flip_mat, _mul_mat4(_inv_rigid(matrices[b]), flip_mat))
            else:
                m_loc = m_loc_game
                m_inv = _inv_rigid(matrices[b])

            tx, ty, tz = m_loc[12] * scale, m_loc[13] * scale, m_loc[14] * scale
            q = _mat_row_to_quat(m_loc)

            m_inv_scaled = (
                m_inv[0], m_inv[1], m_inv[2], 0.0,
                m_inv[4], m_inv[5], m_inv[6], 0.0,
                m_inv[8], m_inv[9], m_inv[10], 0.0,
                m_inv[12] * scale, m_inv[13] * scale, m_inv[14] * scale, 1.0,
            )
            ibm_chunks.append(struct.pack("<16f", *m_inv_scaled))

            node_idx = len(gltf_nodes)
            bone_node_indices.append(node_idx)
            node = {
                "name": f"bone_{b:02d}",
                "translation": [tx, ty, tz],
                "rotation": [q[0], q[1], q[2], q[3]],
            }
            if children_of[b]:
                node["children"] = [1 + c for c in children_of[b]]
            gltf_nodes.append(node)

        gltf_nodes[armature_node_idx]["children"] = [1 + r for r in root_bones]

        ibm_acc = bb.add_accessor(b"".join(ibm_chunks), 5126, mat_cnt, "MAT4")
        gltf_skins.append({
            "name": f"{model_name}_skin",
            "inverseBindMatrices": ibm_acc,
            "skeleton": armature_node_idx,
            "joints": bone_node_indices,
        })

        for mi, pname in enumerate(mesh_part_names):
            m_node_idx = len(gltf_nodes)
            gltf_nodes.append({
                "name": pname,
                "mesh": mi,
                "skin": 0,
            })
            scene_roots.append(m_node_idx)
    else:
        for mi, pname in enumerate(mesh_part_names):
            m_node_idx = len(gltf_nodes)
            gltf_nodes.append({
                "name": pname,
                "mesh": mi,
            })
            scene_roots.append(m_node_idx)

    # 4. Clips de animación (.anm -> glTF animations)
    gltf_animations = []
    if has_skin and animations:
        for anim in animations:
            anm_parsed = anim["parsed"]
            if not anm_parsed or not anm_parsed["tracks"]:
                continue
            channels = []
            samplers = []
            # Evitar canales duplicados para el mismo (bone_id, path) dentro del mismo clip
            seen_ch = set()

            for tr in anm_parsed["tracks"]:
                bid = tr["bone_id"]
                path = tr["path"]
                if bid >= mat_cnt:
                    continue
                if (bid, path) in seen_ch:
                    continue
                seen_ch.add((bid, path))

                times = tr["times"]
                vals = tr["values"]
                kcnt = len(times)
                if kcnt == 0:
                    continue

                t_bytes = struct.pack(f"<{kcnt}f", *times)
                t_acc = bb.add_accessor(
                    t_bytes, 5126, kcnt, "SCALAR",
                    min_vals=[times[0]],
                    max_vals=[times[-1]],
                )

                if path == "rotation":
                    v_bytes = b"".join(struct.pack("<4f", *q) for q in vals)
                    v_acc = bb.add_accessor(v_bytes, 5126, kcnt, "VEC4")
                else:  # translation / scale
                    v_bytes = b"".join(struct.pack("<3f", *v) for v in vals)
                    v_acc = bb.add_accessor(v_bytes, 5126, kcnt, "VEC3")

                s_idx = len(samplers)
                samplers.append({
                    "input": t_acc,
                    "interpolation": "LINEAR",
                    "output": v_acc,
                })
                channels.append({
                    "sampler": s_idx,
                    "target": {
                        "node": bone_node_indices[bid],
                        "path": path,
                    },
                })

            if channels:
                gltf_animations.append({
                    "name": anim["name"],
                    "channels": channels,
                    "samplers": samplers,
                })

    # 5. Ensamblar JSON + chunk BIN en formato GLB 2.0
    bb._align4()
    bin_data = bytes(bb.buf)

    gltf = {
        "asset": {
            "version": "2.0",
            "generator": "CastlevaniaCOD extract_dar.py",
        },
        "scene": 0,
        "scenes": [{"name": model_name, "nodes": scene_roots}],
        "nodes": gltf_nodes,
        "meshes": gltf_meshes,
        "materials": gltf_materials,
        "accessors": bb.accessors,
        "bufferViews": bb.buffer_views,
        "buffers": [{"byteLength": len(bin_data)}],
    }
    if gltf_images:
        gltf["images"] = gltf_images
        gltf["textures"] = gltf_textures
        gltf["samplers"] = gltf_samplers
    if gltf_skins:
        gltf["skins"] = gltf_skins
    if gltf_animations:
        gltf["animations"] = gltf_animations

    json_bytes = json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    j_pad = (4 - (len(json_bytes) & 3)) & 3
    json_bytes += b" " * j_pad

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
    with open(glb_path, "wb") as f:
        f.write(struct.pack("<3I", 0x46546C67, 2, total_len))  # 'glTF', version 2, length
        f.write(struct.pack("<2I", len(json_bytes), 0x4E4F534A))  # 'JSON'
        f.write(json_bytes)
        f.write(struct.pack("<2I", len(bin_data), 0x004E4942))  # 'BIN\0'
        f.write(bin_data)

    return {
        "raw_verts": unified["raw_verts"],
        "welded_verts": unified["welded_verts"],
        "tris": total_tris,
        "parts": len(gltf_meshes),
        "materials": len(gltf_materials),
        "bones": mat_cnt,
        "animations": len(gltf_animations),
    }


# ---------------------------------------------------------------------------
# Exportador estático Wavefront .obj + .mtl (pose base)
# ---------------------------------------------------------------------------

def write_obj_and_mtl(obj_path: str, mtl_path: str, mdl_parsed: dict, tex_id_to_png: dict):
    """Exporta un modelo decodificado a Wavefront .obj y .mtl con objetos independientes por submalla."""
    mtl_filename = os.path.basename(mtl_path)
    submeshes = mdl_parsed["submeshes"]

    materials = {}
    for sm in submeshes:
        tid = sm["tex_id"]
        tidx = sm["tex_idx"]
        mat_key = (tid, tidx)
        if mat_key not in materials:
            mat_name = f"mat_tex_{tid:04x}" if tid is not None else f"mat_idx_{tidx:02d}"
            png_name = tex_id_to_png.get(tid) if tid is not None else None
            materials[mat_key] = {
                "name": mat_name,
                "png": png_name,
                "diffuse": sm["diffuse"],
            }

    with open(mtl_path, "w", encoding="utf-8", newline="\n") as mf:
        mf.write("# Material library generated by extract_dar.py\n\n")
        for mat in materials.values():
            r, g, b, a = mat["diffuse"]
            mf.write(f"newmtl {mat['name']}\n")
            mf.write("Ka 0.200000 0.200000 0.200000\n")
            mf.write(f"Kd {r:.6f} {g:.6f} {b:.6f}\n")
            mf.write("Ks 0.000000 0.000000 0.000000\n")
            mf.write(f"d {a:.6f}\n")
            mf.write("illum 1\n")
            if mat["png"]:
                mf.write(f"map_Kd {mat['png']}\n")
            mf.write("\n")

    total_verts = 0
    total_tris = 0
    with open(obj_path, "w", encoding="utf-8", newline="\n") as of:
        of.write("# Wavefront OBJ generated by extract_dar.py\n")
        of.write(f"mtllib {mtl_filename}\n\n")

        v_offset = 1
        for sm in submeshes:
            mat = materials[(sm["tex_id"], sm["tex_idx"])]
            bones = sm.get("bones") or []
            bone_tag = f"bone{bones[0]:02d}" if len(bones) == 1 else (
                f"bones_{'_'.join(f'{b:02d}' for b in bones[:3])}" if bones else "nobone"
            )
            origin_tag = "_origin" if sm.get("is_origin_part") else ""
            obj_name = f"mesh_{sm['index']:02d}_{bone_tag}{origin_tag}"
            grp_name = f"{obj_name}_p{sm['pass_idx']}_{mat['name']}"

            of.write(f"o {obj_name}\n")
            of.write(f"g {grp_name}\n")
            of.write(f"usemtl {mat['name']}\n")

            for x, y, z in sm["verts"]:
                of.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
            for u, v in sm["uvs_d3d"]:
                # V invertida para estándar Wavefront OBJ (D3D v=0 arriba -> OBJ v=0 abajo)
                of.write(f"vt {u:.6f} {1.0 - v:.6f}\n")
            for nx, ny, nz in sm["nrms"]:
                of.write(f"vn {nx:.6f} {ny:.6f} {nz:.6f}\n")

            for a, b, c in sm["tris"]:
                ia = v_offset + a
                ib = v_offset + b
                ic = v_offset + c
                of.write(f"f {ia}/{ia}/{ia} {ib}/{ib}/{ib} {ic}/{ic}/{ic}\n")

            v_offset += len(sm["verts"])
            total_verts += len(sm["verts"])
            total_tris += len(sm["tris"])
            of.write("\n")

    return total_verts, total_tris


# ---------------------------------------------------------------------------
# Desempaquetado de .dar y flujo principal
# ---------------------------------------------------------------------------

def parse_dar_entries(data: bytes):
    """Parsea la tabla de entradas de un archivo .dar usando offsets relativos."""
    if len(data) < 0x20:
        return None
    magic = struct.unpack_from("<I", data, 0x00)[0]
    if magic != DAR_MAGIC:
        return None

    count, table_off = struct.unpack_from("<II", data, 0x10)
    entries = []
    for i in range(count):
        at = table_off + i * 16
        if at + 16 > len(data):
            break
        entry_id, entry_type, rel_off, size = struct.unpack_from("<4I", data, at)
        abs_off = at + rel_off
        if size == 0 or abs_off >= len(data):
            continue
        end_off = min(abs_off + size, len(data))
        entries.append({
            "index": i,
            "id": entry_id,
            "type": entry_type,
            "offset": abs_off,
            "size": end_off - abs_off,
            "payload": data[abs_off:end_off],
        })
    return entries


def extract_dar(
    dar_path: str,
    out_dir: str = None,
    export_format: str = "both",
    keep_raw: bool = False,
    apply_skinning: bool = True,
    y_up: bool = True,
    scale: float = DEFAULT_SCALE,
    fps: float = DEFAULT_FPS,
    skip_empty: bool = False,
    verbose: bool = True,
    log_cb=None,
):
    """
    Desempaqueta un .dar y exporta:
      - Texturas (.tex, tipo 2) -> .png
      - Personajes, Jefes, Enemigos, Innocent Devils, Armas e Ítems (.mdl, tipo 14) -> .glb / .obj
      - Salas / Mapas / Escenarios completos (.stg, tipo 3) -> .glb / .obj (con COLOR_0 y transparencia)
      - Objetos 3D estáticos de escenario (tipo 4, 0xFFF00000 en embg*.dar) -> .glb / .obj
      - Esqueletos (.skl, tipo 15) y Animaciones (.anm, tipo 18) incrustadas en .glb
    """
    def _log(msg):
        if log_cb is not None:
            log_cb(msg)
        elif verbose:
            print(msg)

    with open(dar_path, "rb") as f:
        data = f.read()

    entries = parse_dar_entries(data)
    if entries is None:
        _log(f"[!] {dar_path} no es un archivo .dar válido (firma != 0x82734927).")
        return None

    base_name = os.path.splitext(os.path.basename(dar_path))[0]
    if out_dir is None:
        out_dir = os.path.join(os.path.dirname(os.path.abspath(dar_path)), "extracted_" + base_name)

    tex_entries = [e for e in entries if e["type"] == 2]
    mdl_entries = [e for e in entries if e["type"] in (14, 3)]
    prop4_entries = []
    if not mdl_entries:
        prop4_entries = [
            e for e in entries
            if e["type"] == 4 and len(e["payload"]) >= 0x20
            and struct.unpack_from("<I", e["payload"], 0)[0] == PROP4_MAGIC
        ]
    skl_entries = [e for e in entries if e["type"] == 15]
    anm_entries = [e for e in entries if e["type"] == 18]

    want_png_only = (export_format == "png")
    want_obj = export_format in ("obj", "both")
    want_glb = export_format in ("glb", "both")

    has_3d = bool(mdl_entries or prop4_entries)
    if skip_empty and not tex_entries and (want_png_only or not has_3d) and not keep_raw:
        return {
            "dar": base_name,
            "entries": len(entries),
            "pngs": 0,
            "palettes_only": 0,
            "models": 0,
            "glbs": 0,
            "animations": 0,
            "verts": 0,
            "tris": 0,
            "skipped": True,
        }

    os.makedirs(out_dir, exist_ok=True)

    # 0. Opcionalmente guardar subarchivos crudos en raw/
    if keep_raw:
        raw_dir = os.path.join(out_dir, "raw")
        os.makedirs(raw_dir, exist_ok=True)
        for e in entries:
            ext = TYPE_EXT.get(e["type"], f"bin{e['type']}")
            raw_path = os.path.join(raw_dir, f"{e['index']:02d}_id{e['id']}.{ext}")
            with open(raw_path, "wb") as rf:
                rf.write(e["payload"])

    # 1. Decodificar texturas .tex (tipo 2)
    tex_id_to_png = {}
    tex_info_by_id = {}
    first_tex_id = None
    png_count = 0
    palette_only_count = 0

    for e in tex_entries:
        decoded = decode_tex(e["payload"])
        if decoded["kind"] == "image":
            tid = decoded["tex_id"]
            if first_tex_id is None:
                first_tex_id = tid
            png_name = f"tex_{tid:04x}_id{e['id']}.png"
            png_bytes = encode_png_rgba(decoded["width"], decoded["height"], decoded["rgba_rows"])
            if want_png_only or want_obj or not has_3d:
                with open(os.path.join(out_dir, png_name), "wb") as pf:
                    pf.write(png_bytes)
            tex_id_to_png.setdefault(tid, png_name)
            tex_info_by_id.setdefault(tid, {
                "png_name": png_name,
                "png_bytes": png_bytes,
                "width": decoded["width"],
                "height": decoded["height"],
                "alpha_kind": decoded["alpha_kind"],
            })
            png_count += 1
        elif decoded["kind"] == "palette_only":
            palette_only_count += 1

    # Si solo se pidieron texturas PNG, terminar aquí
    if want_png_only:
        stats = {
            "dar": base_name,
            "out_dir": out_dir,
            "entries": len(entries),
            "pngs": png_count,
            "palettes_only": palette_only_count,
            "models": 0,
            "glbs": 0,
            "animations": 0,
            "verts": 0,
            "tris": 0,
            "skipped": False,
        }
        _log(f"[OK] {base_name}.dar -> {out_dir} | png={png_count}, paletas={palette_only_count}")
        return stats

    # 2. Decodificar esqueleto (.skl) y clips de animación (.anm en convención glTF +Y arriba, +Z frente)
    skl_parsed = decode_skl(skl_entries[0]["payload"]) if skl_entries else None
    decoded_anims = []
    if want_glb and anm_entries:
        for ai, ae in enumerate(anm_entries):
            ap = decode_anm(ae["payload"], y_up=y_up, z_forward=True, scale=scale, fps=fps)
            if ap and ap["tracks"]:
                decoded_anims.append({
                    "name": f"anim_{ai:02d}_id{ae['id']}",
                    "id": ae["id"],
                    "parsed": ap,
                })

    # 3. Exportar modelos 3D (tipo 14 personajes/armas/ítems, tipo 3 salas/mapas, y tipo 4 props embg*)
    mdl_count = 0
    glb_count = 0
    total_verts = 0
    total_tris = 0
    total_anims_written = 0
    weld_summary = ""

    all_3d_items = [("mdl", e) for e in mdl_entries] + [("prop4", e) for e in prop4_entries]

    for kind, e in all_3d_items:
        stem = f"{base_name}_id{e['id']}" if len(all_3d_items) == 1 else f"{base_name}_{e['index']:02d}_id{e['id']}"
        exported_any = False

        if want_obj:
            if kind == "mdl":
                parsed_obj = decode_mdl(
                    e["payload"],
                    apply_skinning=apply_skinning,
                    y_up=y_up,
                    z_forward=False,
                    scale=scale,
                    skl_override=skl_parsed,
                )
            else:
                parsed_obj = decode_type4_prop(
                    e["payload"],
                    default_tex_id=first_tex_id,
                    available_tex_ids=tex_id_to_png,
                    y_up=y_up,
                    z_forward=False,
                    scale=scale,
                )
            if parsed_obj and parsed_obj["submeshes"]:
                obj_path = os.path.join(out_dir, f"{stem}.obj")
                mtl_path = os.path.join(out_dir, f"{stem}.mtl")
                v_cnt, t_cnt = write_obj_and_mtl(obj_path, mtl_path, parsed_obj, tex_id_to_png)
                total_verts += v_cnt
                total_tris += t_cnt
                exported_any = True

        if want_glb:
            if kind == "mdl":
                parsed_glb = decode_mdl(
                    e["payload"],
                    apply_skinning=apply_skinning,
                    y_up=y_up,
                    z_forward=True,
                    scale=scale,
                    skl_override=skl_parsed,
                )
            else:
                parsed_glb = decode_type4_prop(
                    e["payload"],
                    default_tex_id=first_tex_id,
                    available_tex_ids=tex_info_by_id,
                    y_up=y_up,
                    z_forward=True,
                    scale=scale,
                )
            if parsed_glb and parsed_glb["submeshes"]:
                glb_path = os.path.join(out_dir, f"{stem}.glb")
                mat_cnt = len(parsed_glb["matrices"])
                mdl_parents = parsed_glb["parents"]
                # Vincular animaciones compatibles por número exacto de huesos o por coincidencia de jerarquía
                # (ej. Trevor tiene 52 huesos con capa/cabello y sus clips .anm animan los 33 huesos base,
                # o Pumpkins/Musya de 24 huesos con clips de 26-27 huesos de anclaje).
                compat_anims = []
                if mat_cnt > 0 and decoded_anims:
                    for a in decoded_anims:
                        ap = a["parsed"]
                        bc = ap["bone_count"]
                        if bc == mat_cnt or (bc == 0 and all(t["bone_id"] < mat_cnt for t in ap["tracks"])):
                            compat_anims.append(a)
                            continue
                        apars = ap.get("bone_parents", ())
                        if apars and mdl_parents:
                            k = min(len(apars), mat_cnt)
                            if k >= 4 and abs(len(apars) - mat_cnt) <= 24 and apars[:k] == mdl_parents[:k]:
                                compat_anims.append(a)
                gst = write_glb(glb_path, stem, parsed_glb, tex_info_by_id, compat_anims)
                if gst:
                    glb_count += 1
                    total_anims_written += gst["animations"]
                    if not want_obj:
                        total_verts += gst["welded_verts"]
                        total_tris += gst["tris"]
                    weld_summary = (
                        f" | glb: partes={gst['parts']}, v={gst['raw_verts']}->{gst['welded_verts']} (soldados), "
                        f"tri={gst['tris']}, huesos={gst['bones']}, anims={gst['animations']}"
                    )
                    exported_any = True

        if exported_any:
            mdl_count += 1

    stats = {
        "dar": base_name,
        "out_dir": out_dir,
        "entries": len(entries),
        "pngs": png_count,
        "palettes_only": palette_only_count,
        "models": mdl_count,
        "glbs": glb_count,
        "animations": total_anims_written,
        "verts": total_verts,
        "tris": total_tris,
        "skipped": False,
    }

    _log(
        f"[OK] {base_name}.dar -> {out_dir} | "
        f"entradas={len(entries)}, png={png_count}, paletas={palette_only_count}, "
        f"modelos={mdl_count}{weld_summary}"
    )
    return stats


def extract_all(
    data_dir: str,
    out_root: str,
    export_format: str = "both",
    keep_raw: bool = False,
    apply_skinning: bool = True,
    y_up: bool = True,
    scale: float = DEFAULT_SCALE,
    fps: float = DEFAULT_FPS,
    pattern: str = "*.dar",
    limit: int = 0,
):
    """Exporta en lote todos los archivos .dar de `data_dir` en subcarpetas ordenadas."""
    dars = sorted(glob.glob(os.path.join(data_dir, pattern)))
    if limit > 0:
        dars = dars[:limit]

    if not dars:
        print(f"[!] No se encontraron archivos '{pattern}' en: {data_dir}")
        return

    os.makedirs(out_root, exist_ok=True)
    print(f"[*] Procesando {len(dars)} archivos .dar ({export_format}, scale={scale}) -> {out_root}")

    totals = {
        "processed": 0,
        "exported_dars": 0,
        "skipped_dars": 0,
        "errors": 0,
        "pngs": 0,
        "palettes_only": 0,
        "models": 0,
        "glbs": 0,
        "animations": 0,
        "verts": 0,
        "tris": 0,
    }

    for idx, dar_path in enumerate(dars, 1):
        base_name = os.path.splitext(os.path.basename(dar_path))[0]
        sub_out = os.path.join(out_root, base_name)
        try:
            st = extract_dar(
                dar_path,
                out_dir=sub_out,
                export_format=export_format,
                keep_raw=keep_raw,
                apply_skinning=apply_skinning,
                y_up=y_up,
                scale=scale,
                fps=fps,
                skip_empty=True,
                verbose=False,
            )
            totals["processed"] += 1
            if st is None:
                totals["errors"] += 1
            elif st["skipped"]:
                totals["skipped_dars"] += 1
            else:
                totals["exported_dars"] += 1
                totals["pngs"] += st["pngs"]
                totals["palettes_only"] += st["palettes_only"]
                totals["models"] += st["models"]
                totals["glbs"] += st["glbs"]
                totals["animations"] += st["animations"]
                totals["verts"] += st["verts"]
                totals["tris"] += st["tris"]
        except Exception as exc:
            totals["errors"] += 1
            print(f"[ERROR] {dar_path}: {exc}")

        if idx % 100 == 0 or idx == len(dars):
            print(
                f"  [{idx}/{len(dars)}] exportados={totals['exported_dars']} "
                f"png={totals['pngs']} modelos={totals['models']} glb={totals['glbs']} "
                f"anims={totals['animations']} errores={totals['errors']}"
            )

    print(
        f"\n[COMPLETADO] {totals['processed']} .dar analizados | "
        f"{totals['exported_dars']} con assets ({totals['skipped_dars']} sin tex/mdl) | "
        f"{totals['pngs']} PNGs | {totals['palettes_only']} solo-paleta | "
        f"{totals['models']} modelos ({totals['glbs']} GLB, {totals['animations']} clips ANM) | "
        f"errores={totals['errors']}"
    )


# ---------------------------------------------------------------------------
# Unificación de todas las salas de un área en un solo mapa 3D (.glb / .obj)
# ---------------------------------------------------------------------------

def _room_world_mat_game(tx: float, ty: float, tz: float, turn: int):
    """Matriz 4x4 row-major de colocación de una sala en espacio original del juego (Y-abajo)."""
    if turn == 1:      # (x, y, z) -> (z, y, -x)
        r = (0.0, 0.0, -1.0,  0.0, 1.0, 0.0,  1.0, 0.0, 0.0)
    elif turn == 2:    # (x, y, z) -> (-x, y, -z)
        r = (-1.0, 0.0, 0.0,  0.0, 1.0, 0.0,  0.0, 0.0, -1.0)
    elif turn == 3:    # (x, y, z) -> (-z, y, x)
        r = (0.0, 0.0, 1.0,  0.0, 1.0, 0.0,  -1.0, 0.0, 0.0)
    else:              # (x, y, z) -> (x, y, z)
        r = (1.0, 0.0, 0.0,  0.0, 1.0, 0.0,  0.0, 0.0, 1.0)
    return (
        r[0], r[1], r[2], 0.0,
        r[3], r[4], r[5], 0.0,
        r[6], r[7], r[8], 0.0,
        tx,   ty,   tz,   1.0,
    )


def _safe_filename(text: str) -> str:
    out = []
    for ch in text:
        if ch.isalnum() or ch in ("_", "-"):
            out.append(ch)
        elif ch in (" ", "/", "—"):
            out.append("_")
    res = "".join(out)
    while "__" in res:
        res = res.replace("__", "_")
    return res.strip("_") or "area"


def export_unified_area(
    area_code: str,
    data_dir: str,
    out_dir: str,
    export_format: str = "both",
    scale: float = DEFAULT_SCALE,
    y_up: bool = True,
    include_save_warp: bool = True,
    progress_cb=None,
    log_cb=None,
    cancel_event=None,
):
    """
    Unifica todas las salas de un área en un único mapa 3D interconectado (.glb y/o .obj/.mtl/.png)
    usando las coordenadas exactas verificadas en minimap.cpp / minimap_model.h (kRoomTable) y los
    portales GMAD sec 0xA del juego. Nunca modifica ningún .dar original.
    """
    def _log(msg):
        if log_cb is not None:
            log_cb(msg)
        else:
            print(msg)

    code = area_code.lower().strip()
    if code not in UNIFIED_AREA_ROOMS:
        _log(f"[ERROR] Área desconocida o sin tabla de coordenadas: '{area_code}'. Disponibles: {', '.join(UNIFIED_AREA_ORDER)}")
        return None

    area_label = MAP_ZONE_NAMES.get(code, code)
    room_specs = [
        spec for spec in UNIFIED_AREA_ROOMS[code]
        if include_save_warp or spec[7] == "room"
    ]
    if not room_specs:
        _log(f"[ERROR] No hay salas seleccionadas para el área '{code}'.")
        return None

    want_glb = export_format in ("glb", "both")
    want_obj = export_format in ("obj", "both")
    want_png_only = (export_format == "png")

    os.makedirs(out_dir, exist_ok=True)
    safe_stem = f"{code}_{_safe_filename(area_label)}_unified"

    # Pool compartido de texturas por tex_id (verificado: 0 colisiones dentro de cada área)
    tex_info_by_id = {}
    tex_id_to_png = {}
    room_entries_glb = []
    room_entries_obj = []
    loaded_rooms = 0
    missing_rooms = 0
    total_steps = len(room_specs)

    for idx, (rid, dar_fn, tx, ty, tz, turn, fl, kind) in enumerate(room_specs, 1):
        if cancel_event is not None and cancel_event.is_set():
            _log(f"[INFO] Unificación de {area_label} cancelada por el usuario.")
            return None

        dar_path = os.path.join(data_dir, dar_fn)
        if not os.path.isfile(dar_path):
            missing_rooms += 1
            if progress_cb:
                progress_cb(idx, total_steps, f"Omitida (falta {dar_fn})")
            continue

        if progress_cb:
            progress_cb(idx, total_steps, f"Leyendo {dar_fn} (Sala {rid:02d}, {_floor_tag(fl)})")

        with open(dar_path, "rb") as f:
            entries = parse_dar_entries(f.read())
        if not entries:
            missing_rooms += 1
            continue

        # Decodificar solo texturas aún no cargadas en el pool del área
        for e in entries:
            if e["type"] != 2 or len(e["payload"]) < 0x80:
                continue
            tid = struct.unpack_from("<I", e["payload"], 12)[0]
            if tid in tex_info_by_id:
                continue
            decoded = decode_tex(e["payload"])
            if decoded["kind"] == "image":
                png_name = f"tex_{tid:04x}.png"
                png_bytes = encode_png_rgba(decoded["width"], decoded["height"], decoded["rgba_rows"])
                if want_obj or want_png_only:
                    with open(os.path.join(out_dir, png_name), "wb") as pf:
                        pf.write(png_bytes)
                tex_id_to_png[tid] = png_name
                tex_info_by_id[tid] = {
                    "png_name": png_name,
                    "png_bytes": png_bytes,
                    "width": decoded["width"],
                    "height": decoded["height"],
                    "alpha_kind": decoded["alpha_kind"],
                }

        if want_png_only:
            loaded_rooms += 1
            continue

        stage_mdls = [e for e in entries if e["type"] == 3]
        if not stage_mdls:
            continue

        kind_sfx = "_SaveRoom" if kind == "save" else ("_WarpRoom" if kind == "warp" else "")
        room_node_name = f"{code}_r{rid:02d}_{_floor_tag(fl)}{kind_sfx}"
        m_world_game = _room_world_mat_game(tx, ty, tz, turn)

        if want_glb:
            submeshes_glb = []
            for me in stage_mdls:
                parsed = decode_mdl(me["payload"], apply_skinning=True, y_up=y_up, z_forward=True, scale=scale)
                if parsed and parsed["submeshes"]:
                    submeshes_glb.extend(parsed["submeshes"])
            if submeshes_glb:
                prims, r_v, w_v = _weld_submeshes_by_material(submeshes_glb, tex_info_by_id)
                if prims:
                    m_glb = _mul_mat4(_MAT_FLIP_XY, _mul_mat4(m_world_game, _MAT_FLIP_XY)) if y_up else m_world_game
                    room_entries_glb.append({
                        "name": room_node_name,
                        "primitives": prims,
                        "raw_verts": r_v,
                        "welded_verts": w_v,
                        "translation": [m_glb[12] * scale, m_glb[13] * scale, m_glb[14] * scale],
                        "rotation": list(_mat_row_to_quat(m_glb)),
                    })

        if want_obj:
            submeshes_obj = []
            for me in stage_mdls:
                parsed = decode_mdl(me["payload"], apply_skinning=True, y_up=y_up, z_forward=False, scale=scale)
                if parsed and parsed["submeshes"]:
                    submeshes_obj.extend(parsed["submeshes"])
            if submeshes_obj:
                m_obj = _mul_mat4(_MAT_FLIP_YZ, _mul_mat4(m_world_game, _MAT_FLIP_YZ)) if y_up else m_world_game
                m_obj_s = (
                    m_obj[0], m_obj[1], m_obj[2], 0.0,
                    m_obj[4], m_obj[5], m_obj[6], 0.0,
                    m_obj[8], m_obj[9], m_obj[10], 0.0,
                    m_obj[12] * scale, m_obj[13] * scale, m_obj[14] * scale, 1.0,
                )
                room_entries_obj.append({
                    "name": room_node_name,
                    "submeshes": submeshes_obj,
                    "mat": m_obj_s,
                })

        loaded_rooms += 1

    if want_png_only:
        _log(f"[OK] {area_label} ({code}) -> {out_dir} | salas={loaded_rooms}, png_unicos={len(tex_info_by_id)}")
        return {"area": code, "rooms": loaded_rooms, "pngs": len(tex_info_by_id), "tris": 0, "out_dir": out_dir}

    total_tris = 0
    total_verts = 0
    glb_written = None
    obj_written = None

    # --- Exportar GLB unificado con texturas/materiales compartidos y 1 nodo por sala ---
    if want_glb and room_entries_glb:
        bb = _BinBuilder()
        gltf_images = []
        gltf_textures = []
        gltf_samplers = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
        gltf_materials = []
        tex_id_to_gltf_tex = {}
        mat_key_to_idx = {}

        def get_mat_idx(prim):
            tid = prim["tex_id"]
            tidx = prim["tex_idx"]
            alpha_mode = prim["alpha_mode"]
            double_sided = prim["double_sided"]
            mkey = (tid, tidx, alpha_mode, double_sided)
            if mkey in mat_key_to_idx:
                return mat_key_to_idx[mkey]
            tex_index = None
            if tid is not None and tid in tex_info_by_id:
                if tid not in tex_id_to_gltf_tex:
                    bv_idx = bb.add_bytes(tex_info_by_id[tid]["png_bytes"])
                    img_idx = len(gltf_images)
                    gltf_images.append({"name": f"tex_{tid:04x}", "bufferView": bv_idx, "mimeType": "image/png"})
                    tex_index = len(gltf_textures)
                    gltf_textures.append({"sampler": 0, "source": img_idx})
                    tex_id_to_gltf_tex[tid] = tex_index
                else:
                    tex_index = tex_id_to_gltf_tex[tid]
            mat_name = f"mat_tex_{tid:04x}" if tid is not None else f"mat_idx_{tidx:02d}"
            if alpha_mode != "OPAQUE":
                mat_name += f"_{alpha_mode.lower()}"
            elif double_sided:
                mat_name += "_2sided"
            base_color = [1.0, 1.0, 1.0, 1.0] if tex_index is not None else [float(c) for c in prim["diffuse"]]
            pbr = {"baseColorFactor": base_color, "metallicFactor": 0.0, "roughnessFactor": 1.0}
            if tex_index is not None:
                pbr["baseColorTexture"] = {"index": tex_index}
            mat_obj = {"name": mat_name, "pbrMetallicRoughness": pbr, "alphaMode": alpha_mode}
            if alpha_mode == "MASK":
                mat_obj["alphaCutoff"] = 0.5
            if double_sided:
                mat_obj["doubleSided"] = True
            midx = len(gltf_materials)
            gltf_materials.append(mat_obj)
            mat_key_to_idx[mkey] = midx
            return midx

        gltf_meshes = []
        gltf_nodes = [{"name": safe_stem, "children": []}]
        for rinfo in room_entries_glb:
            g_prims = []
            for prim in rinfo["primitives"]:
                midx = get_mat_idx(prim)
                verts = prim["verts"]
                nrms = prim["nrms"]
                uvs = prim["uvs_d3d"]
                tris = prim["tris"]
                vcnt = len(verts)
                icnt = len(tris) * 3
                total_tris += len(tris)
                total_verts += vcnt
                xs = [p[0] for p in verts]
                ys = [p[1] for p in verts]
                zs = [p[2] for p in verts]
                pos_acc = bb.add_accessor(
                    b"".join(struct.pack("<3f", *p) for p in verts), 5126, vcnt, "VEC3",
                    target=34962, min_vals=[min(xs), min(ys), min(zs)], max_vals=[max(xs), max(ys), max(zs)],
                )
                nrm_acc = bb.add_accessor(b"".join(struct.pack("<3f", *n) for n in nrms), 5126, vcnt, "VEC3", target=34962)
                uv_acc = bb.add_accessor(b"".join(struct.pack("<2f", *uv) for uv in uvs), 5126, vcnt, "VEC2", target=34962)
                attrs = {"POSITION": pos_acc, "NORMAL": nrm_acc, "TEXCOORD_0": uv_acc}
                if prim.get("has_vcolor") and prim.get("colors"):
                    attrs["COLOR_0"] = bb.add_accessor(
                        b"".join(struct.pack("<4B", *c) for c in prim["colors"]), 5121, vcnt, "VEC4",
                        target=34962, normalized=True,
                    )
                if vcnt <= 65535:
                    idx_acc = bb.add_accessor(b"".join(struct.pack("<3H", a, b, c) for a, b, c in tris), 5123, icnt, "SCALAR", target=34963)
                else:
                    idx_acc = bb.add_accessor(b"".join(struct.pack("<3I", a, b, c) for a, b, c in tris), 5125, icnt, "SCALAR", target=34963)
                g_prims.append({"attributes": attrs, "indices": idx_acc, "material": midx, "mode": 4})

            mesh_idx = len(gltf_meshes)
            gltf_meshes.append({"name": rinfo["name"], "primitives": g_prims})
            node_idx = len(gltf_nodes)
            gltf_nodes.append({
                "name": rinfo["name"],
                "mesh": mesh_idx,
                "translation": rinfo["translation"],
                "rotation": rinfo["rotation"],
            })
            gltf_nodes[0]["children"].append(node_idx)

        bb._align4()
        bin_data = bytes(bb.buf)
        gltf = {
            "asset": {"version": "2.0", "generator": "CastlevaniaCOD extract_dar.py (Unified Area)"},
            "scene": 0,
            "scenes": [{"name": area_label, "nodes": [0]}],
            "nodes": gltf_nodes,
            "meshes": gltf_meshes,
            "materials": gltf_materials,
            "accessors": bb.accessors,
            "bufferViews": bb.buffer_views,
            "buffers": [{"byteLength": len(bin_data)}],
        }
        if gltf_images:
            gltf["images"] = gltf_images
            gltf["textures"] = gltf_textures
            gltf["samplers"] = gltf_samplers

        json_bytes = json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        json_bytes += b" " * ((4 - (len(json_bytes) & 3)) & 3)
        total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
        glb_path = os.path.join(out_dir, f"{safe_stem}.glb")
        with open(glb_path, "wb") as f:
            f.write(struct.pack("<3I", 0x46546C67, 2, total_len))
            f.write(struct.pack("<2I", len(json_bytes), 0x4E4F534A))
            f.write(json_bytes)
            f.write(struct.pack("<2I", len(bin_data), 0x004E4942))
            f.write(bin_data)
        glb_written = glb_path

    # --- Exportar OBJ + MTL unificado con 1 objeto `o` por sala ---
    if want_obj and room_entries_obj:
        obj_path = os.path.join(out_dir, f"{safe_stem}.obj")
        mtl_path = os.path.join(out_dir, f"{safe_stem}.mtl")
        mtl_filename = os.path.basename(mtl_path)

        materials = {}
        for rinfo in room_entries_obj:
            for sm in rinfo["submeshes"]:
                tid = sm["tex_id"]
                tidx = sm["tex_idx"]
                mkey = (tid, tidx)
                if mkey not in materials:
                    mname = f"mat_tex_{tid:04x}" if tid is not None else f"mat_idx_{tidx:02d}"
                    materials[mkey] = {
                        "name": mname,
                        "png": tex_id_to_png.get(tid) if tid is not None else None,
                        "diffuse": sm["diffuse"],
                    }

        with open(mtl_path, "w", encoding="utf-8", newline="\n") as mf:
            mf.write(f"# Unified area material library ({area_label}) generated by extract_dar.py\n\n")
            for mat in materials.values():
                r, g, b, a = mat["diffuse"]
                mf.write(f"newmtl {mat['name']}\n")
                mf.write("Ka 0.200000 0.200000 0.200000\n")
                mf.write(f"Kd {r:.6f} {g:.6f} {b:.6f}\n")
                mf.write("Ks 0.000000 0.000000 0.000000\n")
                mf.write(f"d {a:.6f}\n")
                mf.write("illum 1\n")
                if mat["png"]:
                    mf.write(f"map_Kd {mat['png']}\n")
                mf.write("\n")

        obj_tris = 0
        obj_verts = 0
        with open(obj_path, "w", encoding="utf-8", newline="\n") as of:
            of.write(f"# Unified area Wavefront OBJ ({area_label}) generated by extract_dar.py\n")
            of.write(f"mtllib {mtl_filename}\n\n")
            v_offset = 1
            for rinfo in room_entries_obj:
                m_s = rinfo["mat"]
                of.write(f"o {rinfo['name']}\n")
                for sm in rinfo["submeshes"]:
                    mat = materials[(sm["tex_id"], sm["tex_idx"])]
                    of.write(f"g {rinfo['name']}_{mat['name']}\n")
                    of.write(f"usemtl {mat['name']}\n")
                    for v in sm["verts"]:
                        wx, wy, wz = _transform_pos(v, m_s)
                        of.write(f"v {wx:.6f} {wy:.6f} {wz:.6f}\n")
                    for u, v_tc in sm["uvs_d3d"]:
                        of.write(f"vt {u:.6f} {1.0 - v_tc:.6f}\n")
                    for n in sm["nrms"]:
                        nx, ny, nz = _transform_nrm(n, m_s)
                        of.write(f"vn {nx:.6f} {ny:.6f} {nz:.6f}\n")
                    for a, b, c in sm["tris"]:
                        ia, ib, ic = v_offset + a, v_offset + b, v_offset + c
                        of.write(f"f {ia}/{ia}/{ia} {ib}/{ib}/{ib} {ic}/{ic}/{ic}\n")
                    v_offset += len(sm["verts"])
                    obj_verts += len(sm["verts"])
                    obj_tris += len(sm["tris"])
                of.write("\n")
        if not want_glb:
            total_tris = obj_tris
            total_verts = obj_verts
        obj_written = obj_path

    _log(
        f"[OK] Mapa unificado '{area_label}' ({code}) -> {out_dir} | "
        f"salas={loaded_rooms}/{len(room_specs)}, texturas_unicas={len(tex_info_by_id)}, "
        f"v={total_verts}, tri={total_tris}"
        + (f" | GLB={os.path.basename(glb_written)}" if glb_written else "")
        + (f" | OBJ={os.path.basename(obj_written)}" if obj_written else "")
    )
    return {
        "area": code,
        "label": area_label,
        "rooms": loaded_rooms,
        "missing": missing_rooms,
        "pngs": len(tex_info_by_id),
        "verts": total_verts,
        "tris": total_tris,
        "glb": glb_written,
        "obj": obj_written,
        "out_dir": out_dir,
    }


# ---------------------------------------------------------------------------
# Extractor de imagen Xbox ISO / XISO (XDVDFS puro Python)
# Basado en `tools/extract_iso.ps1` de https://github.com/jmafort/CastlevaniaCOD-PC
# ---------------------------------------------------------------------------

XBOX_SECTOR_SIZE = 2048
XBOX_VOLUME_MAGIC = b"MICROSOFT*XBOX*MEDIA"
XBOX_PARTITION_OFFSETS = (0, 0x18300000, 0xFD90000)


def extract_xbox_iso(
    iso_path: str,
    out_dir: str,
    progress_cb=None,
    cancel_event=None,
):
    """
    Extrae todos los archivos de una imagen de disco de Xbox original (XISO, XGD1 o XGD2)
    hacia `out_dir` sin modificar nunca la imagen fuente (apertura solo lectura).
    Portado a Python puro a partir de `tools/extract_iso.ps1` del proyecto
    CastlevaniaCOD-PC (https://github.com/jmafort/CastlevaniaCOD-PC).

    Retorna dict: {files, bytes, out_dir, data_dir, cancelled}.
    """
    if not os.path.isfile(iso_path):
        raise FileNotFoundError(f"ISO file not found: {iso_path}")

    file_size = os.path.getsize(iso_path)
    chunk_size = 8 * 1024 * 1024

    def _read_at(fh, at: int, length: int) -> bytes:
        fh.seek(at)
        buf = fh.read(length)
        if len(buf) < length:
            raise ValueError(f"Unexpected end of ISO image while reading {length} bytes at {at:#x}")
        return buf

    with open(iso_path, "rb") as fh:
        base = -1
        root_sec = 0
        root_size = 0
        for part_off in XBOX_PARTITION_OFFSETS:
            if part_off + 33 * XBOX_SECTOR_SIZE > file_size:
                continue
            vd = _read_at(fh, part_off + 32 * XBOX_SECTOR_SIZE, XBOX_SECTOR_SIZE)
            if vd[:20] == XBOX_VOLUME_MAGIC and vd[0x7EC:0x7EC + 20] == XBOX_VOLUME_MAGIC:
                base = part_off
                root_sec, root_size = struct.unpack_from("<II", vd, 0x14)
                break

        if base < 0:
            raise ValueError("Not a valid original Xbox disc image (MICROSOFT*XBOX*MEDIA descriptor not found).")

        os.makedirs(out_dir, exist_ok=True)
        count = 0
        total_bytes = 0
        folders = [(root_sec, root_size, out_dir)]

        while folders:
            if cancel_event is not None and cancel_event.is_set():
                return {
                    "files": count,
                    "bytes": total_bytes,
                    "out_dir": out_dir,
                    "data_dir": "",
                    "cancelled": True,
                }

            sec, size, cur_dir = folders.pop()
            os.makedirs(cur_dir, exist_ok=True)
            if size == 0:
                continue

            table = _read_at(fh, base + sec * XBOX_SECTOR_SIZE, size)
            todo = [0]
            seen = set()

            while todo:
                if cancel_event is not None and cancel_event.is_set():
                    return {
                        "files": count,
                        "bytes": total_bytes,
                        "out_dir": out_dir,
                        "data_dir": "",
                        "cancelled": True,
                    }

                at = todo.pop()
                if at + 0x0E > size or at in seen:
                    continue
                seen.add(at)

                left, right = struct.unpack_from("<HH", table, at)
                if left == 0xFFFF:
                    continue
                name_len = table[at + 0x0D]
                if at + 0x0E + name_len > size:
                    continue
                if left:
                    todo.append(left * 4)
                if right:
                    todo.append(right * 4)

                start_sec, entry_bytes = struct.unpack_from("<II", table, at + 4)
                attrs = table[at + 0x0C]
                raw_name = table[at + 0x0E:at + 0x0E + name_len]
                name = raw_name.decode("ascii", errors="replace").strip("\x00")
                if not name or name in (".", "..") or "/" in name or "\\" in name:
                    continue

                dest_path = os.path.join(cur_dir, name)
                if attrs & 0x10:
                    folders.append((start_sec, entry_bytes, dest_path))
                    continue

                fh.seek(base + start_sec * XBOX_SECTOR_SIZE)
                remain = entry_bytes
                with open(dest_path, "wb") as out_f:
                    while remain > 0:
                        if cancel_event is not None and cancel_event.is_set():
                            return {
                                "files": count,
                                "bytes": total_bytes,
                                "out_dir": out_dir,
                                "data_dir": "",
                                "cancelled": True,
                            }
                        buf = fh.read(min(chunk_size, remain))
                        if not buf:
                            raise ValueError(f"ISO ends early while extracting '{name}'")
                        out_f.write(buf)
                        remain -= len(buf)

                count += 1
                total_bytes += entry_bytes
                if progress_cb is not None and (count % 25 == 0 or count <= 5):
                    progress_cb(count, total_bytes, name)

        if progress_cb is not None:
            progress_cb(count, total_bytes, "")

    # Detectar carpeta data con .dar dentro de out_dir
    data_dir = ""
    for cand in (os.path.join(out_dir, "data"), out_dir):
        if os.path.isdir(cand) and glob.glob(os.path.join(cand, "*.dar")):
            data_dir = cand
            break
    if not data_dir:
        for walk_root, _dirs, files in os.walk(out_dir):
            if any(fn.lower().endswith(".dar") for fn in files):
                data_dir = walk_root
                break

    return {
        "files": count,
        "bytes": total_bytes,
        "out_dir": out_dir,
        "data_dir": data_dir,
        "cancelled": False,
    }


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))

    parser = argparse.ArgumentParser(
        description="Extractor de texturas (.png), modelos estáticos (.obj/.mtl) y modelos rigged/animados (.glb) desde .dar de Castlevania: Curse of Darkness (Xbox)."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Archivo .dar individual a extraer (por defecto: enbscrazy01.dar si no se usa --all).",
    )
    parser.add_argument(
        "--format",
        choices=["glb", "obj", "both", "png"],
        default="both",
        help="Formato de exportación: 'glb' (rig+animaciones), 'obj' (estático .obj/.mtl/.png), 'both' (ambos) o 'png' (solo texturas).",
    )
    parser.add_argument(
        "--extract-iso",
        default=None,
        help="Extrae una imagen Xbox ISO/XISO (XDVDFS) a la carpeta indicada en -o/--out.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Modo por lotes: procesa todos los .dar de --data-dir en carpetas ordenadas.",
    )
    parser.add_argument(
        "--area",
        default=None,
        help="Unifica todas las salas de un área en 1 mapa 3D interconectado (ej: 'kepa', 'yama', 'kepb' o 'all').",
    )
    parser.add_argument(
        "--no-save-warp",
        action="store_true",
        help="Al usar --area, omitir Save Rooms y Warp Rooms (mcmn002/003).",
    )
    parser.add_argument(
        "--data-dir",
        default=script_dir,
        help="Directorio que contiene los archivos .dar para --all (por defecto: directorio del script).",
    )
    parser.add_argument(
        "-o", "--out",
        default=None,
        help="Carpeta de salida (por defecto: extracted_<nombre> para un archivo, o <data-dir>/extracted_all para --all).",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Guarda además los subarchivos desempaquetados originales en raw/.",
    )
    parser.add_argument(
        "--no-skin",
        action="store_true",
        help="No aplicar matrices de huesos en bind-pose (deja los vértices en espacio local de cada hueso).",
    )
    parser.add_argument(
        "--no-flip-y",
        action="store_true",
        help="Mantener coordenadas originales Y-abajo de PS2/Xbox en lugar de rotar a Y-arriba.",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=DEFAULT_SCALE,
        help=f"Factor de escala a metros (por defecto: {DEFAULT_SCALE} = 1/200 -> Hector ≈ 1.85 m).",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=DEFAULT_FPS,
        help=f"Cuadros por segundo para las animaciones .anm en .glb (por defecto: {DEFAULT_FPS}).",
    )
    parser.add_argument(
        "--pattern",
        default="*.dar",
        help="Patrón glob para modo --all (por ejemplo 'enbs*.dar', 'en*.dar' o 'play*.dar').",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limitar el número de .dar procesados en modo --all (0 = sin límite).",
    )

    args = parser.parse_args()

    if args.extract_iso:
        iso_out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.extract_iso)), "extracted_iso")
        print(f"[*] Extracting Xbox ISO: {args.extract_iso} -> {iso_out}")
        res = extract_xbox_iso(
            args.extract_iso,
            iso_out,
            progress_cb=lambda c, b, _n: (
                print(f"      {c} files, {b // (1024 * 1024)} MB") if c % 200 == 0 else None
            ),
        )
        print(
            f"[OK] ISO extracted: {res['files']} files, {res['bytes'] // (1024 * 1024)} MB | "
            f"data_dir={res['data_dir'] or res['out_dir']}"
        )
    elif args.area:
        codes = list(UNIFIED_AREA_ORDER) if args.area.lower() == "all" else [args.area.lower()]
        for ac in codes:
            area_out = args.out or os.path.join(args.data_dir, f"unified_{ac}")
            if len(codes) > 1 and args.out:
                area_out = os.path.join(args.out, f"unified_{ac}")
            export_unified_area(
                area_code=ac,
                data_dir=args.data_dir,
                out_dir=area_out,
                export_format=args.format,
                scale=args.scale,
                y_up=not args.no_flip_y,
                include_save_warp=not args.no_save_warp,
            )
    elif args.all:
        out_root = args.out or os.path.join(args.data_dir, "extracted_all")
        extract_all(
            data_dir=args.data_dir,
            out_root=out_root,
            export_format=args.format,
            keep_raw=args.raw,
            apply_skinning=not args.no_skin,
            y_up=not args.no_flip_y,
            scale=args.scale,
            fps=args.fps,
            pattern=args.pattern,
            limit=args.limit,
        )
    else:
        target = args.target or os.path.join(script_dir, "enbscrazy01.dar")
        if not os.path.exists(target):
            candidate = os.path.join(script_dir, target)
            if os.path.exists(candidate):
                target = candidate
        if not os.path.isfile(target):
            print(f"[!] Archivo no encontrado: {target}")
            sys.exit(1)
        extract_dar(
            target,
            out_dir=args.out,
            export_format=args.format,
            keep_raw=args.raw,
            apply_skinning=not args.no_skin,
            y_up=not args.no_flip_y,
            scale=args.scale,
            fps=args.fps,
        )


if __name__ == "__main__":
    main()
