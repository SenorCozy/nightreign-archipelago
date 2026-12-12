"""Elden Ring Nightreign: Archipelago world (hooked client, not Manual). Early scaffold.

Items unlock expeditions (Nightlords), Nightfarers, Shifting Earth and Deep of Night; the client
enforces them by rewriting the menus' unlock-flag fields at runtime (see game_data.py).
Checks are Nightlord / Everdark defeats and Remembrance steps, all detected from event flags.
"""
import json
import logging
import pkgutil
from typing import Dict, List, Set

from BaseClasses import Item, ItemClassification, Location, Region, Tutorial
from Options import OptionError
from worlds.AutoWorld import WebWorld, World
from worlds.LauncherComponents import Component, Type, components, launch as launch_component

from .game_data import (BASE_STARTERS, DEEP_OF_NIGHT_FLAG, EVENT_CHECKS, EVENT_ENCOUNTER_NAMES, FREE_EXPEDITION,
                        GREAT_HOLLOW, NIGHTFARERS, NIGHTLORDS, SHIFTING_EARTH)
from . import herobuilder
from .garbs import GARBS
from .options import MAX_MILESTONE_THRESHOLD, MILESTONE_CATEGORIES, POI_MILESTONES
from . import encounter_counters, pickups, scarabap
from .hero_budget import TOKEN as HERO_REBUILD_TOKEN
from .options import (OPTION_GROUPS, OPTION_PRESETS, DeepOfNight, DeepOfNightDepthModel, EverdarkUnlocks, Goal,
                      NightreignOptions, RelicMode)
from .remembrance_data import REMEMBRANCE_STEPS
from .remembrance_dlc_data import REMEMBRANCE_DLC
from .remembrance_gates import NATIVE_HERO_FLAGS, gate_for
from .field_boss_data import EVERGAOL_BOSSES, FIELD_BOSSES, NIGHT_BOSSES
from .relic_data import RELIC_GROUPS, RELIC_EFFECTS
from .relics import rules_effects, rules_groups
from .starting_arts import STARTING_ART_ITEMS, individual_groups
from .armory_catalog import BUNDLE_IDS, RARITIES, eligible_rarities, filtered_weapons, theme_bundles
from .armory import ENTRIES as ARMORY_ENTRIES, SLOT_ITEM as ARMORY_SLOT, item_id as armory_item_id,     kind_entries as armory_kind_entries
from .weapon_data import STARTING_KITS, WEAPON_POOL, WEAPON_TYPES
from .map_data import CHURCH_SITES, DLC_CHURCH_SITES, DLC_TILES, FLAG_TILE, PATTERNS, SLOTS
from .layout import TILE_FLAGS
from .tier_data import CASTLE_BASEMENT_SLOTS, CASTLE_ROOF_SLOTS
import zlib
from BaseClasses import LocationProgressType

GAME = "Elden Ring Nightreign"
BASE_ID = 0x4E520000  # "NR"

# ---------------------------------------------------------------- name tables (all content, fixed IDs)
ITEM_TABLE: Dict[str, int] = {}
LOCATION_TABLE: Dict[str, int] = {}
LOCATION_FLAGS: Dict[str, int] = {}


_SEQUENTIAL: List[str] = []


def _item(name: str) -> None:
    # Sequential IDs (append-only). Armory entries take IDs from their game IDs instead, so they don't count here.
    _SEQUENTIAL.append(name)
    ITEM_TABLE[name] = BASE_ID + len(_SEQUENTIAL)


def _loc(name: str, flag: int) -> None:
    # ID derived from the game flag that completes the check: stable no matter how checks are added,
    # removed or reordered (every check has its own flag).
    loc_id = BASE_ID + 0x200000 + flag
    assert loc_id not in LOCATION_TABLE.values(), f"duplicate check flag {flag}"
    LOCATION_TABLE[name] = loc_id
    LOCATION_FLAGS[name] = flag


def expedition_item(nl) -> str:
    return f"Expedition: {nl.expedition}"


def nightlord_loc(nl) -> str:
    return f"Defeat {nl.boss} ({nl.expedition})"


# Stable IDs across seeds and character pools. Each pair is an extra AP check only.
NIGHTFARER_WINS = {f"Defeat {nl.boss} as {nf.name}": (nl.menu_row, nf.hero_row)
                   for nl in NIGHTLORDS if not nl.dlc for nf in NIGHTFARERS}
for _name, (_row, _hero) in NIGHTFARER_WINS.items():
    LOCATION_TABLE[_name] = BASE_ID + 0xD00000 + _row * 0x100 + _hero


def everdark_loc(nl) -> str:
    return f"Defeat Everdark Sovereign {nl.boss}"


def everdark_item(nl) -> str:
    return f"Everdark Expedition: {nl.expedition}"


def remembrance_loc(farer: str, index: int, desc: str) -> str:
    return f"{farer} Remembrance {index:02d}: {desc}"


for _nl in NIGHTLORDS:
    if _nl.expedition != FREE_EXPEDITION:
        _item(expedition_item(_nl))
for _nf in NIGHTFARERS:
    _item(_nf.name)
for _se, _flag in SHIFTING_EARTH:
    _item(f"Shifting Earth: {_se}")
_item("Deep of Night")
_item("Murk Cache")
for _nl in NIGHTLORDS:  # appended later: keep earlier item IDs stable
    if _nl.everdark_flag:
        _item(everdark_item(_nl))
_item(f"Shifting Earth: {GREAT_HOLLOW[0]}")  # appended in 0.0.18 (DLC)
_item(f"Expedition: {FREE_EXPEDITION}")  # appended in 0.0.19: an item only when starting_expedition isn't it
# Relic builder (0.0.23): one craft token + effect-group unlocks. Append-only: new groups go after these.
RELIC_BUILD = "Relic Build"
_item(RELIC_BUILD)
RELIC_GROUP_ITEMS = {g: f"Relic Effects: {g}" for g in RELIC_GROUPS}
for _g in RELIC_GROUPS:
    _item(RELIC_GROUP_ITEMS[_g])
# Ability locks (0.0.27, global mode): unlock the Character Skill / Ultimate Art for every Nightfarer.
ABILITY_ITEMS = ("Character Skill", "Ultimate Art")
for _a in ABILITY_ITEMS:
    _item(_a)
# Armory (0.0.30): loadout-slot item (sequential) + one unlock per weapon / goods / talisman (IDs from game IDs).
_item(ARMORY_SLOT)
ITEM_TABLE.update({name: BASE_ID + offset for name, offset in BUNDLE_IDS.items()})
for _name in ARMORY_ENTRIES:
    ITEM_TABLE[_name] = armory_item_id(BASE_ID, _name)
SOVEREIGN_SIGIL = "Sovereign Sigil"  # 0.0.37: Collector Signboard currency (client gives sovereign_sigils_per_item)
_item(SOVEREIGN_SIGIL)
# 0.0.46: per-Nightfarer ability unlocks (ability_locks: per_nightfarer). Append-only.
NF_ABILITY_ITEMS: Dict[str, tuple] = {}
for _nf in NIGHTFARERS:
    NF_ABILITY_ITEMS[_nf.name] = (f"{_nf.name}'s Character Skill", f"{_nf.name}'s Ultimate Art")
    _item(NF_ABILITY_ITEMS[_nf.name][0])
    _item(NF_ABILITY_ITEMS[_nf.name][1])
# 0.0.80: Remembrance chapter unlocks (remembrance_chapter_items). Append-only.
from .remembrance_chapters import CHAPTERS as REM_CHAPTERS  # noqa: E402
CHAPTER_ITEMS: Dict[tuple, str] = {}  # (hero_id, chapter_no) -> item name
for _hero, _no, _flag, _first, _last, _rows in REM_CHAPTERS:
    CHAPTER_ITEMS[(_hero, _no)] = f"{NIGHTFARERS[_hero - 1].name} Remembrance Chapter {_no}"
    _item(CHAPTER_ITEMS[(_hero, _no)])
# 0.0.82: remembrance_unlocks global / per_nightfarer. Append-only.
REM_GLOBAL_ITEM = "Remembrance Unlock"
_item(REM_GLOBAL_ITEM)
REM_NF_ITEMS = {nf.name: f"{nf.name} Remembrance Unlock" for nf in NIGHTFARERS}
for _n in REM_NF_ITEMS.values():
    _item(_n)
# 0.0.83: relic vessels as items (chalice_unlocks: ap_items). Append-only.
from .chalice_data import CHALICES  # noqa: E402
CHALICE_ITEMS: Dict[int, str] = {}  # stand id -> item name
for _stand, _farer, _vessel, _flag, _kind in CHALICES:
    if _kind != "default":
        CHALICE_ITEMS[_stand] = f"Chalice: {_vessel}"
        _item(CHALICE_ITEMS[_stand])
# 0.0.86: favors as items for replaced set pieces (set_piece_roles). Append-only.
# set-piece option key -> package site; favor item for the three that regrant
SET_PIECE_SITES = {"Crater Legendary Anvil": "crater", "Mountaintop Frost Ward": "mountaintop",
                   "Noklateo Revive": "noklateo", "Rotted Woods Favor": "woods", "Great Hollow Crystal Favor": "hollow"}
FAVOR_ITEMS = {"mountaintop": "Favor of the Mountaintop", "woods": "Favor of the Rotted Woods",
               "hollow": "Favor of the Great Hollow"}
FAVOR_FLAGS = {"woods": 69781, "mountaintop": 69782, "hollow": 69783}  # : AP entitlement flags
for _n in FAVOR_ITEMS.values():
    _item(_n)
# 0.0.88: Noklateo Revive as an AP item (noklateo_revive_items; one revive per copy). Append-only.
NOKLATEO_REVIVE_ITEM = "Noklateo Revive"
_item(NOKLATEO_REVIVE_ITEM)
# Hero Builder reuses the per-Nightfarer skill and art IDs. Append only the passive and kit IDs.
for _nf in NIGHTFARERS:
    for _part in ("passive", "loadout"):
        _item(herobuilder.component_item(_part, _nf.name))
# Preserve all previously allocated component IDs. The three optional body/growth categories follow them.
for _nf in NIGHTFARERS:
    for _part in herobuilder.EXTRA_PARTS:
        _item(herobuilder.component_item(_part, _nf.name))
# 0.0.92 (Opus brief, progressive Bazaar prototype): each copy opens one hidden Small Jar Bazaar listing
# (bazaar_stock_listings). Append-only: after every earlier item.
BAZAAR_STOCK_ITEM = "Small Jar Bazaar Stock"
_item(BAZAAR_STOCK_ITEM)
_item(herobuilder.GLOBAL_ABILITIES["passive"])
_item(HERO_REBUILD_TOKEN)
# Level unlocks (Pain option prototype, Opus Nov 26, staged lab only; re-append after the dev line's last item when
# promoting). The grace "Level up" branch of t000001000 is patched to also need LEVEL_GATE_FLAG; the client keeps
# that flag on only while the current level is below 1 + received unlocks. 69980 = last verified-unreferenced decade
# (pick_flags_data), past the Armory rows, orb cards (69800-69960) and the scarab check (69970).
LEVEL_UNLOCK_ITEM = "Progressive Level Unlock"
_item(LEVEL_UNLOCK_ITEM)
LEVEL_GATE_FLAG = 69980
MAX_LEVEL = 15
# Deep of Night options (Opus Nov 27, staged lab only; re-append after the dev line's last item when promoting).
DEPTH_ITEM = "Progressive Depth"
_item(DEPTH_ITEM)
for _recipe in STARTING_ART_ITEMS.values():
    _item(_recipe)
GARB_VOUCHERS = {goods: f"Garb Voucher: {hero} - {garb}" for goods, hero, garb, _, _ in GARBS}
GARB_PURCHASES = {goods: f"Buy Garb: {hero} - {garb}" for goods, hero, garb, _, _ in GARBS}
for _goods, _, _, _stock_flag, _ in GARBS:
    _item(GARB_VOUCHERS[_goods])
    _loc(GARB_PURCHASES[_goods], _stock_flag)
DEPTH_RATINGS = (0, 1000, 2000, 4000, 6000)  # vanilla rating at which Depth 1..5 begins
HERO_COMPONENTS = set(herobuilder.component_items(herobuilder.FULL_ROSTER, herobuilder.ALL_PARTS))
assert len(set(ITEM_TABLE.values())) == len(ITEM_TABLE), "item id collision"


def chapters_needed(farer: str, step_code: int) -> List[str]:
    """Chapter items a Remembrance step needs: every chapter of that Nightfarer starting at or before the step's row."""
    hero = next(i + 1 for i, nf in enumerate(NIGHTFARERS) if nf.name == farer)
    return [CHAPTER_ITEMS[(h, no)] for h, no, _f, first, _l, _r in REM_CHAPTERS if h == hero and first <= step_code]

for _nl in NIGHTLORDS:
    _loc(nightlord_loc(_nl), _nl.defeat_flag)
for _nl in NIGHTLORDS:
    if _nl.everdark_flag:
        _loc(everdark_loc(_nl), _nl.everdark_flag)
for _farer, _steps in REMEMBRANCE_STEPS.items():
    for _i, (_flag, _code, _kind, _desc) in enumerate(_steps, 1):
        _loc(remembrance_loc(_farer, _i, _desc), _flag)
# DLC Nightfarers (0.0.21): Scholar / Undertaker, from PersonalScenarioParam. name -> gate (None/"dlc"/"dreglord")
REMEMBRANCE_DLC_GATES: Dict[str, object] = {}
for _farer, _steps in REMEMBRANCE_DLC.items():
    for _i, (_flag, _code, _kind, _desc, _gate) in enumerate(_steps, 1):
        _name = remembrance_loc(_farer, _i, _desc)
        _loc(_name, _flag)
        REMEMBRANCE_DLC_GATES[_name] = (_farer, _gate)
# 0.0.88: Remembrance boss fights in Limveld (): one check per defeat flag. The logic step code is
# the matching objective's (our own REMEMBRANCE_STEPS row), so the fight needs what that objective needs.
from .remembrance_fights_data import FIGHTS as REM_FIGHTS  # noqa: E402
REM_FIGHT_LOCS: Dict[str, tuple] = {}  # location -> (hero, step code)
for _fight, _flag, _hero, _chap, _row, _obj in REM_FIGHTS:
    _code = next(c for f, c, _k, _d in REMEMBRANCE_STEPS[_hero] if f == _obj)
    _name = f"{_hero} Remembrance Fight: {_fight}"
    _loc(_name, _flag)
    REM_FIGHT_LOCS[_name] = (_hero, _code)

# 0.0.88: night-boss flask charge checks (night_boss_flask_role): the in-run "Day N night boss defeated" flags.
NIGHT_FLASK_LOCS = {"Day 1 Night Boss: Flask Charge": ("night1", 7502),
                    "Day 2 Night Boss: Flask Charge": ("night2", 7507)}
for _name, (_site, _flag) in NIGHT_FLASK_LOCS.items():
    _loc(_name, _flag)

# Field/night boss types: any of the type's encounter flags completes the check. Stable IDs from the name.
FIELD_BOSS_LOCS: Dict[str, List[int]] = {}
for _boss, (_flags, _maps) in FIELD_BOSSES.items():
    if _boss.startswith("Unknown") or _boss in EVENT_ENCOUNTER_NAMES:
        continue
    _name = f"Defeat a {_boss}"
    _id = BASE_ID + 0x400000 + (zlib.crc32(_boss.encode()) & 0xFFFFF)
    assert _id not in LOCATION_TABLE.values(), f"field boss id collision: {_boss}"
    LOCATION_TABLE[_name] = _id
    FIELD_BOSS_LOCS[_name] = list(_flags)
ALL_FIELD_FLAGS = sorted({f for fl in FIELD_BOSS_LOCS.values() for f in fl})

# Night bosses (Day 1/Day 2 arenas): their own checks, separate from field versions of the same enemy.
# A duo is one encounter/flag ("Demi-Human Queen & Swordmaster"). Stable IDs from the name.
NIGHT_BOSS_LOCS: Dict[str, List[int]] = {}
for _boss, (_flags, _maps) in NIGHT_BOSSES.items():
    if _boss.startswith("Unknown"):
        continue
    _name = f"Night Boss: {_boss}"
    _id = BASE_ID + 0x700000 + (zlib.crc32(_boss.encode()) & 0xFFFFF)
    assert _id not in LOCATION_TABLE.values(), f"night boss id collision: {_boss}"
    LOCATION_TABLE[_name] = _id
    NIGHT_BOSS_LOCS[_name] = list(_flags)
ALL_NIGHT_FLAGS = sorted({f for fl in NIGHT_BOSS_LOCS.values() for f in fl})

# Evergaol bosses (common event 90045002 sets a per-boss flag). Stable IDs from the name.
EVERGAOL_LOCS: Dict[str, List[int]] = {}
for _boss, (_flags, _maps) in EVERGAOL_BOSSES.items():
    if _boss.startswith("Unknown"):
        continue
    _name = f"Evergaol: {_boss}"
    _id = BASE_ID + 0x800000 + (zlib.crc32(_boss.encode()) & 0xFFFFF)
    assert _id not in LOCATION_TABLE.values(), f"evergaol id collision: {_boss}"
    LOCATION_TABLE[_name] = _id
    EVERGAOL_LOCS[_name] = list(_flags)

# Random map events. Stable IDs from the name.
EVENT_LOCS: Dict[str, List[int]] = {}
EVENT_DLC: Set[str] = set()
for _ev, (_flags, _dlc) in EVENT_CHECKS.items():
    _name = f"Event: {_ev}"
    LOCATION_TABLE[_name] = BASE_ID + 0x900000 + (zlib.crc32(_ev.encode()) & 0xFFFFF)
    EVENT_LOCS[_name] = list(_flags)
    if _dlc:
        EVENT_DLC.add(_name)

# Nightlord-locked expedition checks (0.0.26): abstract per-expedition slots the client binds to this run's spots.
# The low byte is the check number. Armory expansion may extend the ordinary 20 checks per row.
EXP_POOL_LOCS: Dict[str, tuple] = {}
for _nl in NIGHTLORDS:
    for _n in range(1, 256):
        _name = f"{_nl.expedition} Expedition: Check {_n:02d}"
        LOCATION_TABLE[_name] = BASE_ID + 0xA00000 + _nl.menu_row * 0x100 + _n
        EXP_POOL_LOCS[_name] = (_nl.menu_row, _n)

# Global bag entries use their own permanent IDs. Row -1 means any included expedition.
for _n in range(1, 201 + len(ARMORY_ENTRIES)):
    _name = f"Expedition Check {_n:03d}"
    LOCATION_TABLE[_name] = BASE_ID + 0xB00000 + _n
    EXP_POOL_LOCS[_name] = (-1, _n)

# Shifting Earth set pieces (0.0.74, flags from 2026-11-23 trace; to be confirmed live).
# name -> (flag, Shifting Earth it needs, option key)
SET_PIECE_DEFS = {
    "Set Piece: Crater Legendary Anvil": (9194, "The Crater", "Crater Legendary Anvil"),   # anvil used
    "Set Piece: Crater Magma Wyrm": (1048202800, "The Crater", "Crater Magma Wyrm"),       # guardian killed
    "Set Piece: Mountaintop Frost Ward": (9193, "Mountaintop", "Mountaintop Frost Ward"),  # frost protection taken
    "Set Piece: Noklateo Revive": (9191, "Noklateo", "Noklateo Revive"),                    # chest favor acquired
    "Set Piece: Noklateo Astel": (1026500800, "Noklateo", "Noklateo Astel"),               # guardian killed
    # 0.0.75 ()
    "Set Piece: Rotted Woods Favor": (9192, "Rotted Woods", "Rotted Woods Favor"),         # favor picked up
    "Set Piece: Great Hollow Crystal Favor": (9195, "Great Hollow", "Great Hollow Crystal Favor"),  # DLC map
    # The solo and party branches set this when the great crystal shatters. Favor collection happens later.
    "Set Piece: Great Hollow Great Crystal Shattered": (1037400205, "Great Hollow", "Great Hollow Great Crystal Shattered"),
}
for _name, (_flag, _se, _key) in SET_PIECE_DEFS.items():
    _loc(_name, _flag)
# Set pieces completed by any of several flags (one moving fight / one of several sites). Stable IDs from the name.
SET_PIECE_SET_DEFS = {
    # All 28 physical Resonating Crystal sites pass these destruction flags to native event 90015440.
    "Set Piece: Great Hollow Resonating Crystal": (
        [1037400310, 1037400311, 1037400312, 1037400313, 1037400314, 1037400315, 1037400316,
         1037400317, 1037400319, 1037400321, 1037400322, 1037400323, 1037400324, 1037400325,
         1037400326, 1037400327, 1037400328, 1037400329, 1037400330, 1037400331, 1037400332,
         1037400333, 1037400334, 1037400335, 1037400336, 1037400337, 1037400338, 1037400339],
        "Great Hollow", "Great Hollow Resonating Crystal"),
    # Ice Dragon: common event 90015407, one defeat output per route (a check once, whichever copy dies)
    "Set Piece: Mountaintop Ice Dragon": ([1028100800, 1029100800, 1039100800, 1039100801], "Mountaintop",
                                          "Mountaintop Ice Dragon"),
    # Rotted Woods guardians (Ancestral Follower Warriors): the selected site's group-death flag
    "Set Piece: Rotted Woods Ancestral Followers": ([1046300800, 1047300800, 1057300800], "Rotted Woods",
                                                    "Rotted Woods Ancestral Followers"),
}
SET_PIECE_SET_LOCS: Dict[str, List[int]] = {}
for _name, (_flags, _se, _key) in SET_PIECE_SET_DEFS.items():
    LOCATION_TABLE[_name] = BASE_ID + 0xC00000 + (zlib.crc32(_name.encode()) & 0xFFFFF)
    assert list(LOCATION_TABLE.values()).count(LOCATION_TABLE[_name]) == 1, _name
    SET_PIECE_SET_LOCS[_name] = list(_flags)
ALL_SET_PIECES = {**{n: (se, k) for n, (_f, se, k) in SET_PIECE_DEFS.items()},
                  **{n: (se, k) for n, (_f, se, k) in SET_PIECE_SET_DEFS.items()}}

# Libra's invasion split (libra_checks: defeat_only / separate). Stable IDs from the name.
LIBRA_LOCS: Dict[str, List[int]] = {"Event: Curse of the Demon (defeat Libra)": [45550800],
                                    "Event: Curse of the Demon (pay off Libra)": [8106]}
for _name in LIBRA_LOCS:
    LOCATION_TABLE[_name] = BASE_ID + 0x900000 + (zlib.crc32(_name.encode()) & 0xFFFFF)
    assert list(LOCATION_TABLE.values()).count(LOCATION_TABLE[_name]) == 1, _name

# Castle bosses: tiles that sit on the rooftop / basement slots of any layout (their encounter flags).
CASTLE_ROOF_FLAGS = sorted({f for _p in PATTERNS.values() for _s, _t in _p[3] if _s in CASTLE_ROOF_SLOTS
                            for f in TILE_FLAGS.get(_t, ())})
CASTLE_BASEMENT_FLAGS = sorted({f for _p in PATTERNS.values() for _s, _t in _p[3] if _s in CASTLE_BASEMENT_SLOTS
                                for f in TILE_FLAGS.get(_t, ())})
CASTLE_POS = SLOTS[CASTLE_ROOF_SLOTS[0]]
CONDEMNED_BITS = (8155, 8156, 8157)  # "Dark Spirit Defeat Count", 3-bit per-expedition counter ( capped at 4)

# All "any of these flags" checks, by name (field bosses, night bosses, Evergaol bosses, events).
FLAG_SET_LOCS: Dict[str, List[int]] = {**FIELD_BOSS_LOCS, **NIGHT_BOSS_LOCS, **EVERGAOL_LOCS, **EVENT_LOCS,
                                       **LIBRA_LOCS, **SET_PIECE_SET_LOCS}

# Cumulative counters: name -> (counter key, N). IDs = BASE + 0x500000 + kind*0x100 + N.
COUNT_KINDS = {"field": ("Field Bosses Defeated", 0), "night": ("Night Bosses Defeated", 1),
               "evergaol": ("Evergaols Cleared", 2), "flask": ("Flask Charges Found", 3),
               "rise": ("Sorcerer's Rises Opened", 4),
               # 0.0.74: castle split + Night's Condemned (append-only kinds: IDs stay stable)
               "castle_basement": ("Castle Basement Bosses Defeated", 5),
               "castle_rooftop": ("Castle Rooftop Bosses Defeated", 6),
               "condemned": ("Night's Condemned Defeated", 7),
               # Level checks prototype: highest level ever reached (2..15 used); counter kept by the client.
               "level": ("Highest Level Reached", 8),
               # Enemies felled milestones: N = milestone index (slot data carries N x step as the target)
               "kills": ("Enemies Felled Milestone", 9),
               # Deep of Night (companion-kept): best depth won at, best depth reached, Deep of Night wins
               "don_depth_won": ("Deep of Night Depth Won", 10),
               "don_depth": ("Deep of Night Depth Reached", 11),
               "don_wins": ("Deep of Night Wins", 12),
               # 13 is reserved for the Deep of Night target checklist.
               "ruins": ("Ruins Cleared", 14), "great_church": ("Great Churches Cleared", 15),
               "camp": ("Camps Cleared", 16), "fort": ("Forts Cleared", 17),
               "chest": ("Buried Treasure Chests Opened", 18), "poi_boss": ("POI Bosses Defeated", 19)}
COUNT_LOCS: Dict[str, tuple] = {}
for _key, (_label, _k) in COUNT_KINDS.items():
    _limit = MAX_MILESTONE_THRESHOLD if _key in MILESTONE_CATEGORIES else 5 if _key in ("don_depth_won", "don_depth") else 50
    for _n in range(1, _limit + 1):
        _name = f"{_label}: {_n}"
        LOCATION_TABLE[_name] = BASE_ID + 0x500000 + _k * 0x100 + _n
        COUNT_LOCS[_name] = (_key, _n)

# Deep of Night Nightlord checklist (only mode, Opus Nov 27, staged lab): one per Nightlord Deep of Night can roll
# (not Heolstor) and per Everdark Sovereign. IDs = BASE + 0x500000 + 13 * 0x100 + menu_row (+ 0x80 for Everdark):
# counter kind 13 is unused, so they can't collide with the counters. name -> (Nightlord, everdark?)
DON_CHECKLIST_KIND = 13
DON_CHECKLIST_LOCS: Dict[str, tuple] = {}
for _nl in NIGHTLORDS:
    if _nl.expedition == "Night Aspect":
        continue
    for _ev in (False, True):
        if _ev and not _nl.everdark_flag:
            continue
        _name = "Deep of Night: " + (everdark_loc(_nl) if _ev else nightlord_loc(_nl))
        _id = BASE_ID + 0x500000 + DON_CHECKLIST_KIND * 0x100 + (0x80 if _ev else 0) + _nl.menu_row
        assert _id not in LOCATION_TABLE.values(), _name
        LOCATION_TABLE[_name] = _id
        DON_CHECKLIST_LOCS[_name] = (_nl, _ev)

# Small-church sites: taking the church's flask charge (Estus counter 9041+ goes up) while standing at the site.
# Stable IDs from the site name.
CHURCH_LOCS: Dict[str, tuple] = {}
# Native Great Hollow fixed flask markers 164394020 / 164484020, independent of recipe slots.
HOLLOW_CHURCH_SITES = {"Great Hollow North": (10999.27, 10023.41), "Great Hollow Central": (11199.43, 9719.92)}
# Four shared attach slots roll tile 5100 (Church) or 5110 (Sorcerer's Rise). Positions are native map icons.
HOLLOW_CHURCH_SLOTS = {1150: ("Great Hollow Southwest", (10924.0, 9186.0)),
                       1151: ("Great Hollow West", (10912.0, 9566.0)),
                       1152: ("Great Hollow Inner East", (11311.44, 9588.31)),
                       1153: ("Great Hollow Outer East", (11548.0, 9482.0))}
HOLLOW_CHURCH_SITES.update(HOLLOW_CHURCH_SLOTS.values())
for _site, _pos in (CHURCH_SITES | HOLLOW_CHURCH_SITES).items():
    _name = f"Church Flask: {_site}"
    LOCATION_TABLE[_name] = BASE_ID + 0x600000 + (zlib.crc32(_site.encode()) & 0xFFFFF)
    CHURCH_LOCS[_name] = _pos

# Merchant purchase checks (0.0.45): the lineup row's stock flag turns on when the item is bought. IDs from the flag.
from .merchant_data import MERCHANT_ROWS  # noqa: E402
MERCHANT_LOCS: Dict[str, int] = {}
for _flag, (_merchant, _itemname, _price, _block) in MERCHANT_ROWS.items():
    _name = f"Merchant: {_merchant} - {_itemname}"
    if _name in MERCHANT_LOCS:
        _name = f"{_name} ({_flag})"
    _loc(_name, _flag)
    MERCHANT_LOCS[_name] = _block

# AP items for sale (0.0.49): the client borrows a hidden ShopLineupParam row per slot, shows placeholder goods
# 60-68 renamed in memory to the AP item, and the slot's own stock flag is the check. Flags 90800+ / 67500+ are
# unused by the game (checked against params + events).
SHOP_AP_SLOTS = {  # shop -> (lineup block, display name, [stock flag per slot], first placeholder goods id)
    "castle": (3000, "Castle Merchant", [90800, 90810, 90820], 60),
    "shelter": (2000, "Spirit Shelter Merchant", [90850, 90860, 90870], 63),
    "bazaar": (10000, "Small Jar Bazaar", [67500, 67510, 67520], 66),
    # Wandering Merchant (field merchant, some maps only; talk t903006000 opens block 1000). Only 60-69 are blank
    # goods rows, so he shares 66-68 with the Bazaar: the client names them for the Bazaar in the Roundtable and for
    # him on expeditions (shopap.NAME_CONTEXT). Flags 90880+: no param or event uses them (checked 2026-11-22).
    "wandering": (1000, "Wandering Merchant", [90880, 90890, 90900], 66),
}
# Entire stock-counter decades audited against event, talk, named-flag and regulation data.
SHARED_MERCHANT_FLAGS = [90830, 90840, *range(90910, 90990, 10)]
SHARED_MERCHANT_LOCS = {}
for _k, _flag in enumerate(SHARED_MERCHANT_FLAGS, 1):
    _name = f"Expedition Merchant: Shared Listing {_k:02d}"
    _loc(_name, _flag)
    SHARED_MERCHANT_LOCS[_name] = _flag

SHOP_FILLER_ONLY = {"wandering"}  # not on every map: never progression there

# AP cards in dormant power orbs (orbap.py). Flag = the card's getItemFlagId: the first flag of a free decade from
# the verified-unused pool (pick_flags_data, past the Armory's 409; 69990+ are named game flags).
ORB_AP_FLAGS = [69800, 69810, 69820, 69840, 69850, 69890, 69920, 69940, 69950, 69960]
ORB_AP_LOCS: Dict[str, int] = {}
for _k, _flag in enumerate(ORB_AP_FLAGS):
    _name = f"Dormant Power: Archipelago Card {_k + 1}"
    _loc(_name, _flag)
    ORB_AP_LOCS[_name] = _k
# Scarab talisman check (scarab_check, live-passed prototype; scarabap.py): the client puts this pickup flag on the
# scarab lot rows while the check is open, keeping the native talisman. 69970 = the last-but-one decade of the
# verified-unused pool (pick_flags_data: no event / talk / param reference in 69970-69979, inside the live-verified
# 68000-69999 block), past the Armory's 409 rows and the orb cards' 69800-69960; 69980 is the level gate. Once per seed.
SCARAB_FLAG = 69970
SCARAB_LOC = "Scarab: Talisman Pickup"
_loc(SCARAB_LOC, SCARAB_FLAG)
PICKUP_NAMES = set()
for group, (_, flags) in pickups.TRACKS.items():
    for index, flag in enumerate(flags):
        name = pickups.location_name(group, index)
        if name != SCARAB_LOC:
            _loc(name, flag)
        PICKUP_NAMES.add(name)
SHOP_AP_LOCS: Dict[str, tuple] = {}
for _shop, (_block, _disp, _flags, _goods) in SHOP_AP_SLOTS.items():
    for _k, _flag in enumerate(_flags):
        _name = f"{_disp}: Archipelago Item {_k + 1}"
        _loc(_name, _flag)
        SHOP_AP_LOCS[_name] = (_shop, _k)

FILLER = "Murk Cache"

# Name groups (hints, start_inventory, exclude_locations... by group, e.g. "!hint Expeditions").
ITEM_GROUPS: Dict[str, Set[str]] = {
    "Expeditions": {expedition_item(nl) for nl in NIGHTLORDS},
    "Everdark Expeditions": {everdark_item(nl) for nl in NIGHTLORDS if nl.everdark_flag},
    "Nightfarers": {nf.name for nf in NIGHTFARERS},
    "Shifting Earth": {f"Shifting Earth: {se}" for se, _ in SHIFTING_EARTH} | {f"Shifting Earth: {GREAT_HOLLOW[0]}"},
    "Relic Effects": set(RELIC_GROUP_ITEMS.values()) | set(STARTING_ART_ITEMS.values()),
    "Abilities": set(ABILITY_ITEMS) | {i for pair in NF_ABILITY_ITEMS.values() for i in pair},
    "Hero Builder Components": HERO_COMPONENTS,
    "Remembrance Chapters": set(CHAPTER_ITEMS.values()),
    "Chalices": set(CHALICE_ITEMS.values()),
    "Garb Vouchers": set(GARB_VOUCHERS.values()),
    "Favors": set(FAVOR_ITEMS.values()),
    "Shop Stock": {BAZAAR_STOCK_ITEM},
    "Remembrance Unlocks": set(CHAPTER_ITEMS.values()) | set(REM_NF_ITEMS.values()) | {REM_GLOBAL_ITEM},
    "Armory": set(ARMORY_ENTRIES) | set(BUNDLE_IDS) | {ARMORY_SLOT},
    "Armory Weapons": {n for n, (k, _g) in ARMORY_ENTRIES.items() if k == "weapon"},
    "Armory Items": {n for n, (k, _g) in ARMORY_ENTRIES.items() if k == "goods"},
    "Armory Talismans": {n for n, (k, _g) in ARMORY_ENTRIES.items() if k == "talisman"},
}
LOCATION_GROUPS: Dict[str, Set[str]] = {
    "Nightlords": {nightlord_loc(nl) for nl in NIGHTLORDS},
    "Nightfarer Victories": set(NIGHTFARER_WINS),
    "Everdark Sovereigns": {everdark_loc(nl) for nl in NIGHTLORDS if nl.everdark_flag},
    "Remembrances": {n for n in LOCATION_FLAGS if " Remembrance " in n},
    "Remembrance Fights": set(REM_FIGHT_LOCS),
    "Field Bosses": set(FIELD_BOSS_LOCS),
    "Night Bosses": set(NIGHT_BOSS_LOCS),
    "Night Boss Flask Charges": set(NIGHT_FLASK_LOCS),
    "Evergaols": set(EVERGAOL_LOCS),
    "Map Events": set(EVENT_LOCS) | set(LIBRA_LOCS),
    "Set Pieces": set(ALL_SET_PIECES),
    "Castle Bosses": {n for n, (k, _n) in COUNT_LOCS.items() if k.startswith("castle_")},
    "Churches": set(CHURCH_LOCS),
    "Milestones": set(COUNT_LOCS),
    "Merchants": set(MERCHANT_LOCS) | set(SHOP_AP_LOCS) | set(SHARED_MERCHANT_LOCS),
    "Dormant Power Cards": set(ORB_AP_LOCS),
    "Scarabs": {pickups.location_name("scarab", i) for i in range(3)},
    "Chest Pickups": PICKUP_NAMES - {pickups.location_name("scarab", i) for i in range(3)},
    "Expedition Checks": set(EXP_POOL_LOCS),
    "Deep of Night Checklist": set(DON_CHECKLIST_LOCS),
}
for _nf in NIGHTFARERS:
    LOCATION_GROUPS[f"{_nf.name} Remembrances"] = {n for n in LOCATION_GROUPS["Remembrances"]
                                                   if n.startswith(_nf.name + " Remembrance ")}
for _nl in NIGHTLORDS:
    LOCATION_GROUPS[f"{_nl.expedition} Expedition Checks"] = {n for n in EXP_POOL_LOCS
                                                              if n.startswith(_nl.expedition + " Expedition: ")}
assert not (set(ITEM_GROUPS) | set(LOCATION_GROUPS)) & (set(ITEM_TABLE) | set(LOCATION_TABLE)), "group name clash"


def launch_client(*args: str) -> None:
    from .client import launch
    launch_component(launch, name="NightreignClient", args=args)


components.append(Component("Nightreign Client", func=launch_client, component_type=Type.CLIENT,
                            game_name=GAME, supports_uri=True, description="Connect Nightreign to Archipelago."))


def _world_version() -> str:
    """world_version from this APWorld's own archipelago.json (the co-op same-build gate compares it, D6)."""
    try:
        raw = pkgutil.get_data(__name__, "archipelago.json") or b"{}"
        return str(json.loads(raw.decode("utf-8-sig")).get("world_version", ""))
    except (OSError, ValueError, AttributeError):
        return ""


WORLD_VERSION = _world_version()
COOP_PROFILE_KEYS = {"level_unlocks"}


def _coop_package() -> dict:
    """coop_package.json, written into the APWorld by the co-op package build: the SHA-256 of the in-game DLL and
    of Seamless's nrsc.dll that ship in the same package ({"dll_sha256": ..., "seamless_sha256": ...}). Missing in
    development builds: then the gate can't verify those files and only warns (D6)."""
    try:
        raw = pkgutil.get_data(__name__, "coop_package.json")
        data = json.loads(raw.decode("utf-8-sig")) if raw else {}
    except (OSError, ValueError, AttributeError):
        return {}
    return {k: str(v).lower() for k, v in data.items() if k in ("dll_sha256", "seamless_sha256") and v} \
        if isinstance(data, dict) else {}


COOP_PACKAGE = _coop_package()


class NightreignItem(Item):
    game = GAME


class NightreignLocation(Location):
    game = GAME


class NightreignWeb(WebWorld):
    theme = "stone"
    option_groups = OPTION_GROUPS
    options_presets = OPTION_PRESETS
    bug_report_page = None
    tutorials = [Tutorial(
        "Setup Guide", "How to set up the Nightreign Archipelago client.", "English",
        "setup_en.md", "setup/en", ["Nightreign AP contributors"])]


class NightreignWorld(World):
    """Elden Ring Nightreign: a co-op roguelite. Unlock Nightfarers and expeditions through the multiworld."""

    game = GAME
    web = NightreignWeb()
    options_dataclass = NightreignOptions
    options: NightreignOptions
    item_name_to_id = ITEM_TABLE
    location_name_to_id = LOCATION_TABLE
    item_name_groups = ITEM_GROUPS
    location_name_groups = LOCATION_GROUPS
    topology_present = False

    starting_farer: str
    hero_builder_config = None
    hero_component_pool = ()
    relaxed_exclusions: Dict[str, int] = {}  # 0.0.121 filler shortfall report (empty = none)
    hero_token_stock = 0
    goal_boss_count: int = 0
    pinned_patterns: Dict[int, int]
    expedition_seed: int = 0
    start_expedition: str = FREE_EXPEDITION
    starting_weapons: Dict[int, int]
    exp_pool_counts: Dict[str, int]  # expedition -> Nightlord-locked checks (check_budget spreads them over the goal)

    # ------------------------------------------------------------ helpers
    def _nightlords(self):
        dlc = self.options.forsaken_hollows and self.options.dlc_nightlords
        return [n for n in NIGHTLORDS if dlc or not n.dlc]

    def _farers(self):
        dlc = self.options.forsaken_hollows and self.options.dlc_nightfarers
        return [f for f in NIGHTFARERS if dlc or not f.dlc]

    def _rem_mode(self) -> str:
        """vanilla | global | per_nightfarer | per_chapter (remembrance_chapter_items = per_chapter, older YAMLs)."""
        if not self.options.remembrance_checks:
            return "vanilla"
        if self.options.remembrance_unlocks.value:
            return self.options.remembrance_unlocks.current_key
        return "per_chapter" if self.options.remembrance_chapter_items else "vanilla"

    def _rem_needs(self, farer: str, code: int) -> tuple:
        mode = self._rem_mode()
        if mode == "per_chapter":
            return tuple(chapters_needed(farer, code))
        if mode == "per_nightfarer":
            return (REM_NF_ITEMS[farer],)
        if mode == "global":
            return (REM_GLOBAL_ITEM,)
        return ()

    def _rem_rule(self, farer: str, code: int, playable):
        """Logic for a Remembrance step / fight (0.0.90): its unlock item(s) plus the journal's own story gates
        (remembrance_gates: another Nightfarer's native unlock, e.g. Wylder chapter 1 waits for Duchess; N distinct
        Nightlords defeated, e.g. 113 = the 4th). None = can never open in this seed (gate Nightfarer not playable
        or fewer Nightlords than needed): the location is left out."""
        need = self._rem_needs(farer, code)
        gate_items, lords = gate_for(farer, code)
        if any(g not in playable for g in gate_items) or lords > len(self._nightlords()):
            return None
        req = (farer, *need, *gate_items)
        nls = self._nightlords()
        if not lords:
            return lambda s, r=req: s.has_all(r, self.player)
        return lambda s, r=req, n=lords: s.has_all(r, self.player) and \
            sum(1 for nl in nls if self._can_reach_expedition(s, nl)) >= n

    def _rem_items(self) -> List[str]:
        playable = {f.name for f in self._farers()}
        mode = self._rem_mode()
        if mode == "per_chapter":
            return [n for (h, _no), n in CHAPTER_ITEMS.items() if NIGHTFARERS[h - 1].name in playable]
        if mode == "per_nightfarer":
            return [REM_NF_ITEMS[f] for f in REM_NF_ITEMS if f in playable]
        if mode == "global":
            return [REM_GLOBAL_ITEM]
        return []

    def _set_piece_progression(self) -> bool:
        """Set-piece checks may hold progression only when the player can conjure the Shifting Earth they need."""
        return bool(self.options.set_piece_checks.value and self.options.set_piece_progression
                    and self.options.shifting_earth_sigils.value > 0)

    def _set_piece_earths(self) -> Set[str]:
        if not self._set_piece_progression():
            return set()
        chosen = self.options.set_piece_checks.value
        return {f"Shifting Earth: {se}" for _n, (se, key) in ALL_SET_PIECES.items() if key in chosen
                and (se != GREAT_HOLLOW[0] or self._dlc_map()) and self._set_piece_prog_for(se)}

    def _set_piece_prog_for(self, se: str) -> bool:
        """conjuring the Great Hollow costs 2 Sovereign Sigils at the Collector Signboard (the others
        1), so it can hold progression only when one Shifting Earth item gives at least 2."""
        if se == GREAT_HOLLOW[0] and not self._hollow_ordinary():
            return False  # a randomly rolled Deep of Night map cannot guarantee progression
        need = 2 if se == GREAT_HOLLOW[0] else 1
        return self._set_piece_progression() and self.options.shifting_earth_sigils.value >= need

    def _dlc_map(self) -> bool:
        return bool(self.options.forsaken_hollows and self.options.dlc_map_content)

    def _hollow_ordinary(self) -> bool:
        return self._dlc_map() and bool(self.options.dlc_nightlords) and not self._don_only()

    def _hollow_in_pool(self) -> bool:
        return self._dlc_map() and (self._hollow_ordinary() or bool(self.options.deep_of_night))

    def _can_reach_hollow(self, state, required=False) -> bool:
        # The ordinary selector accepts Balancers and Dreglord. Deep can roll Hollow independently.
        if self._hollow_ordinary() and any(self._can_reach_expedition(state, nl)
                                           for nl in self._nightlords() if nl.dlc):
            if not required or state.has("Shifting Earth: Great Hollow", self.player):
                return True
        return (not required and self._dlc_map() and bool(self.options.deep_of_night)
                and state.has("Deep of Night", self.player))

    @staticmethod
    def _dlc_only(flags) -> bool:
        """True if every flag belongs to a tile that only appears in DLC layouts."""
        tiles = [FLAG_TILE.get(f) for f in flags]
        return bool(tiles) and all(t is not None and t in DLC_TILES for t in tiles)

    def _goal_expeditions(self) -> List[str]:
        """Expeditions whose Nightlord the goal needs (boss_count: any of them can count, so all)."""
        base7 = ["Tricephalos", "Gaping Jaw", "Sentient Pest", "Augur", "Equilibrious Beast", "Darkdrift Knight",
                 "Fissure in the Fog"]
        goal = self.options.goal.value
        names = {Goal.option_heolstor: ["Night Aspect"], Goal.option_all_base_nightlords: base7,
                 Goal.option_all_base_and_heolstor: base7 + ["Night Aspect"],
                 Goal.option_all_everdark_and_heolstor: base7 + ["Night Aspect"]}.get(goal)
        included = [nl.expedition for nl in self._nightlords()]
        return included if names is None else [n for n in names if n in included]

    def _progression_count(self) -> int:
        n = 0 if self._don_only() else sum(1 for nl in self._nightlords() if nl.expedition != self.start_expedition)
        if self.options.nightfarer_items:
            n += sum(1 for nf in self._farers() if nf.name != self.starting_farer)
        if self.options.everdark_checks and self.options.everdark_unlocks == EverdarkUnlocks.option_separate_items \
                and not self._don_only():
            n += sum(1 for nl in self._nightlords() if nl.everdark_flag)
        n += len(self._rem_items())
        n += self._bazaar_stock_count()
        if self.options.level_unlocks:  # prototype items: keep enough locations for them too
            n += MAX_LEVEL - 1
        if self.options.deep_of_night == DeepOfNight.option_mixed:
            n += 1
        if self.options.deep_of_night and                 self.options.deep_of_night_depth_model == DeepOfNightDepthModel.option_progressive_items:
            start, limit = self._depths()
            n += limit - start
        return n

    def _don_only(self) -> bool:
        return self.options.deep_of_night == DeepOfNight.option_only

    def _don_checklist_names(self) -> List[str]:
        """Checklist entries in this slot (only mode). Deep of Night rolls the DLC Nightlords whenever the game owns
        the DLC, so they're in with forsaken_hollows even if dlc_nightlords is off."""
        mode = self.options.deep_of_night_checklist.value
        if not self._don_only() or not mode:
            return []
        dlc = bool(self.options.forsaken_hollows)
        return [n for n, (nl, ev) in DON_CHECKLIST_LOCS.items() if (dlc or not nl.dlc) and (mode == 2 or not ev)]

    def _don_goal_depth(self) -> int:
        start, limit = self._depths()
        target = min(self.options.deep_of_night_goal_depth.value, limit)
        if self.options.deep_of_night_depth_model == DeepOfNightDepthModel.option_fixed:
            target = start  # every run is the start depth
        return target

    def _can_reach_expedition(self, state, nl) -> bool:
        if self._don_only():
            return True  # every Deep of Night run is an expedition; the game picks the Nightlord
        # The starting expedition is precollected as an item, except vanilla Tricephalos which is simply open.
        return (nl.expedition == FREE_EXPEDITION and self.start_expedition == FREE_EXPEDITION) or \
            state.has(expedition_item(nl), self.player)

    # ------------------------------------------------------------ generation steps
    def generate_early(self) -> None:
        if self.options.coop_mode:
            if self.options.death_link:
                raise OptionError(f"{self.player_name}: coop_mode: shared_slot needs death_link off (co-op rule).")
            for name, prof in dict(self.options.party_profiles.value).items():
                # default, seat1 ... seat6, or a lowercase profile name a player picks locally (not seat-like, so a
                # typo such as seat7 / Seat1 / seat1x is an error instead of a profile nobody uses: R2 note)
                seat_ok = name in {f"seat{n}" for n in range(1, 7)}
                named_ok = (name.isidentifier() and name == name.lower() and not name.startswith("seat")
                            and name != "default")
                if not (name == "default" or seat_ok or named_ok):
                    raise OptionError(f"{self.player_name}: party_profiles key {name!r} must be default, seat1 to "
                                      "seat6, or a lowercase profile name.")
                if not isinstance(prof, dict) or not set(prof) <= COOP_PROFILE_KEYS:
                    raise OptionError(f"{self.player_name}: party_profiles {name!r} may only set {sorted(COOP_PROFILE_KEYS)}.")
        if self.options.deep_of_night:
            o = self.options
            start, limit = self._depths()
            if o.deep_of_night_start_depth.value > limit:
                logging.getLogger(__name__).warning(
                    f"{self.player_name}: Deep of Night Starting Depth {o.deep_of_night_start_depth.value} is deeper "
                    f"than Deepest Depth {limit}; starting at Depth {limit}.")
            if o.level_unlocks and limit >= 4 and o.level_unlock_mercy.value < 5:
                logging.getLogger(__name__).warning(
                    f"{self.player_name}: Deep of Night up to Depth {limit} with Level "
                    f"Unlocks and mercy {o.level_unlock_mercy.value} will be very hard.")
            if self._don_only():
                log = logging.getLogger(__name__)
                if o.deep_of_night_goal == o.deep_of_night_goal.option_nightlords and not o.deep_of_night_checklist:
                    o.deep_of_night_checklist.value = o.deep_of_night_checklist.option_nightlords
                if o.starting_expedition.current_key != "tricephalos":
                    log.warning(f"{self.player_name}: deep_of_night: only has no normal expeditions; "
                                "starting_expedition is ignored.")
                if self._don_depth_goal():
                    target = o.deep_of_night_goal_depth.value
                    if o.deep_of_night_depth_model == DeepOfNightDepthModel.option_fixed:
                        if target > start:
                            raise OptionError(
                                f"{self.player_name}: Deep of Night Goal is Win at a depth with Target Depth {target}, "
                                f"but How Depth Changes is Fixed depth, so every run is Depth {start}. Either set "
                                f"Starting Depth and Deepest Depth to {target} or deeper, or change How Depth Changes "
                                "to Progressive Depth items or AP rating.")
                    elif target > o.deep_of_night_depth_limit.value:
                        log.info(f"{self.player_name}: Deepest Depth raised from "
                                 f"{o.deep_of_night_depth_limit.value} to {target} to match Target Depth.")
                if not o.forsaken_hollows:
                    log.warning(f"{self.player_name}: Deep of Night also rolls DLC Nightlords and maps when the game "
                                "owns Forsaken Hollows. Those runs count as wins, but this slot has no DLC checks "
                                "(turn on forsaken_hollows if you own the DLC).")
        key = self.options.starting_nightfarer.current_key
        playable = [f.name for f in self._farers()]
        legacy_gate = self.options.ability_locks.current_key
        requested = {"skill": self.options.skill_unlocks.current_key,
                     "ultimate": self.options.ultimate_unlocks.current_key,
                     "passive": self.options.passive_unlocks.current_key}
        self.ability_gates = {part: legacy_gate if mode == "inherit" else mode for part, mode in requested.items()}
        parts = self.options.hero_builder_parts.value if self.options.hero_builder else set()
        if self.ability_gates["passive"] != "off" and "passive" not in parts:
            raise OptionError(f"{self.player_name}: passive_unlocks requires hero_builder and its passive category.")
        if key == "random_any":
            self.starting_farer = self.random.choice(playable)
        elif key == "random_base" or key.capitalize() not in playable:  # e.g. Scholar without the DLC
            self.starting_farer = self.random.choice(BASE_STARTERS)
        else:
            self.starting_farer = key.capitalize()
        if self.options.hero_builder:
            if not parts:
                raise OptionError(f"{self.player_name}: enable at least one hero_builder_parts category or turn off hero_builder.")
            access = self.options.hero_builder_access.current_key
            gates = self.ability_gates.copy()
            if access == "legacy":
                # Earlier seeds ceded controlled abilities to component receipts.
                for part in parts:
                    if requested.get(part) == "inherit":
                        gates[part] = "off"
            modern = (access != "legacy" or self.options.allow_locked_hero_abilities
                      or self.options.hero_rebuild_cost.current_key == "token"
                      or requested != {"skill": "inherit", "ultimate": "inherit", "passive": "off"})
            self.hero_builder_config = herobuilder.slot_config(
                self.starting_farer, playable, parts, access=access if modern else None,
                ability_gates=gates, allow_locked_hero_abilities=bool(self.options.allow_locked_hero_abilities),
                skill_exempt=set(self.options.skill_lock_exempt.value).intersection(playable))
            self.hero_component_pool = tuple(herobuilder.pool_items(self.hero_builder_config))
            logging.getLogger(__name__).warning(
                "%s: experimental Hero Builder seed. Blank abilities and donor actions require compatible "
                "in-game support; mixed combinations are pending live verification.", self.player_name)
        if self.hero_builder_config and self.options.hero_rebuild_cost.current_key == "token":
            self.hero_builder_config["rebuild_cost"] = "token"
            source = self.options.hero_rebuild_token_source.current_key
            if source in ("bazaar", "both"):
                self.hero_token_stock = self.options.hero_rebuild_bazaar_stock.value
            if source in ("ap_items", "both"):
                self.hero_component_pool += (HERO_REBUILD_TOKEN,) * self.options.hero_rebuild_token_count.value
        self.multiworld.push_precollected(self.create_item(self.starting_farer))
        # Starting expedition (experimental): any other than Tricephalos is precollected, and Tricephalos becomes
        # an item the client locks until received. Heolstor (Night Aspect) is never a starting expedition.
        se = "tricephalos" if self._don_only() else self.options.starting_expedition.current_key
        lords = [nl.expedition for nl in self._nightlords() if nl.expedition != "Night Aspect"]
        base = [nl.expedition for nl in self._nightlords() if not nl.dlc and nl.expedition != "Night Aspect"]
        named = {nl.expedition.lower().replace(" ", "_"): nl.expedition for nl in self._nightlords()}
        if se == "random_base":
            self.start_expedition = self.random.choice(base)
        elif se == "random_any":
            self.start_expedition = self.random.choice(lords)
        elif se in named:
            self.start_expedition = named[se]
        else:  # tricephalos, or a DLC expedition without the DLC options: vanilla
            self.start_expedition = FREE_EXPEDITION
        if self.start_expedition != FREE_EXPEDITION:
            self.multiworld.push_precollected(self.create_item(f"Expedition: {self.start_expedition}"))
        # Starting weapons (experimental): one per Nightfarer for the whole seed.
        self.starting_weapons = {}
        sw = self.options.starting_weapon.current_key
        if sw != "vanilla":
            for hero, (vanilla_id, _rows) in STARTING_KITS.items():
                wtype = WEAPON_TYPES.get(vanilla_id)
                pool = sorted(w for w, (_n, t, _r) in WEAPON_POOL.items() if sw == "any" or t == wtype)
                if pool:
                    self.starting_weapons[hero] = self.random.choice(pool)
        # Pinned layouts (0.0.34): one random 32-bit expedition seed per slot, fed to thefifthmatt's
        # NightreignRandomizerHelper by the client. The game derives each Nightlord's pattern from it. (The earlier
        # param-rewrite pins, `pinned_patterns`, were proven ineffective live and are no longer generated.)
        self.pinned_patterns = {}
        self.expedition_seed = self.random.getrandbits(32) or 1 if self.options.pinned_layouts else 0
        # Nightlord-locked expedition checks per expedition. check_budget (A): split budget_nightlord_checks evenly
        # over the goal's Nightlords (remainder to random ones, max 20 each); other Nightlords get the non-goal count.
        if self.options.check_budget:
            goal_exps = self._goal_expeditions()
            total = self.options.budget_nightlord_checks.value
            self.exp_pool_counts = {nl.expedition: self.options.budget_non_goal_nightlord_checks.value
                                    for nl in self._nightlords()}
            if goal_exps:
                each, extra = divmod(total, len(goal_exps))
                lucky = set(self.random.sample(goal_exps, extra))
                for e in goal_exps:
                    self.exp_pool_counts[e] = min(20, each + (1 if e in lucky else 0))
        else:
            self.exp_pool_counts = {nl.expedition: self.options.expedition_checks.value for nl in self._nightlords()}
        self.global_pool_count = 0
        if self.options.expedition_check_scope == "global":
            self.global_pool_count = (self.options.budget_nightlord_checks.value if self.options.check_budget
                                      else sum(self.exp_pool_counts.values()))
            self.exp_pool_counts = {}
        if self.options.goal == Goal.option_all_everdark_and_heolstor and not self.options.everdark_checks \
                and not self._don_only():
            self.options.everdark_checks.value = 1
        if self._don_only() and self.exp_pool_counts:
            # No Nightlord can be chosen: per-Nightlord expedition checks become "any expedition" ones.
            self.global_pool_count = min(200, self.global_pool_count + sum(self.exp_pool_counts.values()))
            self.exp_pool_counts = {}

    def create_regions(self) -> None:
        menu = Region("Menu", self.player, self.multiworld)
        roundtable = Region("Roundtable Hold", self.player, self.multiworld)
        menu.connect(roundtable)
        self.multiworld.regions += [menu, roundtable]

        def add(name: str, rule) -> None:
            loc = NightreignLocation(self.player, name, LOCATION_TABLE[name], roundtable)
            loc.access_rule = rule
            roundtable.locations.append(loc)

        for name in self._don_checklist_names():
            add(name, lambda s: True)  # any Deep of Night run may roll it (Deep of Night is precollected)
        for nl in ([] if self._don_only() else self._nightlords()):
            add(nightlord_loc(nl), lambda s, nl=nl: self._can_reach_expedition(s, nl))
            if self.options.nightfarers_per_nightlord and not nl.dlc:
                farers = self._farers()
                count = min(self.options.nightfarers_per_nightlord.value, len(farers))
                for nf in self.random.sample(farers, count):
                    add(f"Defeat {nl.boss} as {nf.name}",
                        lambda s, nl=nl, nf=nf: self._can_reach_expedition(s, nl) and s.has(nf.name, self.player))
            if self.options.everdark_checks and nl.everdark_flag:
                if self.options.everdark_unlocks == EverdarkUnlocks.option_separate_items:
                    add(everdark_loc(nl), lambda s, nl=nl: s.has(everdark_item(nl), self.player))
                else:  # follow_base: opens with the base expedition (then vanilla: beat the base Nightlord)
                    add(everdark_loc(nl), lambda s, nl=nl: self._can_reach_expedition(s, nl))
        # Layout-dependent checks (filler only: not every boss/Evergaol spawns in every layout). Content that
        # only exists on DLC layouts needs forsaken_hollows + dlc_map_content.
        for enabled, table in ((self.options.field_boss_checks, FIELD_BOSS_LOCS),
                               (self.options.night_boss_checks, NIGHT_BOSS_LOCS),
                               (self.options.evergaol_boss_checks, EVERGAOL_LOCS)):
            if not enabled:
                continue
            for name, flags in table.items():
                if self._dlc_only(flags) and not self._dlc_map():
                    continue
                add(name, lambda s: True)
                roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        if self.options.event_checks:
            chosen = set(self.options.event_check_list.value)
            names = [n for n in EVENT_LOCS if n.split(": ", 1)[1] in chosen]
            if "Event: Curse of the Demon" in names and self.options.libra_checks.value:
                names.remove("Event: Curse of the Demon")
                names += list(LIBRA_LOCS) if self.options.libra_checks == 2 else ["Event: Curse of the Demon (defeat Libra)"]
            for name in names:
                if name in EVENT_DLC and not self.options.forsaken_hollows:
                    continue  # DLC events also happen on Limveld, but only if you own the DLC
                add(name, lambda s: True)
                # Events roll randomly per expedition (and per Nightlord): filler only.
                roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        # night_boss_flask_role (0.0.88): check (flask kept) or replaced (no flask charge, per-seed package)
        self.night_flask_roles = {}
        fmode = self.options.night_boss_flask_role.value
        if fmode:
            for name, (site, _flag) in NIGHT_FLASK_LOCS.items():
                add(name, lambda s: True)  # every expedition has a Day 1 and a Day 2 night boss
                rep = fmode == 2 or fmode == 3 and self.random.random() < 0.5
                self.night_flask_roles[site] = "replaced" if rep else "check"
        # set_piece_roles (0.0.86): replaced / check per powered set piece, fixed for the seed
        self.set_piece_roles = {}
        chosen = [SET_PIECE_SITES[k] for k in sorted(self.options.set_piece_checks.value) if k in SET_PIECE_SITES
                  and (k != "Great Hollow Crystal Favor" or self._hollow_in_pool())]
        mode = self.options.set_piece_roles.value
        n_rep = len(chosen) if mode == 1 else round(len(chosen) * self.options.set_piece_replaced_percent.value / 100) \
            if mode == 2 else 0
        replaced = set(self.random.sample(chosen, n_rep)) if 0 < n_rep < len(chosen) else set(chosen) if n_rep else set()
        self.set_piece_roles = {site: ("replaced" if site in replaced else "check") for site in chosen}
        for name, (se, key) in ALL_SET_PIECES.items():
            if key not in self.options.set_piece_checks.value:
                continue
            if se == GREAT_HOLLOW[0]:
                if not self._hollow_in_pool():
                    continue
                required = self._set_piece_prog_for(se)
                add(name, lambda s, required=required: self._can_reach_hollow(s, required))
                if not required:
                    roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
            elif self._set_piece_prog_for(se):
                add(name, lambda s, se=se: s.has(f"Shifting Earth: {se}", self.player))
            else:  # filler-only: no logic rule (the Shifting Earth item stays "useful"; review)
                add(name, lambda s: True)
                roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        counts = {"field": self.options.field_boss_count_checks.value,
                  "night": self.options.night_boss_count_checks.value,
                  "evergaol": self.options.evergaol_count_checks.value,
                  "flask": self.options.flask_count_checks.value,
                  "rise": self.options.rise_count_checks.value,
                  "castle_basement": self.options.castle_basement_checks.value,
                  "castle_rooftop": self.options.castle_rooftop_checks.value,
                  "condemned": self.options.condemned_count_checks.value}
        counts.update(dict.fromkeys(POI_MILESTONES, 0))
        thresholds = {key: set(self.options.milestone_thresholds.value.get(key, range(1, limit + 1)))
                      for key, limit in counts.items()}
        self.active_tier_tracks = set(self.options.milestone_thresholds.value)
        if self.options.second_tier_milestones:
            for key in ("field", "night", "evergaol", "flask", "rise", "condemned"):
                if counts[key] and key not in self.active_tier_tracks:
                    if key == "condemned":
                        thresholds[key] = {counts[key]}
                    thresholds[key].add(2 * counts[key])
                    self.active_tier_tracks.add(key)
        for name, (key, n) in COUNT_LOCS.items():
            if key == "kills":
                if n <= self.options.enemies_felled_checks.value:
                    add(name, lambda s: True)
                continue
            if key.startswith("don_"):
                rule = self._deep_night_rule(key, n)
                if rule:
                    add(name, rule)
                continue
            if key == "level":
                if self.options.level_checks and 2 <= n <= MAX_LEVEL:
                    if self.options.level_unlocks:
                        add(name, lambda s, need=n - 1: s.has(LEVEL_UNLOCK_ITEM, self.player, need))
                    else:
                        add(name, lambda s: True)
                continue
            if n in thresholds[key]:
                add(name, lambda s: True)
                if key == "condemned" or key in POI_MILESTONES:  # availability depends on the rolled layout
                    roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        for n in range(1, self.global_pool_count + 1):
            add(f"Expedition Check {n:03d}", lambda s: any(self._can_reach_expedition(s, nl) for nl in self._nightlords()))
        if any(self.exp_pool_counts.values()):
            for nl in self._nightlords():
                for n in range(1, self.exp_pool_counts.get(nl.expedition, 0) + 1):
                    # Reachable by playing that expedition: every run places open checks on its own map.
                    add(f"{nl.expedition} Expedition: Check {n:02d}", lambda s, nl=nl: self._can_reach_expedition(s, nl))
        if self.options.garb_unlocks == "purchase_checks":
            playable = {f.name for f in self._farers()}
            for goods, hero, _, _, _ in GARBS:
                if hero in playable:
                    add(GARB_PURCHASES[goods], lambda s: True)
                    # Native wardrobe access and listing prerequisites vary, including post-game unlocks.
                    roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        if self.options.merchant_checks:
            for name, block in MERCHANT_LOCS.items():
                if block == 1000 and self.options.merchant_checks.value < 2:
                    continue  # field merchants: only with merchant_checks: all
                add(name, lambda s: True)
                if block == 1000:  # field merchants aren't on every map: filler only
                    roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        shared = self._shared_merchant_config()
        for name, flag in SHARED_MERCHANT_LOCS.items():
            if flag in shared.get("flags", ()):
                add(name, lambda s: True)
                if shared["shops"] == ["wandering"]:
                    roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        for name, (shop, k) in SHOP_AP_LOCS.items():
            if k < self._shop_ap_count(shop):
                need = self._bazaar_stock_needed(k) if shop == "bazaar" else 0
                # bazaar_stock_listings: a hidden listing opens with the need-th Small Jar Bazaar Stock copy
                add(name, (lambda s, n=need: s.has(BAZAAR_STOCK_ITEM, self.player, n)) if need else (lambda s: True))
                if shop == "bazaar" and k < self.hero_token_stock:
                    roundtable.locations[-1].place_locked_item(self.create_item(HERO_REBUILD_TOKEN))
                if shop in SHOP_FILLER_ONLY:
                    roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        for name, k in ORB_AP_LOCS.items():
            if k < self.options.orb_ap_items.value:
                add(name, lambda s: True)
                if not self.options.orb_ap_progression:
                    roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        pickup_counts = pickups.configured_counts(self.options)
        for group, count in pickup_counts.items():
            for index in range(count):
                add(pickups.location_name(group, index), lambda s: True)
                roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        if self.options.scarab_check and "scarab" not in pickup_counts:
            add(SCARAB_LOC, lambda s: True)
            roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED  # scarabs aren't guaranteed
        self.church_roles = {}
        if self.options.church_checks:
            dlc_sites = DLC_CHURCH_SITES | HOLLOW_CHURCH_SITES.keys()
            sites = [n for n in CHURCH_LOCS if self._dlc_map() or n.split(": ", 1)[1] not in dlc_sites]
            if not self._hollow_in_pool():
                sites = [n for n in sites if n.split(": ", 1)[1] not in HOLLOW_CHURCH_SITES]
            # church_check_percent / church_flask_reward (0.0.76, user design 2026-11-23): each site gets a fixed
            # role for the whole seed: normal (no check), "check" (AP item + flask) or "replaced" (AP item, no flask)
            k = round(len(sites) * self.options.church_check_percent.value / 100)
            picked = sorted(self.random.sample(sites, k)) if k < len(sites) else sites
            mode = self.options.church_flask_reward.value
            n_rep = len(picked) if mode == 1 else round(len(picked) * self.options.church_replaced_percent.value / 100)                 if mode == 2 else 0
            replaced = set(self.random.sample(picked, n_rep)) if n_rep < len(picked) else set(picked)
            for name in picked:
                add(name, self._can_reach_hollow if name.split(": ", 1)[1] in HOLLOW_CHURCH_SITES else lambda s: True)
                # A site has a church in only some layouts: never put progression here.
                roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
                self.church_roles[name] = "replaced" if name in replaced else "check"
        if self.options.remembrance_checks:
            playable = {f.name for f in self._farers()}
            for farer, steps in REMEMBRANCE_STEPS.items():
                if farer not in playable:
                    continue  # e.g. DLC Nightfarers turned off
                for i, step in enumerate(steps, 1):
                    rule = self._rem_rule(farer, step[1], playable)
                    if rule is not None:
                        add(remembrance_loc(farer, i, step[3]), rule)
            if self.options.remembrance_fight_checks:
                for name, (farer, code) in REM_FIGHT_LOCS.items():
                    rule = self._rem_rule(farer, code, playable) if farer in playable else None
                    if rule is not None:
                        add(name, rule)
            # Scholar / Undertaker: steps run in order; after a DLC-target step the rest need a DLC expedition.
            dlc_lords = {nl.expedition for nl in self._nightlords() if nl.dlc}
            for name, (farer, gate) in REMEMBRANCE_DLC_GATES.items():
                if farer not in playable:
                    continue
                if gate == "dreglord" and "Dreglord" not in dlc_lords or gate == "dlc" and not dlc_lords:
                    continue  # needs a DLC expedition that isn't in this seed
                need = [] if gate is None or self._don_only() else ["Expedition: Dreglord"] if gate == "dreglord" \
                    else [f"Expedition: {e}" for e in sorted(dlc_lords)]
                code = next(st[1] for i, st in enumerate(REMEMBRANCE_DLC[farer], 1)
                            if remembrance_loc(farer, i, st[3]) == name)
                chap = self._rem_needs(farer, code)
                add(name, lambda s, f=farer, n=tuple(need), c=chap: s.has(f, self.player)
                    and (not n or s.has_any(n, self.player)) and s.has_all(c, self.player))
                # Not verified in-game yet (and some steps look like alternative branches): filler only for now.
                roundtable.locations[-1].progress_type = LocationProgressType.EXCLUDED
        if self.options.check_budget:
            self._trim_to_budget(roundtable)

    def _expand_armory_checks(self, extra: int) -> None:
        region = self.multiworld.get_region("Roundtable Hold", self.player)

        def add(name, access):
            location = NightreignLocation(self.player, name, LOCATION_TABLE[name], region)
            location.access_rule = access
            region.locations.append(location)

        if self.exp_pool_counts:
            lords = self._nightlords()
            for i in range(extra):
                nl = lords[i % len(lords)]
                self.exp_pool_counts[nl.expedition] += 1
                n = self.exp_pool_counts[nl.expedition]
                add(f"{nl.expedition} Expedition: Check {n:02d}", lambda s, nl=nl: self._can_reach_expedition(s, nl))
        else:
            for n in range(self.global_pool_count + 1, self.global_pool_count + extra + 1):
                add(f"Expedition Check {n:03d}", lambda s: any(self._can_reach_expedition(s, nl) for nl in self._nightlords()))
            self.global_pool_count += extra

    def _select_armory_rewards(self) -> list:
        o = self.options
        weapons = filtered_weapons(o.armory_weapon_rarity.value, families=o.armory_families.value,
                                   groups=o.armory_groups.value,
                                   rarities=[RARITIES.index(r) for r in o.armory_rarities.value])
        picks = []
        for kind, names, count in (("weapon", weapons, o.armory_weapons.value),
                                   ("goods", armory_kind_entries("goods"), o.armory_items.value),
                                   ("talisman", armory_kind_entries("talisman"), o.armory_talismans.value)):
            if kind in o.armory_kinds.value:
                names = eligible_rarities(names, o.armory_category_rarities.value)
                picks.extend(self.random.sample(names, min(count, len(names)))
                             if o.armory_pool_mode == "counts" else names)
        start = set(self.random.sample(picks, min(o.armory_starting_unlocks.value, len(picks))))
        for name in sorted(start):
            self.multiworld.push_precollected(self.create_item(name))
        remaining = [name for name in picks if name not in start]
        if o.armory_bundles:
            self.armory_bundles = theme_bundles(remaining)
            armory_rewards = list(self.armory_bundles)
        else:
            armory_rewards = remaining
        return armory_rewards

    def _don_depth_goal(self) -> bool:
        return self._don_only() and self.options.deep_of_night_goal == self.options.deep_of_night_goal.option_depth

    def _depths(self) -> tuple:
        """(start, limit) of the Deep of Night depth range; start is clamped to the limit. Deep of Night only with a
        depth goal and a model that can climb (Progressive Depth items, AP rating) raises the limit to the target
        depth. Item counts, rules, reward locations and slot data all read this one range."""
        o = self.options
        limit = o.deep_of_night_depth_limit.value
        if self._don_depth_goal() and o.deep_of_night_depth_model != DeepOfNightDepthModel.option_fixed:
            limit = max(limit, o.deep_of_night_goal_depth.value)
        return min(o.deep_of_night_start_depth.value, limit), limit

    def _deep_night_rule(self, key: str, n: int):
        """Logic rule for a Deep of Night location, or None when the location doesn't exist on this slot."""
        mode = self.options.deep_of_night.value
        if mode == DeepOfNight.option_off:
            return None
        types = self.options.deep_of_night_check_types.value
        model = self.options.deep_of_night_depth_model.value
        start, limit = self._depths()
        need_access = mode == DeepOfNight.option_mixed

        def access(s) -> bool:
            return not need_access or s.has("Deep of Night", self.player)
        if key == "don_wins":
            if "wins" not in types or n > self.options.deep_of_night_win_checks.value:
                return None
            return access
        if key == "don_depth_won":
            if "depth_wins" not in types or not start <= n <= limit:
                return None
            if model == DeepOfNightDepthModel.option_fixed and n != start:
                return None
            if model == DeepOfNightDepthModel.option_progressive_items and n > start:
                return lambda s, k=n - start: access(s) and s.has(DEPTH_ITEM, self.player, k)
            return access
        if key == "don_depth":
            # Only the rating model makes reaching a depth an achievement (progressive: an item; fixed: never).
            if "reach_depth" not in types or model != DeepOfNightDepthModel.option_ap_rating or not start < n <= limit:
                return None
            return access
        return None

    def _count_target(self, name: str) -> list:
        key, n = COUNT_LOCS[name]
        return [key, n * self.options.enemies_felled_step.value if key == "kills" else n]

    def _deep_night_slot(self) -> dict:
        start, limit = self._depths()
        return {"mode": self.options.deep_of_night.current_key,
                "depth_model": self.options.deep_of_night_depth_model.current_key,
                "start_depth": start, "depth_limit": limit,
                "depth_floor": bool(self.options.deep_of_night_depth_floor),
                "loss_penalty": self.options.deep_of_night_loss_penalty.current_key,
                "depth_item": ITEM_TABLE[DEPTH_ITEM], "access_item": ITEM_TABLE["Deep of Night"],
                "ratings": list(DEPTH_RATINGS),
                **(self._deep_night_goal_slot() if self._don_only() else {})}

    def _deep_night_goal_slot(self) -> dict:
        """only mode: the goal the client judges, and the checklist (location id -> what completes it)."""
        names = set(self._don_checklist_names()) & {l.name for l in self.multiworld.get_locations(self.player)}
        checklist = {}
        for name in sorted(names):
            nl, ev = DON_CHECKLIST_LOCS[name]
            checklist[str(LOCATION_TABLE[name])] = {
                "name": name, "flags": [nl.everdark_flag if ev else nl.defeat_flag],
                # /stats "target" (once the DLL reports it): a boss / expedition name or a NightBossMenuParam row
                "names": [f"Everdark {nl.boss}", f"Everdark {nl.expedition}"] if ev else [nl.boss, nl.expedition],
                "rows": [nl.everdark_row] if ev else [nl.menu_row]}
        return {"goal": self.options.deep_of_night_goal.current_key,
                "goal_wins": self.options.deep_of_night_goal_wins.value, "goal_depth": self._don_goal_depth(),
                "checklist": checklist}

    def _trim_to_budget(self, region: Region) -> None:
        """check_budget (B): drop random "any expedition" checks until the slot has check_budget checks. Kept:
        Nightlord / Everdark defeats, expedition checks and AP shop slots. Remembrances are outside the budget (kept, not counted)
        unless budget_include_remembrances, then they count and can be trimmed.
        Milestones go from the top: picking one removes the highest count of that kind. Never trims below the
        number of unlock items the pool needs."""
        keep = (set(self._boss_locations()) | set(EXP_POOL_LOCS) | set(SHOP_AP_LOCS) | set(SHARED_MERCHANT_LOCS)  # shop slots: an exact count you set
                | set(ORB_AP_LOCS) | set(ALL_SET_PIECES)  # set pieces: picked one by one
                | set(NIGHT_FLASK_LOCS)  # a seed-fixed reward role
                | set(NIGHTFARER_WINS)  # exact number of assigned Nightfarers per boss
                | set(DON_CHECKLIST_LOCS)  # Deep of Night checklist: picked as a whole
                | {n for n, (k, _n) in COUNT_LOCS.items() if k.startswith(("castle_", "don_"))}  # exact counts
                | (set(self.church_roles) if self.options.church_check_percent.value < 100 else set())
                | PICKUP_NAMES | {"Defeat a Scale-Bearing Merchant"})  # deliberate, individually enabled checks
        include_rem = bool(self.options.budget_include_remembrances)
        outside = [loc for loc in region.locations if not include_rem and " Remembrance " in loc.name]
        cands = [loc for loc in region.locations if loc.name not in keep and loc not in outside]
        reserved = self._progression_count() + len(self.hero_component_pool)
        target = max(self.options.check_budget.value, reserved + self.hero_token_stock + 1 - len(outside))
        remove = min(len(region.locations) - len(outside) - target, len(cands))
        if self.hero_component_pool:
            open_slots = sum(self._hero_item_slot(loc) for loc in region.locations)
        for _ in range(max(0, remove)):
            if self.hero_component_pool and open_slots <= reserved:
                cands = [c for c in cands if not self._hero_item_slot(c)]
                if not cands:
                    break
            pick = self.random.choice(cands)
            if pick.name in COUNT_LOCS:  # take the highest remaining milestone of that kind instead
                kind = COUNT_LOCS[pick.name][0]
                pick = max((c for c in cands if COUNT_LOCS.get(c.name, ("", 0))[0] == kind),
                           key=lambda c: COUNT_LOCS[c.name][1])
            cands.remove(pick)
            region.locations.remove(pick)
            if self.hero_component_pool and self._hero_item_slot(pick):
                open_slots -= 1

    def _hero_item_slot(self, loc):
        return (loc.item is None and loc.progress_type != LocationProgressType.EXCLUDED
                and loc.name not in self.options.exclude_locations.value)

    def create_items(self) -> None:
        progression: List[Item] = []
        for nl in ([] if self._don_only() else self._nightlords()):
            if nl.expedition == self.start_expedition:
                continue  # open from the start (Tricephalos vanilla, or precollected)
            progression.append(self.create_item(expedition_item(nl)))
        for nf in self._farers():
            if nf.name != self.starting_farer:
                if self.options.nightfarer_items:
                    progression.append(self.create_item(nf.name))
                else:  # nightfarer_items off: everyone unlocked from the start
                    self.multiworld.push_precollected(self.create_item(nf.name))
        if self.options.everdark_checks and self.options.everdark_unlocks == EverdarkUnlocks.option_separate_items \
                and not self._don_only():
            for nl in self._nightlords():
                if nl.everdark_flag:
                    progression.append(self.create_item(everdark_item(nl)))
        progression += [self.create_item(n) for n in self._rem_items()]
        progression += [self.create_item(BAZAAR_STOCK_ITEM) for _ in range(self._bazaar_stock_count())]
        don_mode = self.options.deep_of_night.value
        if don_mode != DeepOfNight.option_off and                 self.options.deep_of_night_depth_model == DeepOfNightDepthModel.option_progressive_items:
            start, limit = self._depths()
            progression += [self.create_item(DEPTH_ITEM) for _ in range(limit - start)]
        if self.options.level_unlocks:
            unlocks = [self.create_item(LEVEL_UNLOCK_ITEM) for _ in range(MAX_LEVEL - 1)]
            mercy = min(self.options.level_unlock_mercy.value, len(unlocks))
            if self.options.level_unlock_mercy_placement == self.options.level_unlock_mercy_placement.option_start:
                for item in unlocks[:mercy]:
                    self.multiworld.push_precollected(item)
                unlocks = unlocks[mercy:]
            elif mercy:
                # Sphere 1 of this slot = the starting expedition (and anything open from the start).
                self.multiworld.local_early_items[self.player][LEVEL_UNLOCK_ITEM] = mercy
            progression += unlocks
        useful =[self.create_item(f"Shifting Earth: {se}") for se, _ in SHIFTING_EARTH]
        if self._dlc_map():
            useful.append(self.create_item(f"Shifting Earth: {GREAT_HOLLOW[0]}"))
        controlled = self.hero_builder_config["parts"] if self.hero_builder_config else ()
        native_abilities = []
        for nf in self._farers():
            for part in ("skill", "ultimate"):
                if part in controlled:
                    continue
                mode = self.ability_gates[part]
                if mode == "per_nightfarer" and part == "skill" and nf.name in self.options.skill_lock_exempt.value:
                    continue
                item = herobuilder.ability_item(part, mode, nf.name)
                if item and item not in native_abilities:
                    native_abilities.append(item)
        useful.extend(self.create_item(item) for item in native_abilities)
        if self.options.relic_mode in (RelicMode.option_relic_builder, RelicMode.option_relic_builder_rules):
            playable = {f.name for f in self._farers()}
            individual = individual_groups(self.options.starting_art_unlocks.current_key)
            groups = [g for g in RELIC_GROUPS if g not in individual and
                      (g not in ("Scholar", "Undertaker") or g in playable)]
            recipes = {e for e in STARTING_ART_ITEMS if RELIC_EFFECTS[e][1] in individual}
            if self.options.relic_mode == RelicMode.option_relic_builder_rules:
                # Rules mode: a group the game's relic tables never roll would unlock nothing (Advanced, Starting
                # Armaments (Spell); Scholar/Undertaker without the DLC). Leave it out; the pool fills with filler.
                rollable = rules_groups(bool(self.options.forsaken_hollows))
                groups = [g for g in groups if g in rollable]
                recipes &= rules_effects(bool(self.options.forsaken_hollows))
            useful.extend(self.create_item(STARTING_ART_ITEMS[e]) for e in sorted(recipes))
            start = self.random.sample(groups, min(self.options.relic_starting_groups.value, len(groups)))
            for g in groups:
                item = self.create_item(RELIC_GROUP_ITEMS[g])
                if g in start:
                    self.multiworld.push_precollected(item)
                else:
                    useful.append(item)
        if self.options.relic_mode != RelicMode.option_vanilla:  # super_free: builds only, every group open
            useful += [self.create_item(RELIC_BUILD) for _ in range(self.options.relic_builds.value)]
        self.armory_bundles = {}
        armory_rewards = []
        if self.options.armory:
            armory_rewards = self._select_armory_rewards()
            useful += [self.create_item(ARMORY_SLOT) for _ in range(self.options.armory_slot_items.value)]
        useful += [self.create_item(SOVEREIGN_SIGIL) for _ in range(self.options.sovereign_sigil_items.value)]
        if don_mode == DeepOfNight.option_only:
            pass  # granted from the start (push_precollected below)
        elif don_mode == DeepOfNight.option_mixed:
            progression.append(self.create_item("Deep of Night"))
        else:
            useful.append(self.create_item("Deep of Night"))
        if don_mode == DeepOfNight.option_only:
            self.multiworld.push_precollected(self.create_item("Deep of Night"))
        useful += [self.create_item(FAVOR_ITEMS[s]) for s, r in getattr(self, "set_piece_roles", {}).items()
                   if r == "replaced" and s in FAVOR_ITEMS]
        if self.options.garb_unlocks == "vouchers":
            playable = {f.name for f in self._farers()}
            useful += [self.create_item(GARB_VOUCHERS[g]) for g, hero, _, _, _ in GARBS if hero in playable]
        if self.options.chalice_unlocks:
            playable = {f.name for f in self._farers()}
            useful += [self.create_item(CHALICE_ITEMS[st]) for st, farer, _v, _f, kind in CHALICES
                       if kind != "default" and (farer == "All" or farer in playable)]

        locations = self.multiworld.get_unfilled_locations(self.player)
        if armory_rewards and self.options.armory_check_expansion:
            extra = (len(armory_rewards) * self.options.armory_check_expansion.value + 50) // 100
            target_murk = self.options.armory_murk_percent.value
            if self.options.armory_pool_mode == "fill" and target_murk < 100:
                # Stop expanding once every eligible item would already be needed to reach the filler target.
                # A fill-mode kit may split into individual entries; those are all distinct possible rewards.
                armory_items = sum(map(len, self.armory_bundles.values())) if self.armory_bundles else len(armory_rewards)
                unlocks = len(progression) + len(self.hero_component_pool) + len(useful) + armory_items
                max_checks = unlocks * 100 // (100 - target_murk)
                extra = min(extra, max(0, max_checks - len(locations)))
            if self.options.armory_pool_mode == "fill" and target_murk == 100:
                extra = 0
            if extra:
                self._expand_armory_checks(extra)
                locations = self.multiworld.get_unfilled_locations(self.player)
        slots = len(locations)
        useful_limit = slots
        if len(progression) > slots:
            raise OptionError(
                f"{self.player_name}: {len(progression)} unlock items but only {slots} checks. "
                "Turn on remembrance_checks and/or everdark_checks.")
        pool = progression[:]
        if self.hero_component_pool:
            useful_limit = sum(self._hero_item_slot(loc) for loc in locations)
            room = max(0, useful_limit - len(pool))
            if len(self.hero_component_pool) > room:
                raise OptionError(
                    f"{self.player_name}: Hero Builder needs {len(self.hero_component_pool)} component locations "
                    f"but only {room} non-excluded locations remain after progression. Enable more guaranteed "
                    "checks or select fewer hero_builder_parts.")
            # Never spill a builder component into blanket precollection on small seeds.
            pool.extend(self.create_item(name) for name in self.hero_component_pool)
        for item in useful:  # if there's no room, start with it instead
            if len(pool) < useful_limit:
                pool.append(item)
            else:
                self.multiworld.push_precollected(item)
        if self.options.armory:
            available = max(0, slots - len(pool))
            if self.options.armory_pool_mode == "fill":
                target = (slots * self.options.armory_murk_percent.value + 50) // 100
                budget = max(0, available - target)
                # Keep recognizable kits while there is room for both kits and individual discoveries.
                # Split the largest kit first. Its final member becomes an individual reward as well.
                while self.armory_bundles and len(armory_rewards) < budget:
                    candidates = [name for name, items in self.armory_bundles.items() if len(items) > 1]
                    if not candidates:
                        break
                    largest = max(candidates, key=lambda name: len(self.armory_bundles[name]))
                    members = self.armory_bundles[largest]
                    armory_rewards.append(members.pop(self.random.randrange(len(members))))
                    if len(members) == 1:
                        armory_rewards[armory_rewards.index(largest)] = members[0]
                        del self.armory_bundles[largest]
                armory_rewards = self.random.sample(armory_rewards, min(len(armory_rewards), budget))
                selected = set(armory_rewards)
                self.armory_bundles = {name: items for name, items in self.armory_bundles.items() if name in selected}
            elif self.options.armory_pool_mode == "all" and len(armory_rewards) > available:
                raise OptionError(f"{self.player_name}: all selected Armory rewards need {len(armory_rewards)} "
                                  f"checks but {available} remain. Enable more checks, narrow the selection, "
                                  "or use themed bundles.")
            if self.options.armory_pool_mode == "counts":
                for name in armory_rewards[available:]:
                    self.multiworld.push_precollected(self.create_item(name))
            pool.extend(self.create_item(n) for n in armory_rewards[:available])
        self._cover_excluded(pool, locations)
        if self.options.armory and self.options.armory_pool_mode == "all":
            placed = {item.name for item in pool}
            if any(name not in placed for name in armory_rewards):
                raise OptionError(f"{self.player_name}: excluded checks prevent placing the full Armory selection. "
                                  "Enable more checks, select fewer entries, or use themed bundles.")
        pool += [self.create_item(FILLER) for _ in range(slots - len(pool))]
        self.multiworld.itempool += pool

    def _relax_tiers(self) -> list:
        """Filler-only categories that may take a useful (never progression) item when the slot runs short of filler,
        from the most often met to the rarest. All are excluded for fairness (the spot is not on every map/run, so
        progression there could stall a seed), not because they can't be done. Never relaxed: unverified DLC
        Remembrance steps and the player's own exclude_locations."""
        return [("field boss", set(FIELD_BOSS_LOCS)), ("Evergaol", set(EVERGAOL_LOCS)),
                ("night boss", set(NIGHT_BOSS_LOCS)), ("church", set(CHURCH_LOCS)),
                ("set piece", set(ALL_SET_PIECES)), ("field merchant", set(MERCHANT_LOCS)),
                ("AP shop", set(SHOP_AP_LOCS) | set(SHARED_MERCHANT_LOCS) | set(ORB_AP_LOCS)), ("event", set(EVENT_LOCS) | set(LIBRA_LOCS)),
                ("Night's Condemned", {n for n, (k, _n) in COUNT_LOCS.items() if k == "condemned"}),
                ("POI milestones", {n for n, (k, _n) in COUNT_LOCS.items() if k in POI_MILESTONES}),
                ("scarab", {SCARAB_LOC})]

    def _cover_excluded(self, pool: List[Item], locations: List[Location]) -> None:
        """0.0.121: AP needs a filler item for every excluded location. When the non-filler items (progression plus
        useful) outnumber the non-excluded locations, the pool is short of filler and Fill raises FillError. Make up
        the difference by letting the fewest excluded locations take useful items (progress_type DEFAULT plus an item
        rule that refuses progression), picked with the seed's random tier by tier. Seeds without a shortfall are
        untouched (no random draw). If nothing is left to relax, start with surplus useful items instead."""
        user = set(self.options.exclude_locations.value)  # excluded by AP after create_items
        excluded = [l for l in locations if l.progress_type == LocationProgressType.EXCLUDED or l.name in user]
        short = len(excluded) - (len(locations) - len(pool))
        if short <= 0:
            return
        need, relaxed = short, {}
        for tier, names in self._relax_tiers():
            cands = sorted((l for l in excluded if l.progress_type == LocationProgressType.EXCLUDED
                            and l.name in names and l.name not in user), key=lambda l: l.name)
            for loc in self.random.sample(cands, min(short, len(cands))):
                loc.progress_type = LocationProgressType.DEFAULT
                loc.item_rule = lambda item, old=loc.item_rule: not item.advancement and old(item)
                relaxed[tier] = relaxed.get(tier, 0) + 1
                short -= 1
            if not short:
                break
        started = []
        if short:
            hero = set(self.hero_component_pool)
            spare = [i for i in pool if not i.advancement and i.name not in hero]
            for item in spare[-short:]:
                pool.remove(item)
                self.multiworld.push_precollected(item)
                started.append(item.name)
            short -= len(started)
        if short:
            raise OptionError(
                f"{self.player_name}: {len(excluded)} filler-only locations but only "
                f"{len(locations) - len(pool)} filler items. Enable more guaranteed checks (expedition_checks, "
                "remembrance_checks) or fewer Armory/relic/sigil items.")
        self.relaxed_exclusions = dict(relaxed, start_inventory=len(started))
        logging.warning((
            f"Nightreign: {self.player_name}: {need} more filler-only locations than filler items. "
            + (f"Let {sum(relaxed.values())} take useful items (never progression): "
               + ", ".join(f"{n} {t}" for t, n in relaxed.items()) + ". " if relaxed else "")
            + (f"Started with {len(started)} useful items instead: {', '.join(started)}." if started else "")).strip())

    def _boss_locations(self) -> List[str]:
        if self._don_only():
            return []  # no normal Nightlord checks (the Deep of Night checklist replaces them)
        names = [nightlord_loc(nl) for nl in self._nightlords()]
        if self.options.everdark_checks:
            names += [everdark_loc(nl) for nl in self._nightlords() if nl.everdark_flag]
        return names

    def set_rules(self) -> None:
        if self._don_only():
            # Deep of Night goal (the client judges it from its counters / the checklist): wins and the checklist
            # need only Deep of Night (precollected); a depth goal needs enough Progressive Depth to play that depth.
            goal = self.options.deep_of_night_goal.value
            need_items = 0
            if goal == self.options.deep_of_night_goal.option_depth and \
                    self.options.deep_of_night_depth_model == DeepOfNightDepthModel.option_progressive_items:
                need_items = max(0, self._don_goal_depth() - self._depths()[0])
            checklist = [self.multiworld.get_location(n, self.player) for n in self._don_checklist_names()] \
                if goal == self.options.deep_of_night_goal.option_nightlords else []
            self.multiworld.completion_condition[self.player] = (
                lambda s, k=need_items, ls=checklist: s.has("Deep of Night", self.player)
                and (not k or s.has(DEPTH_ITEM, self.player, k)) and all(l.can_reach(s) for l in ls))
            self.goal_boss_count = 0
            return
        lords = {nl.expedition: nl for nl in self._nightlords()}
        base7 = [nightlord_loc(lords[n]) for n in ("Tricephalos", "Gaping Jaw", "Sentient Pest", "Augur",
                                                   "Equilibrious Beast", "Darkdrift Knight", "Fissure in the Fog")]
        heolstor = nightlord_loc(lords["Night Aspect"])
        everdark7 = [everdark_loc(lords[n]) for n in ("Tricephalos", "Gaping Jaw", "Sentient Pest", "Augur",
                                                       "Equilibrious Beast", "Darkdrift Knight", "Fissure in the Fog")]
        goal = self.options.goal.value
        loc = lambda name: self.multiworld.get_location(name, self.player)
        if goal == Goal.option_boss_count:
            bosses = [loc(n) for n in self._boss_locations()]
            count = min(self.options.goal_boss_count.value, len(bosses))
            self.goal_boss_count = count
            self.multiworld.completion_condition[self.player] = (
                lambda s: sum(1 for b in bosses if b.can_reach(s)) >= count)
            return
        needed = {Goal.option_heolstor: [heolstor],
                  Goal.option_all_base_nightlords: base7,
                  Goal.option_all_base_and_heolstor: base7 + [heolstor],
                  Goal.option_all_everdark_and_heolstor: everdark7 + [heolstor]}[goal]
        needed_locs = [loc(n) for n in needed]
        self.goal_boss_count = len(needed_locs)
        self.multiworld.completion_condition[self.player] = lambda s: all(l.can_reach(s) for l in needed_locs)

    def create_item(self, name: str) -> Item:
        if name == HERO_REBUILD_TOKEN or name in STARTING_ART_ITEMS.values() or name in GARB_VOUCHERS.values():
            cls = ItemClassification.useful
        elif name == FILLER:
            cls = ItemClassification.filler
        elif name == "Deep of Night" and self.options.deep_of_night != DeepOfNight.option_off:
            cls = ItemClassification.progression  # mixed: gates the Deep of Night checks
        elif name in self._set_piece_earths():
            # progression set pieces need their Shifting Earth: in logic, so progression (only those Earths)
            cls = ItemClassification.progression
        elif name in HERO_COMPONENTS or name == herobuilder.GLOBAL_ABILITIES["passive"] or name.startswith("Shifting Earth") or name == "Deep of Night" or name == RELIC_BUILD \
                or name.startswith("Chalice: ") or name.startswith("Favor of the ") or name == NOKLATEO_REVIVE_ITEM \
                or name.startswith("Relic Effects: ") or name in ABILITY_ITEMS or name.startswith("Armory") or name == SOVEREIGN_SIGIL \
                or name.endswith("'s Character Skill") or name.endswith("'s Ultimate Art"):
            cls = ItemClassification.useful
        else:
            cls = ItemClassification.progression
        return NightreignItem(name, cls, ITEM_TABLE[name], self.player)

    def get_filler_item_name(self) -> str:
        return FILLER

    def _shared_merchant_config(self):
        o = self.options
        shops = (["castle", "shelter"] if o.merchant_ap_items.value else [])
        if o.wandering_merchant_ap_items.value:
            shops.append("wandering")
        if not shops or not o.merchant_listing_mode.value or not o.merchant_pool_size.value:
            return {}
        return {"shops": shops, "flags": SHARED_MERCHANT_FLAGS[:o.merchant_pool_size.value],
                "offers": o.merchant_offers.value}

    def _shop_ap_count(self, shop: str) -> int:
        o = self.options
        if shop == "bazaar":
            return max(o.bazaar_ap_items.value, self.hero_token_stock)
        if o.merchant_listing_mode.value:
            return 0
        return o.wandering_merchant_ap_items.value if shop == "wandering" else o.merchant_ap_items.value

    def _shop_ap_price(self, shop: str) -> int:
        o = self.options
        return {"bazaar": o.bazaar_ap_price, "wandering": o.wandering_merchant_ap_price}.get(
            shop, o.merchant_ap_price).value

    def _bazaar_stock_count(self) -> int:
        """bazaar_stock_listings, capped at bazaar_ap_items: the LAST that many Bazaar listings start hidden, and the
        pool gets one Small Jar Bazaar Stock copy per hidden listing."""
        return min(self.options.bazaar_stock_listings.value, self._shop_ap_count("bazaar"))

    def _bazaar_stock_needed(self, k: int) -> int:
        """Stock copies Bazaar listing k (0-based) needs: 0 for an open listing, 1 for the first hidden one, ..."""
        first = self._shop_ap_count("bazaar") - self._bazaar_stock_count()
        return max(0, k - first + 1)

    def extend_hint_information(self, hint_data):
        hints = hint_data.setdefault(self.player, {})
        cap = self.options.expedition_checks_per_run.value
        for location in self.multiworld.get_locations(self.player):
            if location.name in EXP_POOL_LOCS:
                target, _ = EXP_POOL_LOCS[location.name]
                where = "any eligible expedition" if target == -1 else location.name.split(" Expedition:")[0]
                hints[location.address] = (f"Run {where}. Up to {cap} open objectives are assigned per expedition. "
                                           "See /checks expedition for this run's targets.")

    def _armory_rental_flags(self):
        from .armory import BY_GAME_ID
        from .talkmenu import OVERFLOW, WANT_MORE, SHOWING_MORE, PICK_FLAGS
        # The purchase bit belongs to the equipment even when newer unlocks shift its display row.
        # Pin this map into each paid seed so a later catalog expansion cannot move an existing receipt.
        flags = [f for f in PICK_FLAGS if f not in (OVERFLOW, WANT_MORE, SHOWING_MORE)]
        if len(flags) < len(BY_GAME_ID):
            raise ValueError("The paid Armory catalog needs additional audited purchase flags.")
        return {f"{kind}/{gid}": flag for (kind, gid), flag in zip(sorted(BY_GAME_ID), flags)}

    def fill_slot_data(self) -> dict:
        # Everything the client needs to detect checks and apply items without its own copy of the tables.
        return {
            "goal": self.options.goal.value,
            "forsaken_hollows": bool(self.options.forsaken_hollows),
            "death_link": bool(self.options.death_link),
            "world_version": WORLD_VERSION,  # co-op same-build gate (D6); harmless for solo
            **({"coop_mode": "shared_slot", "coop_max_players": int(self.options.coop_max_players.value),
                "coop_kills_rule": self.options.coop_kills_rule.current_key,
                "coop_split_choices": self.options.coop_split_choices.current_key,
                "party_profiles": {k: {kk: bool(vv) for kk, vv in v.items()}
                                   for k, v in dict(self.options.party_profiles.value).items()}}
               if self.options.coop_mode else {}),
            "nightfarer_wins": {("%d/%d" % NIGHTFARER_WINS[loc.name]): loc.address
                                for loc in self.multiworld.get_locations(self.player) if loc.name in NIGHTFARER_WINS},
            "starting_nightfarer": self.starting_farer,
            **({"hero_builder": self.hero_builder_config} if self.hero_builder_config else {}),
            "skip_tutorial": bool(self.options.skip_tutorial),
            **({"level_unlocks": {"gate_flag": LEVEL_GATE_FLAG, "item": ITEM_TABLE[LEVEL_UNLOCK_ITEM],
                                  "max_level": MAX_LEVEL}} if self.options.level_unlocks else {}),
            **({"deep_of_night": self._deep_night_slot()} if self.options.deep_of_night else {}),
            "location_flags": {str(LOCATION_TABLE[l.name]): LOCATION_FLAGS[l.name]
                               for l in self.multiworld.get_locations(self.player) if l.name in LOCATION_FLAGS},
            "location_flag_sets": {str(LOCATION_TABLE[l.name]): FLAG_SET_LOCS[l.name]
                                   for l in self.multiworld.get_locations(self.player) if l.name in FLAG_SET_LOCS},
            # Enemies felled milestones carry their kill target (N x step) so the client's ">= n" test applies as is.
            "count_locations": {str(LOCATION_TABLE[l.name]): self._count_target(l.name)
                                for l in self.multiworld.get_locations(self.player) if l.name in COUNT_LOCS},
            "tiered_milestones": sorted(self.active_tier_tracks),
            # Flags that count toward "Field Bosses Defeated" (night arenas only if the option says so).
            "separate_poi_bosses": True,
            "field_flags": sorted(encounter_counters.FIELD_FLAGS |
                                  (set(ALL_NIGHT_FLAGS) if self.options.night_bosses_count_as_field else set())),
            "night_boss_flags": ALL_NIGHT_FLAGS,
            "goal_boss_count": self.goal_boss_count,
            "boss_flags": [LOCATION_FLAGS[n] for n in self._boss_locations()],
            "everdark_unlocks": self.options.everdark_unlocks.current_key,
            "deep_of_night_flag": DEEP_OF_NIGHT_FLAG,
            "murk_cache_amount": self.options.murk_cache_amount.value,
            "sovereign_sigils_per_item": self.options.sovereign_sigils_per_item.value,
            "shifting_earth_sigils": self.options.shifting_earth_sigils.value,
            "pinned_patterns": {str(k): v for k, v in self.pinned_patterns.items()},
            "pinned_layouts": bool(self.options.pinned_layouts),
            "expedition_seed": self.expedition_seed,
            "map_info_level": self.options.map_info_level.current_key,
            "great_hollow": self._dlc_map(),
            "hollow_church_sites": self._dlc_map(),
            "start_expedition": self.start_expedition,
            "exp_pool": {str(LOCATION_TABLE[l.name]): EXP_POOL_LOCS[l.name][0]
                         for l in self.multiworld.get_locations(self.player) if l.name in EXP_POOL_LOCS},
            "exp_per_run": self.options.expedition_checks_per_run.value,
            "exp_permits": [loc.address for loc in self.multiworld.get_locations(self.player)
                            if loc.name in EXP_POOL_LOCS and loc.item and loc.item.game == self.game
                            and loc.item.name.startswith("Expedition: ")] if self.options.expedition_permits_first else [],
            "expedition_check_scope": self.options.expedition_check_scope.current_key,
            "expedition_rows": [nl.menu_row for nl in self._nightlords()],
            "exp_kinds": {0: ["field", "evergaol", "church", "night"], 1: ["field", "evergaol"],
                          2: ["field", "evergaol", "church"]}[self.options.expedition_check_spots.value],
            "ability_locks": self.options.ability_locks.current_key,
            "ability_gates": dict(self.ability_gates),
            "skill_lock_exempt": sorted(self.options.skill_lock_exempt.value),
            "starting_weapons": {str(k): v for k, v in self.starting_weapons.items()},
            "shared_merchant": self._shared_merchant_config(),
            "shop_ap": {shop: {"block": block, "flags": flags[:self._shop_ap_count(shop)], "goods": goods,
                               "price": self._shop_ap_price(shop),
                               # bazaar_stock_listings (0.0.92): the last `hidden` listings open one per received
                               # stock item. Absent in older seeds = everything open.
                               **({"hidden": self._bazaar_stock_count(), "stock_item": ITEM_TABLE[BAZAAR_STOCK_ITEM]}
                                  if shop == "bazaar" and self._bazaar_stock_count() else {})}
                        for shop, (block, _d, flags, goods) in SHOP_AP_SLOTS.items()},
            "shop_hints": bool(self.options.shop_hints),
            "orb_ap": {"flags": ORB_AP_FLAGS[:self.options.orb_ap_items.value],
                       "offer_chance": self.options.orb_ap_offer_chance.value,
                       "extra_lots": [6320001] if self.options.orb_ap_scale_merchant else []},
            # scarab_check: absent when off, so an option-off seed's slot data is unchanged.
            **({"scarab": {"flag": SCARAB_FLAG, "rows": sorted(scarabap.ROWS)}}
               if self.options.scarab_check and not self.options.scarab_pickups else {}),
            **({"pickup_counts": counts} if (counts := pickups.configured_counts(self.options)) else {}),
            "church_flask_reward": self.options.church_flask_reward.current_key,
            "church_roles": {str(LOCATION_TABLE[n]): r for n, r in self.church_roles.items()
                             if n in {l.name for l in self.multiworld.get_locations(self.player)}},
            "replaced_church_stays_empty": bool(self.options.replaced_church_stays_empty),
            "remembrance_chapter_items": self._rem_mode() == "per_chapter",
            "remembrance_unlocks": self._rem_mode(),
            "chalice_unlocks": self.options.chalice_unlocks.current_key,
            **({"garb_vouchers": {str(g): ITEM_TABLE[GARB_VOUCHERS[g]] for g, hero, _, _, _ in GARBS
                                  if hero in {f.name for f in self._farers()}}}
               if self.options.garb_unlocks == "vouchers" else {}),
            "set_piece_roles": dict(getattr(self, "set_piece_roles", {})),
            "night_flask_roles": dict(getattr(self, "night_flask_roles", {})),
            **({"restore_cleared_rewards": True} if self.options.restore_cleared_rewards else {}),
            "noklateo_revive": {},  # Old rooms can still supply their queued-revive payload.
            "favor_flags": {FAVOR_ITEMS[s]: FAVOR_FLAGS[s] for s, r in getattr(self, "set_piece_roles", {}).items()
                            if r == "replaced" and s in FAVOR_ITEMS},
            "data_profile": "vanilla",  # mod support plan: the client checks the running game against it
            "armory": bool(self.options.armory),
            "armory_bundles": self.armory_bundles,
            "armory_starting_slots": self.options.armory_starting_slots.value,
            "armory_slot_mode": self.options.armory_slot_mode.current_key,
            "armory_category_slots": {"weapon": self.options.armory_weapon_slots.value,
                                      "talisman": self.options.armory_talisman_slots.value,
                                      "goods": self.options.armory_item_slots.value},
            "armory_main_hand": bool(self.options.armory_main_hand),
            "armory_loadout_reset": bool(self.options.armory_loadout_reset),
            **({"armory_equip_prices": {tier: (price * self.options.armory_equip_price_percent.value + 50) // 100
                                        for tier, price in self.options.armory_equip_prices.value.items()},
                "armory_priced_kinds": ["weapon"],
                "armory_rental_flags": self._armory_rental_flags()}
               if self.options.armory and self.options.armory_equip_murk else {}),
            "relic_mode": self.options.relic_mode.current_key,
            "starting_art_unlocks": self.options.starting_art_unlocks.current_key,
            "relic_build_murk_cost": self.options.relic_build_murk_cost.value,
            "relic_build_purchase_limit": self.options.relic_build_purchase_limit.value,
            "church_locations": {str(LOCATION_TABLE[l.name]): list(CHURCH_LOCS[l.name])
                                 for l in self.multiworld.get_locations(self.player) if l.name in CHURCH_LOCS},
            # 0.0.74 difficulty / routing layer
            "exp_tier_mode": self.options.expedition_check_difficulty.current_key,
            "exp_prog": sorted(l.address for l in self.multiworld.get_locations(self.player)
                               if l.name in EXP_POOL_LOCS and l.item and l.item.advancement)
                        if self.options.progression_on_hard_bosses else [],
            "basement_counts_as_hard": bool(self.options.basement_counts_as_hard),
            "formidable_reveal": self.options.formidable_reveal.current_key,
            "castle": {"roof_flags": CASTLE_ROOF_FLAGS, "basement_flags": CASTLE_BASEMENT_FLAGS,
                       "pos": list(CASTLE_POS), "radius": 150.0},
            "condemned_bits": list(CONDEMNED_BITS),
        }
