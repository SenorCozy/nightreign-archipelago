"""Nightreign Archipelago client.

Bridges the Archipelago server and the in-game DLL (nr_ap_client.dll, localhost HTTP API):
  * checks:  polls location flags via /flags and sends LocationChecks for newly set ones
  * locks:   keeps NightBossMenuParam / HeroParam unlock fields at 6000 (locked) or 6001 (unlocked)
  * unlocks: sets Shifting Earth / Deep of Night flags when those items arrive
  * goal:    sends CLIENT_GOAL when the goal's defeat flags are all set
The DLL must run with allow_write=1 for locks/unlocks to apply.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import urllib.parse
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Set

import Utils
from CommonClient import (ClientCommandProcessor, CommonContext, get_base_parser, gui_enabled, handle_url_arg,
                          logger, server_loop)
from NetUtils import ClientStatus

from . import COOP_PACKAGE, GAME, HOLLOW_CHURCH_SITES, HOLLOW_CHURCH_SLOTS, ITEM_TABLE, LOCATION_TABLE, WORLD_VERSION, everdark_item, expedition_item
from . import armory, coop, currency, exppool, layout, mappage, relics, orbap, seedpaths, setpieces, shopap, talkmenu, tier_data
from . import encounter_counters, deepnight, pickups, player_icons, scarabap, site_milestones
from .hero_session import HOLD_MAP, HeroSession, edit_area
from .shifted_data import EARTH_NAMES, PATTERN_EARTH, SHIFTED_POIS
from .armory_data import KIT_FIELDS
from .map_data import CHURCH_SITES, FLAG_TILE, PATTERN_ROWS, PATTERNS, SLOTS
from .weapon_data import STARTING_KITS, WEAPON_POOL, WEP_RIGHT_1_OFFSET
from .game_data import FLAG_ALWAYS_OFF, FLAG_ALWAYS_ON, FREE_EXPEDITION, NIGHTFARERS, NIGHTLORDS, SHIFTING_EARTH, \
    DEEP_OF_NIGHT_FLAG, GREAT_HOLLOW, RISE_BITS

DLL_URL = "http://127.0.0.1:38301"
NIGHTLORD_UNLOCK_OFF = 0x0C   # NightBossMenuParam.unlockEventFlag
HERO_UNLOCK_OFF = 0x14        # HeroParam.characterUnlockFlag
SAVE_LOADED_FLAG = FLAG_ALWAYS_ON  # reads 1 only once a save's flags are loaded
ID_TO_ITEM = {v: k for k, v in ITEM_TABLE.items()}
ID_TO_LOCATION = {v: k for k, v in LOCATION_TABLE.items()}
SHIFTING_EARTH_UNLOCK = {f"Shifting Earth: {n}": 140 + i for i, (n, _) in enumerate(SHIFTING_EARTH)}

GOAL_FLAGS = {
    0: [160],                                        # heolstor
    1: [150, 151, 152, 153, 154, 155, 156],          # all base nightlords
    2: [150, 151, 152, 153, 154, 155, 156, 160],     # base + heolstor
    3: [170, 171, 172, 173, 174, 175, 176, 160],     # all everdark + heolstor
}


def _get(path: str, timeout: float = 3.0) -> Optional[str]:
    try:
        with urllib.request.urlopen(DLL_URL + path, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return None


INSTALL_DIR = Path(os.environ.get("NIGHTREIGN_AP_DIR", Path(os.environ.get("LOCALAPPDATA", "")) / "NightreignAP"))
# Co-op (coop_mode: shared_slot seeds only; solo seeds never create or read these).
COOP_IDENTITY = INSTALL_DIR / "state" / "coop_identity.json"
SEAMLESS_DLL = Path(os.environ.get("NIGHTREIGN_AP_SEAMLESS", Path(os.environ.get("LOCALAPPDATA", ""))
                                   / "NightreignAP-coop" / "seamless" / "SeamlessCoop" / "nrsc.dll"))
# Our own Seamless copy lives here; /launch only ever changes the save setting of a Seamless inside this folder.
COOP_HOME = Path(os.environ.get("LOCALAPPDATA", "")) / "NightreignAP-coop"


def file_sha256(path: Path) -> Optional[str]:
    try:
        import hashlib
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None



def milestone_progress(value, target):
    return f"{value}/{target}" if value <= target else f"{value} total (final target {target})"


def _coop(ctx):
    """The co-op session, or None (solo seeds, and test fixtures that build a context without __init__)."""
    return getattr(ctx, "coop", None)


def _coop_seed(ctx) -> bool:
    """A co-op seed (slot data coop_mode = shared_slot). Reads slot data directly, so stand-in contexts in the
    release audit (no NightreignContext methods) stay solo (R4)."""
    sd = getattr(ctx, "slot_data", None)
    return isinstance(sd, dict) and sd.get("coop_mode") == "shared_slot"


def _level_capped(ctx) -> bool:
    return ctx.coop_level_capped() if _coop(ctx) else True

def apworld_file() -> Optional[Path]:
    """The installed .apworld this companion was loaded from (None when run from a source folder)."""
    for parent in Path(__file__).parents:
        if parent.suffix == ".apworld":
            return parent
    return None


def _user_path_me3() -> str:
    """me3.exe on the user PATH as stored in the registry. The official me3 installer adds its bin folder there, but
    a Launcher that was already open keeps its old PATH, so shutil.which alone misses it (fresh PC, 2026-11-28)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value = winreg.QueryValueEx(key, "Path")[0]
    except (ImportError, OSError):
        return ""
    for folder in os.path.expandvars(value or "").split(os.pathsep):
        if folder.strip() and (Path(folder.strip()) / "me3.exe").is_file():
            return str(Path(folder.strip()) / "me3.exe")
    return ""


def me3_candidates() -> list:
    """Where /launch looks for me3, in order: NIGHTREIGN_AP_ME3, the official me3 installer's folder
    (%LOCALAPPDATA%\\Programs\\garyttierney\\me3\\bin), a manual unpack to %LOCALAPPDATA%\\Programs\\me3\\bin, then PATH."""
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"
    return [os.environ.get("NIGHTREIGN_AP_ME3", ""),
            str(local / "garyttierney" / "me3" / "bin" / "me3.exe"),
            str(local / "me3" / "bin" / "me3.exe"),
            shutil.which("me3") or "",
            _user_path_me3()]


def find_me3() -> Optional[str]:
    return next((c for c in me3_candidates() if c and Path(c).is_file()), None)


def seed_save_name(seed_name: str, slot: int, team: int = 0) -> str:
    return seedpaths.resolve(INSTALL_DIR, seed_name, team or 0, slot, legacy_save_directory)


def context_save(ctx) -> str:
    return seed_save_name(seed_id(ctx), ctx.slot or 0, getattr(ctx, "team", 0))


def native_result_save(ctx) -> Optional[Path]:
    folder = save_dir()
    if not folder:
        return None
    name = context_save(ctx)
    paths = [path for ext in ("sl2", NRHELPER_EXT) if (path := folder / f"{name}.{ext}").is_file()]
    if len(paths) > 1 and hasattr(ctx, "nrhelper_active"):
        extension = NRHELPER_EXT if ctx.nrhelper_active else "sl2"
        paths = [p for p in paths if p.suffix == "." + extension]
    return paths[0] if len(paths) == 1 else None


def seed_save_file(ctx) -> str:
    """The save file the game uses for this seed, for messages: solo <save>.sl2; a co-op seed Seamless's per-seed
    NR0000.<tag> (launch_coop)."""
    save = context_save(ctx)
    return f"NR0000.{coop.seed_save_tag(save)}" if _coop_seed(ctx) else f"{save}.sl2"


def legacy_save_directory(name) -> Optional[Path]:
    root = Path(os.environ.get("APPDATA", "")) / "Nightreign"
    for ext in ("sl2", "sl2.bak", "nrap", "nrap.bak", "co2", "co2.bak"):  # co2: co-op seeds (Seamless default)
        match = next(root.glob(f"*/{name}.{ext}"), None)
        if match:
            return match.parent
    return None


MURK_PER_CACHE = 3000  # default when slot_data has no murk_cache_amount (seeds before world 0.0.8)
# ability_locks: which end of the cooldown counter means "not ready" is unverified; these are the holds used until
# confirmed live (change per seed with /abilitymode skill zero|max, /abilitymode ult zero|max).
ABILITY_HOLD_DEFAULT = {"skill": "flag", "ult": "zero"}  # both live-verified 2026-11-21
STOCK_HERO_NONCE = "0" * 64  # The DLL echoes this marker for an explicitly stock launch.
# WorldMapPointParam (row id = POI slot): u32 word holding variationIconId (low u16) at this byte offset
# (Paramdex NR def via tools/paramdef_offsets.py). Used by the experimental /markers command.
MARKER_OFF = 0x54
FLASK_BITS = (9041, 9042, 9043, 9044)  # Estus charge counter, bit 0..3 ("Count number of estuaries" = Estus)
_BUILD_LOCK = threading.Lock()  # /buildmods: one build at a time
# layout.poi_type -> in-game mini-map icon (client/src/overlay.rs LEGEND / draw_icon)
MINIMAP_TYPE = {"Church": "C", "Castle": "K", "Fort": "F", "Ruins": "R", "Great Church": "G", "Evergaol": "E",
                "Field Boss": "B", "Basement Boss": "L", "Castle basement boss": "L", "Castle rooftop boss": "P",
                "Possible formidable field boss": "?", "Wandering merchant (township)": "T", "Main Encampment": "M", "Small Camp": "M",
                "Sorcerer's Rise": "S", "Township": "T", "Night Boss": "N", "DLC Night Boss": "N", "Night Horde": "H",
                "Event": "V", "DLC POI": "D", "Night boss arena": "N", "Great Hollow landmark": "V",
                "Scale-Bearing Merchant": "$", "Formidable Field Boss": "X",
                "Church (no flask)": "Q", "Set Piece": "V", "Site of Grace": "A", "Spectral Hawk Tree": "Y",
                "Spiritstream": "U", "Tunnel Entrance": "I"}
CHURCH_RADIUS = 160.0  # metres from a church site's slot position that still counts as "at that church" (the
# nearest site wins; live 2026-11-22: the entrance position was 98 m from the North site, 90 m dropped the pickup;
# neighbouring church sites are >= ~127 m apart)


def hidden_formidable(ctx, spot: dict) -> bool:
    """formidable_reveal: game_reveal: a formidable FIELD boss spot stays secret until the Day-2 reveal (the
    castle rooftop is always known)."""
    return ((ctx.slot_data or {}).get("formidable_reveal", "game_reveal") == "game_reveal"
            and getattr(ctx, "formidable_revealed", True) is False
            and spot.get("slot") not in getattr(ctx, "formidable_slots_seen", set())
            and spot.get("tier") == "H" and spot.get("slot") not in tier_data.CASTLE_ROOF_SLOTS)

def spot_label(ctx, spot: dict, candidates=None) -> str:
    """A bound spot's label; formidable_reveal: unmarked drops the "formidable" word."""
    if spot.get("kind") == "encounter":
        return exppool.encounter_objective(spot["count"], spot.get("hard", False),
                                           (ctx.slot_data or {}).get("exp_kinds", exppool.KINDS_ALL))
    if spot.get("kind") in ("tile", "church") and isinstance(spot.get("tile"), int):
        if candidates is None:
            candidates = (getattr(ctx, "_layout_observation", None) or ([],))[0]
        name = layout.assignment_site(spot, candidates)
        if (spot.get("tier") == "H" and name != "Unconfirmed location"
                and (ctx.slot_data or {}).get("formidable_reveal") != "unmarked"):
            return "Formidable " + name
        return name
    label = spot.get("label", "")
    if (ctx.slot_data or {}).get("formidable_reveal") == "unmarked" and label.startswith("formidable "):
        label = label[len("formidable "):]
    return label


def poi_tiers(state: dict) -> None:
    """Tier of every map spot. Ambiguous layouts: "H" only when every candidate agrees, "?H" when some candidate
    has a formidable boss there (hidden before the reveal, never promoted to a red rim: review, patterns
    2/12/17 put different red tiles on shared slots)."""
    cands = state.get("candidates") or []
    for poi in state.get("pois", []):
        tiers = {exppool.spot_tier(c, poi["slot"]) for c in cands} or {"N"}
        poi["tier"] = tiers.pop() if len(tiers) == 1 else ("?H" if "H" in tiers else "N")


def add_shifted_pois(state: dict, on, flag_locs: dict, checked, labels: dict) -> None:
    """Shifting Earth runs (tools/shifted_*.tsv -> shifted_data): the terrain's fixed formidable bosses and its
    set pieces aren't map_data slots; add them so the map page / mini-map show them (live 2026-11-23: Noklateo was
    blank). Only when every candidate layout is the same Shifting Earth."""
    earths = {PATTERN_EARTH.get(c) for c in state.get("candidates") or []}
    if len(earths) != 1 or None in earths:
        return
    earth = earths.pop()
    state["earth"] = EARTH_NAMES.get(earth, "")
    if earth == 7604:
        layout.hollow.add_crystals(state, on, flag_locs, checked, labels)
    for pid, kind, label, x, z, reveal, flags in SHIFTED_POIS.get(earth, ()):
        if earth == 7604 and pid == 1047401500 and layout.hollow.SHATTERED not in on:
            continue
        open_c, done_c = [], []
        for f in flags:
            for loc in flag_locs.get(f, ()):
                (done_c if loc in checked else open_c).append(labels.get(loc, str(loc)))
        boss = kind == "boss"
        state["pois"].append({"slot": -pid, "x": x, "z": z, "tile": 0, "map": "", "certain": True, "fixed": True,
                              "type": "Field Boss" if boss else "Set Piece", "tier": "H" if boss else "N",
                              "bosses": [label], "flags": list(flags), "reveal_flag": reveal,
                              "killed": any(f in on for f in flags) if boss else bool(flags and flags[0] in on),
                              "open_checks": sorted(set(open_c)), "done_checks": sorted(set(done_c) - set(open_c))})


def church_location_at(pos, all_sites, churches):
    """Resolve the physical site first, even if this seed has no AP location there."""
    near = min(all_sites, key=lambda site: (site[0] - pos[0]) ** 2 + (site[1] - pos[1]) ** 2, default=None)
    if near is None or (near[0] - pos[0]) ** 2 + (near[1] - pos[1]) ** 2 > CHURCH_RADIUS ** 2:
        return None
    return next((loc for loc, (x, z) in churches.items() if (x - near[0]) ** 2 + (z - near[1]) ** 2 < 25), None)


def church_sites_for_terrain(churches, hollow):
    """Return all physical sites on this terrain and the subset that rolled a named AP check."""
    terrain_sites = HOLLOW_CHURCH_SITES.values()
    active = {loc: pos for loc, pos in churches.items() if (pos in terrain_sites) == hollow}
    sites = list(terrain_sites if hollow else CHURCH_SITES.values()) + list(active.values())
    return sites, active


def apply_church_roles(state: dict, sd: dict, checked, labels=None) -> None:
    """Map page / mini-map: mark replaced churches (church_flask_reward replace / mixed): their flask is an AP item.
    After the check they turn back into normal churches unless replaced_church_stays_empty."""
    mode = sd.get("church_flask_reward", "keep")
    churches = {int(k): tuple(v) for k, v in (sd.get("church_locations") or {}).items()}
    hollow = state.get("earth") == "Great Hollow"
    all_sites, churches = church_sites_for_terrain(churches, hollow)
    roles = {int(k): v for k, v in (sd.get("church_roles") or {}).items()}
    if not roles and mode == "replace":
        roles = dict.fromkeys(churches, "replaced")
    stay = bool(sd.get("replaced_church_stays_empty"))
    for poi in state.get("pois", []):
        if poi.get("fixed") and poi["type"] == "Church":
            loc = church_location_at((poi["x"], poi["z"]), all_sites, churches)
            if loc is not None:
                bucket = "done_checks" if loc in checked else "open_checks"
                label = (labels or {}).get(loc, str(loc))
                if label not in poi[bucket]:
                    poi[bucket].append(label)
        elif layout.is_flask_church(poi.get("tile", 0)):
            loc = church_location_at((poi["x"], poi["z"]), all_sites, churches)
        else:
            continue
        # A local visit can precede (or miss) the AP check. Both maps and automatic
        # pins consume this field, so keep outstanding church checks visible.
        if poi.get("open_checks"):
            poi["killed"] = False
        if mode != "keep" and loc is not None and roles.get(loc) == "replaced" and (loc not in checked or stay):
            poi["type"] = "Church (no flask)"
            poi["bosses"] = ["Church: AP item instead of the flask"]


def apply_formidable_reveal(state: dict, mode: str, revealed: bool, seen_slots=(), on=()) -> None:
    """Map page / mini-map: red-rim revealed formidable field bosses; before the reveal (game_reveal), hide the
    checks on them (counted in the header instead) and show them as ordinary spots. seen_slots: spots the game
    has revealed one by one (flag 73000 + slot)."""
    hidden = 0
    seen_slots = set(seen_slots)
    on = set(on)
    all_revealed = revealed
    keep = []
    for poi in state.get("pois", []):
        tier = poi.get("tier")
        if tier not in ("H", "?H") or mode == "unmarked":
            keep.append(poi)
            continue
        revealed = all_revealed or poi.get("slot") in seen_slots or (poi.get("reveal_flag") or -1) in on
        if poi.get("fixed") and not revealed and mode == "game_reveal" and not poi.get("killed"):
            hidden += len(poi.get("open_checks") or [])
            continue  # a Shifting Earth's fixed red boss stays off the map until the game reveals it
        keep.append(poi)
        roof = poi.get("slot") in tier_data.CASTLE_ROOF_SLOTS
        if tier in ("H", "?H") and (roof or revealed):
            if poi.get("type") == "Field Boss":
                poi["type"] = "Formidable Field Boss" if tier == "H" else "Possible formidable field boss"
        elif not revealed and not roof:
            hidden += len(poi.get("possible_checks", [])) + len(poi["open_checks"])
            poi["possible_checks"] = []
            poi["open_checks"] = []
            if not poi.get("killed"):
                poi.update(bosses=[], done_checks=[], flags=[], map="", shared_sites=0)
    state["pois"] = keep
    if hidden:
        state["hidden_formidable"] = hidden


def replaced_set_pieces(slot_data) -> List[str]:
    """set_piece_roles: the sites whose power is replaced by the AP check (package sites); night_flask_roles (0.0.88)
    adds night1 / night2 (the night-boss flask charge patch lives in the same package)."""
    sd = slot_data or {}
    roles = {**(sd.get("set_piece_roles") or {}), **(sd.get("night_flask_roles") or {})}
    if sd.get("restore_cleared_rewards"):
        seeded = sd.get("location_flags") or {}
        for site, (name, _flag) in setpieces.REPEAT_GATES.items():
            if roles.get(site) == "replaced":
                if str(LOCATION_TABLE[name]) in seeded:
                    roles["repeat_" + site] = "replaced"  # also changes /buildmods package identity
                else:
                    roles.pop(site)  # a budgeted-out check leaves the native source intact
    if (sd.get("noklateo_revive") or {}).get("flags"):
        roles["revive_item"] = "replaced"  # the Noklateo Revive item's two game events
        if sd.get("restore_cleared_rewards"):
            roles["revive_expiry_v1"] = "replaced"
    if shop_placeholder_cleanup_wanted(sd):
        roles[setpieces.SHOP_PLACEHOLDER_CLEANUP] = "replaced"  # removes bought shop placeholders in game
    if sd.get("data_profile", "vanilla") == "vanilla":
        flags = {f for group in (sd.get("location_flag_sets") or {}).values() for f in group}
        if any(local in flags for _, local, _, _ in setpieces.BOSS_RECEIPTS):
            roles[setpieces.NAMED_BOSS_WITNESSES] = "replaced"
    return sorted(s for s, r in roles.items() if r == "replaced")


def shop_placeholder_cleanup_wanted(slot_data) -> bool:
    """Any AP shop listing in this seed (shop_ap with flags): a purchase hands over a placeholder goods row (60-68),
    which the package's common events then take back out of the inventory (setpieces.SHOP_PLACEHOLDER_CLEANUP)."""
    shops = (slot_data or {}).get("shop_ap") or {}
    return bool((slot_data or {}).get("shared_merchant")) or any(
        (c or {}).get("flags") for c in shops.values() if isinstance(c, dict))


def launch_setpiece_choice(pkg: Path, sites: List[str]) -> str:
    """What /launch does with the set-piece package: "include" (built for exactly these sites), "include_old" (built
    before shop placeholder cleanup joined this seed's sites: every replaced set piece is still right, only the
    cleanup is missing), "cleanup_only" (no package and the cleanup is the only site: a gentle /buildmods note) or
    "missing" (the old warning: replaced set pieces would give their normal power)."""
    if setpiece_package_ok(pkg, sites):
        return "include"
    if setpieces.NAMED_BOSS_WITNESSES in sites:
        prior = [s for s in sites if s != setpieces.NAMED_BOSS_WITNESSES]
        if prior and launch_setpiece_choice(pkg, prior) in ("include", "include_old"):
            return "include_old"
    older = [s for s in sites if s != setpieces.SHOP_PLACEHOLDER_CLEANUP]
    if older == sites:
        return "missing"
    if older and setpiece_package_ok(pkg, older):
        return "include_old"
    return "missing" if older else "cleanup_only"


def setpiece_package(seed: str, slot, team: int = 0) -> Path:
    """Per-seed set-piece package folder (built by /buildmods, loaded by /launch)."""
    return INSTALL_DIR / "setpieces" / seed_save_name(seed, slot or 0, team)


def setpiece_package_ok(pkg: Path, sites: List[str]) -> bool:
    try:
        return (pkg / "REPLACED.txt").read_text(encoding="utf-8").split() == sorted(sites)
    except OSError:
        return False


def seed_id(ctx) -> str:
    """Seed name as reported by the server (Archipelago 0.6.8 keeps it in server_seed_name)."""
    return getattr(ctx, "server_seed_name", None) or getattr(ctx, "seed_name", None) or ""
TEMPLATE = INSTALL_DIR / "template" / "NR_AP_template.sl2"
# 0.0.123 (staging/shippable-template, live PASS Nov 28): the release ships one game-created save from a never-used
# Steam account (one fresh "Nightfarer" in the Roundtable Hold, tutorial done, SteamID replaced by a placeholder).
# install.ps1 copies it to INSTALL_DIR\template-base; on the first /launch without a template the companion writes the
# player's SteamID64 into it (nr_save.rebind) and installs it as TEMPLATE, so no player ever needs New Game.
BASE_TEMPLATE_NAME = "base_template.sl2"
BASE_TEMPLATE_SHA256 = "a3358d40a2cc22662761d86efecdefe3e51db054a897c982fe7e3d6b735e698c"
SHIPPED_TEMPLATE_KEY = "shipped_template"


STEAM_ID64_BASE = 0x0110000100000000  # individual-account SteamID64 = this + the 32-bit account id


def steam_active_account() -> Optional[int]:
    """SteamID64 of the account the running Steam client is logged into (HKCU ActiveProcess\\ActiveUser), else None.
    me3 starts the game under that account, so its save folder is the one the game will use."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess") as key:
            account = int(winreg.QueryValueEx(key, "ActiveUser")[0])
    except (ImportError, OSError, ValueError, TypeError):
        return None
    return STEAM_ID64_BASE + account if account else None


def save_folders() -> List[Path]:
    """Every %APPDATA%\\Nightreign\\<steamid> folder that holds an NR0000.sl2 (one per Steam account on this PC)."""
    root = Path(os.environ.get("APPDATA", "")) / "Nightreign"
    return sorted(d for d in root.glob("*") if d.is_dir() and (d / "NR0000.sl2").exists()) if root.exists() else []


def save_dir() -> Optional[Path]:
    """The game's save folder: %APPDATA%\\Nightreign\\<steamid>\\ (the one holding NR0000.sl2). With several Steam
    accounts on this PC the one Steam is logged into; None if that can't
    be told (Steam not running): then /launch can't prepare the seed save and the New Game path applies."""
    dirs = save_folders()
    active = steam_active_account() if dirs else None
    if not active and len(dirs) == 1:
        return dirs[0]
    match = [d for d in dirs if active and d.name == str(active)]
    return match[0] if len(match) == 1 else None


# First launch of a seed with no template: every save the game
# creates for a new me3 savefile already holds the account's normal character in its first slot, and Continue loads
# that copy. New Game writes a fresh character to the next empty slot; Continue loads that one afterwards.
NEW_SEED_MESSAGE = ("New seed: at the title screen choose New Game (not Continue) to create this seed's Archipelago "
                    "character.")
VANILLA_COPY_MESSAGE = ("This is your vanilla character (copied by the game into the new save). Return to the title "
                        "and choose New Game.")
TEMPLATE_START_MESSAGE = "New seed: starting from your Archipelago template. At the title screen choose Continue."
TEMPLATE_SAVED_MESSAGE = ("Saved this character as your Archipelago template: future seeds start from it (just press "
                          "Continue).")
TEMPLATE_MISSED_MESSAGE = ("Archipelago template not saved: an expedition started before this character's save was "
                           "copied. The next new seed asks for New Game again; stay in the Roundtable Hold for a few "
                           "seconds before your first expedition and the client saves it then.")
TEMPLATE_QUIET_SECONDS = 5  # the seed save must be unchanged this long (and across two polls) before it is copied


def save_signature(src: Path) -> Optional[tuple]:
    """(size, mtime) of a save and its .bak; None while the main file is missing or unreadable."""
    sig = []
    for path in (src, src.with_name(src.name + ".bak")):
        try:
            st = path.stat()
            sig.append((st.st_size, st.st_mtime_ns))
        except FileNotFoundError:
            if path == src:
                return None
            sig.append(None)
        except OSError:
            return None
    return tuple(sig)


def copy_template_from(src: Path, unchanged=lambda: True) -> List[Path]:
    """Copy a seed save (+ .bak) to TEMPLATE the way /maketemplate does, but never over an existing template.
    Each file goes to a temp name first; nothing is renamed into place unless unchanged() still holds afterwards."""
    if TEMPLATE.exists():
        raise FileExistsError(str(TEMPLATE))
    TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
    pairs = [(src, TEMPLATE)]
    bak = src.with_name(src.name + ".bak")
    if bak.is_file():
        pairs.append((bak, TEMPLATE.with_name(TEMPLATE.name + ".bak")))
    temps = []
    try:
        for source, target in pairs:
            tmp = target.with_name(target.name + ".tmp")
            shutil.copy2(source, tmp)
            temps.append((tmp, target))
        if not unchanged():
            raise InterruptedError("the save changed while it was being copied")
        if TEMPLATE.exists():
            raise FileExistsError(str(TEMPLATE))
        for tmp, target in reversed(temps):  # .bak first: the main template file appears last
            os.replace(tmp, target)
        return [target for _, target in temps]
    finally:
        for tmp, _ in temps:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass


def copy_template_to_seed(target: Path) -> bool:
    """Copy the template (+ .bak) to a new seed save. False (nothing left behind) if the copy fails: the seed then
    takes the New Game path and /launch says so, instead of a Continue prompt for a save that isn't there."""
    pairs = [(TEMPLATE, target)]
    bak = TEMPLATE.with_name(TEMPLATE.name + ".bak")
    if bak.is_file():
        pairs.append((bak, target.with_name(target.name + ".bak")))
    done = []
    try:
        for source, dest in pairs:
            shutil.copy2(source, dest)
            done.append(dest)
        return True
    except OSError as e:
        for dest in done:
            try:
                dest.unlink()
            except OSError:
                pass
        logger.warning(f"Nightreign: couldn't copy your Archipelago template to this seed's save ({e}); choose New "
                       "Game at the title screen.")
        return False


def base_template_path() -> Path:
    return INSTALL_DIR / "template-base" / BASE_TEMPLATE_NAME


def template_origin_path() -> Path:
    """Marker written next to a template installed from the shipped base: its sha256 and SteamID."""
    return TEMPLATE.with_name(TEMPLATE.stem + ".origin.json")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def shipped_template_steamid() -> Optional[int]:
    """SteamID64 the template was bound to, if TEMPLATE is still the untouched copy installed from the shipped base
    (the marker's sha256 matches the file); None for a player's own template (/maketemplate or the auto-template)."""
    try:
        origin = json.loads(template_origin_path().read_text(encoding="utf-8"))
        if origin.get("source") == "base_template" and origin.get("sha256") == _sha256(TEMPLATE):
            return int(origin["steamid"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def folder_steamid(folder: Optional[Path]) -> Optional[int]:
    """The SteamID64 a %APPDATA%\\Nightreign\\<steamid64> save folder belongs to (its name), else None."""
    name = folder.name if folder else ""
    if re.fullmatch(r"7656\d{13}", name) and STEAM_ID64_BASE < int(name) < STEAM_ID64_BASE + (1 << 32):
        return int(name)
    return None


def _remove_quietly(*paths: Path) -> None:
    for p in paths:
        try:
            p.unlink()
        except OSError:
            pass


def install_base_template(sdir: Path) -> bool:
    """First /launch without a template (0.0.123): bind the shipped base template to this save folder's Steam account
    and install it as TEMPLATE (+ .bak). Only if no template exists; verified from disk (the file must unbind to the
    shipped base byte for byte). Any failure removes what was written and returns False: the New Game path applies."""
    base = base_template_path()
    if TEMPLATE.exists() or not base.is_file():
        return False
    if not companion_setting(SHIPPED_TEMPLATE_KEY, "NIGHTREIGN_AP_SHIPPED_TEMPLATE"):
        logger.info(f"Nightreign: {SHIPPED_TEMPLATE_KEY} is off, so the shipped Archipelago template is not installed.")
        return False
    sid = folder_steamid(sdir)
    if sid is None:
        logger.warning(f"Nightreign: can't tell the Steam account of {sdir}, so the shipped Archipelago template is "
                       "not installed; choose New Game at the title screen.")
        return False
    bak = TEMPLATE.with_name(TEMPLATE.name + ".bak")
    created = False
    try:
        from . import nr_save
        base_raw = base.read_bytes()
        if hashlib.sha256(base_raw).hexdigest() != BASE_TEMPLATE_SHA256:
            raise nr_save.SaveError(f"{base} is not the shipped base template (sha256 differs); reinstall")
        TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
        result = nr_save.rebind(base, sid, TEMPLATE)
        if result.status != "written":
            raise nr_save.SaveError(f"{result.status}: {result.detail}")
        created = True
        raw = TEMPLATE.read_bytes()
        if bak.read_bytes() != raw or nr_save.Save(raw, TEMPLATE.name).steamid() != sid \
                or not nr_save.is_rebound_base(raw, base_raw):
            raise nr_save.SaveError("the installed template did not verify")
        template_origin_path().write_text(json.dumps({
            "source": "base_template", "base_sha256": BASE_TEMPLATE_SHA256, "sha256": _sha256(TEMPLATE),
            "steamid": sid, "at": time.strftime("%Y-%m-%d %H:%M:%S")}), encoding="utf-8")
        if shipped_template_steamid() != sid:
            raise nr_save.SaveError("the template marker did not verify")
    except Exception as e:  # never half a template: the auto-template (New Game) path stays available
        if created:
            _remove_quietly(TEMPLATE, bak, template_origin_path())
        logger.warning(f"Nightreign: couldn't install the shipped Archipelago template ({type(e).__name__}: {e}); "
                       "choose New Game at the title screen.")
        return False
    logger.info(f"Nightreign: installed the Archipelago template for Steam account {sid} ({TEMPLATE}): every new seed "
                "starts from it, so just choose Continue at the title screen. Your NR0000.sl2 was not touched.")
    return True


def seed_from_base(target: Path, sid: int, exts=("sl2",)) -> bool:
    """A seed save for another Steam account than the installed shipped template's (several accounts on one PC):
    bind the shipped base to this account directly (target + .bak). False (nothing left behind) on any failure.
    exts: as clean_copied_character (co-op: Seamless's extension)."""
    try:
        from . import nr_save
        base = base_template_path()
        if _sha256(base) != BASE_TEMPLATE_SHA256:
            raise nr_save.SaveError("the shipped base template is missing or changed")
        result = nr_save.rebind(base, sid, target, exts=exts)
        if result.status != "written":
            raise nr_save.SaveError(f"{result.status}: {result.detail}")
        return True
    except Exception as e:
        logger.warning(f"Nightreign: couldn't build this seed's save for Steam account {sid} ({type(e).__name__}: {e});"
                       " choose New Game at the title screen.")
        return False


def game_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq nightreign.exe"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return "nightreign.exe" in out.lower()
    except Exception:
        return False


def game_running_strict() -> bool:
    """For save edits: True unless tasklist ran and showed no nightreign.exe (an unknown state counts as running)."""
    try:
        proc = subprocess.run(["tasklist", "/FI", "IMAGENAME eq nightreign.exe"], capture_output=True, text=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return True
    return proc.returncode != 0 or "nightreign.exe" in (proc.stdout or "").lower()


# Option A (0.0.120, staging/save-format/NOTES.md): the game's copy of the normal character in slot 0 of a seed save
# made from the template, and of the template itself, is removed with nr_save, so Continue is the only choice.
# Players can turn it off with clean_seed_saves = 0 in %LOCALAPPDATA%\NightreignAP\companion.ini (or /cleansaves off).
CLEAN_SAVES_KEY = "clean_seed_saves"
CLEANED_SEED_MESSAGE = ("Removed the copy of your normal character from this seed's save: it holds only your "
                        "Archipelago character. At the title screen choose Continue.")
CLEAN_FALLBACK_MESSAGE = ("Continue still loads your Archipelago character. Load Game also lists a copy of your normal "
                          "character; don't pick it (nothing is sent for it).")


def companion_ini() -> Path:
    return INSTALL_DIR / "companion.ini"


def _truthy(value: str) -> bool:
    return value.strip().strip('"').lower() not in ("0", "off", "false", "no")


def clean_seed_saves_enabled() -> bool:
    env = os.environ.get("NIGHTREIGN_AP_CLEAN_SEED_SAVES")
    if env is not None and env.strip():
        return _truthy(env)
    try:
        lines = companion_ini().read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return True
    for line in lines:
        key, sep, value = line.split("#", 1)[0].split(";", 1)[0].partition("=")
        if sep and key.strip().lower() == CLEAN_SAVES_KEY:
            return _truthy(value)
    return True


def set_clean_seed_saves(on: bool) -> Path:
    """Write clean_seed_saves into companion.ini, keeping any other lines."""
    path = companion_ini()
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        lines = ["# Nightreign Archipelago companion settings (read by the AP client, not by the game)"]
    entry = f"{CLEAN_SAVES_KEY} = {1 if on else 0}"
    out, done = [], False
    for line in lines:
        if line.split("=", 1)[0].strip().lower() == CLEAN_SAVES_KEY:
            if not done:
                out.append(entry)
                done = True
            continue
        out.append(line)
    if not done:
        out.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def save_characters(path: Path) -> Optional[List[int]]:
    """The occupied character slots of a save (read only), or None if it can't be read."""
    try:
        from . import nr_save
        occ = nr_save.Save.load(path).occupancy()
        return [i for i, used in enumerate(occ) if used]
    except Exception:
        return None


def clean_copied_character(path: Path, what: str, exts=("sl2",)):
    """Remove slot 0 (the game's copy of the normal character) from an AP save or the template, game closed only.
    Returns the nr_save.CleanResult, or None when clean_seed_saves is off. Never raises: any problem leaves the
    file as it was and the caller keeps today's behaviour. exts: the save extensions allowed (co-op: Seamless's)."""
    if not clean_seed_saves_enabled():
        logger.info(f"Nightreign: {CLEAN_SAVES_KEY} is off, so the copy of your normal character stays in {what}.")
        return None
    roots = [d for d in (save_dir(), TEMPLATE.parent) if d]  # the game's save folder and the AP template folder
    try:
        from . import nr_save
        result = nr_save.clean_vanilla_slot(path, roots, game_running_strict, exts=exts)
    except Exception as e:  # e.g. no AES backend in this Python
        from types import SimpleNamespace
        result = SimpleNamespace(ok=False, status="refused", detail=f"{type(e).__name__}: {e}", backups=[], keep=None)
    if result.status == "cleaned":
        logger.info(f"Nightreign: removed the copy of your normal character from {what} ({path.name}); Continue "
                    f"loads slot {result.keep}. Backup of the untouched file: "
                    + ", ".join(Path(b).name for b in result.backups) + ".")
    elif result.status == "already_clean":
        logger.info(f"Nightreign: {what} holds no copy of your normal character.")
    else:
        logger.warning(f"Nightreign: {what} was left as it was ({result.status}: {result.detail}). "
                       f"Set {CLEAN_SAVES_KEY} = 0 in {companion_ini()} if this keeps happening.")
    return result


# 0.0.123 (staging/save-hero-field, live PASS Nov 28): a seed save made from the template starts as the seed's starting
# Nightfarer, with that Nightfarer's default kit, so the Roundtable Hold shows them right after Continue. Players can
# turn it off with seed_save_hero = 0 in companion.ini (or NIGHTREIGN_AP_SEED_SAVE_HERO=0).
SEED_HERO_KEY = "seed_save_hero"


def companion_setting(key: str, env: str, default: bool = True) -> bool:
    value = os.environ.get(env)
    if value is not None and value.strip():
        return _truthy(value)
    try:
        lines = companion_ini().read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return default
    for line in lines:
        k, sep, v = line.split("#", 1)[0].split(";", 1)[0].partition("=")
        if sep and k.strip().lower() == key:
            return _truthy(v)
    return default


def set_seed_hero(path: Path, slot_data: dict, exts=("sl2",)):
    """Make a new seed save (copied from the template, game closed) start as the seed's starting Nightfarer.
    Returns the nr_save.HeroResult, or None when there is nothing to do. Never raises: any problem leaves the save as
    it was, and the hero guard + Character Selection path applies as before. exts: as clean_copied_character."""
    start = (slot_data or {}).get("starting_nightfarer")
    names = [nf.name for nf in NIGHTFARERS]
    if start not in names:
        return None
    if not companion_setting(SEED_HERO_KEY, "NIGHTREIGN_AP_SEED_SAVE_HERO"):
        logger.info(f"Nightreign: {SEED_HERO_KEY} is off, so this seed's save keeps your template's Nightfarer; choose "
                    f"{start} at Character Selection.")
        return None
    if (slot_data or {}).get("data_profile", "vanilla") != "vanilla":
        logger.info(f"Nightreign: this seed uses the {slot_data.get('data_profile')} game data, so its save keeps your "
                    f"template's Nightfarer; choose {start} at Character Selection.")
        return None
    roots = [d for d in (save_dir(), TEMPLATE.parent) if d]
    try:
        from . import nr_save
        result = nr_save.set_current_hero(path, roots, game_running_strict, names.index(start) + 1, require_kit=True,
                                          exts=exts)
    except Exception as e:  # e.g. no AES backend in this Python
        from types import SimpleNamespace
        result = SimpleNamespace(ok=False, status="refused", detail=f"{type(e).__name__}: {e}", backups=[])
    if result.status == "set":
        logger.info(f"Nightreign: this seed's save starts as {start} ({result.detail}); the Roundtable Hold shows "
                    f"them after Continue. Backup of the untouched file: "
                    + ", ".join(Path(b).name for b in result.backups) + ".")
    elif result.status == "already_set":
        logger.info(f"Nightreign: this seed's save already starts as {start}.")
    elif result.status == "unsupported":
        logger.info(f"Nightreign: this seed's save keeps your template's Nightfarer: its equipment can't be switched "
                    f"to {start}'s ({result.detail}). The client switches you to {start}; the Roundtable model "
                    "updates after Character Selection.")
    else:
        logger.warning(f"Nightreign: this seed's save keeps your template's Nightfarer ({result.status}: "
                       f"{result.detail}); choose {start} at Character Selection.")
    return result


def load_state(name: str) -> dict:
    """Per-seed journal. A missing file is a fresh state; a damaged one falls back to the last good copy (.bak)
    instead of silently resetting every journal."""
    p = INSTALL_DIR / "state" / f"{name}.json"
    for f in (p, p.with_suffix(".json.bak")):
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except Exception:
            logger.warning(f"Nightreign: {f.name} is damaged; trying the backup copy.")
            continue
    return {}


def save_state(name: str, state: dict) -> None:
    """Atomic: write a temp file, keep the previous good copy as .bak, then swap the new one in."""
    p = INSTALL_DIR / "state" / f"{name}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    if p.exists():
        try:
            os.replace(p, p.with_suffix(".json.bak"))
        except OSError:
            pass
    os.replace(tmp, p)


def boot_param_lines(slot_data: dict) -> list:
    """Param writes the in-game client must apply during boot (it reads boot_params.txt). The map-layout lottery reads
    its params once at startup (live-tested 2026-11-21: runtime edits never changed the roll), so pinned layouts go
    here: other patterns of each pinned set are moved to patternSetId 9999, and the random Shifting Earth weights
    (MapPatternSet rows X1/X2/X3/X5 of base Nightlords) are zeroed."""
    pins = {int(k): int(v) for k, v in (slot_data.get("pinned_patterns") or {}).items()}
    lines = []
    for tb, pin in sorted(pins.items()):
        if pin not in PATTERNS:
            continue
        pset = PATTERNS[pin][1]
        for p, v in sorted(PATTERNS.items()):
            if v[0] == tb and v[1] == pset and p != pin:
                lines += [f"LotResultMapPatternFlag {row} 20 {(tb << 16) | 9999}" for row in PATTERN_ROWS.get(p, ())]
        if tb <= 7:
            lines += [f"MapPatternSet {tb * 10 + k} 0 0" for k in (1, 2, 3, 5)]
    return lines


NRHELPER_DLL = "NightreignRandomizerHelper.dll"
NRHELPER_EXT = "nrap"  # save extension the helper uses for our seed saves: alphanumeric, short, never "sl2"


def find_nrhelper() -> Optional[Path]:
    """thefifthmatt's NightreignRandomizerHelper.dll (Nexus 277), which players install themselves:
    %LOCALAPPDATA%/NightreignAP/nrhelper/ or the NIGHTREIGN_AP_NRHELPER path (the dll or its folder)."""
    env = os.environ.get("NIGHTREIGN_AP_NRHELPER", "")
    for c in ([Path(env), Path(env) / NRHELPER_DLL] if env else []) + [INSTALL_DIR / "nrhelper" / NRHELPER_DLL]:
        if c.is_file() and c.suffix.lower() == ".dll":
            return c
    return None


def expedition_seed(slot_data: dict, seed_name: str, slot: int) -> int:
    """The slot's pinned expedition seed: rolled at generation (0.0.34+). Older pinned seeds get a stable value
    derived from the room seed and slot, so they stay unique per multiworld/slot."""
    v = int(slot_data.get("expedition_seed") or 0)
    if v:
        return v & 0xFFFFFFFF
    if slot_data.get("pinned_layouts") or slot_data.get("pinned_patterns"):
        import zlib
        return (zlib.crc32(f"nrap:{seed_name}:{slot}".encode()) & 0xFFFFFFFF) or 1
    return 0


def prepare_nrhelper(slot_data: dict, seed_name: str, slot: int, save: str, sdir: Optional[Path]) -> Optional[Path]:
    """Pinned layouts: write the helper's config (fixed seed) and make sure our seed save exists under the helper's
    extension (it keeps me3's savefile name and swaps .sl2 for saveFileExtension). Returns the dll to load."""
    seed = expedition_seed(slot_data, seed_name, slot)
    if not seed:
        return None
    dll = find_nrhelper()
    if not dll:
        logger.warning("Nightreign: pinned layouts are NOT active this session: they need thefifthmatt's "
                       "NightreignRandomizerHelper.dll (optional, not included; Nexus Mods, Elden Ring Nightreign mod "
                       f"277). Put it in {INSTALL_DIR / 'nrhelper'} and /launch again. Everything else works without it.")
        return None
    cfg = dll.with_name(dll.stem + "_config.ini")
    cfg.write_text("; Written by the Nightreign AP client on /launch (pinned layouts for this seed/slot).\n"
                   "; NightreignRandomizerHelper.dll is by thefifthmatt (Nexus Mods 277).\n"
                   f"[settings]\npatchSeed = true\nseed = 0x{seed:08X}\nsaveFileExtension = {NRHELPER_EXT}\n",
                   encoding="utf-8")
    if sdir:
        pinned, plain = sdir / f"{save}.{NRHELPER_EXT}", sdir / f"{save}.sl2"
        if not pinned.exists():
            src = plain if plain.is_file() else None
            if src:
                shutil.copy2(src, pinned)
                bak = src.with_name(src.name + ".bak")
                if bak.is_file():
                    shutil.copy2(bak, pinned.with_name(pinned.name + ".bak"))
    logger.info(f"Nightreign: pinned layouts on (expedition seed 0x{seed:08X}, save {save}.{NRHELPER_EXT}).")
    return dll


def write_boot_params(slot_data: dict) -> None:
    path = INSTALL_DIR / "boot_params.txt"
    lines = boot_param_lines(slot_data)
    try:
        if lines:
            body = "# written by the Nightreign AP client on /launch (pinned layouts)\n" + "\n".join(lines) + "\n"
            path.write_text(body, encoding="utf-8")
            logger.info(f"Nightreign: {len(lines)} pinned-layout writes queued for game start.")
        elif path.exists():
            path.unlink()  # our own file from another seed: don't pin this one
    except OSError as e:
        logger.warning(f"Nightreign: couldn't write {path}: {e}")


def set_seamless_save_tag(tag: str) -> bool:
    """Point our Seamless copy at this seed's save: save_file_extension = tag in its nrsc_settings.ini (every other
    line kept; the first original is kept as nrsc_settings.ini.before-ap). Only a Seamless inside COOP_HOME is
    changed, never another install the player uses for normal Seamless play. False (and an error) if it can't be
    set: the launch then stops, since Seamless would otherwise load another seed's save."""
    ini = SEAMLESS_DLL.parent / "nrsc_settings.ini"
    try:
        if not SEAMLESS_DLL.resolve().is_relative_to(COOP_HOME.resolve()):
            logger.error(f"Co-op seed: /launch sets Seamless Co-op's save file per seed, so it only uses its own copy "
                         f"in {COOP_HOME} (found {SEAMLESS_DLL}). Extract Seamless Co-op there (see the co-op setup) "
                         "and unset NIGHTREIGN_AP_SEAMLESS; your normal Seamless install is left alone.")
            return False
        text = ""
        if ini.is_file():  # latin-1 and newline="": every other byte (CRLF too) is written back as it was
            with open(ini, encoding="latin-1", newline="") as f:
                text = f.read()
        new = coop.with_save_extension(text, tag)
        if new != text:
            backup = ini.with_name(ini.name + ".before-ap")
            if ini.is_file() and not backup.exists():
                shutil.copy2(ini, backup)
            with open(ini, "w", encoding="latin-1", newline="") as f:
                f.write(new)
        if coop.seamless_extension(ini.read_text(encoding="latin-1")) != tag:
            raise ValueError("the setting did not read back")
    except (OSError, ValueError) as e:
        logger.error(f"Co-op seed: couldn't set Seamless Co-op's save file for this seed in {ini} ({e}). Nothing was "
                     "launched; close anything using that file and /launch again.")
        return False
    return True


def bind_seed_save(sdir: Path, name: str, ext: str, what: str) -> bool:
    """Bind a seed save this /launch prepared (sdir/name + .bak, an NR_AP_*.<ext> file) to the Steam account of its
    save folder. A save from another account (the player's own template or solo save made there, or a co-op save
    brought from another PC) fails to load: "Failed to load save data". True
    when it belongs to this account (already, or now); False (and a warning) if it couldn't be bound. Never raises.
    what: how the messages name the file."""
    here = folder_steamid(sdir)
    if here is None:
        return True  # not a Steam account folder (legacy layout): nothing to compare with
    try:
        from . import nr_save
        owner = nr_save.Save((sdir / name).read_bytes(), name).steamid()
    except Exception as e:
        # Can't read it (no AES backend, a changed save format...): keep the behaviour before this check, the copy
        # as it is, rather than turning every template start into New Game. The game decides whether it loads.
        logger.info(f"Nightreign: couldn't read the Steam account of {what} ({type(e).__name__}); it is used as it is.")
        return True
    if owner == here:
        return True
    try:
        bound = nr_save.rebind_save(sdir / name, [sdir], game_running_strict, here, exts=(ext,))
    except Exception as e:  # e.g. no AES backend in this Python: never raise out of /launch
        from types import SimpleNamespace
        bound = SimpleNamespace(ok=False, status="refused", detail=f"{type(e).__name__}: {e}")
    if bound.status == "written":
        logger.info(f"Nightreign: {what} was made on another Steam account; it now belongs to {here} (the account of "
                    "this save folder).")
    elif not bound.ok:
        logger.warning(f"Nightreign: couldn't bind {what} to Steam account {here} ({bound.detail}); choose New Game "
                       "at the title screen.")
        return False
    return True


def bind_coop_save(sdir: Path, stage: str, tag: str) -> bool:
    """bind_seed_save for this seed's prepared co-op save <save>.<tag> (launch_coop)."""
    return bind_seed_save(sdir, stage, tag, "this seed's co-op save")


def warn_foreign_coop_save(sdir: Path, live: str, stage: str) -> None:
    """A kept NR0000.<tag> is never edited. If it belongs to another Steam account (copied from another PC or
    account), the game can't load it: say so, and how /launch can bind it (read only here)."""
    here = folder_steamid(sdir)
    try:
        from . import nr_save
        owner = nr_save.Save((sdir / live).read_bytes(), live).steamid()  # Save.load refuses NR0000 names; read only
    except Exception:
        return
    if here is None or owner == here:
        return
    logger.error(f"Co-op: this seed's co-op save {live} belongs to another Steam account ({owner}), so the game can't "
                 f"load it on this one ({here}). To keep that character: close the game, rename {live} to {stage} "
                 f"(and {live}.bak to {stage}.bak; replace them if they exist), then /launch again: it is then bound "
                 "to this account and copied back.")


def promote_coop_save(sdir: Path, stage: str, tag: str) -> bool:
    """Copy this seed's prepared co-op save <save>.<tag> (+ .bak) to NR0000.<tag>, the name Seamless loads. Create
    only: an existing file is never replaced, and only a seed tag is accepted, so NR0000.sl2 / NR0000.co2 can't be
    written. False on failure (only files this call created are removed): the title then offers New Game."""
    if not coop.is_seed_tag(tag) or not stage.startswith("NR_AP_") or not stage.endswith(f".{tag}"):
        raise ValueError(f"refusing to promote {stage!r} as {tag!r}")
    pairs = [(sdir / stage, sdir / f"NR0000.{tag}")]
    if (sdir / f"{stage}.bak").is_file():
        pairs.append((sdir / f"{stage}.bak", sdir / f"NR0000.{tag}.bak"))
    created = []
    try:
        for src, dst in pairs:
            data = src.read_bytes()
            with open(dst, "xb") as f:  # "x": fails if the file exists
                created.append(dst)
                f.write(data)
            if dst.read_bytes() != data:
                raise OSError(f"{dst.name} could not be verified")
        return True
    except OSError as e:
        _remove_quietly(*created)
        logger.warning(f"Co-op: couldn't copy this seed's co-op save to NR0000.{tag} ({e}); choose New Game at the "
                       "title screen.")
        return False


def coop_new_save_prompt(ctx, action: str, cleaned=None) -> None:
    """Co-op /launch: the same up-front title-screen prompt as solo for a save that still needs verifying.
    "template": the co-op save was just made from the AP template, so Continue. "new": no save yet, so New Game; the
    game may copy the normal character into the new save (live-unverified for Seamless .co2 saves), and Continue
    would load it. A kept or copied save says nothing here: it already holds this seed's character."""
    if not getattr(ctx, "verify_new_save", False) or action not in ("template", "new"):
        return
    queue = getattr(ctx, "overlay_queue", None)
    if action == "template":
        if cleaned is not None and cleaned.ok:
            logger.info(f"Nightreign: {CLEANED_SEED_MESSAGE}")
        elif cleaned is not None:
            logger.info(f"Nightreign: {TEMPLATE_START_MESSAGE} {CLEAN_FALLBACK_MESSAGE}")
        else:
            logger.info(f"Nightreign: {TEMPLATE_START_MESSAGE}")
        hint = TEMPLATE_START_MESSAGE
    else:
        tutorial = ("New Game starts the game's tutorial. This seed has skip_tutorial on: the client marks it cleared "
                    "and asks you to quit to the title and choose Continue."
                    if (ctx.slot_data or {}).get("skip_tutorial") else
                    "New Game starts the game's tutorial; play it through to reach the Roundtable Hold.")
        logger.info(f"Nightreign: {NEW_SEED_MESSAGE} The game may copy your normal character into the new co-op "
                    "save's first slot, and Continue would load that copy (your own NR0000.sl2 is read, never "
                    "changed). Nothing is sent until a character with no Nightlord clears loads. "
                    f"{tutorial} If you have no Archipelago template yet, this character becomes it once it "
                    "reaches the Roundtable Hold, so later seeds (solo or co-op) start from it.")
        hint = NEW_SEED_MESSAGE
    if queue is not None:
        queue.append((hint, "hint"))


def launch_packages(ctx, trial):
    """me3 [[packages]] for /launch (solo and co-op alike): the Bazaar talk menu, AP icons and the seed's replaced
    set pieces. Returns (packages text, packages a hero trial must not conflict with)."""
    # The Archipelago talk menu (Small Jar Bazaar): a file package built locally by tools/talkmod (only the talk
    # script m10_00_00_00.talkesdbnd changes). Optional: without it everything else works.
    talkmod = INSTALL_DIR / "talkmod"
    icon_package = player_icons.installed(INSTALL_DIR)
    if (icon_package and (icon_package / player_icons.BADGE_MARKER).is_file()
            and player_icons.legacy_installed(talkmod)):
        try:
            talkmod = player_icons.without_legacy_icons(talkmod)
        except OSError as e:
            logger.warning(f"Using the legacy merchant icons. Could not prepare the upgraded menu: {e}")
    bnd = talkmod / "script" / "talk" / talkmenu.TALK_BND
    packages, why = "", ""
    try:
        if os.stat(str(bnd)).st_size > 0:
            packages = f'[[packages]]\nid = "nightreign-ap-menu"\npath = {json.dumps(str(talkmod))}\n\n'
        else:
            why = "its file is empty; run /buildmods again with the game closed"
    except FileNotFoundError:  # the normal case without /buildmods: not an error (fresh PC, 2026-11-28)
        why = ""
    except OSError as e:  # say exactly why (live 2026-11-22: reported missing although the file existed)
        why = f"{bnd} couldn't be read ({type(e).__name__}: {e})"
    ctx.talkmod_launched = bool(packages)
    trial_conflicts = [talkmod] if trial and packages else []
    ctx.ap_icon_launched = bool(packages) and player_icons.legacy_installed(talkmod)
    ctx.merchant_badges_launched = False
    if icon_package and not ctx.ap_icon_launched:
        packages += f'[[packages]]\nid = "nightreign-ap-icons"\npath = {json.dumps(str(icon_package))}\n\n'
        ctx.ap_icon_launched = True
        ctx.merchant_badges_launched = (icon_package / player_icons.BADGE_MARKER).is_file()
        if trial:
            trial_conflicts.append(icon_package)
    if ctx.talkmod_launched:
        logger.info("Nightreign: Archipelago menu (Small Jar Bazaar) included.")
    elif not why:
        logger.info("Nightreign: Bazaar menu not built (optional; run /buildmods with the game closed to enable "
                    "it). The Small Jar Bazaar stays vanilla.")
    else:
        logger.warning(f"Nightreign: Bazaar menu not used: {why}. The Small Jar Bazaar stays vanilla.")
    sites = replaced_set_pieces(ctx.slot_data)
    if sites:
        spkg = setpiece_package(seed_id(ctx), ctx.slot, getattr(ctx, "team", 0))
        choice = launch_setpiece_choice(spkg, sites)
        if choice in ("include", "include_old"):
            if trial:
                trial_conflicts.append(spkg)
            packages += f'[[packages]]\nid = "nightreign-ap-setpieces"\npath = {json.dumps(str(spkg))}\n\n'
            included = (spkg / "REPLACED.txt").read_text(encoding="utf-8").split()
            logger.info(f"Nightreign: replaced set pieces included ({', '.join(included)}).")
            if setpieces.SHOP_PLACEHOLDER_CLEANUP in sites and setpieces.SHOP_PLACEHOLDER_CLEANUP not in included:
                logger.info("Nightreign: this package predates the AP shop placeholder cleanup, so a bought AP "
                            "listing leaves a harmless \"Archipelago Item\" in your inventory. Close the game "
                            "and run /buildmods to add it.")
            if setpieces.NAMED_BOSS_WITNESSES in sites and setpieces.NAMED_BOSS_WITNESSES not in included:
                logger.info("Nightreign: run /buildmods with the game closed to recognize named boss kills "
                            "on repeated expedition tiles.")
        elif choice == "cleanup_only":
            logger.info("Nightreign: run /buildmods (with the game closed) to add the AP shop placeholder "
                        "cleanup. Without it a bought AP listing leaves a harmless \"Archipelago Item\" in "
                        "your inventory; the purchase and its check are unaffected.")
        elif sites == [setpieces.NAMED_BOSS_WITNESSES]:
            logger.info("Nightreign: run /buildmods with the game closed to recognize named boss kills "
                        "on repeated expedition tiles.")
        else:
            logger.warning("Nightreign: this seed replaces set pieces (" + ", ".join(sites) + ") but their package "
                           "isn't built yet: close the game, run /buildmods, then /launch again. Without it the "
                           "pickups give their normal power.")
    return packages, trial_conflicts


class NightreignCommandProcessor(ClientCommandProcessor):
    def _cmd_legacysave(self, seed: str = "") -> bool:
        """Associate an unclaimed older short-name save with this connected seed. Confirm with /legacysave <full seed>."""
        ctx = self.ctx
        current = seed_id(ctx)
        if not current or not ctx.slot:
            logger.info("Connect to the seed that owns your previous save first.")
            return False
        old = seedpaths.legacy_name(current, ctx.slot)
        if seed != current:
            logger.info(f"Only if {old} belongs to this room and AP team, close the game and other companions, "
                        f"then type /legacysave {current} before starting a new save.")
            return False
        if game_running():
            logger.info("Close Nightreign before associating an older save.")
            return False
        try:
            target = seedpaths.adopt(INSTALL_DIR, current, ctx.team or 0, ctx.slot, legacy_save_directory(old))
        except (ValueError, OSError, sqlite3.Error) as error:
            logger.error(f"Could not associate {old}: {error}")
            return False
        logger.info(f"Using {target} for this room. Reconnect before /launch.")
        return True

    def _cmd_game(self) -> bool:
        """Show the in-game client's status."""
        status = _get("/status")
        logger.info(status or f"In-game client not reachable at {DLL_URL} (is the game running through me3?)")
        return True

    def launch_coop(self, ctx, save: str, dll: Path, me3: str) -> bool:
        """Co-op seed launch: Seamless Co-op (load_early) + our DLL under me3, never start_online. Seamless only loads
        NR0000.<save_file_extension> (live 2026-11-29), so each seed gets its own extension (coop.seed_save_tag) and
        its own NR0000.<tag>; NR0000.sl2 and a player's normal NR0000.co2 are never used. A new co-op save is prepared
        as <save>.<tag> (an NR_AP_ name, so every save-editing guard applies: copy, bind to this Steam account, clean,
        starting Nightfarer), then copied once to NR0000.<tag> (create only). An existing NR0000.<tag> is never
        touched. No F9 pause (solo only) and no layout helper (pinned layouts would be host-only, not built yet)."""
        if not SEAMLESS_DLL.is_file():
            logger.error(f"Co-op seed: Seamless Co-op wasn't found at {SEAMLESS_DLL}. Extract the Seamless Co-op zip so "
                         "nrsc.dll, nrsc_settings.ini and the locale folder sit together in that folder. Don't run "
                         "nrsc_launcher.exe; /launch starts it.")
            return False
        tag = coop.seed_save_tag(save)
        if not set_seamless_save_tag(tag):
            return False
        sdir = save_dir()
        existing_dir = sdir or legacy_save_directory(save)
        names = {f.name for f in existing_dir.iterdir()} if existing_dir and existing_dir.is_dir() else set()
        live, stage = f"NR0000.{tag}", f"{save}.{tag}"
        if sdir and not TEMPLATE.exists() and not names & {live, stage, f"{save}.sl2"}:
            install_base_template(sdir)  # 0.0.123, as solo: a PC with no template gets the shipped one (once)
        action, source = coop.coop_save_source(save, tag, names, TEMPLATE.is_file())
        if action in ("template", "new"):  # a new character: check it has no Nightlord clears before syncing
            journal = load_state(save)
            journal["verify_new_save"] = True
            save_state(save, journal)
            ctx.verify_new_save = True
        cleaned = None
        made = action == "promote"
        if sdir and action == "promote" and not bind_coop_save(sdir, stage, tag):
            made = False  # the prepared file is kept as it is (it may be a player's only copy); New Game below
            action = "new"
            journal = load_state(save)
            journal["verify_new_save"] = True  # a New Game character: checked for Nightlord clears before syncing
            save_state(save, journal)
            ctx.verify_new_save = True
        if sdir and action == "keep":
            warn_foreign_coop_save(sdir, live, stage)
        if sdir and action in ("copy", "template"):
            here = folder_steamid(sdir)
            if action == "copy":
                src = sdir / source
                shutil.copy2(src, sdir / stage)
                bak = src.with_name(src.name + ".bak")
                if bak.is_file():
                    shutil.copy2(bak, sdir / f"{stage}.bak")
                made = True
            else:  # as solo 0.0.123: the template, or the shipped base bound here for another Steam account
                shipped = shipped_template_steamid()
                if shipped is not None and here is not None and here != shipped:
                    made = seed_from_base(sdir / stage, here, exts=(tag,))
                else:
                    made = copy_template_to_seed(sdir / stage)
            if made and not bind_coop_save(sdir, stage, tag):
                _remove_quietly(sdir / stage, sdir / f"{stage}.bak")  # only the copy this launch just made
                made = False
            if not made:
                action = "new"  # nothing was left behind: the New Game prompt below
            if made:
                logger.info(f"Co-op: made this seed's co-op save {live} from "
                            + ("its solo save (same character and rewards)." if action == "copy"
                               else "your template save (tutorial already done)."))
            if made and save_characters(sdir / stage) == [0]:
                # One character: the shipped template (or a seed save made from it) holds only the AP character, so
                # Option A has nothing to remove (it would refuse: "slot 0 holds the only character").
                logger.info("Nightreign: this seed's co-op save holds one character (no copy of your normal character).")
            elif made:
                # Option A for the co-op save too (R9): only the file this launch just made, before me3 starts (the
                # game is closed: /launch checked, and the cleaner checks again). A copy of an already-cleaned save is
                # "already_clean". A kept co-op save is never touched, as solo never touches an existing seed save.
                cleaned = clean_copied_character(sdir / stage, "this seed's co-op save", exts=(tag,))
                if action == "copy" and cleaned is not None and not cleaned.ok:
                    logger.info(f"Nightreign: {CLEAN_FALLBACK_MESSAGE}")
            if made and action == "template":
                set_seed_hero(sdir / stage, ctx.slot_data or {}, exts=(tag,))  # 0.0.123: the starting Nightfarer
        if sdir and made and not promote_coop_save(sdir, stage, tag):
            action = "new"
        if action == "new" or (action != "keep" and not sdir):
            logger.info("Co-op: no save for this seed yet. Start a new game in this mod profile. The client checks "
                        "for prior Nightlord clears before syncing.")
        coop_new_save_prompt(ctx, action, cleaned)
        if expedition_seed(ctx.slot_data or {}, seed_id(ctx), ctx.slot):
            logger.info("Co-op: fixed (pinned) layouts aren't supported in co-op yet; layouts are random this session.")
        packages, _ = launch_packages(ctx, None)
        profiles = INSTALL_DIR / "profiles"
        profiles.mkdir(parents=True, exist_ok=True)
        profile = profiles / f"{save}.coop.me3"
        profile.write_text(coop.coop_profile_text(save, str(SEAMLESS_DLL), str(dll), packages, tag), encoding="utf-8")
        ctx.coop_save_watch = (sdir, save, tag, time.time()) if sdir else None  # coop_check_save_written
        ctx.nrhelper_active = False
        write_boot_params({})
        logger.info(f"Co-op: Seamless Co-op is set to this seed's save {live} (save_file_extension = {tag}); your "
                    "NR0000.sl2 and any NR0000.co2 from normal Seamless play are not used.")
        target = live
        logger.info(f"Launching Nightreign co-op (Seamless Co-op, offline, save file {target}). Pick the number of "
                    "players in Seamless's menu; the companion doesn't force One player in co-op. F9 pause is solo only.")
        child_env = os.environ.copy()
        child_env["NIGHTREIGN_AP_CREDIT_SCOPE"] = currency.scope(seed_id(ctx), getattr(ctx, "team", 0), ctx.slot)
        subprocess.Popen([me3, "launch", "-p", str(profile)], cwd=str(INSTALL_DIR), env=child_env,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True

    def _cmd_launch(self, mode: str = "") -> bool:
        """Start this slot with its selected Hero Builder template. /launch stock uses the default characters once."""
        ctx = self.ctx
        if mode not in ("", "stock", "hero-trial"):
            logger.error("Use /launch to play your chosen build or /launch stock for default characters.")
            return False
        if not seed_id(ctx) or ctx.slot is None:
            logger.info("Connect to the room first, then /launch.")
            return False
        if mode != "hero-trial" and game_running():
            logger.info("Quit Nightreign to desktop, leave this client open, then enter /launch.")
            return False
        dll = INSTALL_DIR / "nr_ap_client.dll"
        me3 = find_me3()
        if not dll.is_file():
            logger.error(f"In-game client not found at {dll}. See the setup guide.")
            return False
        if not me3:
            logger.error("me3 not found. Install me3 with its official installer (me3_installer.exe from the "
                         "garyttierney/me3 GitHub releases), then restart the Archipelago Launcher. If me3 is "
                         "somewhere else, set NIGHTREIGN_AP_ME3 to the full path of me3.exe.")
            return False
        if _coop_seed(ctx):  # coop_mode: shared_slot seeds launch with Seamless Co-op (solo path below is unchanged)
            if mode == "hero-trial":
                logger.error("Hero Builder trials are solo only; use /launch on a co-op seed.")
                return False
            return self.launch_coop(ctx, context_save(ctx), dll, me3)
        from . import hero_package
        trial = None
        if (ctx.slot_data or {}).get("hero_builder") and not mappage.start():
            logger.error("Another program owns the Hero Builder port %s. Close the older Nightreign "
                         "companion, keep this slot connected, then retry /launch.", mappage.PORT)
            return False
        finale_borrowers = set()
        if not mode and (ctx.slot_data or {}).get("hero_builder"):
            builder = getattr(ctx, "hero_builder", None)
            if builder is None:
                logger.error("Hero Builder is unavailable. Reconnect to load your build, or enter /launch stock.")
                return False
            try:
                mode = builder.launch_choice()
                if mode == "stock":
                    with builder.lock:
                        finale_borrowers = {
                            recipe.get("movement") or builder.config["base"]
                            for recipe in [builder.saved, *builder.budget.get("templates", [])]
                            if recipe.get("ultimate") == "Duchess"
                        } - {"Duchess"}
            except (OSError, ValueError) as error:
                logger.error("Could not load your saved hero: %s", error)
                return False
        if mode == "hero-trial":
            try:
                hero_package.require_game_closed()
                trial = hero_package.prepare_trial(
                    getattr(ctx, "hero_builder", None), seed_id(ctx), ctx.team, ctx.slot,
                    (ctx.slot_data or {}).get("hero_builder"), ctx.received_names(), INSTALL_DIR / "hero_trials",
                    data_profile=(ctx.slot_data or {}).get("data_profile", "vanilla"))
            except (OSError, ValueError, RuntimeError) as e:
                logger.error(f"Hero Builder trial launch stopped: {e}")
                return False
        save = context_save(ctx)
        sdir = save_dir()
        # Check before either the layout helper or the tutorial template can create the seed save.
        existing_dir = sdir or legacy_save_directory(save)
        existing_plain = bool(existing_dir and (existing_dir / f"{save}.sl2").is_file())
        existing_pinned = bool(existing_dir and (existing_dir / f"{save}.{NRHELPER_EXT}").is_file())
        helper = prepare_nrhelper(ctx.slot_data or {}, seed_id(ctx), ctx.slot, save, sdir)
        ext = NRHELPER_EXT if helper else "sl2"
        target = sdir / f"{save}.{ext}" if sdir else None
        if helper and not sdir:
            logger.error("Cannot identify the active Steam save folder for this pinned campaign. Sign into Steam and retry /launch.")
            return False
        new_seed_save = bool(target and not target.exists())
        recovered_template = False
        if helper:
            from . import nr_save
            account = folder_steamid(sdir)
            if account is None or (steam_active_account() not in (None, account)):
                logger.error("Steam account changed during campaign preparation. Retry /launch.")
                return False
        if helper and target.is_file():
            journal = load_state(save)
            # Older pinned launches copied the template verbatim but recorded a New Game start.
            # Only finish template initialization when the seed file still exactly matches it.
            recovered_template = bool(journal.get("verify_new_save") and not journal.get("template_start")
                                      and TEMPLATE.is_file() and _sha256(target) == _sha256(TEMPLATE))
            bound = nr_save.rebind_save(target, [sdir], game_running_strict, account, exts=(ext,))
            if not bound.ok:
                logger.error(f"Cannot verify the pinned campaign save for this Steam account: {bound.detail}")
                return False
        if sdir is None and len(save_folders()) > 1 and not helper and (TEMPLATE.is_file()
                                                                        or base_template_path().is_file()):
            logger.warning("Nightreign: this PC has Nightreign saves for several Steam accounts and Steam doesn't say "
                           "which one is logged in, so this seed's save can't start from your Archipelago template. "
                           "Start Steam with the account you play on, close the game, and /launch again; otherwise "
                           "choose New Game at the title screen.")
        if new_seed_save and mode == "" and not TEMPLATE.exists():
            install_base_template(sdir)  # 0.0.123: the shipped template, bound to this account (once)
        use_template = bool((new_seed_save or recovered_template) and TEMPLATE.is_file())
        cleaned = None
        shipped = shipped_template_steamid() if use_template else None
        if use_template and not recovered_template:
            here = folder_steamid(sdir)
            if shipped is not None and here is not None and here != shipped:
                use_template = seed_from_base(target, here, exts=(ext,))  # another account on this PC
            else:
                use_template = copy_template_to_seed(target)
                # The player's own template may come from another Steam account on this PC: such a copy fails to
                # load. Bind it here; on failure, New Game.
                if use_template and helper:
                    bound = nr_save.rebind_save(target, [sdir], game_running_strict, folder_steamid(sdir), exts=(ext,))
                    if not bound.ok:
                        logger.error(f"Cannot prepare the pinned template: {bound.detail}")
                        return False
                elif use_template and not bind_seed_save(sdir, target.name, ext, "this seed's save"):
                    _remove_quietly(target, target.with_name(target.name + ".bak"))  # only the copy just made
                    use_template = False
        if recovered_template or (not existing_plain and not (helper and existing_pinned)):
            journal = load_state(save)
            journal["verify_new_save"] = True
            journal["template_start"] = use_template  # what /launch says: Continue (template) or New Game
            if use_template and target and target.is_file() and "result_cache_baseline" not in journal:
                from . import native_results
                try:
                    records = native_results.read_records(target)
                    journal["result_cache_baseline"] = [
                        {"serial": r["serial"], "stamp": r["stamp"]} for r in records]
                except native_results.READ_ERRORS as exc:
                    logger.info("Native Journal baseline unavailable: %s", exc)
            save_state(save, journal)
            ctx.verify_new_save = True
        if use_template and shipped is not None:
            # The shipped template holds one character, the Archipelago one: nothing for Option A to remove.
            logger.info("Nightreign: this seed's save starts from the shipped Archipelago template (one character, no "
                        "copy of your normal character).")
        elif use_template:
            # Option A: the new seed save only, before me3 starts (the game is closed: checked above and again here).
            cleaned = clean_copied_character(target, "this seed's save", exts=(ext,))
        if use_template:
            # 0.0.123: then the seed's starting Nightfarer (and their default kit), with the same game-closed rules.
            set_seed_hero(target, ctx.slot_data or {}, exts=(ext,))
        if getattr(ctx, "verify_new_save", False):
            # Still unverified: a new save, or one whose New Game hasn't happened yet (e.g. Continue last time).
            queue = getattr(ctx, "overlay_queue", None)
            if load_state(save).get("template_start"):
                if cleaned is not None and cleaned.ok:
                    logger.info(f"Nightreign: {CLEANED_SEED_MESSAGE}")
                elif cleaned is not None:
                    logger.info(f"Nightreign: {TEMPLATE_START_MESSAGE} {CLEAN_FALLBACK_MESSAGE}")
                else:
                    logger.info(f"Nightreign: {TEMPLATE_START_MESSAGE}")
                if queue is not None:
                    queue.append((TEMPLATE_START_MESSAGE, "hint"))
            else:
                tutorial = ("New Game starts the game's tutorial. This seed has skip_tutorial on: the client marks "
                            "it cleared and asks you to quit to the title and choose Continue."
                            if (ctx.slot_data or {}).get("skip_tutorial") else
                            "New Game starts the game's tutorial; play it through to reach the Roundtable Hold.")
                once = ("No usable template was available for this pinned campaign." if helper else
                        "You only need New Game once: when the new character reaches the Roundtable Hold, the client "
                        "saves it as your Archipelago template and later seeds start from it: for every new seed "
                        "after this one, just press Continue.")
                logger.info(f"Nightreign: {NEW_SEED_MESSAGE} The game copies your normal character into the new "
                            "save's first slot, and Continue would load that copy (your own NR0000.sl2 is read, "
                            "never changed). Nothing is sent until a character with no Nightlord clears loads. "
                            f"{tutorial} {once}")
                if queue is not None:
                    queue.append((NEW_SEED_MESSAGE, "hint"))
        profiles = INSTALL_DIR / "profiles"
        profiles.mkdir(parents=True, exist_ok=True)
        profile = profiles / (f"{save}.hero-{trial.nonce}.me3" if trial else f"{save}.me3")
        natives = f'[[natives]]\npath = {json.dumps(str(dll))}\n'
        nrpause = INSTALL_DIR / "nrpause" / "nrpause.dll"  # optional: "Pause The Game" by Tom Clark (MIT)
        if nrpause.is_file():
            natives += f'\n[[natives]]\npath = {json.dumps(str(nrpause))}\n'
        if helper:  # thefifthmatt's NightreignRandomizerHelper: fixed expedition seed = pinned layouts
            natives += f'\n[[natives]]\npath = {json.dumps(str(helper))}\n'
        packages, trial_conflicts = launch_packages(ctx, trial)
        if trial:
            try:
                hero_package.check_package_conflicts(trial, trial_conflicts)
            except ValueError as e:
                logger.error(f"Hero Builder trial launch stopped: {e}")
                return False
            packages += f'[[packages]]\nid = "nightreign-ap-hero-trial"\npath = {json.dumps(str(trial.package))}\n\n'
        if (finale_borrowers and existing_plain and target and ext == "sl2"
                and (ctx.slot_data or {}).get("data_profile", "vanilla") == "vanilla"):
            from . import nr_save
            repaired = nr_save.restore_finale_props(target, [sdir], game_running_strict, finale_borrowers)
            if not repaired.ok:
                logger.error("Could not restore the default ultimate art prop: %s", repaired.detail)
                return False
            if repaired.status == "set":
                logger.info("Restored the default ultimate art prop.")
        profile.write_text(
            'profileVersion = "v1"\n'
            f'savefile = "{save}.sl2"\n\n'
            '[[supports]]\ngame = "nightreign"\n\n' + packages + natives, encoding="utf-8")
        ctx.nrhelper_active = bool(helper)
        # The old param-rewrite pins never changed the roll; only use them when the seed helper isn't running.
        write_boot_params({} if helper else (ctx.slot_data or {}))
        logger.info(f"Launching Nightreign (offline, save file {save}.{ext}) ...")
        child_env = os.environ.copy()
        child_env["NIGHTREIGN_AP_CREDIT_SCOPE"] = currency.scope(seed_id(ctx), getattr(ctx, "team", 0), ctx.slot)
        # Only an Applied template that borrows Necromancy names its owner; every other launch clears it.
        child_env.pop(hero_package.NECROMANCY_ENV, None)
        if trial:
            child_env[hero_package.NONCE_ENV] = trial.nonce
            if trial.necromancy:
                child_env[hero_package.NECROMANCY_ENV] = str(trial.necromancy)
        elif mode == "stock":
            child_env[hero_package.NONCE_ENV] = STOCK_HERO_NONCE
        else:
            child_env.pop(hero_package.NONCE_ENV, None)
        subprocess.Popen([me3, "launch", "-p", str(profile)], cwd=str(INSTALL_DIR), env=child_env,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ctx.hero_trial_ticket = trial
        ctx.last_launched_hero_trial = trial
        if trial:
            logger.info("Launching your Hero Builder template (%s).",
                        ", ".join(trial.applied_parts))
            if trial.movement_anchor:
                logger.info("After Continue, choose %s in Character Selection in the Roundtable Hold.",
                            trial.movement_anchor)
        return True

    def _cmd_maketemplate(self) -> bool:
        """Save this seed's save as the template for future seeds (do it right after the tutorial, game closed)."""
        ctx = self.ctx
        if not seed_id(ctx) or ctx.slot is None:
            logger.info("Connect to the room first.")
            return False
        if game_running():
            logger.info("Close Nightreign first (so the save file is complete), then /maketemplate.")
            return False
        sdir = save_dir()
        save = context_save(ctx)
        # co-op seeds play NR0000.<seed tag> (Seamless's name for this seed's save; read only here)
        name = f"NR0000.{coop.seed_save_tag(save)}" if _coop_seed(ctx) else f"{save}.sl2"
        src = sdir / name if sdir else None
        if not src or not src.is_file():
            logger.error("This seed's save file wasn't found. Play it once with /launch first.")
            return False
        TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, TEMPLATE)
        if src.with_name(src.name + ".bak").is_file():
            shutil.copy2(src.with_name(src.name + ".bak"), TEMPLATE.with_name(TEMPLATE.name + ".bak"))
        logger.info(f"Template saved ({TEMPLATE}). New seeds will start from it.")
        return True

    def _cmd_cleansaves(self, mode: str = "") -> bool:
        """/cleansaves on|off: remove the game's copy of your normal character from new seed saves (default on)."""
        if mode.lower() in ("on", "off"):
            path = set_clean_seed_saves(mode.lower() == "on")
            logger.info(f"{CLEAN_SAVES_KEY} = {1 if mode.lower() == 'on' else 0} (saved in {path}).")
        elif mode:
            logger.info("Use /cleansaves on or /cleansaves off.")
            return False
        logger.info(f"{CLEAN_SAVES_KEY} is {'on' if clean_seed_saves_enabled() else 'off'}: new seed saves made from "
                    "your template " + ("have the copy of your normal character removed (game closed, with a "
                                        ".pre-clean backup)." if clean_seed_saves_enabled() else "keep it."))
        return True

    def _cmd_buildmods(self, *args: str) -> bool:
        """With the game closed, build the optional Bazaar menu, compass art and this connected slot's reward changes.
        Needs esdtool (download it yourself: github.com/thefifthmatt/ESDLang) in %LOCALAPPDATA%\\Programs\\esdtool.
        Optional: esdtool=<path to esdtool.exe>  game=<path to the Nightreign Game folder>"""
        from . import localmods
        opts = dict(a.split("=", 1) for a in args if "=" in a)
        if game_running():
            logger.info("Close Nightreign first (the menu is loaded at launch), then /buildmods.")
            return False
        if not _BUILD_LOCK.acquire(blocking=False):  # one build at a time: they share the scratch folders
            logger.info("/buildmods is already running; wait for it to finish.")
            return False

        sites = replaced_set_pieces(self.ctx.slot_data)
        level_unlocks = bool((self.ctx.slot_data or {}).get("level_unlocks"))
        spkg = setpiece_package(seed_id(self.ctx), self.ctx.slot, getattr(self.ctx, "team", 0)) if sites else None

        def work() -> None:
            try:
                ok = localmods.build_talk_menu(INSTALL_DIR / "talkmod", INSTALL_DIR / "build", logger.info,
                                               opts.get("game", ""), opts.get("esdtool", ""))
                if level_unlocks:  # Pain: Level Unlocks: the grace "Already at highest level" prompt
                    localmods.build_grace_gate(INSTALL_DIR / "talkmod", INSTALL_DIR / "build", logger.info,
                                               opts.get("game", ""), opts.get("esdtool", ""))
                if sites and spkg is not None:  # set_piece_roles: this seed's replaced set pieces
                    from . import setpieces
                    game = localmods.find_game(opts.get("game", ""))
                    esd = localmods.find_esdtool(opts.get("esdtool", "")) if "crater" in sites else None
                    if game is None:
                        logger.error("Set pieces: Nightreign wasn't found (/buildmods game=<path to ...\\Game>).")
                    elif "crater" in sites and esd is None:
                        logger.error("Set pieces: this seed replaces the Crater anvil reward, which needs esdtool "
                                     "(optional, not included; see 'Optional helpers' in PLAY.md). The seed's reward "
                                     "changes were not built: install esdtool and run /buildmods again. Without them "
                                     "the pickups give their normal power.")
                    else:
                        setpieces.build_for_seed(sites, spkg, INSTALL_DIR / "build" / "setpieces", logger.info,
                                                 game, esd, localmods.extract)
                game = localmods.find_game(opts.get("game", ""))
                if game:
                    try:
                        player_icons.build(INSTALL_DIR, game, logger.info)
                    except (OSError, ValueError, RuntimeError) as error:
                        logger.error("Compass icon build failed: %s. Run /buildmods again after correcting the error.", error)
            except Exception as e:  # report, never crash the client
                ok = False
                logger.error(f"/buildmods failed: {e}")
            finally:
                _BUILD_LOCK.release()
            if ok:
                logger.info("Bazaar menu built. Its entries depend on this slot's settings.")
            logger.info("/buildmods finished. Review the component messages above before /launch.")

        threading.Thread(target=work, daemon=True).start()
        logger.info("Building local mods from your game files ...")
        return True

    def _cmd_map(self) -> bool:
        """Open the map page: this expedition's POIs and which still hold checks."""
        url = mappage.start()
        if not url:
            logger.error(f"Map page port {mappage.PORT} is in use (another Nightreign client open?).")
            return False
        import webbrowser
        webbrowser.open(url)
        logger.info(f"Map page: {url}")
        return True

    def _cmd_mapinfo(self, level: str = "") -> bool:
        """Set how much the map page shows: off, presence, category, check, full (no argument = show current)."""
        if not level:
            cur = self.ctx.map_level or (self.ctx.slot_data or {}).get("map_info_level", "full")
            logger.info(f"Map info level: {cur}. Choices: {', '.join(layout.LEVELS)}.")
            return True
        if level not in layout.LEVELS:
            logger.info(f"Unknown level '{level}'. Choices: {', '.join(layout.LEVELS)}.")
            return False
        self.ctx.map_level = level
        self.ctx.layout_key = None  # re-announce with the new level
        if getattr(self.ctx, "_layout_frame", None):
            self.ctx.publish_layout(*self.ctx._layout_frame)
        logger.info(f"Map info level set to {level} (this session).")
        return True

    def _cmd_mapheight(self, band: str = "all") -> bool:
        """Great Hollow elevation window. Use all or a 25-metre band start, for example /mapheight -750."""
        result = self.ctx.set_hollow_band(band)
        logger.info(result["message"])
        return result["ok"]

    def _cmd_markers(self, icon: str = "") -> bool:
        """EXPERIMENTAL in-game map markers: '/markers <icon id>' puts that badge icon on every POI that holds an open
        check this run (WorldMapPointParam row = slot, variationIconId u16 @ +0x54); '/markers off' restores them."""
        ctx = self.ctx
        if icon == "off":
            restored = 0
            for row, word in list(ctx.marker_orig.items()):
                if _get(f"/paramset?name=WorldMapPointParam&id={row}&off={MARKER_OFF}&u32={word}"):
                    restored += 1
                    del ctx.marker_orig[row]
            logger.info(f"Markers removed from {restored} map points.")
            return True
        if not icon.isdigit():
            logger.info("Usage: /markers <icon id> (try ids from SmallBaseMapVariationParam, e.g. 42600) | /markers off")
            return False
        slots = [p["slot"] for p in mappage.STATE.get("pois", []) if p.get("open_checks") and not p.get("killed")]
        done = 0
        for slot in slots:
            dump = _get(f"/paramrow?name=WorldMapPointParam&id={slot}")
            word = None
            for line in (dump or "").splitlines():
                parts = line.split("\t")
                if parts and parts[0] == f"{MARKER_OFF:#06x}":
                    word = int(parts[1])
            if word is None:
                continue
            ctx.marker_orig.setdefault(slot, word)
            new = (word & 0xFFFF0000) | (int(icon) & 0xFFFF)
            if _get(f"/paramset?name=WorldMapPointParam&id={slot}&off={MARKER_OFF}&u32={new}"):
                done += 1
        logger.info(f"Badge {icon} set on {done}/{len(slots)} check POIs. Open the in-game map to look; "
                    f"'/markers off' restores.")
        return True

    def _cmd_abilitymode(self, which: str = "", hold: str = "") -> bool:
        """ability_locks test helper: '/abilitymode skill zero|max' or '/abilitymode ult zero|max' picks how a locked
        cooldown is held (whichever keeps it unusable). No arguments: show the current values from the game."""
        ctx = self.ctx
        save = context_save(ctx)
        st = load_state(save)
        modes = dict(st.get("ability_hold", ABILITY_HOLD_DEFAULT))
        if which in modes and hold in ("zero", "max", "flag"):
            modes[which] = hold
            st["ability_hold"] = modes
            save_state(save, st)
            ctx.ability_sent = None  # re-apply on the next sync
            logger.info(f"Ability hold: {modes} (applies within a couple of seconds).")
        else:
            logger.info(f"Ability hold: {modes}. Game: {_get('/abilities') or 'in-game client not reachable'}. "
                        "Usage: /abilitymode skill|ult zero|max|flag")
        return True

    def _cmd_relics(self) -> bool:
        """Open the relic builder page (relic_mode: relic_builder)."""
        url = mappage.start()
        if not url:
            logger.error(f"Map page port {mappage.PORT} is in use.")
            return False
        import webbrowser
        webbrowser.open(url + "relics")
        api = mappage.RELIC_API
        if api:
            snap = api.snapshot(with_murk=False)
            logger.info(f"Relic builder: {url}relics. Builds available: {snap['counts']['available']}, "
                        f"unlocked groups: {', '.join(snap['groups']) or 'none'}"
                        + ("" if snap["enabled"] else " (relic_builder is OFF for this seed)"))
        return True

    def _cmd_armory(self) -> bool:
        """Open the Armory page (option armory): pick each Nightfarer's starting loadout from your unlocks."""
        url = mappage.start()
        if not url:
            logger.error(f"Map page port {mappage.PORT} is in use.")
            return False
        import webbrowser
        webbrowser.open(url + "armory")
        api = mappage.ARMORY_API
        if api:
            snap = api.snapshot()
            n = sum(len(v) for v in snap["unlocked"].values())
            logger.info(f"Armory: {url}armory. {n} unlocks, {snap['slots']} slots"
                        + ("" if snap["enabled"] else " (the Armory is OFF for this seed)"))
        return True

    def _cmd_overlay(self, mode: str = "", value: str = "") -> bool:
        """In-game overlay: '/overlay all' relays every message, '/overlay mine' only yours (default), '/overlay
        off' / '/overlay on' hides/shows it (F8 in-game does the same). Display (this game session; set the
        overlay_* keys in nr_ap_client.ini to keep them): '/overlay alpha 0.3', 'x 12', 'y 12', 'width 560',
        'lines 10', 'fade 20' (seconds, 0 = never), 'progress on|off'. Mini-map: 'minimap on|off' (F7),
        'mapdetail 0-4' (0 only you, 1 + open checks, 2 + bosses, 3 every spot, 4 + legend), 'mapzoom 1|2|4'
        (2/4 follow you; F6 cycles), 'mapalpha 0.3' (map background), 'mapsize 260'."""
        settings = {"alpha": "alpha", "x": "x", "y": "y", "width": "width", "lines": "lines", "fade": "fade",
                    "mapdetail": "mapdetail", "mapzoom": "mapzoom", "mapalpha": "mapalpha"}
        if mode in settings and value:
            r = _get(f"/overlay?{settings[mode]}={urllib.parse.quote(value)}")
            logger.info(f"Overlay {mode} = {value}: {r or 'in-game client not reachable'}")
            return True
        if mode == "minimap" and value in ("on", "off"):
            _get(f"/overlay?minimap={1 if value == 'on' else 0}")
            logger.info(f"Overlay mini-map {value} (F7 in game toggles it too).")
            return True
        if mode == "mapsize" and value.isdigit():
            _get(f"/overlay?mapsize={value}")
            return True
        if mode == "progress" and value in ("on", "off"):
            _get(f"/overlay?showprogress={1 if value == 'on' else 0}")
            logger.info(f"Overlay progress line {value}.")
            return True
        if mode in ("all", "mine"):
            self.ctx.overlay_all = mode == "all"
            logger.info(f"Overlay shows {'every message' if mode == 'all' else 'messages involving you'}.")
        elif mode in ("on", "off"):
            _get(f"/overlay?show={1 if mode == 'on' else 0}")
            logger.info(f"Overlay {mode}.")
        else:
            r = _get("/overlay")
            logger.info(f"Overlay: {r or 'in-game client not reachable'}. Usage: /overlay all|mine|on|off, "
                        "/overlay alpha|x|y|width|lines|fade|mapsize|mapdetail|mapzoom|mapalpha <n>, "
                        "/overlay progress|minimap on|off")
        return True

    def _cmd_receipts(self, kind: str = "", ordinal: str = "", decision: str = "") -> bool:
        """List uncertain currency credits. After checking the balance/log, /receipts murk 3 paid (or retry)."""
        ctx = self.ctx
        if not seed_id(ctx) or ctx.slot is None:
            logger.info("Connect to the seed first.")
            return False
        owner = currency.scope(seed_id(ctx), ctx.team, ctx.slot)
        journal = currency.Journal(INSTALL_DIR / "state")
        pending = journal.pending(owner)
        if not (kind or ordinal or decision):
            for k, count, _, value in pending:
                logger.info("Pending %s #%d (+%d).", k, count + 1, value)
            if not pending:
                logger.info("No unconfirmed currency receipts for this slot.")
            return True
        row = next((r for r in pending if r[0] == kind and str(r[1] + 1) == ordinal), None)
        if row is None or decision not in ("paid", "retry"):
            logger.info("Use /receipts, then /receipts <kind> <number> paid|retry for a listed credit.")
            return False
        status = json.loads(_get("/status") or "{}")
        if status.get("credit_scope") != owner or not status.get("credit_session") or status["credit_session"] == row[2]:
            logger.info("Recovery requires a new /launch for this seed. A running original session retries automatically.")
            return False
        ok = journal.finish(owner, kind, row[1], row[2], decision == "paid")
        logger.info("Recovery decision recorded." if ok else "Receipt state changed. Check /receipts again.")
        return ok

    def _cmd_checks(self, kind: str = "") -> bool:
        """Show progress by type. Use /checks expedition for current targets, or /checks heroes for Nightfarer pairs."""
        if kind.strip().lower() == "expedition":
            frame = mappage.STATE or {}
            for spot in frame.get("pool", []):
                logger.info(f"{'Done' if spot['done'] else 'Open'}  {spot['label']} -> {spot['where']}")
            if not frame.get("pool"):
                logger.info("No expedition targets are visible. Enter an expedition with open checks and map information enabled.")
            return True
        if kind.strip().lower() == "heroes":
            pairs = (self.ctx.slot_data or {}).get("nightfarer_wins", {}).values()
            lines = [f"{'Done' if loc in self.ctx.checked_locations else 'Open'}  {ID_TO_LOCATION[loc]}"
                     for loc in sorted(pairs) if loc in ID_TO_LOCATION]
            logger.info("\n".join(lines) or "This seed has no assigned Nightfarer victories.")
            return True
        p = self.ctx.progress()
        lines = [f"Checks: {p['done']}/{p['total']}"]
        lines += [f"  {cat}: {d}/{t}" for cat, (d, t) in sorted(p["checks"].items())]
        names = {"field": "Field bosses", "night": "Night bosses", "evergaol": "Evergaols", "flask": "Flask charges",
                 "rise": "Sorcerer's Rises", "castle_basement": "Castle basement bosses",
                 "castle_rooftop": "Castle rooftop bosses", "condemned": "Night's Condemned",
                 "ruins": "Ruins", "great_church": "Great churches", "camp": "Camps",
                 "fort": "Forts", "chest": "Buried treasure chests", "poi_boss": "POI bosses defeated"}
        if p["counters"]:
            lines.append("Counters: " + ", ".join(f"{names.get(k, k)} {milestone_progress(v, n)}" for k, (v, n) in p["counters"].items()))
        if p.get("activity"):
            lines.append("Lifetime totals without a milestone: " + ", ".join(
                f"{names.get(k, k)} {v}" for k, v in p["activity"].items()))
        logger.info("\n".join(lines))
        return True

    def _cmd_depth(self, value: str = "") -> bool:
        """Deep of Night depth: '/depth' shows the unlocked range, '/depth N' plays depth N from the next departure,
        '/depth max' follows the highest unlocked depth (the default)."""
        ctx = self.ctx
        dn = (ctx.slot_data or {}).get("deep_of_night")
        if not dn:
            logger.info("This seed has no Deep of Night options.")
            return False
        lo, hi = ctx.depth_range()
        pending = getattr(ctx, "don_choice_pending", None)
        cur = pending if pending is not None else load_state(context_save(ctx)).get("don_choice")
        if not value:
            logger.info(f"Deep of Night ({dn.get('depth_model')}): depths {lo}-{hi} unlocked (limit "
                        f"{dn['depth_limit']}). Next run: Depth {deepnight.chosen_depth(lo, hi, cur)} "
                        f"({'highest unlocked' if cur in (None, 'max') else 'your choice'}). "
                        + ("/depth N or /depth max to change." if lo < hi else "Nothing to choose yet."))
            return True
        choice, err = deepnight.parse_choice(value, lo, hi)
        if err:
            logger.info(err)
            return False
        ctx.don_choice_pending = choice
        logger.info("Deep of Night: next runs at "
                    + ("the highest unlocked depth" if choice == "max" else f"Depth {choice}")
                    + ". It applies before your next departure (a run in progress keeps its depth).")
        return True

    def _cmd_results(self, count: str = "10") -> bool:
        """Show recorded expeditions; /results native opens the detailed offline save view."""
        if count.strip().lower() == "native":
            from . import native_results
            import webbrowser
            ctx = self.ctx
            if not ctx.slot or _coop_seed(ctx):
                logger.info("Open this command from the solo campaign's connected client.")
                return False
            name = context_save(ctx)
            path = native_result_save(ctx)
            if path is None:
                logger.info("Launch this solo seed to identify its active modded save.")
                return False
            try:
                state = load_state(name)
                rows = native_results.seed_records(native_results.read_records(path),
                                                   state.get("results", []), state.get("result_cache_baseline"))
                output = INSTALL_DIR / "state" / (name + "-results.html")
                output.parent.mkdir(parents=True, exist_ok=True)
                native_results.write_report(output, rows, str(ctx.auth))
            except native_results.READ_ERRORS as exc:
                logger.error("Unable to open native results: %s", exc)
                return False
            webbrowser.open(output.resolve().as_uri())
            logger.info("Offline native results (%d records): %s", len(rows), output)
            return True
        hist = load_state(context_save(self.ctx)).get(deepnight.HISTORY_KEY, [])
        if not hist:
            logger.info("No finished expeditions recorded for this seed yet.")
            return True
        n = int(count) if count.isdigit() else 10
        sm = deepnight.summary(hist)
        head = (f"Results: {sm['runs']} runs, {sm['wins']} wins (Deep of Night {sm['don_wins']}/{sm['don_runs']})"
                + (f", {sm['quits']} quit out" if sm.get("quits") else ""))
        logger.info("\n".join([head] + ["  " + deepnight.describe(e) for e in hist[-n:][::-1]]))
        return True

    def _cmd_coop(self, what: str = "", *value: str) -> bool:
        """Co-op seeds: /coop (status), /coop report (every version and file hash, to send to the host),
        /coop name <name>, /coop seat <1-6|none>, /coop level on|off|default (your own Level Unlocks override, D2)."""
        ctx = self.ctx
        if not ctx.coop:
            logger.info("Co-op: this seed isn't a co-op seed (coop_mode: shared_slot), or you're not connected.")
            return True
        ident, arg = ctx.coop.identity, " ".join(value).strip()
        if what == "report":
            others = coop.online_others(ctx.coop.cache.get(ctx.coop.k("players")), ctx.coop.pid, ctx.coop.now())
            verdict, why = ctx.coop.gate(ctx.slot_data or {})
            lines = coop.build_report(ctx.coop.build, ctx.slot_data or {}, others, ident)
            lines.append(f"  same-build check: {verdict}" + "".join(f"\n    - {r}" for r in why))
            lines.append(f"  files: DLL {INSTALL_DIR / 'nr_ap_client.dll'}; Seamless {SEAMLESS_DLL}; "
                         f"APWorld {apworld_file() or 'source folder'}")
            logger.info("\n".join(lines))
            return True
        if what == "host":
            ctx.coop.claim_host()
            asyncio.create_task(ctx.coop_flush())
            logger.info("Co-op: you're now the party's host (the one who picks the expedition). Others see it on "
                        "/coop. Only the host can /coop kick or /coop allow.")
            return True
        if what in ("kick", "allow"):
            pid = ctx.coop.find_player(arg) if arg else None
            if not pid:
                logger.info(f"Co-op: no single player named {arg!r} in this party (see /coop for names).")
                return False
            if not ctx.coop.kick(pid, lift=(what == "allow")):
                logger.info("Co-op: only the party's host can do that (the host types /coop host first).")
                return False
            asyncio.create_task(ctx.coop_flush())
            logger.info(f"Co-op: {arg} " + ("removed from the party (their companion pauses)." if what == "kick"
                                            else "may play again."))
            return True
        if what == "fresh":  # the held save is this player's own (not played on another PC): pay everything
            if not ctx.coop.store.pop("resume_hold", None):
                logger.info("Co-op: nothing is on hold; rewards are already being paid on this PC.")
                return True
            ctx.coop_persist()
            logger.info("Co-op: payouts released. This PC pays every reward the slot has received into this save.")
            return True
        if what == "resume":  # D7: this PC's save was copied from another PC where you played as <name>
            if game_running():
                logger.info("Co-op: close Nightreign first, then /coop resume <name> (before /launch).")
                return False
            pid, ledger, why = ctx.coop.resume_candidate(arg)
            if not pid:
                logger.info(f"Co-op: can't resume: {why}.")
                return False
            save = context_save(ctx)
            owner = currency.scope(seed_id(ctx), ctx.team, ctx.slot)
            journal = currency.Journal(INSTALL_DIR / "state")
            state = load_state(save)
            done = []
            held = []
            for kind, paid in sorted(ledger.items()):
                if kind in currency.KINDS:
                    now_paid = journal.resume(owner, kind, paid)
                    state[currency.KINDS[kind]] = max(int(state.get(currency.KINDS[kind], 0)), now_paid)
                    done.append(f"{kind} #{now_paid}")
                    if now_paid < int(paid):
                        held.append(f"{kind} (kept at #{now_paid}, the old PC had #{int(paid)})")
            save_state(save, state)
            relic = load_state(save + ".relics")  # Relic Builder builds used / bought in the copied save
            for kind in ("relic_builds_used", "relic_builds_bought"):
                if int(ledger.get(kind, 0)) > int(relic.get(kind, 0) or 0):
                    relic[kind] = int(ledger[kind])
                    done.append(f"{kind.replace('relic_builds_', 'relic builds ')} {relic[kind]}")
            if relic:
                relic.setdefault("migrated", True)
                save_state(save + ".relics", relic)
            old = (ctx.coop.cache.get(ctx.coop.k("players")) or {}).get(pid) or {}
            ident.update(player_id=pid, name=old.get("name", ident.get("name")), named=True)
            coop.save_identity(COOP_IDENTITY, ident)
            if ctx.coop.store.pop("resume_hold", None):
                ctx.coop_persist()  # payouts resume from the old PC's counts
            logger.info(f"Co-op: resumed as {ident['name']}. Rewards already in the copied save: {', '.join(done) or 'none'}"
                        ". Reconnect the client (or restart it), then /launch.")
            if held:  # R6 P2: Journal.resume never raises a count while a receipt is unresolved
                logger.warning("Co-op: not resumed for " + ", ".join(held) + ": a receipt on this PC is unresolved. "
                               "Check /receipts, then type /coop resume again.")
            return True
        if what == "sync":  # D22: catch up now (re-read the party, resend this run's contributions)
            ctx.coop.on_connected()
            asyncio.create_task(ctx.coop_flush())
            logger.info("Co-op: re-reading the party's progress and resending this run's contributions.")
            return True
        if what == "name" and coop.clean_name(arg):
            ident["name"], ident["named"] = coop.clean_name(arg), True
        elif what == "seat":
            ident["seat"] = int(arg) if arg.isdigit() and 1 <= int(arg) <= 6 else None
        elif what == "level" and arg in ("on", "off", "default"):
            # per seed (D21): one seed's override never applies to another co-op seed on this PC
            by_seed = dict(ident.get("seed_overrides") or {})
            overrides = dict(by_seed.get(seed_id(ctx)) or {})
            if arg == "default":
                overrides.pop("level_unlocks", None)
            else:
                overrides["level_unlocks"] = arg == "on"
            by_seed[seed_id(ctx)] = overrides
            ident["seed_overrides"] = by_seed
            ctx.native_cap_sent = None  # re-apply the cap on the next sync
        elif what:
            logger.info("Co-op: use /coop, /coop report, /coop name <name>, /coop seat <1-6|none>, "
                        "/coop level on|off|default, /coop host, /coop kick|allow <name>, /coop sync, "
                        "/coop resume <old name>, /coop fresh.")
            return False
        if what:
            coop.save_identity(COOP_IDENTITY, ident)
            ctx.coop.heartbeat(force=True)
            asyncio.create_task(ctx.coop_flush())
        st = ctx.coop.store
        totals = ctx.coop.totals(load_state(context_save(ctx)).get("counters") or {})
        players = ctx.coop.cache.get(ctx.coop.k("players")) or {}
        online = coop.online_others(players, ctx.coop.pid, ctx.coop.now())
        verdict, why = ctx.coop.gate(ctx.slot_data or {})
        logger.info("\n".join([
            f"Co-op: you are {ident.get('name')} (seat {ident.get('seat') or '-'}, id {ctx.coop.pid}).",
            f"  Level Unlocks for you: {'on' if ctx.coop_level_capped() else 'off'}",
            f"  Party online now: {', '.join(o.get('name', '?') for o in online) or 'nobody else'}"
            f" ({len(players)} ever seen). {ctx.coop_party_line()}",
            f"  Host: {(players.get(ctx.coop.host()) or {}).get('name', '-') if ctx.coop.host() else 'nobody yet (/coop host)'}",
            f"  Current run: {st.get('run') or st.get('proposed') or 'none (in the Roundtable)'}",
            "  Pooled: " + ", ".join(f"{k} {totals.get(k, 0)}" for k in coop.POOLED),
            f"  Same-build check: {verdict}" + "".join(f"\n    - {r}" for r in why)]))
        return True

    def _cmd_layout(self) -> bool:
        """Print the detected map layout and its boss POIs."""
        logger.info(layout.text_summary(mappage.STATE))
        return True


class NightreignContext(CommonContext):
    game = GAME
    items_handling = 0b111  # remote items, own items, starting inventory
    command_processor = NightreignCommandProcessor
    # Co-op defaults at class level too, so test fixtures that skip __init__ still see a solo context (R2).
    coop = None
    coop_blocked = False
    coop_gate_last = None
    coop_room_time = None
    coop_refreshed = 0.0
    running_profile = None

    def __init__(self, server_address: Optional[str], password: Optional[str]) -> None:
        super().__init__(server_address, password)
        self.slot_data: Optional[dict] = None
        self.location_flags: Dict[int, int] = {}
        self.shop_assigned: Dict[str, Dict[int, int]] = {}  # shop -> {slot: borrowed ShopLineupParam row}
        self.shop_texts: Dict[int, tuple] = {}  # placeholder goods id -> (name, info, caption) written
        self.shop_icons = False
        self.shop_text_failed = False
        self.shop_session: Optional[str] = None  # game session (flag_man) the shop/menu bookkeeping belongs to
        self.ordinary_icon_rows = set()
        self.ordinary_icon_sent = {}
        self.shop_touched: Set[int] = set()  # rows that may hold non-vanilla values (written, not yet restored)
        self.talkmod_launched = False  # /launch added the Archipelago talk-menu package (Small Jar Bazaar menu)
        self.talk_written: Dict[int, object] = {}  # Armory page row -> entry in memory
        self.talk_labels_done = False
        self.goal_sent = False
        self.dll_ok: Optional[bool] = None
        self.last_lock_state: Optional[tuple] = None
        self.lock_fail_since: Optional[float] = None
        self.lock_fail_warned = False
        self.tutorial_skip_done = False
        self.pending_kill = False
        self.last_hp: Optional[int] = None
        self.last_received_death = 0.0
        self.layout_key: Optional[tuple] = None
        self.kill_pos: Dict[int, tuple] = {}  # encounter flag -> player world (x, z) when it turned on
        self.prev_field_on: Optional[Set[int]] = None
        self.church_visited: list = []  # world positions of flask pickups this expedition (map page)
        self.pin_session: Optional[str] = None   # DLL session the layout pools were rewritten in
        self.pin_weights: Dict[int, int] = {}    # MapPatternSet id -> original weight (Shifting Earth sets)
        self.pin_se_zeroed: Optional[bool] = None
        self.map_level: Optional[str] = None  # /mapinfo override of the seed's map_info_level
        self.overlay_queue: list = []          # (text, kind) waiting for the in-game overlay
        self.overlay_all = False               # /overlay all: relay every message, not just ours
        self.overlay_status: Optional[str] = None
        self.overlay_process = None
        self.overlay_progress: Optional[str] = None
        self.ability_sent: Optional[tuple] = None  # (skill_lock, ult_lock) last set in the in-game client
        self.hero_builder = None
        self.builder_holds_active = False
        self.marker_orig: Dict[int, int] = {}      # /markers: WorldMapPointParam row -> original u32 at MARKER_OFF
        self.weapons_session: Optional[str] = None  # DLL session the starting weapons were written in
        self.armory_session: Optional[str] = None   # DLL session the Armory cache below belongs to
        self.armory_written: Dict[tuple, int] = {}   # (CharaInitParam row, field) -> value currently in the game
        self.armory_applied: Optional[tuple] = None  # (session, armory version, unlock count) last fully applied
        self.don_choice_pending = None  # /depth or map-page choice, stored into the seed state by sync_stats
        self.don_range: Optional[tuple] = None
        self.last_layout_label: Optional[str] = None
        mappage.DEPTH_SET = self.set_depth_choice
        mappage.HEIGHT_SET = self.set_hollow_band
        self.coop: Optional[coop.CoopSession] = None  # co-op seeds only (slot data coop_mode = shared_slot, D1)
        self.coop_blocked = False                     # D6 same-build gate: no checks, pool writes or payouts
        self.coop_gate_last: Optional[tuple] = None
        self.coop_room_time: Optional[tuple] = None   # (RoomInfo.time, our clock in ms when it arrived)
        self.coop_refreshed = 0.0
        self.running_profile: Optional[str] = None   # game data profile seen by check_data_profile

    # ------------------------------------------------------------------ co-op (shared slot; see coop.py)

    def coop_on(self) -> bool:
        return bool(self.slot_data) and self.slot_data.get("coop_mode") == "shared_slot"

    def coop_store_path(self) -> Path:
        return INSTALL_DIR / "state" / f"{context_save(self)}.coop.json"

    def coop_build(self) -> dict:
        """D6 parts this companion can identify. game_build isn't exposed by the DLL yet (not compared)."""
        aw = apworld_file()
        return {"world_version": WORLD_VERSION, "apworld_sha256": file_sha256(aw) if aw else None,
                "dll_sha256": file_sha256(INSTALL_DIR / "nr_ap_client.dll"),
                "seamless_sha256": file_sha256(SEAMLESS_DLL) if SEAMLESS_DLL.is_file() else None,
                "data_profile": self.running_profile, "ap_version": getattr(Utils, "__version__", None)}

    def coop_existing_save(self) -> Optional[str]:
        """The file name of this seed's save if it already exists on this PC (its co-op save NR0000.<tag>, the
        prepared <save>.<tag>, or the solo .sl2 that launch_coop would copy), else None."""
        save = context_save(self)
        d = save_dir() or legacy_save_directory(save)
        if not d or not d.is_dir():
            return None
        tag = coop.seed_save_tag(save)
        for name in (f"NR0000.{tag}", f"{save}.{tag}", f"{save}.sl2"):
            if (d / name).is_file():
                return name
        return None

    def coop_start(self) -> None:
        """On Connected for a co-op seed: identity, the persisted run store, legacy solo progress (D5) once."""
        path = self.coop_store_path()
        new_store = not path.exists()
        try:
            store = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            store = {}
        first = not store
        if not isinstance(store, dict):
            store = {}
        # A save for this seed is already here, but this PC's companion has never played it: it was copied from
        # another PC. Hold reward payouts until the player says /coop resume <old name> or /coop fresh, so the
        # rewards already in that save aren't paid twice.
        copied = self.coop_existing_save() if new_store else None
        if copied:
            store["resume_hold"] = copied
        ident = coop.load_identity(COOP_IDENTITY)
        self.coop = coop.CoopSession(self.team or 0, self.slot or 0, ident, self.coop_build(),
                                     store,
                                     # L3 (live 2026-11-29): every game counts the party's kills, so max when unset
                                     kills_rule=(lambda r: r if r in coop.KILLS_RULES else "max")(
                                         (self.slot_data or {}).get("coop_kills_rule", "max")),
                                     manifest=COOP_PACKAGE)
        if self.coop_room_time:
            self.coop.on_room_info(*self.coop_room_time)
        self.coop_boundary_checked = False  # coop_track_run re-checks for a run that ended unseen
        self.coop.legacy(load_state(context_save(self)).get("counters") or {})
        self.coop.on_connected()
        self.coop_gate()
        if self.coop.store.get("resume_hold"):
            self.coop_hold_message()
        elif first:
            logger.info("Co-op: this PC pays every reward the slot has received into this character (a fresh start, "
                        "D7). If you copied your save here from another PC, type /coop resume <your old name> now, "
                        "before /launch, so nothing is paid twice.")
        if not ident.get("named"):
            logger.info("Co-op: type /coop name <your name> so the party can see who you are.")
        asyncio.create_task(self.coop_flush())

    def coop_hold_message(self) -> None:
        logger.warning(f"Co-op: this seed's save ({self.coop.store['resume_hold']}) is already on this PC, but this PC "
                       "has no record of playing it (it was copied from another PC, or the companion was reinstalled). "
                       "Murk, Shifting Earth and Sovereign Sigil payouts are ON HOLD so nothing is paid twice. If you "
                       "played this save before, here or on another PC, type /coop resume <the name you played as>. "
                       "If you never played it, type /coop fresh. Checks and items still work meanwhile.")
        self.overlay_queue.append(("Co-op: rewards on hold. In the Nightreign Client type /coop resume <old name> "
                                   "or /coop fresh.", "hint"))

    def coop_persist(self) -> None:
        if not self.coop:
            return
        p = self.coop_store_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.coop.store), encoding="utf-8")
        os.replace(tmp, p)

    async def coop_flush(self) -> None:
        if not self.coop:
            return
        packets = self.coop.drain()
        self.coop_persist()
        if packets:
            await self.send_msgs(packets)

    def coop_pool_write(self, msg: dict) -> bool:
        """A Set that changes runs or the pool (blocked by the D6 gate; roster writes still go, so the party sees
        this player's build)."""
        if msg.get("cmd") != "Set" or not str(msg.get("key", "")).startswith("nrap_coop_"):
            return False
        return not any(str(msg["key"]).endswith(f"_{n}") or f"_{n}_" in str(msg["key"])
                       for n in ("players", "first"))

    def coop_mine(self, items) -> list:
        """D28: this player's share of a list of AP choices (shop slots, orb cards); solo / split off: all of them."""
        co = _coop(self)
        if not co:
            return list(items)
        sd = self.slot_data or {}
        return co.mine(items, sd.get("coop_split_choices", "off"), int(sd.get("coop_max_players", 3) or 3))

    def coop_level_capped(self) -> bool:
        """D2/D3: whether Pain: Level Unlocks applies to this player (YAML seat profile, then the local override)."""
        if not self.coop:
            return True
        ident = self.coop.identity
        view = {**ident, "overrides": (ident.get("seed_overrides") or {}).get(seed_id(self)) or {}}  # D21: per seed
        profile = coop.resolve_profile((self.slot_data or {}).get("party_profiles"), view)
        return coop.applies("level_unlocks", profile, True)

    async def send_msgs(self, msgs) -> None:
        """D6: while this co-op companion's build doesn't match, no checks, goal or pool writes leave this PC."""
        if self.coop_blocked:
            msgs = [m for m in msgs if not (m.get("cmd") == "LocationChecks" or self.coop_pool_write(m)
                                            or (m.get("cmd") == "StatusUpdate"
                                                and m.get("status") == ClientStatus.CLIENT_GOAL))]
            if not msgs:
                return
        await super().send_msgs(msgs)

    def coop_gate(self) -> None:
        """D6 same-build gate. Runs at Connected and at the start of every sync, before anything can be sent."""
        if not self.coop:
            return
        verdict, why = self.coop.gate(self.slot_data or {})
        # Never START a pause mid-expedition: warn now, pause once back in the Roundtable. A pause that is
        # already on stays on, and a fixed build resumes at once, wherever the player is.
        mid_run = self.coop.in_run() or bool(self.coop.store.get("deployed"))
        state = "ok" if verdict != "block" else ("block" if self.coop_blocked or not mid_run else "deferred")
        if (state, tuple(why)) != self.coop_gate_last:
            self.coop_gate_last = (state, tuple(why))
            if state == "block":
                logger.warning("Co-op: PAUSED. This PC's own install doesn't match this seed / co-op package, so the "
                               "companion does nothing in the game (no unlocks, menu locks, level cap, rewards or "
                               "checks) until it does. Nothing is lost: it all catches up once it matches. Details:")
                self.overlay_queue.append(("Co-op paused: your install doesn't match. See the Nightreign Client, or "
                                           "type /coop report there and send it to the host.", "hint"))
            elif state == "deferred":
                logger.warning("Co-op: this PC's own install doesn't match. Finish this expedition; co-op will PAUSE "
                               "when you're back in the Roundtable, until it's fixed. Details:")
                self.overlay_queue.append(("Co-op: your install doesn't match. It will pause back in the "
                                           "Roundtable. See the Nightreign Client.", "hint"))
            elif self.coop_blocked:
                logger.info("Co-op: install matches again. Resuming.")
                self.overlay_queue.append(("Co-op: install matches again. Resuming.", "hint"))
            elif why:
                logger.warning("Co-op: not paused, but the party isn't on identical builds:")
            for r in why:
                logger.warning("Co-op:   - " + r)
            if why:
                logger.warning("Co-op: type /coop report for a copyable list of every version and file hash.")
        build_block = state == "block"
        # D18 / D19: the party cap and the host's removal (cooperative; every companion checks itself).
        cap = int((self.slot_data or {}).get("coop_max_players", 3) or 3)
        seat = self.coop.my_status(cap) if self.coop.registered_at is not None else "in"
        if seat == "full" and mid_run and not getattr(self, "coop_seat_paused", False):
            seat = "full_deferred"  # never pause mid-expedition for the cap either
        if seat != getattr(self, "coop_seat_last", "in"):
            inside, _waiting = self.coop.party(cap)
            names = self.coop.cache.get(self.coop.k("players")) or {}
            playing = ", ".join(str((names.get(p) or {}).get("name", p)) for p in inside if p != self.coop.pid)
            if seat == "removed":
                logger.warning("Co-op: PAUSED. The host removed you from this party (/coop kick). Ask them to type "
                               "/coop allow <your name> if that was a mistake.")
                self.overlay_queue.append(("Co-op paused: the host removed you from this party.", "hint"))
            elif seat == "full":
                logger.warning(f"Co-op: PAUSED. The party is full ({cap} players: {playing or '?'}). You'll join as soon "
                               "as a seat frees up; nothing you've earned is lost.")
                self.overlay_queue.append((f"Co-op paused: party full ({cap}/{cap}). You join when a seat frees up.",
                                           "hint"))
            elif seat == "full_deferred":
                logger.warning(f"Co-op: the party is now over its cap of {cap}. Finish this expedition; you'll wait "
                               "for a free seat back in the Roundtable.")
            elif getattr(self, "coop_seat_paused", False):
                logger.info("Co-op: you have a seat in the party again. Resuming.")
                self.overlay_queue.append(("Co-op: you have a seat in the party. Resuming.", "hint"))
            self.coop_seat_last = seat
        self.coop_seat_paused = seat in ("removed", "full")
        self.coop_build_blocked = build_block
        self.coop_blocked = build_block or self.coop_seat_paused

    def coop_party_line(self) -> Optional[str]:
        """'Party 2/3' for the overlay (D22): players online in the party / the cap; ' (Bob offline)' when someone
        seen in the last hour has dropped, so the party notices."""
        if not self.coop:
            return None
        cap = int((self.slot_data or {}).get("coop_max_players", 3) or 3)
        inside, waiting = self.coop.party(cap)
        players = self.coop.cache.get(self.coop.k("players")) or {}
        now = self.coop.now()
        def seen(pid):
            e = players.get(pid)
            return e.get("last_seen_ms") if isinstance(e, dict) and isinstance(e.get("last_seen_ms"), int) else None
        connected = [p for p in inside if p == self.coop.pid or (seen(p) is not None
                                                                   and now - seen(p) <= coop.CONNECTED_MS)]
        # seat kept (seen in the last 10 min) but not connected right now, or dropped within the last hour
        away = [p for p in inside if p not in connected]
        away += [p for p in players if p not in inside and p not in waiting and seen(p) is not None
                 and coop.ONLINE_MS < now - seen(p) <= 60 * 60 * 1000]
        line = f"Party {len(connected)}/{cap}"
        if waiting:
            line += f" (+{len(waiting)} waiting)"
        if away:
            line += " · away: " + ", ".join(sorted(str((players.get(p) or {}).get("name", p)) for p in away)[:3])
        return line

    async def sync_coop(self) -> None:
        """Once per sync on co-op seeds, after the counters: roster heartbeat, run start / end, pool refresh."""
        if not self.coop:
            return
        self.coop.heartbeat()
        relic = load_state(context_save(self) + ".relics")  # D7: Relic Builder use, mirrored for /coop resume
        for kind in ("relic_builds_used", "relic_builds_bought"):
            if int(relic.get(kind, 0) or 0) > 0:
                self.coop.record_payout(kind, int(relic[kind]))
        await self.coop_track_run()
        now = time.monotonic()
        if now - self.coop_refreshed > 30:
            self.coop_refreshed = now
            self.coop.refresh()
        await self.coop_flush()

    async def coop_track_run(self) -> None:
        """Departure = the deploy flag rising outside the Roundtable; end = back in the Roundtable (UNVERIFIED live:
        that flag 9012 stays on for the whole expedition). Win = /stats wins rose during the run."""
        st = self.coop.store
        vals = await self.read_flags([exppool.DEPLOY, 7502, 7507])
        raw = await self.dll("/player")
        try:
            area = (json.loads(raw).get("map") or "") if raw else ""
        except ValueError:
            return
        if vals is None or not area:
            return
        in_hold = area.startswith(("m10_", "m11_"))
        deployed = vals.get(exppool.DEPLOY) == "1" and not in_hold
        if in_hold:
            self.coop.discard_unassigned()  # nothing seen in the Roundtable belongs to a run
        if not getattr(self, "coop_boundary_checked", False):
            # First pass since the companion started (R6 P2): a run in the persisted store may have ended while the
            # companion was closed. The expeditions counter rises at every run end (sync_stats relies on it too).
            self.coop_boundary_checked = True
            if (st.get("deployed") or self.coop.in_run()) and isinstance(st.get("exped_at_depart"), int):
                stats = await self.coop_stats()
                now_exped = stats.get("expeditions")
                if isinstance(now_exped, int) and now_exped > st["exped_at_depart"]:
                    before, after = st.get("wins_at_depart"), stats.get("wins")
                    won = isinstance(before, int) and isinstance(after, int) and after > before
                    self.coop.end(won, int(st.get("day", 1)))
                    for k in ("day", "wins_at_depart", "exped_at_depart"):
                        st.pop(k, None)
                    st["deployed"] = False  # a current expedition is a new departure below
                    st["outcome_for"] = st.get("last_run")
                    logger.info("Co-op: your last expedition ended while the companion was closed. The party's "
                                "result is settled when everyone's expedition has ended (or anyone wins).")
        if not in_hold and (deployed or st.get("deployed") or self.coop.in_run()):
            # Flag 9012 can clear mid-expedition, so the day is tracked for the whole run
            st["day"] = max(int(st.get("day", 1)), 3 if vals.get(7507) == "1" else 2 if vals.get(7502) == "1" else 1)
        if deployed and not st.get("deployed") and not self.coop.in_run():
            stats = await self.coop_stats()
            st["wins_at_depart"] = stats.get("wins")
            st["exped_at_depart"] = stats.get("expeditions")
            # The rolled Nightlord: /stats target_row (0.0.116+ DLL: 0-9, +10 for Everdark; -1 = not rolled yet).
            # Unknown -> None, which matches any target, so grouping falls back to the time window alone.
            row = stats.get("target_row")
            self.coop.depart(row if isinstance(row, int) and not isinstance(row, bool) and row >= 0 else None)
            logger.info("Co-op: expedition started; joining the party's run.")
        elif in_hold and (st.get("deployed") or st.get("run") or st.get("proposed")):
            stats = await self.coop_stats()
            before, after = st.get("wins_at_depart"), stats.get("wins")
            won = isinstance(before, int) and isinstance(after, int) and after > before
            self.coop.end(won, int(st.get("day", 1)))
            st.pop("day", None)
            st.pop("wins_at_depart", None)
            st.pop("exped_at_depart", None)
            st["outcome_for"] = st.get("last_run")
            logger.info(f"Co-op: your expedition is over ({'won' if won else 'not won'}). The party's result is "
                        f"settled when everyone's expedition has ended (or anyone wins).")
        st["deployed"] = deployed
        self.coop_report_outcome()
        self.coop_check_save_written()

    def coop_check_save_written(self) -> None:
        """After a co-op /launch: say once which save the game really writes. Logs only; nothing is paused or moved."""
        watch = getattr(self, "coop_save_watch", None)
        if not watch:
            return
        sdir, save, ext, since = watch
        mtimes = {}
        for name in (f"NR0000.{ext}", f"{save}.{ext}", f"NR0000.{coop.DEFAULT_SAVE_EXT}", f"{save}.sl2"):
            try:
                mtimes[name] = (sdir / name).stat().st_mtime
            except OSError:
                pass
        written = coop.coop_save_written(mtimes, save, ext, since - 2)
        if not written:
            return
        self.coop_save_watch = None
        kinds = {k for k, _ in written}
        names = ", ".join(n for _, n in written)
        if kinds == {"seed"}:
            logger.info(f"Co-op save check: the game is saving to this seed's co-op save ({names}), as designed.")
        if "shared" in kinds:
            logger.error(f"Co-op save check: Seamless is saving to {names}, not this seed's NR0000.{ext}: our "
                         "save_file_extension setting didn't apply, so this character isn't tied to this seed. Close "
                         "the game, /launch again, and tell the developers if it repeats.")
            self.overlay_queue.append((f"Co-op: the game saves to NR0000.{coop.DEFAULT_SAVE_EXT}, not this seed's "
                                       "save. See the client.", "hint"))
        if "solo" in kinds:
            logger.error(f"Co-op save check: the game is saving co-op progress into this seed's SOLO save "
                         f"({save}.sl2). Tell the developers.")

    def coop_report_outcome(self) -> None:
        """D31: say the party's one result once it settles (any member's win, or a loss when the last member's
        expedition has ended). A player's own early results screen, e.g. after dying under Seamless, isn't it."""
        st = self.coop.store
        rid = st.get("outcome_for")
        if not rid:
            return
        out = self.coop.run_outcome(rid)
        if out is None:
            return
        st.pop("outcome_for", None)
        text = "won" if out["won"] else f"lost on Day {out['day']}"
        logger.info(f"Co-op: the party's expedition is settled: {text}.")
        self.overlay_queue.append((f"Party expedition {text}", "hint"))

    async def coop_stats(self) -> dict:
        r = await self.dll("/stats")
        try:
            st = json.loads(r) if r else {}
        except ValueError:
            st = {}
        return st if isinstance(st, dict) and st.get("ok") else {}

    async def server_auth(self, password_requested: bool = False) -> None:
        if password_requested and not self.password:
            await super().server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    def on_package(self, cmd: str, args: dict) -> None:
        if cmd == "Connected":
            self.merchant_deals = {}
            self._layout_frame = None
            self.minimap_sent = None
            self.close_hero_builder()
            self.slot_data = args.get("slot_data", {})
            if config := self.slot_data.get("hero_builder"):
                try:
                    self.hero_builder = HeroSession(
                        config, seed_id(self), self.team, self.slot, INSTALL_DIR / "state",
                        slot_name=self.auth,
                        read_area=lambda: edit_area(lambda path: _get(path, timeout=0.5)),
                        data_profile=self.slot_data.get("data_profile", "vanilla"),
                        paid_preflight=self.preflight_hero_build)
                    self.sync_builder_receipts()
                    mappage.HERO_API = self.hero_builder
                    logger.info("Nightreign: Hero Builder enabled. Open F5 > Hero Builder in the game. "
                                "Mixed actions and passive suppression are experimental.")
                except (OSError, ValueError) as e:
                    logger.error(f"Nightreign: Hero Builder unavailable: {e}")
            self.location_flags = {int(k): v for k, v in self.slot_data.get("location_flags", {}).items()}
            self.goal_sent = False
            self.last_lock_state = None
            self.coop = None
            self.coop_blocked, self.coop_gate_last = False, None
            if self.coop_on():
                self.coop_start()
            if self.slot_data.get("death_link") and not self.coop_on():  # Death Link is off in co-op
                asyncio.create_task(self.update_death_link(True))
            logger.info(f"Nightreign: monitoring {len(self.location_flags)} direct location flags; starting Nightfarer "
                        f"{self.slot_data.get('starting_nightfarer')}. Type /launch to start the game "
                        f"(save file {seed_save_file(self)}).")
            url = mappage.start()
            if url:
                logger.info(f"Nightreign: map page at {url} (or type /map; /layout prints it here).")
            else:
                logger.warning("Nightreign: another program owns companion port %s. Close the older "
                               "Nightreign companion before using the in-game editor.", mappage.PORT)
            save = context_save(self)
            self.verify_new_save = bool(load_state(save).get("verify_new_save"))
            self.auto_template_stage = load_state(save + ".template").get("stage")
            self.precleared_warning = None
            mappage.RELIC_API = relics.RelicBuilder(
                received_names=lambda: [ID_TO_ITEM.get(i.item, "") for i in self.items_received],
                slot_data=lambda: self.slot_data,
                load_state=lambda: load_state(save),
                save_state=lambda st: save_state(save, st),
                dll_get=_get,
                # Own file: the sync loop saves its whole state dict and would undo a craft made meanwhile.
                load_journal=lambda: load_state(save + ".relics"),
                save_journal=lambda st: save_state(save + ".relics", st),
                dll_request=relics.http_request(DLL_URL))
            mappage.ARMORY_API = armory.Armory(
                received_names=lambda: [ID_TO_ITEM.get(i.item, "") for i in self.items_received],
                slot_data=lambda: self.slot_data,
                load_state=lambda: load_state(save),
                save_state=lambda st: save_state(save, st),
                heroes=self.unlocked_heroes,
                # Own file: the sync loop saves its whole state dict and would undo a loadout picked meanwhile.
                load_journal=lambda: load_state(save + ".armory"),
                save_journal=lambda st: save_state(save + ".armory", st),
                in_hold=lambda: self.rental_edit_allowed(save))
            self.armory_applied = None
            if self.slot_data.get("armory") and url:
                logger.info(f"Nightreign: Armory at {url}armory (or type /armory): pick your starting loadouts.")
            if self.slot_data.get("relic_mode") in ("relic_builder", "relic_builder_rules",
                                                    "relic_builder_super_free") and url:
                logger.info(f"Nightreign: relic builder at {url}relics (or type /relics).")
            # Learn what each of our checks holds, so the map page can show "Master Ball (Bob)".
            missing = list(args.get("missing_locations", []))
            if missing:
                asyncio.create_task(self.send_msgs([{"cmd": "LocationScouts", "locations": missing,
                                                     "create_as_hint": 0}]))
        elif cmd == "RoomUpdate" and args.get("checked_locations") and getattr(self, "_layout_frame", None):
            self.publish_layout(*self._layout_frame)
        elif cmd == "ReceivedItems" and self.hero_builder is not None:
            self.sync_builder_receipts()
        elif cmd == "RoomInfo":
            # Server time (once per socket, before Connected) so co-op times are server times (R1 answer 4).
            self.coop_room_time = (args.get("time"), int(time.time() * 1000))
        elif cmd in ("Retrieved", "SetReply") and self.coop:
            self.coop.on_package(cmd, args)
            asyncio.create_task(self.coop_flush())

    def preflight_hero_build(self, proposed):
        from . import hero_package
        sd = self.slot_data or {}
        seed, team, slot = seed_id(self), self.team, self.slot
        try:
            trial = hero_package.prepare_trial(
                self.hero_builder, seed, team, slot, sd.get("hero_builder"), self.received_names(),
                INSTALL_DIR / "hero_trials", proposed=proposed, data_profile=sd.get("data_profile", "vanilla"))
            if trial is None:
                return
            packages = []
            talk = INSTALL_DIR / "talkmod"
            bundle = talk / "script" / "talk" / talkmenu.TALK_BND
            if bundle.is_file() and bundle.stat().st_size:
                packages.append(talk)
            sites = replaced_set_pieces(sd)
            if sites:
                spkg = setpiece_package(seed, slot, team)
                if launch_setpiece_choice(spkg, sites) in ("include", "include_old"):
                    packages.append(spkg)
            hero_package.check_package_conflicts(trial, packages)
        except (RuntimeError, subprocess.SubprocessError) as e:
            raise ValueError(f"Could not build the selected Hero Builder trial: {e}") from e

    def sync_builder_receipts(self):
        token_id = ITEM_TABLE.get("Hero Rebuild Token")
        count = sum(item.item == token_id for item in self.items_received)
        self.hero_builder.update_receipts(self.received_names(), token_count=count)

    def close_hero_builder(self):
        self.hero_trial_ticket = None
        if getattr(self, "hero_builder", None) is not None:
            self.hero_builder.close()
            if mappage.HERO_API is self.hero_builder:
                mappage.HERO_API = None
            self.hero_builder = None

    def trial_for_process(self, nonce):
        ticket = getattr(self, "hero_trial_ticket", None)
        if ticket is None:
            # AP reconnect replaces the editor session, while me3 and its script keep running.
            # The caller still verifies recipient, config, applied build, receipts and movement actor.
            previous = getattr(self, "last_launched_hero_trial", None)
            if previous and previous.nonce == nonce:
                return previous
        return ticket

    async def connection_closed(self):
        self.close_hero_builder()
        # CommonClient clears the authenticated team and slot on disconnect. Drop the associated
        # config too, so the next tick can show the disconnected overlay and wait for Connected.
        self.slot_data = None
        if self.coop:
            self.coop_persist()  # the run store resumes on the next Connected (resend is idempotent)
            self.coop = None
        self.coop_blocked = False
        mappage.STATE = {"in_expedition": False}
        await super().connection_closed()

    def on_print_json(self, args: dict) -> None:
        super().on_print_json(args)
        # Relay to the in-game overlay: items/checks/hints that involve this slot (or everything with /overlay all).
        try:
            text = self.rawjsontotextparser(copy.deepcopy(args.get("data", [])))
        except Exception:
            return
        kind, mine = "info", False
        msg_type = args.get("type")
        item = args.get("item")
        if msg_type in ("ItemSend", "ItemCheat"):
            receiving = args.get("receiving")
            mine = receiving == self.slot or bool(item and item.player == self.slot)
            kind = "item" if receiving == self.slot else "found"
        elif msg_type == "Hint":
            kind, mine = "hint", args.get("receiving") == self.slot or bool(item and item.player == self.slot)
        elif msg_type == "Goal":
            kind, mine = "goal", True
        if mine or self.overlay_all:
            self.overlay_queue.append((text, kind))
            del self.overlay_queue[:-30]

    async def sync_minimap(self) -> None:
        """In-game mini-map: send this run's POIs (from the map page state) to the overlay when they change.
        Markers: c = still holds an open check, d = cleared this run OR every check there already earned (kept across
        runs, so gold only means "something left to find": user request 2026-11-22), b = boss without a check, p = other."""
        st = mappage.STATE or {}
        if not st.get("in_expedition") or st.get("level") == "off" or not st.get("pois"):
            payload = ""
        else:
            marks = []
            for p in st["pois"]:
                if p.get("type") == "Night Horde" and not p.get("open_checks"):
                    continue  # night horde spawn points: dozens per map, not places to visit (user 2026-11-23)
                k = p["status"]
                # map_info_level presence: "something is here" only, so no spot types (icons / legend) either
                code = "." if st.get("level") == "presence" else MINIMAP_TYPE.get(p.get("type", ""), ".")
                # Escape the label separately so punctuation cannot split the marker's fields.
                tip = urllib.parse.quote(p.get("hover", ""), safe="")
                marks.append(f"{p['x']:.0f},{p['z']:.0f},{k},{code},{tip}")
            b = st.get("bounds") or [0, 0, 0, 0]
            payload = ";".join(marks) + "|" + ",".join(f"{v:.0f}" for v in b)
        if payload == getattr(self, "minimap_sent", None):
            return
        marks, _, bounds = payload.partition("|")
        q = f"/overlay?markers={urllib.parse.quote(marks)}" + (f"&bounds={urllib.parse.quote(bounds)}" if bounds else "")
        if await self.dll(q):
            self.minimap_sent = payload

    async def push_overlay_queue(self) -> bool:
        """Send queued overlay messages; False (queue kept) while the in-game client doesn't accept them."""
        queue = getattr(self, "overlay_queue", None)
        while queue:
            text, kind = queue[0]
            r = await self.dll(f"/overlay?text={urllib.parse.quote(text)}&kind={kind}")
            if r is None or '"ok":true' not in r:
                return False
            queue.pop(0)
        return True

    async def sync_overlay(self) -> None:
        """Push queued messages, connection status and the progress line to the in-game overlay."""
        q = urllib.parse.quote
        if not await self.push_overlay_queue():
            return  # in-game client not up; keep the queue
        status = "Connected" if self.slot_data else "Not connected"
        line = None
        if self.slot_data:
            p = self.progress()
            names = {"field": "Field", "night": "Night", "evergaol": "Evergaol", "flask": "Flask", "rise": "Rise",
                     "castle_basement": "Basement", "castle_rooftop": "Rooftop", "condemned": "Condemned",
                     "ruins": "Ruins", "great_church": "Great church", "camp": "Camp",
                     "fort": "Fort", "chest": "Treasure", "poi_boss": "POI bosses"}
            line = f"Checks {p['done']}/{p['total']}" + "".join(
                f" · {names.get(k, k)} {milestone_progress(v, n)}" for k, (v, n) in p["counters"].items())
            party = self.coop_party_line() if _coop(self) else None
            if party:
                line = party + " · " + line
        if status != self.overlay_status or line != self.overlay_progress:
            query = f"/overlay?status={q(status)}"
            if line is not None:
                query += f"&progress={q(line)}"
            if await self.dll(query) is not None:
                self.overlay_status, self.overlay_progress = status, line

        level = self.map_level or (self.slot_data or {}).get("map_info_level", "full")
        purchases = "\n".join(mappage.ordinary_purchases(self, level)[2]) if self.slot_data else ""
        if purchases != getattr(self, "merchant_overlay_sent", None):
            if await self.dll("/overlay?merchantchecks=" + q(purchases, safe="")) is not None:
                self.merchant_overlay_sent = purchases

    def on_deathlink(self, data: dict) -> None:
        super().on_deathlink(data)
        self.pending_kill = True

    async def sync_death_link(self) -> None:
        """Apply received deaths; send ours when HP drops to 0 (not when we were just killed by DeathLink)."""
        if "DeathLink" not in self.tags:
            return
        now = asyncio.get_running_loop().time()
        if self.pending_kill:
            r = await self.dll("/kill")
            if r and '"ok":true' in r:
                self.pending_kill = False
                self.last_received_death = now
                logger.info("Nightreign: DeathLink received.")
        r = await self.dll("/player")
        if not r or '"hp"' not in r:
            self.last_hp = None
            return
        hp = json.loads(r).get("hp", 0)
        if self.last_hp is not None and self.last_hp > 0 >= hp and now - self.last_received_death > 15:
            await self.send_death(f"{self.player_names.get(self.slot, 'A Nightfarer')} fell in Limveld.")
            logger.info("Nightreign: DeathLink sent.")
        self.last_hp = hp

    async def read_flags(self, flags) -> Optional[Dict[int, str]]:
        vals: Dict[int, str] = {}
        flags = list(flags)
        for i in range(0, len(flags), 150):
            r = await self.dll("/flags?ids=" + ",".join(map(str, flags[i:i + 150])))
            if not r:
                return None
            for p in r.split(","):
                if "=" in p:
                    k, v = p.split("=", 1)
                    vals[int(k)] = v
        return vals

    async def remember_concealment(self, run):
        flags = await self.read_flags(deepnight.HIDDEN_FLAGS)
        if flags and all(flags.get(f) in ("0", "1") for f in deepnight.HIDDEN_FLAGS):
            seen = set(run.get("hidden_flags", ()))
            seen.update(f for f in deepnight.HIDDEN_FLAGS if flags[f] == "1")
            run["hidden_flags"] = sorted(seen)

    def report_solo_rating(self, dn, state, c, entry, rating, observed):
        after = deepnight.score_solo_result(dn, state, c, entry, rating, observed)
        text = deepnight.result_display(dn, entry)
        logger.info("Nightreign: %s", text)
        self.overlay_queue.append((text, "hint"))
        return after

    async def read_change_log(self, state: dict, tracked: Set[int]) -> Optional[list]:
        """Events [(ms, flag, on)] for tracked flags from the DLL's own flag-change log since the last one we
        processed, or None if the log can't be used (then we fall back to polling).

        The DLL logs watched flags whenever the game runs, even with this client closed, so kills during a gap
        still count once the client reconnects. Its default watch list covers the night-boss and Evergaol
        flags. Encounter flags are added here via /watch (and via watch_add in nr_ap_client.ini, so they're
        watched from game start). The log belongs to the DLL process. Older builds only expose the
        flag-manager address for session identification."""
        st = await self.dll("/status")
        try:
            status = json.loads(st) if st else {}
        except ValueError:
            return None
        session = status.get("flag_man")
        if not session:
            return None
        watched = [(int(a), int(b)) for a, b in re.findall(r"\((\d+),\s*(\d+)\)", status.get("watch", ""))]
        todo = sorted(f for f in tracked if not any(a <= f <= b for a, b in watched))
        if todo:
            for i in range(0, len(todo), 60):
                await self.dll("/watch?add=" + ",".join(map(str, todo[i:i + 60])))
            await asyncio.sleep(0.6)  # let the DLL's watcher record their current values
        process = status.get("credit_session")
        previous_process = state.get("dll_process_session")
        if process and previous_process:
            restarted = process != previous_process
        else:
            restarted = state.get("dll_session") != session
        # Also recognize a reset when upgrading an address-only journal and the OS
        # has reused the address. Attaching to the same live process keeps its cursor.
        if status.get("changes") is not None and int(status["changes"]) < state.get("change_seq", 0):
            restarted = True
        upgrading = "dll_session" not in state and "counters" in state
        state["dll_session"] = session
        if process:
            state["dll_process_session"] = process
        if restarted:
            state["change_seq"] = 0
            state.pop("site_ordered", None)
            state.pop("boss_ordered", None)
            state.pop("flask_skip_seq", None)
            state.pop("flask_request", None)
            state.pop("night_boss_ms", None)
            state.pop("polled_night_boss_ms", None)
            if not upgrading:
                state["evergaol_value"] = 0  # a new game session starts outside any expedition
                state["flask_value"] = 0
                state["rise_value"] = 0
                state["condemned_value"] = 0
            if upgrading:
                # First run of this logic on a seed that was counted by polling: start from the log's end
                # so this session's earlier events aren't counted twice.
                r = await self.dll("/changes?since=0")
                seqs = [int(l.split("\t")[0]) for l in (r or "").splitlines()[1:] if l.split("\t")[0].isdigit()]
                state["change_seq"] = max(seqs, default=0)
                return []
        r = await self.dll(f"/changes?since={state['change_seq']}")
        if r is None or not r.startswith("seq"):
            return None
        events, last = [], state["change_seq"]
        for line in r.splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 4 or not parts[0].isdigit():
                continue
            last = max(last, int(parts[0]))
            flag = int(parts[2])
            if flag in FLASK_BITS and int(parts[0]) <= int(state.get("flask_skip_seq", 0)):
                continue  # the client's own counter correction after a replace take (apply_flask_replace)
            if flag in tracked:
                # DLL 0.0.11+: player world x/z when the flag changed -> which map spot it happened at
                pos = exppool.change_position(parts)
                events.append((int(parts[1]), flag, parts[3] == "1", pos))
                if parts[3] == "1" and pos:
                    self.kill_pos[flag] = pos
        state["change_seq"] = last
        return events

    async def sync_counters(self, save_name: str) -> None:
        """Field-boss type checks (any flag of the type ON) and cumulative counters (field bosses, night bosses,
        Evergaols). Encounter flags reset every expedition, so a flag counts once each time it turns ON.
        Counting replays the DLL's change log (catches kills made while this client was closed); without it,
        it falls back to polling with the set of currently-ON flags persisted per seed."""
        sd = self.slot_data or {}
        sets = setpieces.named_boss_sets(sd)
        counts = {int(k): v for k, v in sd.get("count_locations", {}).items()}
        counter_kinds = {kind for kind, _ in counts.values()}
        split_bosses = bool(sd.get("separate_poi_bosses"))
        count_poi = split_bosses or "poi_boss" in counter_kinds
        site_units = site_milestones.flag_units(counter_kinds | ({"poi_boss"} if count_poi else set()))
        if not split_bosses and not sets and not counts and not sd.get("church_locations") and not sd.get("exp_pool") \
                and not sd.get("deep_of_night") and not sd.get("nightfarer_wins"):
            # Even a seed without counter checks can show its recorded expeditions.
            vals = await self.read_flags([7502, 7507])
            if vals is None:
                return
            day = 3 if vals.get(7507) == "1" else 2 if vals.get(7502) == "1" else 1
            state = load_state(save_name)
            await self.sync_stats(state, state.setdefault("counters", {}), None, day)
            save_state(save_name, state)
            return
        field = set(sd.get("field_flags", ()))
        night = (7502, 7507)
        gaol_bits = (8145, 8146, 8147, 8148)
        flask_bits = FLASK_BITS
        rise_bits = RISE_BITS
        churches = {int(k): tuple(v) for k, v in sd.get("church_locations", {}).items()}
        sites_by_terrain = {hollow: church_sites_for_terrain(churches, hollow) for hollow in (False, True)}
        castle = sd.get("castle") or {}
        roof_flags, base_flags = set(castle.get("roof_flags", ())), set(castle.get("basement_flags", ()))
        condemned_bits = tuple(sd.get("condemned_bits", ()))
        set_flags = {f for flags in sets.values() for f in flags}  # field + night boss check flags
        tracked = (set(field) | set_flags | set(night) | set(gaol_bits) | set(flask_bits) | {exppool.FLASK_REQUEST} | set(rise_bits)
                   | roof_flags | base_flags | set(condemned_bits))
        tracked.update(site_units)
        if split_bosses:
            tracked.update(layout.SIGNATURE_FLAGS)
            tracked.add(7500)
        if count_poi:
            tracked.update(encounter_counters.EXTRA_POI_FLAGS)
        tracked.add(7604)  # legacy seeds still count genuine Hollow pickups against their generic milestones
        vals = await self.read_flags(sorted(tracked))
        if vals is None:
            return
        on = {f for f, v in vals.items() if v == "1"}
        state = load_state(save_name)
        c = state.setdefault("counters", {"field": 0, "night": 0, "evergaol": 0})
        c.setdefault("flask", 0)
        c.setdefault("rise", 0)
        events = await self.read_change_log(state, tracked)
        turned_on: Set[int] = set()
        flask_pickups: list = []  # (position, named check on the terrain where this pickup occurred)
        coop_events: list = []  # co-op seeds: shared world events this sync, pooled once per run (coop.py)

        def credit(kind, unit):
            c[kind] = c.get(kind, 0) + 1
            coop_events.append(coop.shared_event(kind, unit))

        for kind, unit in site_milestones.collect(state, site_units, vals, events):
            if kind in counter_kinds or (split_bosses and kind in site_milestones.COUNTER_BASES):
                credit(kind, unit)
            if count_poi and kind in site_milestones.COUNTER_BASES:
                credit("poi_boss", f"{kind}.{unit}")
        counter_bits = set(gaol_bits) | set(flask_bits) | set(rise_bits) | set(condemned_bits)

        def coop_units() -> None:
            """Co-op: the per-expedition counters (pooled as one key per unit, from the departure baseline)."""
            if _coop(self):
                for key in ("evergaol", "rise", "condemned"):
                    _coop(self).set_counter(key, int(state.get(f"{key}_value", 0)))

        layout_cands = list((getattr(self, "_layout_observation", None) or ([], "", {}))[0] or [])
        hollow_patterns = [p for p in layout_cands if PATTERN_EARTH.get(p) == 7604]
        # A Hollow attachment can hold a different landmark on this expedition.
        inactive_church_sites = {pos for slot, (_, pos) in HOLLOW_CHURCH_SLOTS.items() if hollow_patterns
                                 and all(not layout.is_flask_church(dict(PATTERNS[p][3]).get(slot))
                                         for p in hollow_patterns)}
        try:  # the expedition attempt number (exppool journal): unresolved rooftop kills belong to one attempt
            attempt_no = int(exppool.load_journal(exppool.journal_path(INSTALL_DIR, seed_id(self), self.slot or 0, getattr(self, "team", 0)))
                             .get("number", 0))
        except (OSError, ValueError, TypeError, AttributeError):
            attempt_no = 0

        def castle_kill(f: int, pos) -> None:
            """Castle split: basement tiles only exist in the basement (checked against every layout); rooftop
            kills are matched against this run's layout (on_roof)."""
            if f in base_flags:
                c["castle_basement"] = c.get("castle_basement", 0) + 1
                coop_events.append(coop.shared_event("castle_basement", f))
                logger.info("Nightreign: castle basement boss defeated.")
            elif f in roof_flags:
                role = encounter_counters.roof_role(f, pos, layout_cands)
                if not layout_cands:
                    # a rooftop kill before the layout is known used to be lost; keep it for this
                    # attempt and decide once the layout is detected
                    state.setdefault("roof_pending", []).append([f, pos[0] if pos else None, pos[1] if pos else None,
                                                                 attempt_no])
                    return
                if role == "roof":
                    c["castle_rooftop"] = c.get("castle_rooftop", 0) + 1
                    coop_events.append(coop.shared_event("castle_rooftop", f))
                    logger.info("Nightreign: castle rooftop boss defeated.")
                else:
                    logger.debug("Nightreign: a rooftop-family boss died off the castle roof (or the layout isn't "
                                 "known yet) - not a castle rooftop kill")

        def legacy_kill(f, pos):
            if f in field:
                credit("field", f)
            if f in roof_flags or f in base_flags:
                castle_kill(f, pos)

        def count_up(key: str, value: int) -> None:
            """Per-expedition counters (Evergaols, Sorcerer's Rises): add increases, follow resets."""
            if value > state.get(f"{key}_value", 0):
                c[key] = c.get(key, 0) + value - state.get(f"{key}_value", 0)
            state[f"{key}_value"] = value

        def bits_value(bits_on, group) -> int:
            return sum(1 << i for i, f in enumerate(group) if f in bits_on)

        def flask_increase(gain: int, pos, hollow: bool) -> None:
            if not gain:
                return
            all_sites, active = sites_by_terrain[hollow]
            if pos is not None and all_sites:
                # every church site (live 2026-11-23: check_budget had trimmed this church's own check, and the
                # pickup was then dropped as "away from any church")
                site = min(all_sites, key=lambda xy: (xy[0] - pos[0]) ** 2 + (xy[1] - pos[1]) ** 2)
                if ((site[0] - pos[0]) ** 2 + (site[1] - pos[1]) ** 2 > CHURCH_RADIUS ** 2
                        or (hollow and site in inactive_church_sites)):
                    logger.debug("Nightreign: flask charge away from any church (night boss reward?) - not counted")
                    return
            c["flask"] += gain
            flask_pickups.append((pos, church_location_at(pos, all_sites, active) if pos is not None else None))

        if not split_bosses and layout_cands and state.get("roof_pending"):
            for f, x, z, att in state.pop("roof_pending"):
                if att == attempt_no:
                    castle_kill(int(f), (x, z) if x is not None else None)
        if split_bosses:
            watched = field | roof_flags | base_flags
            if count_poi:
                watched |= encounter_counters.EXTRA_POI_FLAGS
            kills = encounter_counters.rises(state, watched, vals, events)
            pending = state.pop("pending_site_bosses", [])
            current = state.get("boss_attempt", 0)
            kills.extend((f, pos, sig, run) for f, pos, sig, run in pending if run == current)
            player = {}
            if any(f in roof_flags and run == current for f, _, _, run in kills):
                try:
                    player = json.loads(await self.dll("/player") or "{}")
                except (ValueError, TypeError):
                    pass
            for f, pos, sig, run in kills:
                if f in base_flags:
                    role = "castle_basement"
                elif f in roof_flags:
                    signatures = set(sig)
                    if run == current:
                        signatures |= set(state.get("boss_run_flags", ())) - {7500}
                    candidates, _ = layout.detect(signatures, [f], include_supersets=True)
                    if run == current and player.get("map") and not player["map"].startswith(("m10_", "m11_")):
                        pin = expedition_seed(sd, seed_id(self), self.slot or 0)
                        candidates = layout.candidates_for_native(candidates, player, pin)
                    resolved = encounter_counters.roof_role(f, pos, candidates)
                    if resolved is None:
                        if run == current:
                            state.setdefault("pending_site_bosses", []).append([f, pos, sorted(signatures), run])
                        continue
                    role = "castle_rooftop" if resolved == "roof" else "field"
                elif f in field:
                    role = "field"
                else:
                    role = "poi_boss"
                if role != "poi_boss":
                    credit(role, "mountaintop_dragon" if f in encounter_counters.ICE_DRAGON else f)
                if count_poi and role != "field":
                    credit("poi_boss", f)
        seen = set(state.get("seen_on", []))
        # Preserve the clear observation if a later poll loses the ordered DLL change log.
        if set(night).intersection(on - seen):
            state["polled_night_boss_ms"] = int(time.time() * 1000)
        if events is not None:
            night_set = set(night)
            # Group by poll pass (same ms) so multi-bit counter changes are applied atomically.
            bits = {f for i, f in enumerate(gaol_bits) if state.get("evergaol_value", 0) >> i & 1}
            bits |= {f for i, f in enumerate(flask_bits) if state.get("flask_value", 0) >> i & 1}
            bits |= {f for i, f in enumerate(rise_bits) if state.get("rise_value", 0) >> i & 1}
            bits |= {f for i, f in enumerate(condemned_bits) if state.get("condemned_value", 0) >> i & 1}
            by_pass: Dict[int, list] = {}
            for ms, f, v, pos in events:
                by_pass.setdefault(ms, []).append((f, v, pos))
            hollow = 7604 in on
            for _, flag, value, _ in events:
                if flag == 7604:  # replay historical pickups using the terrain at each watcher pass
                    hollow = not value
                    break
            for ms in sorted(by_pass):
                for f, v, pos in by_pass[ms]:
                    if f == 7604:
                        hollow = v
                    if f in counter_bits:
                        (bits.add if v else bits.discard)(f)
                    elif v:
                        turned_on.add(f)
                        if not split_bosses:
                            legacy_kill(f, pos)
                        c["night"] += f in night_set
                        if f in night_set:
                            coop_events.append(coop.shared_event("night", f))
                count_up("evergaol", bits_value(bits, gaol_bits))
                count_up("rise", bits_value(bits, rise_bits))
                if condemned_bits:
                    count_up("condemned", bits_value(bits, condemned_bits))
                coop_units()
                fvalue = bits_value(bits, flask_bits)
                previous = state.get("flask_value", 0)
                gain, pos = exppool.church_flask_gain(state, ms, by_pass[ms], previous, fvalue)
                flask_increase(gain, pos, hollow)
                state["flask_value"] = fvalue
            if turned_on or events:
                logger.debug(f"Nightreign: replayed {len(events)} flag events")
        else:
            c["night"] += sum(1 for f in night if f in on and f not in seen)
            coop_events.extend(coop.shared_event("night", f) for f in night if f in on and f not in seen)
            count_up("evergaol", bits_value(on, gaol_bits))  # 4-bit per-expedition counts
            count_up("rise", bits_value(on, rise_bits))
            if condemned_bits:
                count_up("condemned", bits_value(on, condemned_bits))
            coop_units()
            if not split_bosses:
                for f in sorted(on - seen):
                    legacy_kill(f, self.kill_pos.get(f))
            fvalue = bits_value(on, flask_bits)
            # Old DLLs without ordered events have only the local observation time.
            now_ms = int(time.time() * 1000)
            recent_boss = now_ms - state.get("polled_night_boss_ms", 0) < exppool.NIGHT_REWARD_WINDOW_MS
            previous = state.get("flask_value", 0)
            if previous and fvalue > previous and not recent_boss:
                flask_increase(fvalue - previous, None, 7604 in on)
            state["flask_value"] = fvalue
        state["seen_on"] = sorted(on - counter_bits)
        # (saved once below, together with the church results: review - two commits could lose a church
        # check whose pickup event was already consumed)
        on |= turned_on

        new = [loc for loc, flags in sets.items() if loc not in self.checked_locations and any(f in on for f in flags)]
        # Church flasks: the pickup counts for the church site within CHURCH_RADIUS of where the player stood.
        # The pickup event is consumed above, so a church check is journaled (pending_locs, resent by the check
        # loop until the server has it) and a replace-mode charge is queued (flask_replace_due) BEFORE anything is
        # sent or written (a disconnect here used to lose the check after taking the charge).
        church_new: list = []
        # church_flask_reward (0.0.76): keep | replace | mixed. church_roles: loc -> "check" / "replaced", fixed per
        # seed (older seeds: replace = every church check replaced). replaced_church_stays_empty: a replaced church
        # never gives its flask again, even after its check.
        mode = sd.get("church_flask_reward", "keep")
        roles = {int(k): v for k, v in (sd.get("church_roles") or {}).items()}
        if not roles and mode == "replace":
            roles = {loc: "replaced" for loc in churches}
        stay_empty = bool(sd.get("replaced_church_stays_empty"))
        replace = mode in ("replace", "mixed")
        pending_now = {int(x) for x in state.get("pending_locs", [])} - set(self.checked_locations)
        replace_takes = 0  # pickups whose flask becomes the AP item
        pool_churches = []
        if replace and flask_pickups and sd.get("exp_pool"):
            try:
                book = exppool.load_journal(exppool.journal_path(INSTALL_DIR, seed_id(self), self.slot or 0, getattr(self, "team", 0)))
                # Counters run before sync_layout. A previous game's bindings can
                # still be on disk during the first poll after a restart.
                if exppool.same_session(book, state.get("dll_session"), state.get("dll_process_session")):
                    pool_churches = [(int(k), (b["x"], b["z"])) for k, b in book.get("attempt", {}).get("binds", {}).items()
                                     if b.get("kind") == "church"]
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pool_churches = []
        claimed_pool: set = set()
        for pos, loc_here in flask_pickups:
            # No position in the log: don't guess from where the player is NOW (after a reconnect that can be
            # another church: review); the DLL logs positions for every change since 2026-11-21.
            if pos is None:
                if churches or pool_churches:
                    message = ("Flask pickup position unavailable. Site check still open. "
                               "Revisit this church on a later expedition once the map shows your position.")
                    logger.warning("Nightreign: %s", message)
                    if getattr(self, "overlay_queue", None) is not None:
                        self.overlay_queue.append((message, "hint"))
                continue
            self.church_visited.append(pos)
            # the church is the nearest of ALL sites (a site without a check in this seed must not hand its pickup
            # to a neighbouring site that has one)
            earned = earned_site = False
            if loc_here is not None:
                loc = loc_here
                if loc not in self.checked_locations and loc not in pending_now and loc not in church_new:
                    church_new.append(loc)
                    earned = earned_site = True
                    logger.info(f"Nightreign: church flask taken at {ID_TO_LOCATION.get(loc, loc)}.")
            for loc, (bx, bz) in pool_churches:
                # an open expedition check on this church (exppool completes it from the same pickup)
                # (a church gives its charge once per run, so a pickup there IS the one that earns the bound check,
                # even if the pool sync already sent it)
                if (loc not in claimed_pool
                        and (bx - pos[0]) ** 2 + (bz - pos[1]) ** 2 <= exppool.CHURCH_RADIUS ** 2):
                    claimed_pool.add(loc)
                    earned = True
                    break
            role = roles.get(loc_here) if loc_here is not None else None
            if mode == "replace":
                take = earned or (stay_empty and role == "replaced")
            elif mode == "mixed":
                take = role == "replaced" and (earned or stay_empty)
            else:
                take = False
            if take and not earned_site and role == "replaced":
                logger.info("Nightreign: this church is a replaced church: its flask stays an AP item.")
            replace_takes += take
        if church_new:
            state["pending_locs"] = sorted({int(x) for x in state.get("pending_locs", [])} | set(church_new))
            new += church_new
        if replace and replace_takes:
            if True:
                ops = state.setdefault("flask_ops", [])
                for _ in range(replace_takes):
                    state["flask_op_seq"] = int(state.get("flask_op_seq", 0)) + 1
                    ops.append({"op": state["flask_op_seq"], "session": getattr(self, "shop_session", None)})
        # Every seed: the result history needs /stats too (one read-only request per pass).
        # Day of the run from the in-run night-boss flags: 7502 = Day 1 night boss down, 7507 = Day 2's
        new += await self.sync_stats(state, c, sd.get("deep_of_night"), 3 if 7507 in on else 2 if 7502 in on else 1)
        if _coop(self) and coop_events:
            # Into the co-op store and onto disk BEFORE the change-log cursor is committed: a crash in between
            # only replays events, and a replayed event is the same pool key (idempotent).
            _coop(self).add_events(coop_events)
            self.coop_persist()
        save_state(save_name, state)  # change-log cursor, counters, church checks and flask debt: one commit
        if replace:
            await self.apply_flask_replace(save_name)
        totals = _coop(self).totals(c) if _coop(self) else c  # co-op: pooled counters, flask / don_* stay local
        new += [loc for loc, (key, n) in counts.items()
                if loc not in self.checked_locations and totals.get(key, 0) >= n]
        if new:
            await self.send_msgs([{"cmd": "LocationChecks", "locations": new}])

    async def note_boss_flags(self, state: dict, is_don: Optional[bool], won: bool, st: dict,
                              exped: Optional[int] = None) -> None:
        """Mixed-mode live diagnostic (no credit is awarded here): after each expedition, log which ordinary Nightlord
        and Everdark defeat flags became set, so a Deep of Night win shows whether it sets the same flags as a normal
        run. is_don None takes the baseline only. The baseline records the expedition count it was read at; a run
        is compared only against a baseline from just before it (count exped - 1). A missing or older baseline, or
        a failed read, logs "inconclusive" instead of "none" ()."""
        flags = [int(f) for f in (self.slot_data or {}).get("boss_flags", [])]
        r = await self.dll("/flags?ids=" + ",".join(map(str, flags))) if flags else None
        target = st.get("target_name") or st.get("target_row") or st.get("target") or "not identified"
        head = f"Nightreign: Deep of Night {'win' if won else 'loss'} (target {target}): "
        if not r:
            state.pop("boss_flags_seen", None)
            state.pop("boss_flags_exped", None)
            if is_don:
                logger.info(head + "defeat flags could not be read; result inconclusive.")
            return
        now = sorted(int(p.split("=")[0]) for p in r.split(",") if p.endswith("=1"))
        before, before_exped = state.get("boss_flags_seen"), state.get("boss_flags_exped")
        state["boss_flags_seen"], state["boss_flags_exped"] = now, exped
        if is_don:
            if before is None or exped is None or before_exped != exped - 1:
                logger.info(head + "no defeat-flag reading from just before this run; result inconclusive.")
                return
            new = [f for f in now if f not in set(before)]
            logger.info(head + f"ordinary defeat flags newly set: {new or 'none'}.")

    async def sync_stats(self, state: dict, c: dict, dn: Optional[dict], day: int = 1) -> List[int]:
        """Enemies felled milestones, the AP-side result history and Deep of Night (staged prototype, Opus Nov 27).
        Reads the DLL's read-only /stats (seeds/kill-count-research/NOTES.md). Kills: the per-run counter with the
        count_up rule (add increases, follow resets), plus a lifetime backstop (normal + Depths totals minus the total
        seen on the first loaded sync) that recovers whole runs played while the companion was closed and never
        subtracts.
        Run end: the total-expeditions counter rises. It goes into the result history (state["results"], one entry
        per expedition number). The session's Depths marker (S+0x3d == 2) says it was a Deep of Night run, and a rise
        in total wins (or S+0x3c) that it was won. The run's depth is /stats "depth" (S+0x54) when the DLL reports
        it, else the depth written before it departed. Then the next depth (the player's /depth choice clamped to the
        unlocked range, default the highest) is written with /deepnight.
        Returns Deep of Night checklist locations found this pass (already journalled in state["pending_locs"])."""
        found: List[int] = []
        r = await self.dll("/stats")
        try:
            st = json.loads(r) if r else None
        except ValueError:
            st = None
        if not st or not st.get("ok"):
            return found
        kills, great = int(st.get("kills", -1)), int(st.get("great_kills", -1))
        if kills >= 0:
            previous = int(state.get("kills_value", 0))
            if kills > previous:
                c["kills"] = c.get("kills", 0) + kills - previous
            # this run's peak (the session counter resets when the next run starts): for the result history
            state["run_kills_peak"] = kills if kills < previous else max(int(state.get("run_kills_peak", 0)), kills)
            state["kills_value"] = kills
            if _coop(self):
                _coop(self).set_kills(kills)  # this player's per-run kills into the party's run (k:<player>)
        if great >= 0:
            previous = int(state.get("great_value", 0))
            state["run_great_peak"] = great if great < previous else max(int(state.get("run_great_peak", 0)), great)
            state["great_value"] = great
        life = [int(st.get(k, -1)) for k in ("life_kills", "life_kills_depths")]
        # The lifetime backstop (runs played with the companion closed) is solo only: in co-op those totals include
        # runs already pooled, so it would count them twice. Known limit: such runs aren't pooled.
        if min(life) >= 0 and int(st.get("expeditions", -1)) >= 0 and not _coop(self):
            # Only once a save is loaded (the title screen may read zeros, then the save's totals)
            lv = await self.dll("/level")
            loaded = bool(lv) and '"ok":true' in lv
            if loaded:
                base = state.setdefault("kills_life_base", sum(life))
                if sum(life) < base:  # a different / restored save: re-baseline, never subtract
                    state["kills_life_base"] = base = sum(life)
                c["kills"] = max(c.get("kills", 0), sum(life) - base)
        elif min(life) >= 0 and int(st.get("expeditions", -1)) >= 0 and _coop(self):
            # Co-op (D22): kills this player made while the companion was closed = the save's lifetime total minus
            # everything this player already pooled. Pooled as its own only-growing entry, so never counted twice.
            lv = await self.dll("/level")
            if bool(lv) and '"ok":true' in lv:
                _coop(self).offline_kills(sum(life))
        exped, wins = int(st.get("expeditions", -1)), int(st.get("wins", -1))
        mode, won_byte = int(st.get("session_mode", -1)), int(st.get("session_won", -1))
        try:
            # S+0x54 (live-verified Nov 27): "session_depth" in the 0.0.115+ in-game client
            live_depth = int(st.get("depth", st.get("session_depth", 0)) or 0)
        except (TypeError, ValueError):
            live_depth = 0
        if mode == 2 and 1 <= live_depth <= 5:
            state["don_actual_depth"] = live_depth
        start = int(dn["start_depth"]) if dn else 1
        solo_rating = bool(dn and dn.get("depth_model") == "ap_rating" and not _coop_seed(self) and not _coop(self))
        rating = int(state.get("don_rating", dn["ratings"][start - 1])) if dn else 0
        checklist = (dn or {}).get("checklist") or {}
        ended_don = False
        if exped >= 0 and wins >= 0:
            last = state.get("don_expeditions")
            if last is None or exped < last:
                state["don_expeditions"], state["don_wins_seen"] = exped, wins
                if (dn or {}).get("mode") == "mixed":
                    await self.note_boss_flags(state, None, False, st, exped)
            elif exped == last and (dn or {}).get("mode") == "mixed" and state.get("boss_flags_exped") != exped:
                await self.note_boss_flags(state, None, False, st, exped)  # retry a missed baseline
            elif exped > last:
                won = wins > int(state.get("don_wins_seen", wins)) or won_byte > 0
                # Only attribute a single observed victory to the hero from that expedition.
                # A counter jump while offline can't identify the winners of intervening runs.
                run = state.get("quit_run") or {}
                if (exped == last + 1 and run.get("exped") == last and not run.get("don")
                        and wins == run.get("pair_start_wins", -2) + 1):
                    pair = run.get("nightfarer_pair")
                    location = (self.slot_data or {}).get("nightfarer_wins", {}).get(pair)
                    if location is not None and location not in self.checked_locations:
                        found.append(location)
                        state["pending_locs"] = sorted(set(state.get("pending_locs", [])) | {location})
                        logger.info("Nightreign: %s.", ID_TO_LOCATION.get(location, location))
                is_don = mode == 2
                run_depth = int(state.pop("don_actual_depth", 0) or 0) or \
                    int(state.get("don_run_depth", start)) if is_don else None
                # (don_run_day: pre-history key; a stale 3 from an older win leaked into a Day 1 loss, live Nov 27)
                state.pop("don_run_day", None)
                run_day = max(int(state.pop("run_day", 1)), 1)
                state["run_day_hold"] = True  # ignore stale night flags until they read Day 1 again
                logger.info(f"Nightreign: expedition ended (won={won}, session mode {mode}, Deep of Night depth "
                            f"{run_depth if is_don else '-'}).")
                if (dn or {}).get("mode") == "mixed":
                    await self.note_boss_flags(state, is_don, won, st, exped)
                entry = deepnight.make_entry(
                    exped, won, is_don, run_depth, run_day, max(kills, int(state.get("run_kills_peak", 0))),
                    max(great, int(state.get("run_great_peak", 0))),
                    st.get("target_name") or (st.get("target") if isinstance(st.get("target"), str) else None),
                    st.get("map"),
                    getattr(self, "last_layout_label", None) or None, missed=exped - last - 1)
                new_result = deepnight.record_result(state, entry)
                if new_result:
                    logger.info("Nightreign: result " + deepnight.describe(entry))
                if is_don and dn and new_result:
                    ended_don = True
                    if won:
                        c["don_wins"] = c.get("don_wins", 0) + 1
                        c["don_depth_won"] = max(c.get("don_depth_won", 0), run_depth)
                        found += deepnight.checklist_match(
                            checklist, st.get("target_row", st.get("target")))
                    if solo_rating:
                        witness = run if run.get("exped") == last == exped - 1 else {}
                        if run_depth >= 3 and last == exped - 1:
                            await self.remember_concealment(witness)
                        observed = witness.get("hidden_flags")
                        rating = self.report_solo_rating(dn, state, c, entry, rating, observed)
                    else:
                        rating += 200 if won else -deepnight.loss_points(dn, run_depth, run_day)
                        floor = dn["ratings"][1] if dn.get("depth_floor") and c.get("don_depth", 0) >= 2 else 0
                        rating = state["don_rating"] = max(rating, floor)
                        logger.info(f"Nightreign: Deep of Night run on Day {run_day}"
                                    + (f"; rating now {rating}." if dn.get("depth_model") == "ap_rating" else "."))
                    if _coop(self):  # D12: the party's result, counted once per run
                        _coop(self).record_don(won, run_depth, run_day)
                state["don_expeditions"], state["don_wins_seen"] = exped, wins
        quit_entry = await self.track_quit_out(state, st, exped, mode)
        if getattr(self, "journal_in_hold", False):
            await self.sync_native_journal(state)
        if quit_entry and quit_entry.get("don") and dn:
            # the game never counts a quit-out, but the rating treats it as a loss at that day.
            q_depth, q_day = int(quit_entry.get("depth") or start), int(quit_entry.get("day", 1))
            if solo_rating:
                quit_entry["depth"] = q_depth
                rating = self.report_solo_rating(dn, state, c, quit_entry, rating, [])
            else:
                rating -= deepnight.loss_points(dn, q_depth, q_day)
                floor = dn["ratings"][1] if dn.get("depth_floor") and c.get("don_depth", 0) >= 2 else 0
                rating = state["don_rating"] = max(rating, floor)
            logger.info(f"Nightreign: Deep of Night quit-out at Depth {q_depth} on Day {q_day} counts as a loss"
                        + (f"; rating now {max(rating, 0)}." if dn.get("depth_model") == "ap_rating" else "."))
        # the furthest day seen in this run (flags may clear before the results are read)
        if "run_day" not in state and "run_day_hold" not in state:
            state["run_day_hold"] = True  # new state: night flags may be left over from the last run
        if state.get("run_day_hold"):
            if day <= 1:
                state.pop("run_day_hold", None)
                state["run_day"] = 1
        else:
            state["run_day"] = max(int(state.get("run_day", 1)), day)
        if not dn:
            return found
        if checklist:
            in_run = mode == 2 or ended_don
            if in_run or "don_lord_base" not in state:
                # the first read of each run re-baselines: only flags that turn on during the run count
                found += await self.sync_don_checklist(state, checklist, in_run and bool(state.get("don_lord_run")))
            state["don_lord_run"] = mode == 2
        if _coop(self) and dn.get("depth_model") == "ap_rating":
            party = _coop(self).party_don_rating(dn)  # D12: one rating for the whole party
            if party is not None:
                rating = state["don_rating"] = party
        items = sum(1 for i in self.items_received if i.item == dn["depth_item"])
        lo, hi = deepnight.unlocked_range(dn, items, rating, shared_slot=_coop_seed(self) or bool(_coop(self)))
        self.don_range = (lo, hi)
        c["don_depth"] = max(c.get("don_depth", 0), hi)
        pick = getattr(self, "don_choice_pending", None)
        if pick is not None:  # /depth or the map page (applied here so the state file has one writer)
            self.don_choice_pending = None
            state["don_choice"] = pick
        depth = deepnight.chosen_depth(lo, hi, state.get("don_choice"))
        if mode != 2:  # not inside (or on the results of) a Deep of Night run: this is the next run's depth
            state["don_run_depth"] = depth
        if depth != getattr(self, "don_depth_sent", None):
            res = await self.dll(f"/deepnight?bypass=1&depth={depth}")
            if res and '"ok":true' in res:
                self.don_depth_sent = depth
                logger.info(f"Nightreign: Deep of Night offline at Depth {depth} ({res.strip()}).")
                self.overlay_queue.append((f"Deep of Night: Depth {depth}", "hint"))
            elif not getattr(self, "don_warned", False):
                self.don_warned = True
                logger.warning("Nightreign: this in-game client can't open Deep of Night offline (no /deepnight "
                               f"bypass): {res.strip() if res else 'no answer'}")
        await self.sync_don_menu_text(dn, lo, hi, depth, c, rating, state)
        if found:
            state["pending_locs"] = sorted({int(x) for x in state.get("pending_locs", [])} | set(found))
            names = ", ".join(checklist.get(str(f), {}).get("name", str(f)) for f in found)
            logger.info(f"Nightreign: Deep of Night checklist: {names}.")
        if dn.get("goal") and not self.goal_sent:
            done = set(self.checked_locations) | set(found) | {int(x) for x in state.get("pending_locs", [])}
            met, text = deepnight.goal_status(dn, c, done)
            if met:
                await self.send_msgs([{"cmd": "StatusUpdate", "status": ClientStatus.CLIENT_GOAL}])
                self.goal_sent = True
                logger.info(f"Nightreign: goal complete! ({text})")
        return found

    async def track_quit_out(self, state: dict, st: dict, exped: int, mode: int) -> Optional[dict]:
        """Quit-outs (0.0.123): the game counts no expedition when the player quits to the title or the
        desktop mid-run (live 0.0.122, smoke-122: expeditions stayed 0). A run is open once the player is on an m6x
        field map after this seed's character has been in the Roundtable Hold (the New Game tutorial is an m6 map
        too). Seeing the Hold again with the expedition counter unchanged, on two passes in a row, records
        "quit out (Day N, kills)". A quit to desktop is recorded when the Hold is next seen (the next launch).
        A normal end raises the counter and is recorded by sync_stats instead. Returns the quit entry, if any."""
        self.journal_in_hold = False
        run = state.get("quit_run")
        if exped < 0:
            return None
        if exped != state.get("quit_exped"):
            if "quit_exped" in state:  # a run just ended (results screen on the field map): the next one starts
                state["quit_hold_seen"] = False  # from the Hold
            state["quit_exped"] = exped
        if run and exped != int(run.get("exped", exped)):
            state.pop("quit_run", None)  # the run ended normally (or another save): nothing to record
            state.pop("quit_seen", None)
            run = None
        r = await self.dll("/player")
        try:
            player = json.loads(r) if r else None
        except ValueError:
            player = None
        if not isinstance(player, dict) or int(player.get("max_hp", 0) or 0) <= 0:
            return None
        area = player.get("map") or ""
        if area.startswith(("m10_", "m11_")):
            self.journal_in_hold = True
            state["quit_hold_seen"] = True
            if not run:
                return None
            if int(state.get("quit_seen", 0)) < 1:
                state["quit_seen"] = 1  # confirm on the next pass: the counter may rise as the results close
                return None
            state.pop("quit_run", None)
            state.pop("quit_seen", None)
            q = int(state.get("quit_seq", 0)) + 1
            state["quit_seq"] = q
            don = bool(run.get("don"))
            depth = (int(state.pop("don_actual_depth", 0) or 0) or int(run.get("depth") or 0) or None) if don else None
            day = max(int(state.pop("run_day", 1)), int(run.get("day", 1)), 1)
            state["run_day_hold"] = True  # ignore stale night flags until they read Day 1 again
            entry = deepnight.make_quit_entry(
                q, don, depth, day, int(state.get("run_kills_peak", 0)), int(state.get("run_great_peak", 0)),
                run.get("target"), run.get("map"), getattr(self, "last_layout_label", None) or None)
            if deepnight.record_result(state, entry):
                logger.info("Nightreign: result " + deepnight.describe(entry))
            return entry
        if area.startswith("m6") and state.get("quit_hold_seen"):
            if not run:
                run = state["quit_run"] = {"exped": exped}
            state.pop("quit_seen", None)
            run["don"] = bool(run.get("don")) or mode == 2
            if (self.slot_data or {}).get("nightfarer_wins"):
                row = st.get("target_row", -1)
                if (mode >= 0 and mode != 2 and 0 <= row <= 7 and row == st.get("session_target")
                        and st.get("wins", -1) >= 0):
                    raw_hero = await self.dll("/hero")
                    try:
                        hero = json.loads(raw_hero or "{}").get("hero")
                    except ValueError:
                        hero = None
                    if isinstance(hero, int) and 1 <= hero <= len(NIGHTFARERS):
                        run["nightfarer_pair"] = f"{row}/{hero}"
                        run.setdefault("pair_start_wins", st["wins"])
                elif row >= 0 or mode == 2:
                    run.pop("nightfarer_pair", None)
            if mode == 2:
                run["depth"] = int(state.get("don_actual_depth") or state.get("don_run_depth") or 0) or None
                dn = (self.slot_data or {}).get("deep_of_night") or {}
                if ((run["depth"] or 0) >= 3 and dn.get("depth_model") == "ap_rating"
                        and not _coop_seed(self) and not _coop(self)
                        and len(run.get("hidden_flags", ())) < len(deepnight.HIDDEN_FLAGS)):
                    await self.remember_concealment(run)
            run["day"] = max(int(run.get("day", 1)), int(state.get("run_day", 1)))
            target = st.get("target_name") or (st.get("target") if isinstance(st.get("target"), str) else None)
            for key, value in (("target", target), ("map", st.get("map"))):
                if value not in (None, "", -1):
                    run[key] = value
        return None

    async def sync_native_journal(self, state: dict) -> None:
        from . import native_results
        entries = state.get(deepnight.HISTORY_KEY, [])
        now = time.monotonic()
        save = context_save(self)
        if getattr(self, "native_journal_seed", None) != save:
            self.native_journal_seed = save
            self.native_journal_probe_at = self.native_journal_panel_at = -100
            self.native_journal_signature = self.native_journal_view = self.native_journal_panel = None
        if now - self.native_journal_probe_at >= 8:
            self.native_journal_probe_at = now
            try:
                path = None if _coop_seed(self) else native_result_save(self)
                if path:
                    signature = (path, path.stat().st_mtime_ns, len(entries), entries[-1].get("time") if entries else None)
                    if signature != self.native_journal_signature:
                        records = await asyncio.to_thread(native_results.read_records, path)
                        rows = native_results.seed_records(records, entries, state.get("result_cache_baseline"))
                        self.native_journal_view = native_results.game_history(rows)
                        self.native_journal_signature = signature
                else:
                    self.native_journal_view = self.native_journal_signature = None
            except native_results.READ_ERRORS:
                pass  # The game can be writing this save. Retry on the next pass.
        text, panel = self.native_journal_view or (deepnight.journal_text(entries), "")
        if panel != self.native_journal_panel or now - self.native_journal_panel_at >= 60:
            if await self.dll("/overlay?resulthistory=" + urllib.parse.quote(panel, safe="")) is not None:
                self.native_journal_panel, self.native_journal_panel_at = panel, now
        await self.sync_journal_results(entries, text)

    async def sync_journal_results(self, entries: list, text: Optional[str] = None) -> None:
        text = text or deepnight.journal_text(entries)
        now = time.monotonic()
        if text == getattr(self, "journal_attempt_text", None) and now - self.journal_attempt_at < 60:
            return
        self.journal_attempt_text, self.journal_attempt_at = text, now
        gc, sc, mid = deepnight.RESULT_DIALOG
        orig = urllib.parse.quote(deepnight.RESULT_DIALOG_ORIGINAL, safe="")
        path = f"/text?gc={gc}&sc={sc}&id={mid}&original={orig}"
        try:
            probe = json.loads(await self.dll(path) or "{}")
        except ValueError:
            return
        if not isinstance(probe, dict) or probe.get("tables") != 1 or probe.get("original_guard") is not True:
            return  # Older DLL, another language/version, or an ambiguous match: /results remains available.
        if probe.get("ok") is True and probe.get("text") != text:
            await self.dll(f"{path}&tidx=0&set={urllib.parse.quote(text, safe='')}")

    async def sync_don_menu_text(self, dn: dict, lo: int, hi: int, depth: int, c: dict, rating: int,
                                 state: dict) -> None:
        """Show the next run's depth and the score on the Expeditions menu's Deep of Night row (in-memory text only).
        Written when it changes, and re-written about once a minute in case the game reloaded its text."""
        goal_text = None
        if dn.get("goal"):
            done = set(self.checked_locations) | {int(x) for x in state.get("pending_locs", [])}
            goal_text = deepnight.goal_status(dn, c, done)[1]
        texts = deepnight.menu_text(dn, lo, hi, depth, c, rating, goal_text)
        now = time.monotonic()
        if texts == getattr(self, "don_menu_sent", None) and now - getattr(self, "don_menu_at", 0.0) < 60:
            return
        gc, sc = deepnight.MENU_FMG
        ok = True
        for mid, text in zip((deepnight.MENU_NAME_ID, deepnight.MENU_DESC_ID), texts):
            r = await self.dll(f"/text?gc={gc}&sc={sc}&id={mid}&set={urllib.parse.quote(text, safe='')}")
            ok &= bool(r) and '"ok":true' in r
        self.don_menu_at = now
        if ok:
            if texts != getattr(self, "don_menu_sent", None):
                logger.info(f"Nightreign: Deep of Night menu row now shows Depth {depth}.")
            self.don_menu_sent = texts
        elif not getattr(self, "don_menu_warned", False):
            self.don_menu_warned = True
            logger.warning("Nightreign: couldn't write the Deep of Night menu text (the overlay still shows the depth).")

    async def sync_don_checklist(self, state: dict, checklist: dict, counting: bool) -> List[int]:
        """Deep of Night Nightlord checklist (only mode): a Nightlord / Everdark defeat flag that turns on during a Deep
        of Night run checks that entry. The flags are assumed shared with normal runs (to verify live). Read only
        inside Deep of Night runs; the first read of a run (counting False) merges whatever is already on into the
        baseline, so flags from the template save or from outside Deep of Night never count."""
        flags = sorted({f for e in checklist.values() for f in e.get("flags", [])})
        vals = await self.read_flags(flags) if flags else None
        if vals is None:
            return []
        on = {f for f, v in vals.items() if v == "1"}
        if "don_lord_base" not in state:
            state["don_lord_base"] = sorted(on)
            return []
        base = set(state["don_lord_base"])
        if not counting:
            state["don_lord_base"] = sorted(base | on)  # already on when the run started: not this run's kill
            return []
        return [int(loc) for loc, e in checklist.items()
                if int(loc) not in self.checked_locations and any(f in on and f not in base for f in e.get("flags", []))]

    async def apply_flask_replace(self, save_name: str) -> None:
        """church_flask_reward: replace: the church's flask charge becomes the AP item. One /flask?take=1&op=N per
        new church check (state["flask_ops"], queued by sync_counters with the game session): the in-game client
        lowers max flasks (PlayerGameData + 0xFF) and the current charges (the flask's inventory quantity) by one,
        never below 1, and answers the same op id with the same result (a lost reply can't take twice).
        A take is dropped when its game session ended or the player is back in the Roundtable (it never hits the
        next run), or when the game refuses it for good (terminal: max at 1 / no flask). Transport failures are
        retried next sync; an unverified write gets a fresh op id and is retried."""
        st = load_state(save_name)
        ops = list(st.get("flask_ops", []))
        legacy = int(st.get("flask_replace_due", 0))  # queue format before 2026-11-23 04:30
        if legacy:
            session = getattr(self, "shop_session", None)
            for _ in range(legacy):
                st["flask_op_seq"] = int(st.get("flask_op_seq", 0)) + 1
                ops.append({"op": st["flask_op_seq"], "session": session})
            st["flask_replace_due"] = 0
        if not ops:
            if legacy:
                save_state(save_name, st)
            return
        r = await self.dll("/player")
        try:
            where = (json.loads(r).get("map") or "") if r else ""
        except ValueError:
            where = ""
        session = getattr(self, "shop_session", None)
        keep = []
        new_max = None
        for i, o in enumerate(ops):
            if where.startswith(("m10_", "m11_")) or (o.get("session") and session and o["session"] != session):
                logger.info("Nightreign: a church flask replacement was dropped (that expedition is over).")
                continue
            if not where:
                keep.extend(ops[i:])  # not in game right now
                break
            r = await self.dll(f"/flask?take=1&op={o['op']}")
            try:
                res = json.loads(r) if r else None
            except ValueError:
                res = None
            if res is None:
                keep.extend(ops[i:])  # transport failure / old in-game client: retry the same op next sync
                break
            if res.get("max") is not None and (res.get("ok") or res.get("terminal")):
                new_max = int(res["max"])
            if res.get("ok"):
                logger.info(f"Nightreign: the church's flask charge was replaced by the AP item (now "
                            f"{res.get('current')}/{res.get('max')} flasks"
                            + ("; your last charge was left alone" if not res.get("took_current", True) else "") + ").")
            elif res.get("terminal"):
                logger.info(f"Nightreign: church flask replacement skipped: {res.get('error')}.")
            else:  # write not verified: retry with a fresh op id next sync
                st["flask_op_seq"] = int(st.get("flask_op_seq", 0)) + 1
                keep.append({"op": st["flask_op_seq"], "session": o.get("session")})
                keep.extend(ops[i + 1:])
                break
        if new_max is not None:
            # The flask flag counter (9041-9044) mirrors max flasks and is how pickups are seen. The game sets it to the
            # new max at a pickup; after our take it would stay one too high, so the NEXT church raises max back to the
            # counter's value and the pickup is invisible (live 2026-11-23: West church missed after Southwest).
            v = max(0, min(15, new_max))
            for i, f in enumerate(FLASK_BITS):
                await self.dll(f"/set?id={f}&v={(v >> i) & 1}")
            # our own writes land in the DLL change log one bit at a time (passing through higher values): skip
            # those entries (sync_counters / read_change_log) and start from the written value
            stat = await self.dll("/status")
            try:
                skip_seq = int(json.loads(stat).get("changes", 0)) if stat else 0
            except ValueError:
                skip_seq = 0
        st2 = load_state(save_name)
        if new_max is not None:
            st2["flask_value"] = max(0, min(15, new_max))
            st2["flask_skip_seq"] = skip_seq
        st2["flask_ops"] = keep
        st2["flask_op_seq"] = max(int(st2.get("flask_op_seq", 0)), int(st.get("flask_op_seq", 0)))
        st2["flask_replace_due"] = 0
        save_state(save_name, st2)

    def set_hollow_band(self, value):
        if value == "all":
            self.hollow_band = None
        else:
            if str(value) not in {str(b) for b in layout.hollow.BANDS}:
                return {"ok": False, "message": "Choose all or one of " + ", ".join(map(str, layout.hollow.BANDS))}
            self.hollow_band = int(value)
        return {"ok": True, "message": f"Great Hollow map elevation set to {value}."}

    async def sync_layout(self) -> None:
        """Detect the expedition's map layout from flags and publish it to the map page."""
        self._verified_physical = None
        vals = await self.read_flags(sorted(exppool.TRACKED))
        if vals is None or any(vals.get(f) not in ("0", "1") for f in exppool.TRACKED):
            return
        on = {f for f, v in vals.items() if v == "1"}
        if 7604 in on and (self.slot_data or {}).get("great_hollow", (self.slot_data or {}).get("forsaken_hollows", True)):
            crystal_flags = await self.read_flags(sorted(layout.hollow.FLAGS))
            if crystal_flags and all(crystal_flags.get(f) in ("0", "1") for f in layout.hollow.FLAGS):
                on.update(f for f, v in crystal_flags.items() if v == "1")
        raw_player = await self.dll("/player")
        try:
            player = json.loads(raw_player) if raw_player else {}
        except ValueError:
            player = {}
        if getattr(self, "hero_builder", None) and player.get("map") != HOLD_MAP:
            self.hero_builder.leave_hold()
        in_hold = player.get("map", "").startswith(("m10_", "m11_"))
        # formidable_reveal (0.0.74): game_reveal hides formidable field-boss checks until the game's Day-2 reveal
        reveal_mode = (self.slot_data or {}).get("formidable_reveal", "game_reveal")
        revealed = reveal_mode != "game_reveal" or exppool.REVEAL_FLAG in on
        was_revealed = getattr(self, "formidable_revealed", None)
        self.formidable_revealed = revealed
        seen_before = set(getattr(self, "formidable_slots_seen", set()))
        self.formidable_slots_seen = {sl for sl in exppool.SLOT_REVEAL_SLOTS if exppool.SLOT_REVEAL_BASE + sl in on}
        binds = await self.sync_pool(None, on & layout.FLAG_TILE.keys(), on, in_hold=in_hold)
        level_now = self.map_level or (self.slot_data or {}).get("map_info_level", "full")
        if revealed and was_revealed is False and reveal_mode == "game_reveal" and level_now != "off":
            hard = [(loc, sp) for loc, sp in binds.items() if loc not in self.checked_locations
                    and sp.get("tier") == "H" and sp.get("slot") not in tier_data.CASTLE_ROOF_SLOTS]
            lines = ["Day 2: the formidable bosses are revealed."]
            if hard:
                lines.append("Your expedition check(s) on them are now on the map.")
                self.announce_pool(dict(hard))
            for line in lines:
                logger.info(f"Nightreign: {line}")
                self.overlay_queue.append((line, "hint"))
        if not revealed and reveal_mode == "game_reveal" and level_now != "off":
            # a single red boss found up close before Day 2: its hidden check is pinned now
            found = {loc: sp for loc, sp in binds.items() if loc not in self.checked_locations and sp.get("tier") == "H"
                     and sp.get("slot") in self.formidable_slots_seen - seen_before}
            if found:
                self.announce_pool(found)
        cands, how, attempt = self._layout_observation
        if not attempt:
            self.kill_pos.clear()
            self.church_visited.clear()
            await self.apply_pins()
        pool_candidates = cands
        if len({layout.PATTERNS[c][0] for c in cands}) > 1 and player.get("map") and not in_hold:
            stats = await self.coop_stats()
            display_candidates = layout.candidates_for_target(cands, stats)
            if display_candidates != cands:
                cands, how = display_candidates, how + "+target"
        if len(cands) > 1 and player.get("map") and not in_hold:
            pin = expedition_seed(self.slot_data or {}, seed_id(self), self.slot or 0)
            display_candidates = layout.candidates_for_native(cands, player, pin)
            if display_candidates != cands:
                cands, how = display_candidates, how + "+native"
        self._layout_frame = (cands, how, attempt, binds, on, reveal_mode, revealed, player, pool_candidates)
        self.publish_layout(*self._layout_frame)
        if attempt.get("physical_encounters") and cands == [attempt["physical_encounters"]["key"][0]]:
            snapshot = {"seed": seed_id(self), "identity": attempt["physical_encounters"]["key"], "physical": attempt["physical_encounters"]["cleared"],
                        "last_by_slot": dict(attempt["physical_encounters"]["last"]), "progress": mappage.STATE.get("progress"),
                        "checked": sorted(self.checked_locations), "bindings": binds,
                        "markers": [{k: p.get(k) for k in ("slot", "type", "status", "open_checks", "done_checks")}
                                    for p in mappage.STATE["pois"]]}
            if snapshot != getattr(self, "_marker_snapshot", None):
                with (INSTALL_DIR / "marker-observations.jsonl").open("a", encoding="utf8") as out:
                    out.write(json.dumps({"time": time.time(), "player": player.get("world"), **snapshot}) + "\n")
                self._marker_snapshot = snapshot
        await self.sync_minimap()
        level = self.map_level or (self.slot_data or {}).get("map_info_level", "full")
        # Connected scouts missing locations. Recover bought shop labels too when joining an existing room.
        if level == "full" and (self.slot_data or {}).get("shop_ap") and self.server:
            connection = (self.server, seed_id(self), self.slot)
            if getattr(self, "_shop_map_scout", None) != connection:
                flags = {f for cfg in self.slot_data["shop_ap"].values() for f in cfg["flags"]}
                flags.update((self.slot_data.get("shared_merchant") or {}).get("flags", ()))
                bought = [loc for loc, f in self.location_flags.items() if f in flags
                          and loc in self.checked_locations and loc not in self.locations_info]
                if bought:
                    await self.send_msgs([{"cmd": "LocationScouts", "locations": bought, "create_as_hint": 0}])
                self._shop_map_scout = connection

    def publish_layout(self, cands, how, attempt, binds, on, reveal_mode, revealed, player, pool_candidates) -> None:
        """Rebuild both map views from the last observed expedition and current server acknowledgments."""
        field_on = set(attempt.get("kills", []))
        positions = {int(k): v for k, v in attempt.get("positions", {}).items()}
        sets = {int(k): v for k, v in (self.slot_data or {}).get("location_flag_sets", {}).items()}
        flag_checks: Dict[int, list] = {}
        for loc, flags in sets.items():
            for f in flags:
                flag_checks.setdefault(f, []).append(loc)
        churches = {int(k): tuple(v) for k, v in (self.slot_data or {}).get("church_locations", {}).items()}
        level = self.map_level or (self.slot_data or {}).get("map_info_level", "full")
        labels = self.location_labels() if level == "full" else ID_TO_LOCATION
        state = layout.build_state(cands, how, field_on, flag_checks, set(self.checked_locations),
                                   labels, positions, churches, attempt.get("churches", []))
        poi_tiers(state)
        flag_locs = {f: list(ls) for f, ls in flag_checks.items()}
        for loc, f in self.location_flags.items():
            flag_locs.setdefault(f, []).append(loc)
        add_shifted_pois(state, on, flag_locs, set(self.checked_locations), labels)
        if cands and binds:
            # Show this run's expedition checks on their spots (and night-boss ones in the header).
            state["pool"] = []
            for loc, spot in binds.items():
                done = loc in self.checked_locations
                label = labels.get(loc, str(loc))
                where = ("a formidable field boss (revealed on Day 2)" if hidden_formidable(self, spot)
                         else spot_label(self, spot, cands))
                if spot["kind"] == "encounter":
                    hard = spot.get("hard", False)
                    where = exppool.encounter_objective(spot["count"], hard,
                        (self.slot_data or {}).get("exp_kinds", exppool.KINDS_ALL),
                        len(attempt.get("hard_tiles" if hard else "boss_tiles", ())))
                state["pool"].append({"label": label, "where": where, "done": done,
                                      "category": layout.assignment_kind(spot, cands)})
                for poi in state["pois"]:
                    if spot["kind"] in ("tile", "church") and poi["slot"] == spot["slot"]:
                        bucket = "done_checks" if done else "open_checks"
                        poi[bucket].append(label)
                        if done:
                            poi["all_named_done"] = True
            sd = self.slot_data or {}
            exppool.mark_fallback_spots(state, attempt, binds, set(self.checked_locations),
                                        sd.get("exp_kinds", exppool.KINDS_ALL),
                                        sd.get("great_hollow", sd.get("forsaken_hollows", True)),
                                        sd.get("basement_counts_as_hard", True), patterns=pool_candidates)
        sample = attempt.get("physical_encounters", {})
        if sample and sample["key"] == getattr(self, "_verified_physical", None) and cands == [sample["key"][0]]:
            from . import physical_encounters
            physical_encounters.mark(state, physical_encounters.SITES[cands[0]], set(sample["cleared"]),
                            self.slot_data["count_locations"], self.checked_locations, labels)
        apply_formidable_reveal(state, reveal_mode, revealed, self.formidable_slots_seen, on)
        layout.apply_native_map_points(state, on)
        apply_church_roles(state, self.slot_data or {}, set(self.checked_locations), labels)
        if cands:
            state["player"] = player.get("world")
        state = layout.redact(state, level, labels_are_plain=level != "full",
                              hollow_band=getattr(self, "hollow_band", None))
        state["shops"] = mappage.shop_inventory(self, level)
        state["progress"] = self.progress()
        state["deep_night"] = self.deep_night_page()
        if cands and state.get("label"):
            self.last_layout_label = state["label"]  # for the result history (the run's map)
        mappage.STATE = state
        key = (tuple(cands), how)
        if key != self.layout_key:
            self.layout_key = key
            if cands and level != "off":
                n_open = sum(1 for p in state["pois"] if p["open_checks"] and not p["killed"])
                night = " or ".join(" / ".join(pair) for pair in state.get("night_pairs", []))
                pattern = f"pattern {cands[0]}" if len(cands) == 1 else f"possible patterns {cands}"
                logger.info(f"Nightreign: layout {state['label']}, {pattern}"
                            + f": {n_open} spots hold checks"
                            + (f"; night bosses: {night}" if night else "")
                            + ". /map or /layout for details.")

    async def sync_starting_weapons(self) -> None:
        """starting_weapon: write each Nightfarer's seed weapon into all their CharaInitParam garb rows
        (equip_Wep_Right_1 @ +0x4). Param edits vanish on game restart, so this runs once per DLL session."""
        chosen = {int(k): int(v) for k, v in ((self.slot_data or {}).get("starting_weapons") or {}).items()}
        if not chosen:
            return
        st = await self.dll("/status")
        try:
            session = json.loads(st).get("flag_man") if st else None
        except ValueError:
            session = None
        if not session or session == self.weapons_session:
            return
        ok = fail = 0
        for hero, wid in chosen.items():
            for row in STARTING_KITS.get(hero, (0, []))[1]:
                r = await self.dll(f"/paramset?name=CharaInitParam&id={row}&off={WEP_RIGHT_1_OFFSET}&u32={wid}")
                if r and '"ok":true' in r:
                    ok += 1
                else:
                    fail += 1
        if ok and not fail:
            self.weapons_session = session
            names = ", ".join(f"{NIGHTFARERS[h - 1].name}: {WEAPON_POOL.get(w, ('?',))[0]}"
                              for h, w in sorted(chosen.items()) if h - 1 < len(NIGHTFARERS))
            logger.info(f"Nightreign: starting weapons set ({names}).")

    async def sync_remembrance_locks(self) -> None:
        """remembrance_chapter_items: the Roundtable journal can Begin / Resume a chapter only when PersonalScenarioParam
        +0x19 bit 0x02 is set on the selected row (). Clear it on every row of a chapter whose AP item
        hasn't arrived; put the original byte back once it has, or when the chapter is already under way (its flashback
        flag is on: never block an active Remembrance). Param edits vanish on game restart: per game session cache."""
        sd = self.slot_data or {}
        mode = sd.get("remembrance_unlocks") or ("per_chapter" if sd.get("remembrance_chapter_items") else "vanilla")
        if mode == "vanilla":
            return
        from .remembrance_chapters import CHAPTERS, CHAPTER_BUTTON_BIT, CHAPTER_BYTE_OFFSET
        st = await self.dll("/status")
        try:
            session = json.loads(st).get("flag_man") if st else None
        except ValueError:
            session = None
        if not session or session == "0x0":
            return
        if getattr(self, "chapter_session", None) != session:
            self.chapter_session, self.chapter_written = session, {}
        have = self.received_names()
        flags = await self.read_flags(sorted({c[2] for c in CHAPTERS}))
        if flags is None:
            return
        want = {}
        def owned(hero: int, no: int) -> bool:
            name = NIGHTFARERS[hero - 1].name
            if mode == "global":
                return "Remembrance Unlock" in have
            if mode == "per_nightfarer":
                return f"{name} Remembrance Unlock" in have
            return f"{name} Remembrance Chapter {no}" in have

        for hero, no, flag, _first, _last, rows in CHAPTERS:
            open_ = owned(hero, no) or flags.get(flag) == "1"
            for row, orig in rows:
                want[row] = orig if open_ else orig & ~CHAPTER_BUTTON_BIT & 0xFF
        writes = [(row, CHAPTER_BYTE_OFFSET, "u8", v) for row, v in sorted(want.items())
                  if self.chapter_written.get(row) != v]
        if writes and await self.param_writes("PersonalScenarioParam", writes):
            self.chapter_written.update({r: v for r, _o, _k, v in writes})
            locked = sum(1 for hero, no, flag, *_ in CHAPTERS if not owned(hero, no) and flags.get(flag) != "1")
            logger.info(f"Nightreign: Remembrance journal updated ({locked} chapter(s) locked until their item arrives).")

    async def check_data_profile(self) -> None:
        """Mod data profiles (, tools/mod_profiles.md): three param words that AP never writes tell vanilla,
        More Map Variations, MoreWeapons and Skin Overhaul apart. Once per game session, warn when the running game's
        data doesn't match the profile the seed was made for (map checks, kits and shops could be wrong)."""
        session = getattr(self, "shop_session", None) or "?"
        if getattr(self, "profile_session", None) == session:
            return
        probes = (("LotResultPlayAreaParam", 0, 0x10), ("EquipParamWeapon", 24040000, 0xEC), ("CharaInitParam", 50730, 0x1C))
        got = []
        for name, row, off in probes:
            w = await self._param_words(name, row, (off,))
            if w is None:
                return  # params not ready yet: try again later
            got.append(w[off])
        self.profile_session = session
        known = {(318509889, 16455680, 5037000): "vanilla", (325915486, 16455680, 5037000): "More Map Variations",
                 (318509889, 65411072, 5037000): "MoreWeapons", (318509889, 16455680, 6001700): "Skin Overhaul"}
        running = known.get(tuple(got), "an unknown modded game data set")
        self.running_profile = running
        if _coop(self):  # D6: the party sees this player's game data; the gate compares it with the seed's
            _coop(self).build["data_profile"] = running
            _coop(self).heartbeat(force=True)
        expected = {"vanilla": "vanilla"}.get((self.slot_data or {}).get("data_profile", "vanilla"), "vanilla")
        if running != expected:
            msg = (f"This seed was made for {expected} game data, but the game is running {running}. Map spots, "
                   "checks, starting kits and shops may be wrong. Launch without that mod (or use a seed made for it).")
            logger.warning("Nightreign: " + msg)
            self.overlay_queue.append((msg, "hint"))
        else:
            logger.debug(f"Nightreign: game data profile {running} (matches the seed).")

    async def sync_favors(self) -> None:
        """set_piece_roles replaced: a received "Favor of the ..." item turns on its AP entitlement flag (69781 Woods,
        69782 Mountaintop, 69783 Great Hollow; the seed's set-piece package grants the favor from it while that
        Shifting Earth is active). Reconciled once per game session and whenever a new one arrives."""
        flags = {n: int(f) for n, f in ((self.slot_data or {}).get("favor_flags") or {}).items()}
        if not flags:
            return
        have = self.received_names()
        want = {f for n, f in flags.items() if n in have}
        session = getattr(self, "shop_session", None) or "?"
        key = (session, tuple(sorted(want)))
        if not want or getattr(self, "favors_applied", None) == key:
            return
        vals = await self.read_flags(sorted(want))
        if vals is None:
            return
        ok = True
        for f in sorted(want):
            if vals.get(f) != "1":
                r = await self.dll(f"/set?id={f}&v=1")
                ok &= bool(r and '"ok":true' in r)
        if ok:
            self.favors_applied = key
            names = [n for n, f in flags.items() if f in want]
            logger.info(f"Nightreign: favors active: {', '.join(sorted(names))} (while their Shifting Earth is up).")

    async def sync_repeat_rewards(self, process_scope: str) -> None:
        """Freeze replacement eligibility during an expedition, including field reconnects."""
        sd = self.slot_data
        if not sd or not sd.get("restore_cleared_rewards"):
            return
        owner = (seed_id(self), self.team, self.slot)
        if not all((owner[0], owner[2])) or process_scope != currency.scope(*owner):
            return
        sites = set(replaced_set_pieces(sd))
        # Take the server snapshot before observing the Hold. An acknowledgement arriving during the
        # location probe cannot turn a first-visit pickup into a second reward during departure.
        desired = {flag: LOCATION_TABLE[name] in self.checked_locations
                   for site, (name, flag) in setpieces.REPEAT_GATES.items() if "repeat_" + site in sites}
        if not desired:
            return
        values = await self.read_flags(desired)
        if not values:
            return
        changes = [(flag, int(on)) for flag, on in desired.items() if values.get(flag) == str(int(not on))]
        if not changes:
            return
        try:
            player = json.loads(await self.dll("/player") or "null")
        except ValueError:
            return
        if not isinstance(player, dict) or player.get("map") != HOLD_MAP or type(player.get("hp")) is not int or player["hp"] <= 0:
            return
        for flag, value in changes:
            if self.slot_data is not sd or (seed_id(self), self.team, self.slot) != owner:
                return
            await self.dll(f"/set?id={flag}&v={value}")

    async def sync_native_heroes(self) -> None:
        """0.0.90 (run17: Duchess playable but no journal tab). The Roundtable Journal's tab and story for Duchess /
        Revenant / Scholar / Undertaker come from their personal-scenario scripts (t000005004 / 6 / 9 ...), which wait
        for the NATIVE unlock flag (6031 / 6037 / 6038 / 6039; HeroParam selection is AP's own 6000/6001 redirect, so
        these flags never unlock a Nightfarer by themselves). Other heroes' chapters wait on them too (Wylder chapter 1
        on 6031, Duchess chapter 1 / Guardian chapter 4 on 6037). Turn a native flag on once its Nightfarer item has
        arrived; never off. Story side effects as in vanilla: the hero's skins / pedestal flags (m10 events 1000002705
        / 2706, after the first Nightlord win), the relic filter tab, and the Duchess unlock conversation is skipped."""
        from .remembrance_gates import NATIVE_HERO_FLAGS
        have = self.received_names()
        want = sorted(f for n, f in NATIVE_HERO_FLAGS.items() if n in have)
        session = getattr(self, "shop_session", None) or "?"
        key = (session, tuple(want))
        if not want or getattr(self, "native_heroes_applied", None) == key:
            return
        vals = await self.read_flags(want)
        if vals is None:
            return
        ok = True
        for f in want:
            if vals.get(f) != "1":
                r = await self.dll(f"/set?id={f}&v=1")
                ok &= bool(r and '"ok":true' in r)
                if r and '"ok":true' in r:
                    name = next(n for n, x in NATIVE_HERO_FLAGS.items() if x == f)
                    logger.info(f"Nightreign: {name} unlocked in the Roundtable story too (journal tab, chapters).")
        if ok:
            self.native_heroes_applied = key

    async def sync_revives(self) -> None:
        """Noklateo Revive items (0.0.88, ): one Noklateo revive per received copy. Flags (slot_data
        noklateo_revive.flags = request, armed, spent; the seed's package holds the two game events): with copies left
        (received - spent, spent journaled per save) and nothing requested / armed, raise REQUEST; the game grants the
        favor once the expedition is under way and turns ARMED on. When it revives you the game turns SPENT on: count
        it (journal first, then clear the flag; a crash in between can't count it twice). An unused copy: game event
        69789 turns ARMED off once a new expedition has neither the favor nor the used marker; the client then
        requests it again. The client never clears ARMED itself."""
        cfg = (self.slot_data or {}).get("noklateo_revive") or {}
        if not cfg.get("flags"):
            return
        req, armed, spent = (int(f) for f in cfg["flags"])
        item = cfg.get("item", "Noklateo Revive")
        received = sum(1 for i in self.items_received if ID_TO_ITEM.get(i.item) == item)
        if not received:
            return
        save_name = context_save(self)
        vals = await self.read_flags([req, armed, spent])
        if vals is None:
            return
        st = load_state(save_name)
        used = int(st.get("revives_spent", 0))
        if vals.get(spent) == "1":
            if self.slot_data.get("restore_cleared_rewards") and vals.get(armed) != "0":
                return  # the native expiry/use event has published the spend and still owns the charge
            if not st.get("revive_spent_latched"):
                st["revives_spent"], st["revive_spent_latched"] = used + 1, True
                st.pop("revive_armed_seen", None)  # spent, not "unused"
                save_state(save_name, st)
                reason = "used or expired" if self.slot_data.get("restore_cleared_rewards") else "used"
                logger.info(f"Nightreign: Noklateo Revive {reason} ({max(0, received - used - 1)} left).")
            r = await self.dll(f"/set?id={spent}&v=0")
            if r and '"ok":true' in r:
                st = load_state(save_name)
                st["revive_spent_latched"] = False
                save_state(save_name, st)
            return
        if st.get("revive_spent_latched"):  # cleared last time, the readback just didn't get journaled
            st["revive_spent_latched"] = False
            save_state(save_name, st)
        if vals.get(armed) == "1":
            # Legacy event 69789 returns a lost unused copy. The opt-in events debit it at the Hold or next
            # genuine Day 1 and keep the next queued copy gated. Both packages own the ARMED flag.
            if not self.slot_data.get("restore_cleared_rewards") and not st.get("revive_armed_seen"):
                st["revive_armed_seen"] = True
                save_state(save_name, st)
            return
        if st.pop("revive_armed_seen", False):
            save_state(save_name, st)
            logger.info("Nightreign: unused Noklateo Revive kept for your next expedition.")
        if vals.get(req) == "1" or received - used <= 0:
            return
        r = await self.dll(f"/set?id={req}&v=1")
        if r and '"ok":true' in r:
            logger.info(f"Nightreign: Noklateo Revive ready ({received - used} left): you get it once your next "
                        "expedition's Day 1 starts.")

    async def sync_garb_vouchers(self) -> None:
        vouchers = (self.slot_data or {}).get("garb_vouchers")
        if not vouchers:
            return
        from .garbs import GARBS
        session = await self.shop_session_check()
        if not session:
            return
        if session != getattr(self, "garb_session", None):
            self.garb_session, self.garb_written = session, {}
        received = {item.item for item in self.items_received}
        writes, changed = [], {}
        for goods, _, _, _, rows in GARBS:
            if str(goods) not in vouchers:
                continue
            owned = vouchers[str(goods)] in received
            if self.garb_written.get(goods) == owned:
                continue
            for row in rows:
                writes.append((row, shopap.F_VALUE, "u32", 0))
                writes.append((row, shopap.F_RELEASE, "u32", FLAG_ALWAYS_ON if owned else FLAG_ALWAYS_OFF))
            changed[goods] = owned
        if writes and await self.param_writes("ShopLineupParam", writes):
            self.garb_written.update(changed)

    async def sync_chalices(self) -> None:
        """chalice_unlocks: ap_items: a relic vessel is selectable only when its item arrived: AntiqueStandParam row
        +0x0C (signed unlock flag, CS::AntiqueStandParam::CalcCanUse; ) -> 6001 (always on) when received,
        6000 (always off) when not. Each Nightfarer's starting Urn is left alone. Params reset with the game: per
        session write cache."""
        if (self.slot_data or {}).get("chalice_unlocks") != "ap_items":
            return
        from .chalice_data import CHALICES, CHALICE_UNLOCK_OFFSET
        st = await self.dll("/status")
        try:
            session = json.loads(st).get("flag_man") if st else None
        except ValueError:
            session = None
        if not session or session == "0x0":
            return
        if getattr(self, "chalice_session", None) != session:
            self.chalice_session, self.chalice_written = session, {}
        have = self.received_names()
        want = {stand: (FLAG_ALWAYS_ON if f"Chalice: {vessel}" in have else FLAG_ALWAYS_OFF)
                for stand, _farer, vessel, _flag, kind in CHALICES if kind != "default"}
        writes = [(stand, CHALICE_UNLOCK_OFFSET, "u32", v) for stand, v in sorted(want.items())
                  if self.chalice_written.get(stand) != v]
        if writes and await self.param_writes("AntiqueStandParam", writes):
            self.chalice_written.update({r: v for r, _o, _k, v in writes})
            n = sum(1 for v in want.values() if v == FLAG_ALWAYS_ON)
            logger.info(f"Nightreign: relic vessels updated ({n} of {len(want)} unlocked by items).")

    async def sync_hold_facilities(self, session) -> None:
        """Open the Dresser, the Collector Signboard and their Hold-menu destinations on a loaded AP save."""
        key = (seed_id(self), self.team, self.slot, session)
        if session and getattr(self, "hold_facilities_ready", None) == key:
            return
        # 6050 opens the Dresser and gates menu row 1020. The Signboard uses 10001861 for the
        # physical board and the persistent first-visit flag 10001860 for menu row 1065.
        flags = (6050, 10001861, 10001860)
        values = await self.read_flags(flags)
        if not values or any(values.get(flag) not in ("0", "1") for flag in flags):
            return
        for flag in flags:
            if values[flag] == "0":
                reply = await self.dll(f"/set?id={flag}&v=1")
                if not reply or '"ok":true' not in reply:
                    return
        self.hold_facilities_ready = key

    async def sync_solo_default(self, solo: bool = True) -> None:
        """Expeditions -> Number of Players: we're always offline, so set One player once per game session when the
        save is loaded in the Roundtable (DLL /solo, : menu save data byte; the menu reads it when it opens).
        Once per session only, so a manual change in the menu is respected. Needs the in-game client 13:20+.
        Co-op seeds (solo=False) leave Number of Players alone (it would force Seamless's Solo Mission) and only turn
        the tutorial popups off."""
        session = getattr(self, "shop_session", None) or "?"
        if getattr(self, "solo_session", None) == session:
            return
        r = await self.dll("/player")
        try:
            area = (json.loads(r).get("map") or "") if r else ""
        except ValueError:
            return
        if not area.startswith(("m10_", "m11_")):
            return
        if not solo:
            t = await self.dll("/tips?set=0")
            if t is not None:
                self.solo_session = session
            return
        r = await self.dll("/solo?set=1")
        if r is None:  # older in-game client without /solo: don't keep asking
            self.solo_session = session
            return
        try:
            res = json.loads(r)
        except ValueError:
            return
        if res.get("ok"):
            self.solo_session = session
            if res.get("before") != 2:
                logger.info("Nightreign: Number of Players set to One player (offline play).")
            # same moment, once per session: tutorial popups off (DLL /tips, ); a later manual change sticks
            t = await self.dll("/tips?set=0")
            try:
                tr = json.loads(t) if t else {}
            except ValueError:
                tr = {}
            if tr.get("ok") and tr.get("before") == 1:
                logger.info("Nightreign: tutorial popups turned off (Settings in game turns them back on).")
        elif "vtable" in str(res.get("error", "")):
            self.solo_session = session  # unexpected game build: leave it alone
            logger.debug(f"Nightreign: One-player default skipped: {res.get('error')}")

    def rental_edit_allowed(self, save) -> bool:
        """The browser server is a separate thread. A stale page cannot change a paid kit during an expedition."""
        if not getattr(self, "armory_rental_ready", False) or context_save(self) != save:
            return False
        try:
            return json.loads(_get("/player") or "{}").get("map") == HOLD_MAP
        except ValueError:
            return False

    async def check_loadout_reset(self) -> None:
        """armory_loadout_reset: when the player comes back to the Roundtable Hold from an expedition, clear the
        Armory loadouts (they were applied to that run's starting kit already)."""
        sd = self.slot_data or {}
        api = mappage.ARMORY_API
        if not (sd.get("armory") and api and (sd.get("armory_loadout_reset") or api.paid())):
            return
        r = await self.dll("/player")
        try:
            area = (json.loads(r).get("map") or "") if r else ""
        except ValueError:
            return
        if not area:
            return
        in_hold = area.startswith(("m10_", "m11_"))
        self.loadout_area_hold = in_hold
        if api.paid():
            # Only the actual Hold is a rental checkout. Spirit Shelter / title transitions cannot restock it.
            in_hold = area == HOLD_MAP
            stats = await self.dll("/stats") if in_hold else None
            try:
                total = json.loads(stats).get("expeditions") if stats else None
            except ValueError:
                total = None
            if not isinstance(total, int) or total < 0:
                total = None
            restock = api.rental_transition(area.startswith("m6"), in_hold, total)
            self.armory_rental_ready = in_hold and total is not None and not restock
            if restock and in_hold and total is not None:
                flags = tuple(sd["armory_rental_flags"].values())
                bits = await self.read_flags(flags)
                if not bits or any(bits.get(f) not in ("0", "1") for f in flags):
                    return
                for flag in flags:
                    if bits[flag] == "1":
                        answer = await self.dll(f"/set?id={flag}&v=0")
                        if not answer or '"ok":true' not in answer:
                            return
                api.finish_restock()
                self.armory_rental_ready = True
                self.overlay_queue.append(("Armory: rentals expired. Choose your next loadout at the Bazaar.", "info"))
            return
        # Only a real expedition counts (live 2026-11-28, smoke-117): quit to title + Continue and the first save
        # load after /launch also pass through a non-Hold area, and clearing there wiped a pick made in the Hold
        # before the player departed. Expeditions run on the m6x field maps (Limveld m60).
        if area.startswith("m6"):
            self.loadout_saw_expedition = True
        if not in_hold or not getattr(self, "loadout_saw_expedition", False):
            return
        self.loadout_saw_expedition = False
        if await asyncio.to_thread(api.clear_all):
            msg = "Armory: loadouts cleared after the expedition (armory_loadout_reset). Pick again before the next run."
            logger.info(f"Nightreign: {msg}")
            self.overlay_queue.append((msg, "info"))

    async def sync_hero_guard(self) -> None:
        """Tell the DLL which Nightfarers are unlocked (and whom to switch to) BEFORE the save loads, so a locked
        Nightfarer is replaced as soon as the save's value appears, ideally before the Roundtable spawns the model
        (user request 2026-11-22: the right character on the first load). Needs DLL 15:00+ (older: ignored)."""
        unlocked = self.unlocked_heroes()
        if not unlocked:
            return
        start = (self.slot_data or {}).get("starting_nightfarer")
        target = next((h for h, n in unlocked if n == start), unlocked[0][0])
        spec = (",".join(str(h) for h, _n in sorted(unlocked)), target)
        if spec == getattr(self, "hero_guard_sent", None):
            return
        r = await self.dll(f"/hero?allow={spec[0]}&fallback={spec[1]}")
        if r is not None:
            self.hero_guard_sent = spec

    async def check_current_hero(self) -> None:
        """The save's current Nightfarer (PlayerGameData + 0xC7) survives the menu locks: a template save made as
        Wylder keeps loading Wylder even when only Raider is unlocked (live 2026-11-21). Warn (once per change)
        so the player picks an unlocked one at Character Selection. Needs DLL /hero (0.0.39+)."""
        r = await self.dll("/hero")
        try:
            hero = int(json.loads(r).get("hero", -1)) if r else -1
        except ValueError:
            return
        if not 1 <= hero <= len(NIGHTFARERS):
            return
        unlocked = self.unlocked_heroes()
        if any(h == hero for h, _n in unlocked):
            self.hero_warned = None
            return
        if getattr(self, "hero_warned", None) != hero:
            self.hero_warned = hero
            # Switch to the starting Nightfarer (or the first unlocked one). Live 2026-11-21: setting the byte makes
            # Character Selection and the next expedition use that Nightfarer; the Roundtable model may not refresh.
            start = (self.slot_data or {}).get("starting_nightfarer")
            target = next((h for h, n in unlocked if n == start), unlocked[0][0] if unlocked else None)
            r = await self.dll(f"/hero?set={target}") if target else None
            if r and '"ok":true' in r:
                self.hero_warned = target
                msg = (f"You were playing {NIGHTFARERS[hero - 1].name}, who isn't unlocked in this seed: switched to "
                       f"{NIGHTFARERS[target - 1].name} (your next expedition uses them; the Roundtable model may "
                       "only update after Character Selection).")
            else:
                names = ", ".join(n for _h, n in unlocked) or "your starting Nightfarer"
                msg = (f"You're playing {NIGHTFARERS[hero - 1].name}, who isn't unlocked in this seed. Pick one of "
                       f"{names} at Character Selection before your next expedition.")
            logger.warning("Nightreign: " + msg)
            self.overlay_queue.append((msg, "hint"))

    def unlocked_heroes(self) -> list:
        """[(hero row 1..10, name)] for the Nightfarers this slot can play."""
        have = self.received_names()
        start = (self.slot_data or {}).get("starting_nightfarer")
        return [(i + 1, nf.name) for i, nf in enumerate(NIGHTFARERS) if nf.name in have or nf.name == start]

    async def sync_armory(self) -> None:
        """Reconcile Armory picks, Hero Builder donor hands and seed weapons through one writer."""
        api = mappage.ARMORY_API
        sd = self.slot_data or {}
        use_armory = bool(api and api.enabled())
        builder = getattr(self, "hero_builder", None)
        if getattr(self, "stock_hero_process", False):
            builder = None
        if builder and "loadout" not in builder.config["parts"]:
            builder = None
        if not builder and not use_armory and not getattr(self, "builder_kit_rows", None):
            return
        st = await self.dll("/status")
        try:
            session = json.loads(st).get("flag_man") if st else None
        except ValueError:
            session = None
        if not session or str(session).lower() in ("0", "0x0"):
            return
        if session != self.armory_session:  # fresh game: every row holds vanilla values again
            self.armory_session = session
            self.armory_written = {(row, f): v for row, kit in armory.VANILLA_KITS.items() for f, v in kit.items()}
            self.builder_kit_rows = set()
            self.builder_kit_profile = None
        selected = builder.selection() if builder else {}
        donor = selected.get("loadout")
        hero_ids = {nf.name: nf.hero_row for nf in NIGHTFARERS}
        base = hero_ids[builder.config["base"]] if builder else None
        if builder and getattr(self, "builder_kit_profile", None) is None:
            self.builder_kit_profile = await armory.stock_kit_profile(self._param_words)
            if self.builder_kit_profile is None:
                return
        supported = builder and self.builder_kit_profile and sd.get("data_profile", "vanilla") == "vanilla"
        status = (f"{donor}'s starting weapons set for the next kit" if donor
                  else "Base starting weapons set for the next kit")
        if builder and not supported:
            status = "Donor equipment requires the vanilla regulation profile"
            base = donor = None
        elif supported and "movement" in builder.config["parts"]:
            from . import hero_package
            movement = selected.get("movement")
            nonce = await self.dll("/herotrial")
            ticket = self.trial_for_process((nonce or "").strip())
            anchor = getattr(ticket, "movement_anchor", None)
            recipient = (seed_id(self), self.team, self.slot)
            matching = bool(nonce and re.fullmatch(r"[0-9a-f]{64}", nonce.strip()) and
                            builder.recipient == recipient and hero_package.matching_config(
                                ticket, nonce.strip(), *recipient, builder.config, selected,
                                received=self.received_names()))
            # Once a foreign actor is requested, a stale/missing launch never redirects the
            # recipe onto the original base. The reconciliation below still restores our prior writes.
            foreign = movement and movement != builder.config["base"]
            if anchor or foreign or ((ticket or nonce != "") and not matching):
                base = None
                if donor is None:
                    status = "No donor equipment selected; using ordinary starting gear"
                elif not matching or not anchor or movement != anchor or "movement" not in ticket.applied_parts:
                    status = "Quit to desktop and use /launch to load this movement and equipment combination."
                else:
                    try:
                        actor = int(json.loads(await self.dll("/hero") or "{}").get("hero", 0))
                    except (ValueError, TypeError):
                        actor = 0
                    if not 1 <= actor <= len(NIGHTFARERS):
                        # During the departure load, keep the verified kit until the actor is readable again.
                        return
                    if actor == hero_ids[anchor]:
                        base = actor
                        status = f"{donor}'s starting weapons set for {anchor}'s next kit"
                    else:
                        status = f"Select {anchor} in Character Selection for the trial starting kit"
        key = (session, api.version if use_armory else None, len(self.items_received), base, donor,
               builder.scope if builder else None)
        if key == self.armory_applied:
            if builder:
                builder.applied(selected, {"loadout": status})
            return
        self.armory_applied = None  # a partial write invalidates even the previous completed selection
        seed_weapons = {int(k): int(v) for k, v in (sd.get("starting_weapons") or {}).items()}
        loadouts = api.effective() if use_armory else {}
        main_hand = api.main_hand() if use_armory else False
        current_rows = set(STARTING_KITS[base][1]) if base else set()
        touched = current_rows | getattr(self, "builder_kit_rows", set())
        self.builder_kit_rows = touched
        if touched:
            hands = await armory.read_hands(self._param_words, touched)
            if hands is None:
                return
            self.armory_written.update(hands)
        # The first row is the default HeroMenuParam kit (50000..50900), verified for all ten heroes.
        donor_kit = armory.VANILLA_KITS[STARTING_KITS[hero_ids[donor]][1][0]] if donor else None
        want: Dict[tuple, int] = {}
        for hero, (_vanilla, rows) in STARTING_KITS.items():
            want.update(armory.desired_rows(rows, loadouts.get(hero, {}), main_hand, seed_weapons.get(hero),
                                           donor_kit if hero == base else None))
        fail = 0
        changed = 0
        written = []
        for (row, field), value in sorted(want.items()):
            if self.armory_written.get((row, field)) == value:
                continue
            off, size = KIT_FIELDS[field]
            arg = f"u8={value & 0xFF}" if size == 1 else f"u32={value & 0xFFFFFFFF}"
            r = await self.dll(f"/paramset?name=CharaInitParam&id={row}&off={off}&{arg}")
            if r and '"ok":true' in r:
                self.armory_written[(row, field)] = value
                changed += 1
                written.append((row, field))
            else:
                self.armory_written.pop((row, field), None)  # a lost reply can still have applied the write
                fail += 1
        if not fail and touched and changed:
            hands = await armory.read_hands(self._param_words, touched)
            if hands is None or any(want[key] != value for key, value in hands.items()):
                return
        if not fail:
            self.armory_applied = key
            self.builder_kit_rows = current_rows
            if builder:
                builder.applied(selected, {"loadout": status})
            if changed and use_armory:
                names = []
                for hero, lo in sorted(loadouts.items()):
                    if lo and hero - 1 < len(NIGHTFARERS):
                        picks = [armory.BY_GAME_ID.get((armory.SLOT_BY_KEY[k][2], g), "?").replace(armory.PREFIX, "")
                                 for k, g in lo.items()]
                        names.append(f"{NIGHTFARERS[hero - 1].name}: {', '.join(picks)}")
                logger.info("Nightreign: Armory loadouts set" + (f" ({'; '.join(names)})" if names else " (cleared)")
                            + ". They apply from the next expedition.")
                hint = armory.goods_hint(written, loadouts, {nf.hero_row: nf.name for nf in NIGHTFARERS})
                # With /give_goods the client hands the items over in the expedition itself (sync_armory_goods).
                if hint and not getattr(self, "give_goods_supported", False) and await self.in_hold():
                    logger.info(f"Nightreign: {hint}")
                    self.overlay_queue.append((hint, "hint"))

    async def sync_armory_goods(self) -> None:
        """Give the current Nightfarer's Armory items once the expedition has loaded (DLL /give_goods). Journalled per
        seed in "<save>.armory_give": {"expedition": "<game session>:<seq>", "ops": {gid: entry}}, so a lost reply,
        a reconnect or a client restart never gives twice in one expedition; a new expedition or game session
        starts a new journal, and the Hold clears it. Items the game did deliver (pouch read) are not given again."""
        api = mappage.ARMORY_API
        if not (api and api.enabled()):
            return
        r = await self.dll("/expedition")
        try:
            ex = json.loads(r) if r else None
        except ValueError:
            ex = None
        if not isinstance(ex, dict) or "seq" not in ex:
            self.give_goods_supported = False  # older in-game client
            return
        self.give_goods_supported = bool(ex.get("give_goods"))
        st = await self.dll("/status")
        try:
            session = json.loads(st).get("flag_man") if st else None
        except ValueError:
            session = None
        if not session or not self.give_goods_supported:
            return
        name = context_save(self) + ".armory_give"
        key = f"{session}:{ex.get('seq')}"
        j = load_state(name)
        if ex.get("place") != "run":
            if j.get("ops"):
                save_state(name, {})  # the expedition (or the game session) is over
            return
        if j.get("expedition") != key:
            j = {"expedition": key, "ops": {}}
            save_state(name, j)
        if int(ex.get("run_ms", 0)) < armory.GIVE_SETTLE_MS:
            return
        try:
            hero = int(json.loads(await self.dll("/hero") or "{}").get("hero", 0))
        except (ValueError, TypeError):
            hero = 0
        if not 1 <= hero <= len(NIGHTFARERS):
            return
        wanted = armory.goods_wanted(api.effective().get(hero, {}))
        ops = j.setdefault("ops", {})
        for gid, qty in sorted(wanted.items()):
            label = armory.goods_name(gid)
            e = ops.get(str(gid))
            if e and e.get("hero") != hero:
                continue  # an entry for another Nightfarer in this expedition: never give twice
            if e is None:
                have = await self.goods_count(gid)
                if have is not None and have >= qty:
                    ops[str(gid)] = {"hero": hero, "status": "present", "have": have}
                    save_state(name, j)
                    logger.info(f"Nightreign: Armory: {label} x{have} is already in the pouch; not given.")
                    continue
                give = qty - (have or 0)
                e = ops[str(gid)] = {"hero": hero, "qty": give, "attempt": 0, "status": "pending",
                                     "op": armory.give_op(seed_id(self), key, hero, gid), "before": have}
                save_state(name, j)  # journal first: a crash after the request retries the same op
            if e.get("status") == "pending":
                r = await self.dll(f"/give_goods?id={gid}&qty={e['qty']}&op={e['op']}")
                try:
                    res = json.loads(r) if r else None
                except ValueError:
                    res = None
                if not isinstance(res, dict):
                    continue  # no answer: retry the same op next pass
                if res.get("ok"):
                    slot = res.get("pouch_slot")
                    if type(slot) is not int or slot < 1:
                        # Earlier DLLs can add the goods without binding them to a usable slot.
                        # Retrying an acknowledged grant could add a second stack.
                        e.update(status="unconfirmed", after=res.get("after"))
                        save_state(name, j)
                        message = (f"Armory: {label} grant acknowledged without a pouch slot. "
                                   "Install the matching player build to confirm pouch delivery.")
                        logger.warning("Nightreign: %s", message)
                        self.overlay_queue.append((message, "hint"))
                        continue
                    e.update(status="verified", at=time.time(), after=res.get("after"), pouch_slot=slot)
                    save_state(name, j)
                    logger.info(f"Nightreign: Armory: {label} x{e['qty']} given for this expedition "
                                f"(op {e['op']}, pouch {res.get('before')} -> {res.get('after')}).")
                    self.overlay_queue.append((f"Armory: {label} x{e['qty']} in pouch slot {slot}", "item"))
                elif res.get("terminal"):
                    e.update(status="failed", error=res.get("error"))
                    save_state(name, j)
                    logger.warning(f"Nightreign: Armory: {label} could not be given: {res.get('error')}")
                continue
            if e.get("status") == "given" and time.time() - float(e.get("at", 0)) >= armory.GIVE_VERIFY_S:
                have = await self.goods_count(gid)
                before = e.get("before") or 0
                if have is not None and have <= before and e.get("attempt", 0) == 0:
                    # None of the give stayed (a late departure reset): one more try, with a new op id.
                    e.update(status="pending", attempt=1, op=armory.give_op(seed_id(self), key, hero, gid, 1))
                    save_state(name, j)
                    logger.warning(f"Nightreign: Armory: {label} left the pouch right after it was given; "
                                   "giving it once more.")
                else:
                    e["status"] = "verified" if have is None or have > before else "lost"
                    save_state(name, j)

    async def goods_count(self, gid: int) -> Optional[int]:
        """Quantity of goods `gid` in the pouch (DLL /goods), None when it can't be read."""
        r = await self.dll(f"/goods?id={gid}")
        try:
            res = json.loads(r) if r else None
        except ValueError:
            return None
        if isinstance(res, dict) and res.get("ok") and isinstance(res.get("count"), int):
            return res["count"]
        return None

    async def in_hold(self) -> bool:
        """True while the player is in the Roundtable Hold (m10/m11), like check_loadout_reset."""
        r = await self.dll("/player")
        try:
            area = (json.loads(r).get("map") or "") if r else ""
        except ValueError:
            return False
        return area.startswith(("m10_", "m11_"))

    async def sync_abilities(self) -> None:
        """Reconcile the two native holds. Each category has exactly one owner for this seed."""
        sd = self.slot_data or {}
        api = getattr(self, "hero_builder", None)
        parts = (sd.get("hero_builder") or {}).get("parts", ())
        process_reply = await self.dll("/herotrial") if api else ""
        nonce = (process_reply or "").strip()
        if process_reply is not None:
            self.stock_hero_process = nonce == STOCK_HERO_NONCE
        if api and getattr(self, "stock_hero_process", False):
            api.applied(api.selection(), {p: "Playing default characters this launch." for p in parts})
            api, parts, nonce = None, (), ""
        tracks = set(parts).intersection(("skill", "ultimate"))
        legacy = sd.get("ability_locks", "off")
        gates = sd.get("ability_gates") or {"skill": legacy, "ultimate": legacy, "passive": "off"}
        native_locks = any(gates.get(p, "off") != "off" for p in ("skill", "ultimate") if p not in tracks)
        if not api and not tracks and not native_locks and not getattr(self, "builder_holds_active", False):
            return
        selected = api.selection() if api else {}
        ticket = self.trial_for_process(nonce)
        in_trial_process = len(nonce) == 64 and all(c in "0123456789abcdef" for c in nonce)
        trial_matches = False
        have = self.received_names()
        if api and ticket and in_trial_process:
            from . import hero_package
            trial_matches = hero_package.matching_config(ticket, nonce, seed_id(self), self.team, self.slot,
                                                         api.config, selected, received=have)
        trial_actor = (getattr(ticket, "movement_anchor", None) or api.config["base"]) if trial_matches else None
        exempt = set(sd.get("skill_lock_exempt", []))
        hero_name = None
        read_actor_for_holds = bool(tracks or exempt or "per_nightfarer" in gates.values())
        if read_actor_for_holds or "passive" in parts:
            r = await self.dll("/hero")
            try:
                hero = int(json.loads(r).get("hero", -1)) if r else -1
            except (ValueError, AttributeError, TypeError):
                hero = -1
            if 1 <= hero <= len(NIGHTFARERS):
                hero_name = NIGHTFARERS[hero - 1].name
                if api:
                    api.own_hero = hero_name
        if trial_matches and getattr(self, "hero_guide_nonce", None) != nonce:
            from . import hero_guide
            if await hero_guide.apply(trial_actor, selected, ticket.applied_parts,
                                      self._param_words, self.param_writes):
                self.hero_guide_nonce = nonce
        statuses = {}
        if api:
            for part in ("appearance", "stats", "movement"):
                if part not in parts:
                    continue
                if trial_matches and part in ticket.applied_parts:
                    statuses[part] = f"This build loaded for {trial_actor}. Select {trial_actor} in Character Selection."
                elif ticket or in_trial_process:
                    statuses[part] = "Quit to desktop and use /launch to load your saved selection."
                elif selected[part] and selected[part] != api.config["base"]:
                    statuses[part] = "Saved for your next /launch."
                else:
                    statuses[part] = "Using the base Nightfarer's native trait"
        if api and "passive" in parts:
            if not hero_name:
                statuses["passive"] = "Waiting for the current Nightfarer."
            elif trial_matches and hero_name != trial_actor:
                statuses["passive"] = (f"Choose {trial_actor} in Character Selection for this build. "
                                       f"You are playing {hero_name}.")
            elif (ticket or in_trial_process) and not trial_matches:
                statuses["passive"] = "Quit to desktop and use /launch to load your saved passive."
            elif not selected.get("passive"):
                statuses["passive"] = f"Empty: {hero_name}'s own passive remains active"
            elif trial_matches and "passive" in ticket.applied_parts:
                statuses["passive"] = f"This build loaded the selected passive for {trial_actor}."
            elif selected["passive"] == hero_name:
                statuses["passive"] = f"{hero_name}'s own passive is selected."
            else:
                statuses["passive"] = "Your selected passive will load on the next /launch."
        if api and statuses:
            api.applied(selected, statuses)
        if not tracks and not native_locks and not getattr(self, "builder_holds_active", False):
            return
        save = context_save(self)
        modes = load_state(save).get("ability_hold", ABILITY_HOLD_DEFAULT)  # /abilitymode overrides, per seed
        from . import herobuilder
        tracked_locks = any(gates.get(p, "off") != "off" for p in tracks)
        if read_actor_for_holds and hero_name is None and (not tracks or tracked_locks):
            return  # actor not loaded yet: keep the current hold
        config = sd.get("hero_builder") or {}
        own = api.own() if api else (hero_name or config.get("base") or "The Nightfarer")
        want = []
        locked_by = {}  # part -> the AP item its lock waits for
        for part, mode in (("skill", "skill"), ("ultimate", "ult")):
            if part in tracks:
                # 0.0.122: the Hero Builder never holds an ability by itself. An Empty slot, or any choice
                # the running game can't apply, keeps the Nightfarer's own skill/art, and only the seed's
                # ability locks can lock that one (the same item rules as without the Builder).
                donor = selected.get(part)
                scripted = bool(trial_matches and hero_name == trial_actor and part in ticket.applied_parts)
                item = herobuilder.native_ability_item(config, part, own, gates, skill_exempt=exempt)
                allowed = item is None or item in have
                want.append("off" if allowed or (scripted and donor) else modes[mode])
                if not (allowed or (scripted and donor)):
                    locked_by[part] = item
                title = herobuilder.ability_label(part, own) if own in herobuilder.ABILITY_TITLES else ""
                kept = (f"{own}'s own {herobuilder.PART_NAMES[part]}" + (f" ({title})" if title else "")
                        + (" is active" if allowed else f" stays locked until you receive {item}"))
                if scripted and donor:
                    statuses[part] = f"This build loaded {donor}'s {herobuilder.PART_NAMES[part]} for {trial_actor}."
                elif donor is None:
                    statuses[part] = f"Empty: {kept}"
                elif donor == hero_name and not (ticket or in_trial_process):
                    statuses[part] = kept
                elif trial_matches and hero_name != trial_actor:
                    statuses[part] = f"Choose {trial_actor} in Character Selection for this build. {kept}"
                elif ticket or in_trial_process:
                    statuses[part] = f"Quit to desktop and use /launch to load your saved selection. {kept}"
                else:
                    statuses[part] = f"{donor}'s action will load on the next /launch. {kept}"
            else:
                allowed = herobuilder.ability_allowed(part, hero_name, gates, have, skill_exempt=exempt)
                want.append("off" if allowed else modes[mode])
                if not allowed:
                    locked_by[part] = herobuilder.ability_item(part, gates[part], hero_name)
        want = tuple(want)
        if want != self.ability_sent:
            r = await self.dll(f"/abilities?skill_lock={want[0]}&ult_lock={want[1]}")
            if r and '"ok":true' in r:
                self.announce_ability_holds(self.ability_sent, want, locked_by, hero_name or own)
                self.ability_sent = want
        if self.ability_sent == want:
            self.builder_holds_active = bool(tracks or native_locks)
            if api:
                api.applied(selected, statuses)

    def announce_ability_holds(self, before, want, locked_by, hero) -> None:
        """Client log + overlay line whenever a skill/ultimate hold is set or released (0.0.122)."""
        whose = f"{hero}'s " if hero in {nf.name for nf in NIGHTFARERS} else ""
        for i, (part, name) in enumerate((("skill", "Character Skill"), ("ultimate", "Ultimate Art"))):
            old = before[i] if before is not None else "off"
            if (want[i] == "off") == (old == "off"):
                continue
            if want[i] == "off":
                text = f"Ability lock: {whose}{name} released"
            else:
                item = locked_by.get(part)
                text = f"Ability lock: {whose}{name} locked" + (f" until you receive {item}" if item else "")
            logger.info(f"Nightreign: {text}.")
            queue = getattr(self, "overlay_queue", None)
            if queue is not None:
                queue.append((text, "hint"))
                del queue[:-30]

    async def sync_pool(self, cands: Optional[list], field_on: Set[int], flags_on: Set[int],
                        *, in_hold: bool = False) -> Dict[int, dict]:
        """Replay watched changes before the current snapshot. Journal earned IDs before contacting AP."""
        sd = self.slot_data or {}
        seed, slot = seed_id(self), self.slot or 0
        path = exppool.journal_path(INSTALL_DIR, seed, slot, getattr(self, "team", 0))
        book = exppool.load_journal(path)
        before = copy.deepcopy(book)
        pool = {int(k): int(v) for k, v in (sd.get("exp_pool") or {}).items()}
        checked = set(self.checked_locations)
        book["pending"] = sorted(set(book.get("pending", ())) - checked)
        args = (pool, sd.get("exp_kinds", exppool.KINDS_ALL), int(sd.get("exp_per_run", 3)), seed, slot,
                sd.get("great_hollow", sd.get("forsaken_hollows", True)), checked)
        rows = sd.get("expedition_rows")
        # expedition_check_difficulty / progression_on_hard_bosses (0.0.74): which spots this run's checks take
        tiering = {"tier_mode": sd.get("exp_tier_mode", "any"), "prog": sd.get("exp_prog", []),
                   "permits": sd.get("exp_permits", ()),
                   "basement_hard": bool(sd.get("basement_counts_as_hard", True))}
        on = flags_on | field_on
        announced = {}
        co = _coop(self)
        if co:  # D20: every companion in the run uses the same spots (the first one stored on the server)
            tiering = {**tiering, "hold": True, "forced_binds": co.party_binds()}
        if cands is None:
            raw_status = await self.dll("/status")
            status = json.loads(raw_status) if raw_status else {}
            session, seq = status.get("flag_man"), status.get("changes", 0)
            if not session or session == "0x0":
                self._layout_observation = ([], "", {})
                return {}
            old = book.get("cursor", 0)
            process = status.get("credit_session")
            resumed = bool(book.get("session")) and exppool.same_session(book, session, process) and seq >= old
            watch_session = (session, process)
            if watch_session != getattr(self, "_layout_watch_session", None):
                ranges = [(int(a), int(b)) for a, b in re.findall(r"\((\d+),\s*(\d+)\)", status.get("watch", ""))]
                missing = sorted(f for f in exppool.TRACKED if not any(a <= f <= b for a, b in ranges))
                for i in range(0, len(missing), 60):
                    await self.dll("/watch?add=" + ",".join(map(str, missing[i:i + 60])))
                self._layout_watch_session = watch_session
            raw = await self.dll(f"/changes?since={old}") if resumed and seq > old else None
            batches = exppool.change_batches(raw, old) if raw and raw.startswith("seq") else []
            if resumed and seq > old and not batches:
                self._layout_observation = ([], "waiting for flag history", {})
                return {}
            if not resumed or (batches and batches[0][1][0][1] != old + 1):
                # New DLL or truncated ring buffer: keep pending checks, start from a fresh baseline.
                book.pop("attempt", None)
                book.pop("on", None)
                book.pop("flask_request", None)
                book.pop("night_boss_ms", None)
                batches = []
            last = old if resumed else seq
            history = set(book.get("on", ()))
            latest = {}
            for ms, entries in batches:
                positions = {}
                before_flasks = sum(1 << i for i, f in enumerate(FLASK_BITS) if f in history)
                for _, last, flag, value, pos in entries:
                    if flag in exppool.TRACKED:
                        latest[flag] = value
                        (history.add if value else history.discard)(flag)
                        if value and pos:
                            positions[flag] = pos
                after_flasks = sum(1 << i for i, f in enumerate(FLASK_BITS) if f in history)
                gain, pos = exppool.church_flask_gain(book, ms, (e[2:] for e in entries), before_flasks, after_flasks)
                visits = [pos] if gain and pos is not None else ()
                _, _, new = exppool.observe(book, history, positions, *args, allowed_rows=rows, visits=visits, **tiering)
                announced.update(new)
            # The flag snapshot was taken before reading the journal. Apply any later recorded edges to it.
            for flag, value in latest.items():
                (on.add if value else on.discard)(flag)
            book["session"], book["cursor"] = session, max(seq, last)
            book["process_session"] = process
            candidates, how, new = exppool.observe(book, on, {}, *args, allowed_rows=rows, in_hold=in_hold, **tiering)
        else:
            # A caller supplying resolved candidates can use snapshot-only observations.
            candidates, how, new = exppool.observe(book, on, self.kill_pos, *args, candidates=cands,
                                                   visits=self.church_visited, allowed_rows=rows, **tiering)
        announced.update(new)
        attempt = book.get("attempt", {})
        shared = sd.get("shared_merchant")
        if shared and attempt and candidates and not in_hold:
            if "merchant_deals" not in attempt:
                done = checked | self.pending_locs()
                used = {self.location_flags[loc] for loc in done if loc in self.location_flags}
                attempt["merchant_deals"] = shopap.deal_merchants(
                    shared, seed, slot, book["number"], set(shared["flags"]) - used)
            self.merchant_deals = attempt["merchant_deals"]
        elif in_hold or not attempt:
            self.merchant_deals = {}
        if co and attempt.get("unconfirmed") and attempt.get("binds"):
            co.offer_binds(attempt.get("row"), attempt.get("pattern"), attempt["binds"])
            await self.coop_flush()
        binds = {int(k): v for k, v in attempt.get("binds", {}).items()}
        if attempt.get("unconfirmed"):
            binds, announced = {}, {}  # not shown or completed until the party's choice is back (a moment later)
        if not candidates or (attempt.get("pattern") is not None and candidates != [attempt["pattern"]]):
            binds = {}
        self._verified_physical = None
        if attempt and not in_hold and not co:
            from . import physical_encounters
            sample = await physical_encounters.verified_sample(self, candidates, how, expedition_seed(sd, seed, slot))
            if sample is None:
                physical_encounters.break_observation(attempt)
            else:
                key, values = sample
                sites = physical_encounters.SITES[key[0]]
                cleared = physical_encounters.observe(attempt, key, values)
                self._verified_physical = key
                physical_binds = binds if attempt.get("pattern") == key[0] else {}
                due = physical_encounters.claims(sites, cleared, sd["location_flag_sets"], physical_binds, checked)
                book["pending"] = sorted(set(book["pending"]) | due)
                if any(spot["kind"] == "encounter" for spot in binds.values()):
                    eligible = exppool.fallback_tiles([key[0]], args[1], args[5])
                    tiles = {sites[n][0] for n in cleared} & eligible
                    attempt["boss_tiles"] = sorted(set(attempt["boss_tiles"]) | tiles)
                    hard = exppool.consensus_hard_tiles([key[0]], args[1], tiering["basement_hard"])
                    attempt["hard_tiles"] = sorted(set(attempt.get("hard_tiles", [])) | (tiles & hard))
                    exppool.complete_spots(book, attempt, attempt.get("pattern"), checked)
        self._layout_observation = (candidates, how, attempt)
        if before != book:
            exppool.save_journal(path, book)
        current = {k: v for k, v in announced.items() if binds.get(k) == v}
        if current:
            self.announce_pool(current)
        if book["pending"]:
            await self.send_msgs([{"cmd": "LocationChecks", "locations": book["pending"]}])
        return binds

    def announce_pool(self, binds: Dict[int, dict]) -> None:
        """Tell the player where this run's expedition checks are, at their map_info_level."""
        level = self.map_level or (self.slot_data or {}).get("map_info_level", "full")
        if level == "off":
            return
        labels = self.location_labels() if level == "full" else ID_TO_LOCATION
        hidden = {loc for loc, s in binds.items() if hidden_formidable(self, s)}
        if hidden and level != "presence":
            for loc in hidden:
                what = labels.get(loc, str(loc)) if level in ("full", "check") else "Expedition check"
                line = f"{what} -> a formidable field boss (the game reveals where at the start of Day 2)"
                logger.info(f"Nightreign: {line}")
                self.overlay_queue.append((line, "hint"))
            binds = {loc: s for loc, s in binds.items() if loc not in hidden}
            if not binds:
                return
        if level == "presence":
            lines = [f"{len(binds)} expedition check(s) are on this map. /map shows where."]
        elif level == "category":
            candidates = (getattr(self, "_layout_observation", None) or ([],))[0]
            lines = [f"Expedition check at {layout.assignment_kind(s, candidates)}" for s in binds.values()]
        else:
            lines = [f"{labels.get(loc, str(loc))} -> {spot_label(self, s)}" for loc, s in binds.items()]
            if any(s["kind"] == "encounter" for s in binds.values()):
                lines.append("Repeat copies of the same encounter layout count once. Try different landmarks.")
        for line in lines:
            logger.info(f"Nightreign: {line}")
            self.overlay_queue.append((line, "hint"))

    async def apply_pins(self) -> None:
        """pinned_layouts: make each expedition roll its seed-chosen pattern. Call between expeditions.

        Lever (live-verified once, 2026-11-21): every other pattern of the Nightlord's normal set gets its
        LotResultMapPatternFlag rows moved to an unused patternSetId (u16 at +0x14; targetBoss u16 at +0x16 is
        kept), so the lottery can only pick the pinned one. The random Shifting Earth chance (MapPatternSet
        weights of sets X1/X2/X3/X5) is zeroed while no Shifting Earth is active, and restored while one is."""
        if getattr(self, "nrhelper_active", False):
            return  # the expedition seed pins the layout; the old param rewrites are pointless
        pins = {int(k): int(v) for k, v in (self.slot_data or {}).get("pinned_patterns", {}).items()}
        if not pins:
            return
        st = await self.dll("/status")
        try:
            session = json.loads(st).get("flag_man") if st else None
        except ValueError:
            session = None
        if not session:
            return
        if self.pin_session != session:
            moved = failed = 0
            for tb, pin in pins.items():
                if pin not in PATTERNS:
                    continue
                pset = PATTERNS[pin][1]
                for p, v in PATTERNS.items():
                    if v[0] != tb or v[1] != pset or p == pin:
                        continue
                    for row in PATTERN_ROWS.get(p, ()):
                        r = await self.dll(f"/paramset?name=LotResultMapPatternFlag&id={row}&off=20"
                                           f"&u32={(tb << 16) | 9999}")
                        if r and '"ok":true' in r:
                            moved += 1
                        else:
                            failed += 1
            if failed and not moved:
                return  # params not ready yet (or writes disabled): retry next sync
            self.pin_session, self.pin_weights, self.pin_se_zeroed = session, {}, None
            names = {nl.menu_row: nl.expedition for nl in NIGHTLORDS}
            logger.info("Nightreign: pinned layouts applied (" + ", ".join(
                f"{names.get(tb, tb)}: pattern {p}" for tb, p in sorted(pins.items())) + ")"
                + (f"; {failed} writes failed" if failed else "") + ".")
        # Random Shifting Earth: off while none is active (so pinned maps stay pinned), vanilla while one is.
        se = await self.read_flags(range(6070, 6075))
        if se is None:
            return
        active = any(v == "1" for v in se.values())
        if self.pin_se_zeroed == (not active):
            return
        for tb in pins:
            if tb > 7:
                continue  # DLC Nightlords: their extra sets aren't Shifting Earth; leave them alone
            for k in (1, 2, 3, 5):
                sid = tb * 10 + k
                if active:
                    if sid in self.pin_weights:
                        await self.dll(f"/paramset?name=MapPatternSet&id={sid}&off=0&u32={self.pin_weights[sid]}")
                else:
                    r = await self.dll(f"/paramset?name=MapPatternSet&id={sid}&off=0&u32=0")
                    try:
                        before = json.loads(r).get("before") if r else None
                    except ValueError:
                        before = None
                    if before and sid not in self.pin_weights:
                        self.pin_weights[sid] = int(before)
        self.pin_se_zeroed = not active

    def depth_range(self) -> tuple:
        """(lowest, highest) Deep of Night depth the player may choose now."""
        dn = (self.slot_data or {}).get("deep_of_night")
        if not dn:
            return 1, 1
        state = load_state(context_save(self))
        rating = int(state.get("don_rating", dn["ratings"][int(dn["start_depth"]) - 1]))
        items = sum(1 for i in self.items_received if i.item == dn["depth_item"])
        return deepnight.unlocked_range(dn, items, rating, shared_slot=_coop_seed(self) or bool(_coop(self)))

    def set_depth_choice(self, value: str) -> dict:
        """Map page: choose the depth for the next runs (same rules as /depth). Runs on the page's thread, so it
        only sets don_choice_pending; sync_stats stores it in the seed state."""
        if not (self.slot_data or {}).get("deep_of_night"):
            return {"ok": False, "error": "This seed has no Deep of Night options."}
        lo, hi = self.depth_range()
        choice, err = deepnight.parse_choice(value, lo, hi)
        if err:
            return {"ok": False, "error": err}
        self.don_choice_pending = choice
        logger.info("Deep of Night (map page): next runs at "
                    + ("the highest unlocked depth." if choice == "max" else f"Depth {choice}."))
        return {"ok": True, "choice": choice}

    def deep_night_page(self) -> dict:
        """Map page block: the result history (every seed) and the Deep of Night depth picker."""
        state = load_state(context_save(self))
        hist = state.get(deepnight.HISTORY_KEY, [])
        out = {"history": [deepnight.describe(e) for e in hist[-25:][::-1]], "summary": deepnight.summary(hist)}
        dn = (self.slot_data or {}).get("deep_of_night")
        if dn:
            lo, hi = self.depth_range()
            pending = getattr(self, "don_choice_pending", None)
            cur = pending if pending is not None else state.get("don_choice")
            out.update(enabled=True, lo=lo, hi=hi, limit=dn["depth_limit"], model=dn.get("depth_model"),
                       choice=cur if cur is not None else "max", next=deepnight.chosen_depth(lo, hi, cur),
                       goal=deepnight.goal_status(dn, state.get("counters", {}),
                                                  set(self.checked_locations))[1] if dn.get("goal") else "")
        return out

    async def watch_deep_night(self) -> None:
        """Re-open the Deep of Night row quickly after a save (re)load. Quit-to-title reloads the save's flags and
        clears 130 until sync_once's full pass sets it again (live Nov 27: the row was missing for a few seconds).
        One small /flags read every 0.5 s, and only while the slot owns Deep of Night."""
        item = ITEM_TABLE["Deep of Night"]
        want = f"{SAVE_LOADED_FLAG}=1,{DEEP_OF_NIGHT_FLAG}=0"
        while not self.exit_event.is_set():
            try:
                if self.slot_data and self.dll_ok and not getattr(self, "wrong_process", None) \
                        and any(i.item == item for i in self.items_received):
                    r = await self.dll(f"/flags?ids={SAVE_LOADED_FLAG},{DEEP_OF_NIGHT_FLAG}")
                    if r == want:
                        await self.dll(f"/set?id={DEEP_OF_NIGHT_FLAG}&v=1")
                        logger.info("Nightreign: Deep of Night row re-opened after a save load.")
            except Exception:  # noqa: BLE001 (best effort; the full pass enforces it too)
                pass
            await asyncio.sleep(0.5)

    def progress(self) -> dict:
        """Checks done/total per category (from the server's checked/missing lists) plus counter values."""
        cats = [("Nightlords", ("Defeat Gladius", "Defeat Adel", "Defeat Gnoster", "Defeat Maris", "Defeat Libra",
                                "Defeat Fulghor", "Defeat Caligo", "Defeat Heolstor", "Defeat Harmonia",
                                "Defeat Straghess", "Defeat Everdark")),
                ("Remembrances", (" Remembrance ",)), ("Named bosses", ("Defeat a ",)),
                ("Night bosses", ("Night Boss: ",)), ("Evergaol bosses", ("Evergaol: ",)), ("Events", ("Event: ",)),
                ("Churches", ("Church Flask: ",)), ("Counts", ("Defeated: ", "Cleared: ", "Found: ", "Opened: ")),
                ("Expedition checks", (" Expedition: Check ",))]
        out: Dict[str, list] = {}
        checked, missing = set(self.checked_locations), set(self.missing_locations)
        farer_wins = set((self.slot_data or {}).get("nightfarer_wins", {}).values())
        for loc in checked | missing:
            name = ID_TO_LOCATION.get(loc, "")
            cat = ("Nightfarer victories" if loc in farer_wins else
                   next((c for c, keys in cats if any(k in name for k in keys)), "Other"))
            out.setdefault(cat, [0, 0])
            out[cat][1] += 1
            out[cat][0] += loc in checked
        state = load_state(context_save(self))
        counters = state.get("counters", {})
        if _coop(self):  # co-op: the party's pooled counters (flask / don_* stay this player's own)
            counters = _coop(self).totals(counters)
        sd = self.slot_data or {}
        targets = {}
        for _, (key, n) in (sd.get("count_locations") or {}).items():
            targets.setdefault(key, []).append(n)
        tiered = set(sd.get("tiered_milestones", ()))
        for key, milestones in targets.items():
            latest = counters.get(key, 0)
            cap = max(milestones)
            targets[key] = min((n for n in milestones if n > latest), default=cap) if key in tiered else cap
        activity = {k: counters[k] for k in ("poi_boss", "field", *site_milestones.COUNTER_BASES)
                    if sd.get("separate_poi_bosses") and k not in targets and counters.get(k, 0)}
        return {"checks": out, "activity": activity,
                "counters": {k: [counters.get(k, 0), targets[k]] for k in sorted(targets)},
                "done": len(checked), "total": len(checked | missing)}

    def location_labels(self) -> Dict[int, str]:
        """Location id -> "Check name: Item (Player)" using scouted LocationInfo where we have it."""
        labels: Dict[int, str] = {}
        info = getattr(self, "locations_info", {}) or {}
        for loc, name in ID_TO_LOCATION.items():
            item = info.get(loc)
            if item is None:
                labels[loc] = name
                continue
            try:
                item_name = self.item_names.lookup_in_slot(item.item, item.player)
            except Exception:
                item_name = f"item {item.item}"
            who = "you" if item.player == self.slot else self.player_names.get(item.player, f"player {item.player}")
            labels[loc] = f"{name}: {item_name} ({who})"
        return labels

    def received_names(self) -> Set[str]:
        return {ID_TO_ITEM.get(i.item, "") for i in self.items_received}

    def run_gui(self) -> None:
        from kvui import GameManager

        class NightreignManager(GameManager):
            base_title = "Archipelago Nightreign Client"

        self.ui = NightreignManager(self)
        self.ui_task = asyncio.create_task(self.ui.async_run(), name="UI")

    # ------------------------------------------------------------ game sync
    async def dll(self, path: str) -> Optional[str]:
        return await asyncio.to_thread(_get, path)

    async def param_writes(self, name: str, writes) -> bool:
        """Apply (row, off, "u32"|"u8", value) writes to one param table. Batches through /paramsetmany (DLL 12:49+,
        ~120 writes a request; the first Armory page used to take ~1200 single requests); falls back to single
        /paramset calls with an older DLL. True only if every write was applied."""
        writes = list(writes)
        i = 0
        while i < len(writes) and getattr(self, "batch_writes", True):
            chunk = writes[i:i + 120]
            spec = ";".join(f"{r}.{o}.{'w' if k == 'u32' else 'b'}.{v}" for r, o, k, v in chunk)
            res = await self.dll(f"/paramsetmany?name={name}&w={spec}")
            if res is None:
                self.batch_writes = False  # older in-game client: no batch endpoint
                break
            try:
                done = int(json.loads(res).get("done", 0))
            except ValueError:
                return False
            i += done
            if done < len(chunk):
                return False
        for r, o, k, v in writes[i:]:
            res = await self.dll(f"/paramset?name={name}&id={r}&off={o}&{k}={v}")
            if not (res and '"ok":true' in res):
                return False
        return True

    def probe_talkmod(self) -> None:
        """A client (re)started while the game runs didn't launch it: trust this seed's me3 profile."""
        if getattr(self, "talkmod_launched", False) or getattr(self, "_talk_probed", False):
            return
        self._talk_probed = True
        # a co-op seed launches from <save>.coop.me3 (launch_coop); reading the solo name there found no file and
        # turned the launched AP icons off
        prof = INSTALL_DIR / "profiles" / f"{context_save(self)}{'.coop' if _coop_seed(self) else ''}.me3"
        try:
            profile = prof.read_text(encoding="utf-8") if prof.is_file() and game_running() else ""
            self.talkmod_launched = "nightreign-ap-menu" in profile
            self.merchant_badges_launched = player_icons.badges_in_profile(INSTALL_DIR, profile)
            # the icon state too (after a reconnect the shops fell back to icon 680 and the orb
            # card kept the vanilla icon although the launched package had our icons)
            self.ap_icon_launched = ("nightreign-ap-icons" in profile or
                                     self.talkmod_launched and player_icons.legacy_installed(INSTALL_DIR / "talkmod"))
        except OSError:
            pass

    async def reset_custom_flags(self, save_name: str) -> bool:
        """Fresh seed: our own invented flags (orb cards, AP shop slots) live in the save, and a new seed's save is a
        copy of the template, which may carry them ON from another seed (live 2026-11-22: run8 started with the 3
        orb flags set, so all 3 orb checks were sent at once and the orbs never showed a card). Once per seed, before
        shops / orbs are set up or any check is read, clear the ones whose check the server doesn't have yet.
        True once done. Every cleared flag must read back an explicit 0 (a timed-out readback used
        to count as success, and the inherited flag was then sent as a check)."""
        state = load_state(save_name)
        if state.get("custom_flags_reset"):
            return True
        sd = self.slot_data or {}
        custom = set((sd.get("orb_ap") or {}).get("flags") or [])
        custom |= {f for cfg in (sd.get("shop_ap") or {}).values() for f in cfg.get("flags", [])}
        custom.update((sd.get("shared_merchant") or {}).get("flags", ()))
        for flags in pickups.enabled(sd).values():
            custom.update(flags)
        if scarabap.config(sd):
            custom.add(scarabap.config(sd)["flag"])
        flag_loc = {f: loc for loc, f in self.location_flags.items()}
        todo = sorted(f for f in custom if flag_loc.get(f) not in self.checked_locations)

        def parse(r):
            return dict(p.split("=", 1) for p in (r or "").split(",") if "=" in p)

        if todo:
            vals = parse(await self.dll("/flags?ids=" + ",".join(map(str, todo))))
            if any(vals.get(str(f)) not in ("0", "1") for f in todo):
                return False  # save not loaded yet: try again next sync
            stale = [f for f in todo if vals[str(f)] == "1"]
            for f in stale:
                await self.dll(f"/set?id={f}&v=0")
            if stale:
                back = parse(await self.dll("/flags?ids=" + ",".join(map(str, stale))))
                if any(back.get(str(f)) != "0" for f in stale):
                    if not getattr(self, "_reset_warned", False):
                        self._reset_warned = True
                        logger.info("Nightreign: couldn't clear leftover flags from an earlier seed yet (in-game "
                                    "client too old, or the game is busy); checks wait until they clear.")
                    return False
                logger.info(f"Nightreign: new seed: reset {len(stale)} leftover flag(s) from an earlier seed "
                            "(orb cards / shop slots).")
        state = load_state(save_name)
        state["custom_flags_reset"] = True
        save_state(save_name, state)
        return True

    async def prime_talk_labels(self) -> None:
        """Write labels as soon as their text table loads. A later poll resumes at the first missing entry."""
        if self.talk_labels_done:
            return
        for (gc, sc), labels in ((talkmenu.EVENT_TEXT, talkmenu.LABELS), (talkmenu.MENU_TEXT, talkmenu.TITLES)):
            for mid, text in labels.items():
                if mid in self.talk_text_ids:
                    continue
                res = await asyncio.to_thread(
                    _get, f"/text?gc={gc}&sc={sc}&id={mid}&set={urllib.parse.quote(text, safe='')}", 30.0)
                if not res or '"ok":true' not in res:
                    return
                self.talk_text_ids.add(mid)
        self.talk_labels_done = True

    async def write_armory_rows(self, writes) -> bool:
        """Send only changed fields of the dedicated Armory shop rows for this session."""
        if not self.talk_written or getattr(self, "armory_row_cache_session", None) != self.shop_session:
            self.armory_row_cache_session = self.shop_session
            self.armory_row_fields = {}
        fields = self.armory_row_fields
        changed = [write for write in writes if fields.get(write[:3]) != write[3]]
        if changed and not await self.param_writes("ShopLineupParam", changed):
            # The game may have received part of the batch. Rebuild the entire page next poll.
            fields.clear()
            self.talk_written = {}
            return False
        fields.update((write[:3], write[3]) for write in changed)
        return True

    async def sync_talkmenu(self) -> None:
        """The Archipelago menu at the Small Jar Bazaar (see talkmenu.py): labels, menu flags, the Armory page rows,
        and Armory picks (taking an entry toggles it in the current Nightfarer's loadout)."""
        if not getattr(self, "talkmod_launched", False):
            return
        if await self.shop_session_check() is None:
            return
        api = mappage.ARMORY_API
        armory_on = bool(api and api.enabled())
        bazaar = ((self.slot_data or {}).get("shop_ap") or {}).get("bazaar") or {}
        flag_loc = {f: loc for loc, f in self.location_flags.items()}
        done = self.checked_locations | self.pending_locs()
        for_sale = self.shop_open("bazaar", bazaar) if bazaar else set()
        open_goods = [bazaar["goods"] + k for k, f in enumerate(bazaar.get("flags", []))
                      if flag_loc.get(f) not in done and k in for_sale]
        if not self.talk_written and not getattr(self, "talk_flags_reset", False):
            # New game session: the menu flags are still ON in the save from last time, so the menu would show
            # before its labels / rows exist (live 2026-11-22: "?EventTextForTalk?" and a page of leftover rows).
            for flag in (talkmenu.ARMORY_MENU_FLAG, talkmenu.SHOP_MENU_FLAG, talkmenu.OVERFLOW,
                         talkmenu.WANT_MORE, talkmenu.SHOWING_MORE, *(p[3] for p in talkmenu.PAGES.values())):
                await self.dll(f"/set?id={flag}&v=0")
            self.talk_more_weapons = False
            self.talk_flags_reset = True
        await self.prime_talk_labels()
        overflow = False
        requested_more = False
        if armory_on:
            unlocked = api.unlocked()
            overflow = len(unlocked["weapon"]) > len(talkmenu.PAGE_ROWS["weapon"])
            if overflow:
                request = await self.dll(f"/flags?ids={talkmenu.WANT_MORE}")
                if request not in (f"{talkmenu.WANT_MORE}=0", f"{talkmenu.WANT_MORE}=1"):
                    return
                requested_more = request.endswith("=1")
            entries = talkmenu.entry_list(unlocked, getattr(self, "talk_more_weapons", False))
            new, writes = talkmenu.plan(entries, self.talk_written, api if api.paid() else None)
            if writes and not await self.write_armory_rows(writes):
                return  # params not ready (or an old in-game client): menu stays off, retry next sync
            self.talk_written = new
        # Only offer a page once it's ready: labels written, Armory rows written, Bazaar slot names written.
        ready = self.talk_labels_done
        shop_named = bool(open_goods) and all(g in self.shop_texts for g in open_goods)
        available = armory_on and (not api.paid() or getattr(self, "armory_rental_ready", False))
        want = {talkmenu.ARMORY_MENU_FLAG: available and ready and bool(self.talk_written),
                talkmenu.OVERFLOW: overflow and ready,
                talkmenu.SHOWING_MORE: overflow and getattr(self, "talk_more_weapons", False),
                talkmenu.SHOP_MENU_FLAG: ready and shop_named}
        for kind, (_lo, _hi, _title, page_flag) in talkmenu.PAGES.items():  # submenu entry per non-empty page
            want[page_flag] = armory_on and any(e is not None and e[0] == kind for e in self.talk_written.values())
        cur = await self.dll("/flags?ids=" + ",".join(map(str, want)))
        vals = dict(p.split("=") for p in (cur or "").split(",") if "=" in p)
        for flag, on in want.items():
            if vals.get(str(flag)) not in (None, "", "1" if on else "0"):
                await self.dll(f"/set?id={flag}&v={int(on)}")
        await self.shop_page_hints(bazaar, flag_loc)
        if not available:
            return
        shown = [talkmenu.ROW_FLAG[row] for row, entry in self.talk_written.items() if entry is not None]
        if not shown:
            return
        hr = await self.dll("/hero")
        try:
            hero = int(json.loads(hr).get("hero", -1)) if hr else -1
        except ValueError:
            hero = -1
        await self.armory_titles(api, hero)
        if api.paid():
            if hero not in dict(api.heroes()):
                return
            # Scan every unlocked entry, including purchases made just before paging or reconnecting.
            items = {(api.rental_flag(kind, gid)): (kind, gid) for kind, gids in unlocked.items() for gid in gids}
            flags = await self.read_flags(items)
            if flags is None:
                return
            already = set(api.journal().get("armory_rentals", ()))
            for flag, entry in items.items():
                if flag not in already and flags.get(flag) == "1":
                    message = api.accept_rental(hero, *entry)
                    if message:
                        self.overlay_queue.append((message, "item"))
                        logger.info(message)
            if requested_more != getattr(self, "talk_more_weapons", False):
                entries = talkmenu.entry_list(unlocked, requested_more)
                new, writes = talkmenu.plan(entries, self.talk_written, api)
                if not writes or await self.write_armory_rows(writes):
                    self.talk_written = new
                    self.talk_more_weapons = requested_more
                    await self.dll(f"/set?id={talkmenu.SHOWING_MORE}&v={int(requested_more)}")
            return
        stuck = self.__dict__.setdefault("armory_stuck", set())
        # Picks whose flag reset we sent but couldn't read back: 0 now = that reset landed, so the pick is applied
        # now; 1 = it didn't, and the pick is handled below like a new one. Either way it toggles exactly once.
        unconfirmed = self.__dict__.setdefault("armory_unconfirmed", set())
        r = await self.dll("/flags?ids=" + ",".join(map(str, sorted(set(shown) | unconfirmed))))
        if r is None:
            return
        vals = {int(k): v for k, v in (p.split("=") for p in r.split(",") if "=" in p)}
        apply = [f for f in sorted(unconfirmed) if vals.get(f) == "0"]
        unconfirmed.clear()
        picked = [f for f in shown if vals.get(f) == "1" and f not in stuck]
        for flag in picked:
            # Reset first, apply after: a toggle is only applied once its flag is known to be down, so a dropped
            # in-game client or a companion stopping mid-pick can't apply it a second time (lab 2026-11-25).
            for f in range(flag, flag + 10):  # the purchase counter spans the decade: reset it so it can be taken again
                await self.dll(f"/set?id={f}&v=0")
            after = await self.dll(f"/flags?ids={flag}")
            if after == f"{flag}=0":
                apply.append(flag)
            elif after == f"{flag}=1":
                # Old in-game client (flag clear was broken until DLL 18:13): apply once, then ignore this entry
                # until the game restarts (live 2026-11-22: the "all 3 Armory slots" message repeated endlessly).
                stuck.add(flag)
                apply.append(flag)
                logger.info("Nightreign: couldn't reset an Armory pick in game (update the in-game client); "
                            "that entry stays as it is until the game restarts.")
            else:
                unconfirmed.add(flag)  # no answer: settle it on the next sync
        if not apply:
            # The talk script waits outside the shop while its requested page is being installed.
            # Drain any purchase from the page it just closed before reusing the same row flags.
            if (not picked and not unconfirmed and requested_more != getattr(self, "talk_more_weapons", False)):
                entries = talkmenu.entry_list(unlocked, requested_more)
                new, writes = talkmenu.plan(entries, self.talk_written)
                if not writes or await self.write_armory_rows(writes):
                    self.talk_written = new
                    self.talk_more_weapons = requested_more
                    await self.dll(f"/set?id={talkmenu.SHOWING_MORE}&v={int(requested_more)}")
            return
        for flag in apply:
            entry = self.talk_written.get(talkmenu.FLAG_ROW.get(flag))
            if not entry:
                continue
            kind, gid = entry
            _changed, msg = await asyncio.to_thread(api.toggle, hero, kind, gid)
            logger.info(f"Nightreign: {msg}")
            self.overlay_queue.append((msg, "item"))
        await self.armory_titles(api, hero)

    async def shop_page_hints(self, bazaar: dict, flag_loc: Dict[int, int]) -> None:
        """shop_hints: the talk script raises SHOP_SEEN_FLAG when the Archipelago Shop page opens; hint the open
        Bazaar slots once (LocationScouts with create_as_hint=2), then lower the flag."""
        r = await self.dll(f"/flags?ids={talkmenu.SHOP_SEEN_FLAG}")
        if r != f"{talkmenu.SHOP_SEEN_FLAG}=1":
            return
        await self.dll(f"/set?id={talkmenu.SHOP_SEEN_FLAG}&v=0")
        if not (self.slot_data or {}).get("shop_hints", True):
            return
        hinted = self.__dict__.setdefault("shop_hinted", set())
        for_sale = self.shop_open("bazaar", bazaar)
        locs = [flag_loc[f] for k, f in enumerate(bazaar.get("flags", []))
                if k in for_sale and f in flag_loc and flag_loc[f] not in self.checked_locations
                and flag_loc[f] not in hinted]
        if locs:
            await self.send_msgs([{"cmd": "LocationScouts", "locations": locs, "create_as_hint": 2}])
            hinted.update(locs)
            logger.info(f"Nightreign: hinted {len(locs)} Archipelago Shop item{'s' if len(locs) != 1 else ''}.")

    async def armory_titles(self, api, hero: int) -> None:
        """Each Armory page's window title shows the current Nightfarer's picks of that kind and the slot count, e.g.
        "Armory: Weapons (Raider: 2/3 Armory slots): Wing of Astel" (so the loadout is visible in game)."""
        heroes = dict(api.heroes())
        who = heroes.get(hero)
        lo = api.effective().get(hero, {}) if who else {}
        names = {"weapon": armory.ARMORY_WEAPONS, "talisman": armory.ARMORY_TALISMANS, "goods": armory.ARMORY_GOODS}
        label = {"weapon": "Weapons", "talisman": "Talismans", "goods": "Items"}
        gc, sc = talkmenu.MENU_TEXT
        for kind, (_lo, _hi, title_id, _flag) in talkmenu.PAGES.items():
            picks = [names[kind][g][0] for k, g in lo.items() if armory.SLOT_BY_KEY[k][2] == kind and g in names[kind]]
            text = f"Armory: {label[kind]}" + (f" ({who}: {api.count_text(lo, kind)})" if who else "")
            if picks:
                text += ": " + ", ".join(picks)
            if self.__dict__.setdefault("armory_title_sent", {}).get(title_id) == text:
                continue
            res = await asyncio.to_thread(
                _get, f"/text?gc={gc}&sc={sc}&id={title_id}&set={urllib.parse.quote(text, safe='')}", 30.0)
            if res and '"ok":true' in res:
                self.armory_title_sent[title_id] = text

    async def shop_session_check(self, st=None) -> Optional[str]:
        """Param / text edits live as long as the game process. Key the bookkeeping to the game session (flag_man
        address from /status): a missed poll keeps it; a client restart reloads it from the state file; a new game
        process starts clean (every row is vanilla again)."""
        if st is None:
            st = await self.dll("/status")
        try:
            session = json.loads(st).get("flag_man") if st else None
        except ValueError:
            session = None
        if not session or str(session).lower() in ("0x0", "0"):
            return None  # no flag manager yet (loading): not a session
        if session != self.shop_session:
            saved = load_state(context_save(self)).get("shop_book") or {}
            if saved.get("session") == session:
                self.shop_assigned = {sh: {int(k): int(r) for k, r in a.items()}
                                      for sh, a in (saved.get("assigned") or {}).items()}
                self.shop_touched = set(saved.get("touched") or [])
            else:
                self.shop_assigned, self.shop_touched = {}, set()
            self.ordinary_icon_rows = (set(saved.get("ordinary_icon_rows", ())) & shopap.ORDINARY_ICONS.keys()
                                       if saved.get("session") == session else set())
            self.ordinary_icon_sent = {}
            self.shop_offer_flags = {}  # the first deal after a restart rewrites even retained rows
            self.shop_texts, self.shop_icons, self.shop_text_failed = {}, False, False
            self.shop_icon_sent = {}
            self.talk_written, self.talk_labels_done = {}, False
            self.talk_text_ids = set()
            self.armory_title_sent = {}
            self.shop_page_init = False
            self.talk_flags_reset = False
            self.shop_session = session
        return session

    def save_shop_book(self) -> None:
        save_name = context_save(self)
        st = load_state(save_name)
        st["shop_book"] = {"session": self.shop_session, "touched": sorted(self.shop_touched),
                           "ordinary_icon_rows": sorted(self.ordinary_icon_rows),
                           "assigned": {sh: {str(k): r for k, r in a.items()} for sh, a in self.shop_assigned.items()}}
        save_state(save_name, st)

    async def sync_ordinary_icons(self, flag_loc, done, borrowed):
        level = getattr(self, "map_level", None) or (self.slot_data or {}).get("map_info_level", "full")
        desired = shopap.ordinary_icon_targets(flag_loc, done, borrowed, level,
                                               getattr(self, "merchant_badges_launched", False))
        # Borrowed rows get their full AP lineup record, including its own icon policy.
        # Forget their previous mark so a later release restores the ordinary icon.
        for row in borrowed:
            self.ordinary_icon_sent.pop(row, None)
        restore = self.ordinary_icon_rows - desired.keys() - borrowed
        updates = {row: icon for row, icon in desired.items() if self.ordinary_icon_sent.get(row) != icon}
        updates.update({row: shopap.ORDINARY_ICONS[row][1] & 0xffffffff for row in restore})
        if not updates:
            return
        # Record all potentially changed rows before sending a batch; failed or interrupted writes are retried.
        self.ordinary_icon_rows.update(updates)
        self.save_shop_book()
        success = await self.param_writes("ShopLineupParam", (
            (row, shopap.F_ICON, "u32", icon) for row, icon in updates.items()))
        if success:
            self.ordinary_icon_sent.update(updates)
            self.ordinary_icon_rows.difference_update(restore)
            self.save_shop_book()
        else:
            for row in updates:
                self.ordinary_icon_sent.pop(row, None)

    def shop_open(self, shop: str, cfg: dict) -> Set[int]:
        """Slot indices of an AP shop that are for sale now (bazaar_stock_listings hides the last ones until their
        Small Jar Bazaar Stock copy arrives). Logs each newly opened listing once per client run."""
        hidden = int(cfg.get("hidden") or 0)
        if not hidden:  # option off / older seed: everything for sale, exactly as before
            return self.shop_share(cfg, shopap.open_slots(cfg, 0))
        received = shopap.stock_received(cfg, (i.item for i in self.items_received))
        seen = self.__dict__.setdefault("shop_stock_seen", {})
        if seen.get(shop) != received:
            if received:
                msg = f"Nightreign: Small Jar Bazaar stock: {min(received, hidden)} of {hidden} hidden listings open."
                if received > hidden:
                    msg += f" {received - hidden} extra Stock item(s) do nothing."
                logger.info(msg)
            seen[shop] = received
        return self.shop_share(cfg, shopap.open_slots(cfg, received))

    def shop_share(self, cfg: dict, open_now: Set[int]) -> Set[int]:
        """Co-op D28: only this player's share of the shop's AP slots (by slot index); solo: unchanged."""
        if not _coop(self):
            return open_now
        return open_now & set(self.coop_mine(range(len(cfg.get("flags") or []))))

    def pending_locs(self) -> Set[int]:
        """Checks seen earned but not yet acknowledged by the server (journaled; see the check loop)."""
        st = load_state(context_save(self))
        return {int(x) for x in st.get("pending_locs", [])} - set(self.checked_locations)

    async def sync_shop(self) -> None:
        """merchant_ap_items / wandering_merchant_ap_items / bazaar_ap_items: AP items for sale in the game's own shops (see shopap.py)."""
        cfg = {k: v for k, v in shopap.shop_configs(
            self.slot_data or {}, getattr(self, "merchant_deals", {})).items() if v.get("flags")}
        if await self.shop_session_check() is None:
            return
        if getattr(self, "talkmod_launched", False) and "bazaar" in cfg:
            cfg["bazaar"]["block"] = shopap.AP_PAGE_BLOCK  # "Archipelago Shop" page instead of borrowed Bazaar rows
        flag_loc = {f: loc for loc, f in self.location_flags.items()}
        if not cfg and not self.shop_touched and not self.ordinary_icon_rows and not (
                getattr(self, "ap_icon_launched", False) and flag_loc.keys() & shopap.MERCHANT_ROWS.keys()):
            return
        want = shopap.watched_flags({c["block"] for c in cfg.values()})
        r = await self.dll("/flags?ids=" + ",".join(map(str, sorted(want)))) if want else ""
        if r is None:
            return
        vals = dict(p.split("=") for p in r.split(",") if "=" in p)
        if want and (len(vals) < len(want) or any(v not in ("0", "1") for v in vals.values())):
            return  # incomplete read (save unloading?): never guess which rows are hidden
        on = {int(k) for k, v in vals.items() if v == "1"}
        info = getattr(self, "locations_info", {}) or {}
        done = set(self.checked_locations) | self.pending_locs()

        async def paramset(name: str, row: int, off: int, kind: str, value: int) -> bool:
            res = await self.dll(f"/paramset?name={name}&id={row}&off={off}&{kind}={value}")
            return bool(res and '"ok":true' in res)

        if any(c["block"] == shopap.AP_PAGE_BLOCK for c in cfg.values()) and not getattr(self, "shop_page_init", False):
            # every leftover row on the Archipelago Shop page starts hidden; the restore loop below hides them
            self.shop_touched |= set(shopap.rows_for(shopap.AP_PAGE_BLOCK))
            self.shop_page_init = True
        plans = {}
        for shop, c in cfg.items():
            open_now = self.shop_open(shop, c)
            slots = {k: f for k, f in enumerate(c["flags"]) if flag_loc.get(f) not in done and k in open_now}
            plans[shop] = shopap.plan(c["block"], slots, self.shop_assigned.get(shop, {}), on)
        keep = {row for new, *_ in plans.values() for row in new.values()}
        keep |= {t for t in map(shopap.twin, keep) if t}  # castle / Wandering Merchant copies for flag 7800
        # Restore every row we may have changed that no slot keeps: rows the plan left, rows of a half-finished
        # earlier write, rows of a shop that was turned off. Each restore is complete or the row stays "touched".
        restore_rows = sorted(self.shop_touched - keep)
        for i in range(0, len(restore_rows), 120):
            batch = restore_rows[i:i+120]
            if await self.param_writes("ShopLineupParam", (w for row in batch for w in shopap.vanilla_writes(row))):
                self.shop_touched.difference_update(batch)
                self.save_shop_book()
            else:
                return  # retry the entire idempotent batch before making its page available
        for row in restore_rows:
            self.ordinary_icon_sent.pop(row, None)  # restoring the full vanilla row also restored iconId
        await self.sync_ordinary_icons(flag_loc, done, keep)
        for shop in list(self.shop_assigned):
            if shop not in cfg:
                del self.shop_assigned[shop]
        area_ctx: Optional[str] = None  # 'hold' / 'field' / '' (read once, only if shops share goods)
        for shop, c in cfg.items():
            new, _restore, write, displaced = plans[shop]
            # An assigned row whose twin we never wrote (assignment from before twins existed, kept across a
            # reconnect to the same game) is written again, twin included.
            write = sorted(set(write) | {r for r in new.values() if shopap.twin(r) and shopap.twin(r) not in self.shop_touched})
            last_flags = self.__dict__.setdefault("shop_offer_flags", {}).get(shop)
            if shop in getattr(self, "merchant_deals", {}) and last_flags != c["flags"]:
                write = sorted(new.values())  # a retained row can now point to a different AP stock counter
            by_row = {row: k for k, row in new.items()}
            ok = True
            for row in write:
                k = by_row[row]
                for r in (row, shopap.twin(row)):
                    if r is None:
                        continue
                    self.shop_touched.add(r)  # dirty before the first field changes
                    self.save_shop_book()
                    if not await self.param_writes("ShopLineupParam", shopap.ap_writes(
                            r, c["goods"] + k, int(c["price"]), c["flags"][k], shop == "bazaar")):
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                continue  # params not loaded yet (or an old in-game client): keep the old plan, retry next sync
            if displaced:
                logger.info(f"Nightreign: {shop} shop has no hidden row left; an AP item replaced a vanilla one.")
            self.shop_offer_flags[shop] = list(c["flags"])
            self.shop_assigned[shop] = new
            self.save_shop_book()
            # Shared placeholder goods (Bazaar + Wandering Merchant): only the shop reachable where the player is
            # names them, else the two would overwrite each other every sync.
            span = set(range(c["goods"], c["goods"] + len(c["flags"])))
            if any(span & set(range(o["goods"], o["goods"] + len(o["flags"]))) for s2, o in cfg.items() if s2 != shop):
                if area_ctx is None:
                    r = await self.dll("/player")
                    try:
                        area_ctx = shopap.name_context((json.loads(r).get("map") or "") if r else "")
                    except ValueError:
                        area_ctx = ""
                if shopap.NAME_CONTEXT.get(shop) != area_ctx:
                    continue
            # Names: "Master Ball for Bob" (needs the scouted item; until then "Archipelago Item").
            for k in new:
                loc, goods = flag_loc.get(c["flags"][k]), c["goods"] + k
                item = info.get(loc)
                if item is not None:
                    try:
                        item_name = self.item_names.lookup_in_slot(item.item, item.player)
                    except Exception:
                        item_name = f"item {item.item}"
                    player = self.player_names.get(item.player, f"player {item.player}")
                    game = getattr(self.slot_info.get(item.player), "game", None) if getattr(self, "slot_info", None) else None
                    texts = shopap.labels(item_name, player, game, int(getattr(item, "flags", 0)))
                    style = shopap.classification(int(getattr(item, "flags", 0)))
                else:
                    texts = shopap.labels(None, None, None, 0)
                    style = "progression"
                # the slot's icon: our compass in the item's classification colour (needs the icon archives in the
                # launched package; otherwise Wending Grace's icon)
                icon = shopap.AP_ICONS[style] if getattr(self, "ap_icon_launched", False) else shopap.PLACEHOLDER_ICON
                sent_icons = self.__dict__.setdefault("shop_icon_sent", {})
                if sent_icons.get(goods) != icon and await self.param_writes("EquipParamGoods", [
                        (goods, shopap.GOODS_ICON_OFF, "u8", icon & 0xFF),
                        (goods, shopap.GOODS_ICON_OFF + 1, "u8", icon >> 8)]):
                    sent_icons[goods] = icon
                if self.shop_texts.get(goods) == texts or time.monotonic() < (self.shop_text_failed or 0):
                    continue
                sent = True
                for (gc, sc), text in zip((shopap.GOODS_NAME, shopap.GOODS_INFO, shopap.GOODS_CAPTION), texts):
                    q = urllib.parse.quote(text, safe="")
                    res = await asyncio.to_thread(_get, f"/text?gc={gc}&sc={sc}&id={goods}&set={q}", 30.0)
                    if not res or '"ok":true' not in res:
                        sent = False
                        break
                if sent:
                    self.shop_texts[goods] = texts
                    if goods not in getattr(self, "_shop_logged", set()):
                        self.__dict__.setdefault("_shop_logged", set()).add(goods)
                        logger.info(f"Nightreign: {shop.capitalize()} shop sells \"{texts[0]}\".")
                else:
                    first = not self.shop_text_failed
                    self.shop_text_failed = time.monotonic() + 60  # retry in a minute (rows still work, unnamed)
                    if first:
                        logger.info("Nightreign: the game's text tables aren't ready yet, so the shop's AP items are "
                                "unnamed for now (they still work); retrying every minute.")

    async def _param_words(self, name: str, row: int, offs=None) -> Optional[Dict[int, int]]:
        """Selected u32 words of one param row (by id; offs None = every word), or None when unreadable."""
        r = await self.dll(f"/paramrow?name={name}&id={row}")
        if not r or not r.startswith(name):
            return None
        try:
            words = {int(l.split("\t")[0], 16): int(l.split("\t")[1]) for l in r.splitlines()[2:] if l.strip()}
        except (ValueError, IndexError):
            return None
        if offs is None:
            return words or None
        return {o: words[o] for o in offs} if all(o in words for o in offs) else None

    async def sync_scarab(self) -> None:
        """scarab_check (prototype, see scarabap.py): while the seed's scarab check is open, the scarab lot rows carry
        its pickup flag (native talisman kept); once it's sent (or the flag is on), the flag word goes back to 0.
        Option off / older slot data: the rows are never read or written."""
        cfg = scarabap.config(self.slot_data)
        st = self.__dict__.setdefault("scarab_state", {})
        if cfg is None and not st.get("tagged"):
            return
        session = await self.shop_session_check()
        if session is None:
            return
        if st.get("session") != session:  # new game process: the rows are vanilla again
            tagged_flag = st.get("flag")
            st.clear()
            st["session"] = session
            if tagged_flag is not None and cfg is None:
                return  # we tagged in a game that has since closed: nothing left to restore
        flag = cfg["flag"] if cfg else st.get("flag")
        want = False
        if cfg:
            loc = next((l for l, f in self.location_flags.items() if f == flag), None)
            if loc is not None and loc not in set(self.checked_locations) | self.pending_locs():
                r = await self.dll(f"/flags?ids={flag}")
                if r not in (f"{flag}=0", f"{flag}=1"):
                    return  # save not loaded / unreadable: retry next sync
                want = r == f"{flag}=0"
        goal = "tag" if want else "restore"
        if st.get("state") == goal:
            return  # this game process already has the rows that way (nothing else writes them)
        words = {}
        for row in scarabap.ROWS:
            w = await self._param_words("ItemLotParam_enemy", row, scarabap.WORDS)
            if w is None:
                return  # params not loaded yet (or an old in-game client)
            words[row] = w
        writes, why = scarabap.plan(words, flag, want)
        if writes is None:
            if st.get("refused") != why:
                st["refused"] = why
                logger.warning(f"Nightreign: scarab check: {why}; scarab drops are left alone.")
            return
        if writes and not await self.param_writes("ItemLotParam_enemy", writes):
            return
        st.update(state=goal, flag=flag, tagged=want)
        st.pop("refused", None)
        if writes and want:
            logger.info("Nightreign: the first scarab talisman you pick up is also a check.")
        elif writes:
            logger.info("Nightreign: scarab check done; scarab drops are back to normal.")

    async def sync_orbs(self) -> None:
        """orb_ap_items: an AP card on card 2 of field-boss dormant power orbs (see orbap.py)."""
        cfg = (self.slot_data or {}).get("orb_ap") or {}
        flags = list(cfg.get("flags") or [])
        chance = cfg.get("offer_chance")
        st = self.__dict__.setdefault("orb_state", {})
        if not flags and not st.get("orig") and not (load_state(context_save(self))
                                                     .get("orb_book") or {}).get("orig"):
            return  # (a saved book still means our edits may be in the game: go on and restore: review)
        session = await self.shop_session_check()
        if session is None:
            return
        if st.get("session") != session:  # new game process: params are vanilla again, read the originals anew
            st.clear()
            st["session"] = session
        # Same game process, AP client restarted: our edits are still in the game, so take the originals from the
        # book before deciding anything, restoration included (after the last card the restore
        # path ran with no originals and left the lots / placeholder rows modified).
        save_name = context_save(self)
        if "orig" not in st:
            book = load_state(save_name).get("orb_book") or {}
            if book.get("session") == session and book.get("orig"):  # AP client restarted, game still running
                o = book["orig"]
                st["orig"] = {"lots": {int(r): {int(k): v for k, v in w.items()} for r, w in o["lots"].items()},
                              "evergaol": {int(r): v for r, v in o["evergaol"].items()},
                              "buff": {int(k): v for k, v in o["buff"].items()}, "icon": o["icon"],
                              "speffect": {int(k): v for k, v in (o.get("speffect") or {}).items()},
                              "template": {int(k): v for k, v in (o.get("template") or {}).items()}}
                if book.get("name_idx") is not None:
                    st["name_idx"] = book["name_idx"]
        flag_loc = {f: loc for loc, f in self.location_flags.items()}
        done = set(self.checked_locations) | self.pending_locs()
        mine = self.coop_mine(flags) if _coop(self) else flags  # D28: this player's orb cards in co-op
        live = orbap.live_flag(mine, {f for f in mine if flag_loc.get(f) in done})
        P = orbap.PLACEHOLDER
        if live is None:
            orig = st.get("orig")
            if orig:  # every orb check sent (or the option is off): put the game back
                ok = await self.param_writes("ItemLotParam_enemy", orbap.lot_restore(orig["lots"]))
                ok &= await self.param_writes("ItemLotParam_enemy", [(r, orbap.L_ID, "u32", v & 0xFFFFFFFF)
                                                                     for r, v in orig["evergaol"].items()])
                ok &= await self.param_writes("PermanentBuffParam", [(P, o, "u32", v & 0xFFFFFFFF)
                                                                     for o, v in orig["buff"].items()])
                ok &= await self.param_writes("SpEffectParam", [(P, o, "u32", v & 0xFFFFFFFF)
                                                                for o, v in (orig.get("speffect") or {}).items()])
                ok &= await self.param_writes("EquipParamGoods", [(P, orbap.G_ICON, "u8", orig["icon"] & 0xFF),
                                                                  (P, orbap.G_ICON + 1, "u8", (orig["icon"] >> 8) & 0xFF)])
                for gc, sc in (orbap.BUFF_TEXT, orbap.BUFF_CAPTION):
                    res = await asyncio.to_thread(_get, f"/text?gc={gc}&sc={sc}&id={P}&reset=1", 30.0)
                    ok &= bool(res and '"ok":true' in res)
                if ok:  # all restored and confirmed: retire the book too (else retry next sync)
                    logger.info("Nightreign: all dormant power AP cards taken; orbs are back to normal.")
                    st.clear()
                    st["session"] = session
                    book_state = load_state(save_name)
                    book_state.pop("orb_book", None)
                    save_state(save_name, book_state)
            return
        if "orig" not in st:
            lots = {}
            for row in orbap.card_rows(((self.slot_data or {}).get("orb_ap") or {}).get("extra_lots") or ()):
                offsets = (orbap.L_ID, orbap.L_CAT, orbap.L_POINTS, orbap.L_FLAG)
                if chance is not None:
                    offsets += orbap.WEIGHTED_OFFSETS
                w = await self._param_words("ItemLotParam_enemy", row, offsets)
                if w is None:
                    return  # params not loaded yet (or an old in-game client): retry next sync
                lots[row] = w
            ev = {}
            for row in orbap.EVERGAOL_LOTS:
                w = await self._param_words("ItemLotParam_enemy", row, (orbap.L_ID,))
                if w is None:
                    return
                ev[row] = w[orbap.L_ID]
            buff = await self._param_words("PermanentBuffParam", P, (orbap.B_SPEFFECT, orbap.B_ICON))
            goods = await self._param_words("EquipParamGoods", P, (orbap.G_ICON,))
            sp = await self._param_words("SpEffectParam", P)
            template = await self._param_words("SpEffectParam", orbap.SPEFFECT_TEMPLATE)
            if buff is None or goods is None or sp is None or template is None:
                return
            if any(w[orbap.L_ID] == P or w.get(orbap.L_ID + 12) == P for w in lots.values()):
                return  # rows already hold our card (client restarted while the game ran): originals unknown, wait
            changed = {o for o, v in template.items() if o != orbap.SPEFFECT_NAME_OFF and sp.get(o) != v}
            st["orig"] = {"lots": lots, "evergaol": ev, "buff": buff, "icon": goods[orbap.G_ICON] & 0xFFFF,
                          "speffect": {o: sp[o] for o in changed if o in sp},
                          "template": {o: template[o] for o in changed}}
            book_state = load_state(save_name)
            book_state["orb_book"] = {"session": session, "orig": st["orig"]}
            save_state(save_name, book_state)
        item = (getattr(self, "locations_info", {}) or {}).get(flag_loc.get(live))
        texts, style = orbap.labels(None, None, None, 0), "progression"
        if item is not None:
            try:
                item_name = self.item_names.lookup_in_slot(item.item, item.player)
            except Exception:
                item_name = f"item {item.item}"
            player = self.player_names.get(item.player, f"player {item.player}")
            game = getattr(self.slot_info.get(item.player), "game", None) if getattr(self, "slot_info", None) else None
            texts = orbap.labels(item_name, player, game, int(getattr(item, "flags", 0)))
            style = shopap.classification(int(getattr(item, "flags", 0)))
        icon = shopap.AP_ICONS[style] if getattr(self, "ap_icon_launched", False) else None
        if not st.get("prepared") or st.get("icon") != icon:
            writes_ok = await self.param_writes("PermanentBuffParam", orbap.buff_writes(icon))
            orig = st["orig"]
            writes_ok &= await self.param_writes("SpEffectParam", orbap.speffect_writes(orig["speffect"],
                                                                                         orig["template"]))
            writes_ok &= await self.param_writes("ItemLotParam_enemy", [(r, orbap.L_ID, "u32", orbap.SUBSTITUTE)
                                                                        for r in orbap.EVERGAOL_LOTS])
            if icon is not None:
                writes_ok &= await self.param_writes("EquipParamGoods", [(P, orbap.G_ICON, "u8", icon & 0xFF),
                                                                         (P, orbap.G_ICON + 1, "u8", icon >> 8)])
            if not writes_ok:
                return
            st["prepared"], st["icon"] = True, icon
        if st.get("placed") != live:
            rows = orbap.card_rows(((self.slot_data or {}).get("orb_ap") or {}).get("extra_lots") or ())
            writes = (orbap.lot_writes(live, rows) if chance is None else
                      orbap.weighted_lot_writes(live, st["orig"]["lots"], chance))
            if not writes or not await self.param_writes("ItemLotParam_enemy", writes):
                return
            st["placed"] = live
            logger.info(f'Nightreign: eligible orbs can offer "{texts[0]}".')
        if st.get("texts") != texts:
            gc, sc = orbap.BUFF_TEXT
            if "name_idx" not in st:  # which copy of the 110/270 signature is the name table (the other: info)
                r = await asyncio.to_thread(_get, f"/text?gc={gc}&sc={sc}&id={P}", 30.0)
                try:
                    all_texts = json.loads(r).get("texts") or [] if r else []
                except ValueError:
                    all_texts = []
                st["name_idx"] = all_texts.index(orbap.ORIGINAL_NAME) if orbap.ORIGINAL_NAME in all_texts else None
                if st["name_idx"] is not None:
                    book_state = load_state(save_name)
                    book_state.setdefault("orb_book", {})["name_idx"] = st["name_idx"]
                    save_state(save_name, book_state)
            ni = st["name_idx"]
            q = urllib.parse.quote
            if ni is None:  # unknown layout (old in-game client): one text for both
                calls = [f"/text?gc={gc}&sc={sc}&id={P}&set={q(texts[0], safe='')}"]
            else:
                calls = [f"/text?gc={gc}&sc={sc}&id={P}&tidx={ni}&set={q(texts[0], safe='')}",
                         f"/text?gc={gc}&sc={sc}&id={P}&tidx={1 - ni}&set={q(texts[1], safe='')}"]
            cg, cs = orbap.BUFF_CAPTION
            calls.append(f"/text?gc={cg}&sc={cs}&id={P}&set={q(texts[2], safe='')}")
            sent = True
            for c in calls:
                res = await asyncio.to_thread(_get, c, 30.0)
                sent &= bool(res and '"ok":true' in res)
            if sent:
                st["texts"] = texts

    async def sync_level_unlocks(self) -> None:
        """Pain: Level Unlocks (0.0.115; lab-verified Nov 26-27, seeds/level-cap-lab). Cap = 1 + Progressive Level
        Unlocks received (max 15). The DLL's native max level (/levelcap, PlayerCommonParam+0x6E) stops the Level Up
        menu at the cap even when confirm is mashed; the optional grace edit (/buildmods) also shows "Already at
        highest level" while the gate flag is off. Seeds without Level Unlocks keep the gate flag ON and the stock
        max, so the grace edit never blocks them. "Highest Level Reached: N" is only credited up to the cap."""
        from .localmods import LEVEL_GATE_FLAG
        cfg = (self.slot_data or {}).get("level_unlocks")
        flag = cfg["gate_flag"] if cfg else LEVEL_GATE_FLAG
        if not cfg:
            # Only matters when the grace edit is installed (built for an earlier Level Unlocks seed): keep the gate
            # open. Re-read each pass, since a save reload clears the flag.
            from .localmods import GRACE_BND
            if (INSTALL_DIR / "talkmod" / GRACE_BND.lstrip("/")).is_file():
                r = await self.dll(f"/flag?id={flag}")
                if r and '"value":1' not in r.replace(" ", ""):
                    await self.dll(f"/set?id={flag}&v=1")
            return
        r = await self.dll("/level")
        try:
            info = json.loads(r) if r else None
        except ValueError:
            info = None
        if not info or not info.get("ok"):
            return
        level = int(info["level"])
        if not 1 <= level <= cfg["max_level"]:
            return  # loading / no character yet
        unlocks = sum(1 for i in self.items_received if i.item == cfg["item"])
        cap = min(cfg["max_level"], 1 + unlocks)
        capped = _level_capped(self)  # co-op D2: this player's seat profile / override; always True solo
        if not capped:
            cap = cfg["max_level"]  # the unlock items still arrive; they just do nothing for this player
        gate = 1 if level < cap else 0
        r = await self.dll(f"/flag?id={flag}")  # re-read every pass: a save reload resets it
        if r and f'"value":{gate}' not in r.replace(" ", ""):
            if await self.dll(f"/set?id={flag}&v={gate}"):
                logger.info(f"Nightreign: level {level}, cap {cap}: grace level-up {'open' if gate else 'closed'}.")
        if cap != getattr(self, "native_cap_sent", None):
            r = await self.dll(f"/levelcap?set={cap}")
            if r and '"ok":true' in r:
                self.native_cap_sent = cap
                self.overlay_queue.append((f"Level cap: {cap}", "hint"))
                logger.info(f"Nightreign: level cap {cap} ({unlocks} Progressive Level Unlocks).")
            elif not getattr(self, "level_cap_warned", False):
                self.level_cap_warned = True
                logger.warning("Nightreign: this in-game client can't set the level cap (/levelcap).")
        if not capped:
            return  # D3: only players with the level cap send "Highest Level Reached" (and none is journaled)
        state = load_state(context_save(self))
        best = int(state.get("level_best", 1))
        credited = min(level, cap)  # never credit a level the slot hasn't unlocked
        if credited > best:
            state["level_best"] = best = credited
            save_state(context_save(self), state)
        due = [int(loc) for loc, (key, n) in ((self.slot_data or {}).get("count_locations") or {}).items()
               if key == "level" and n <= best and int(loc) in self.missing_locations
               and int(loc) not in self.checked_locations]
        if due:
            await self.send_msgs([{"cmd": "LocationChecks", "locations": due}])

    async def apply_locks(self, have: Set[str]) -> None:
        """Write 6000/6001 into every lockable menu row. Cheap and idempotent; re-run because param edits
        vanish when the game restarts."""
        writes = []
        start = (self.slot_data or {}).get("start_expedition", FREE_EXPEDITION)
        vanilla_free = start == FREE_EXPEDITION  # else Tricephalos is an item like the rest (experimental)
        # deep_of_night: only: every normal expedition row (Tricephalos and the Everdark rows too) stays locked; the
        # slot has no expedition items, so `have` never opens one. Deep of Night itself is flag 130 (sync_once).
        don_only = ((self.slot_data or {}).get("deep_of_night") or {}).get("mode") == "only"
        if don_only:
            vanilla_free = False
        for nl in NIGHTLORDS:
            if nl.expedition == FREE_EXPEDITION and vanilla_free:
                continue
            on = expedition_item(nl) in have
            writes.append(("NightBossMenuParam", nl.menu_row, NIGHTLORD_UNLOCK_OFF, on))
        for nf in NIGHTFARERS:
            writes.append(("HeroParam", nf.hero_row, HERO_UNLOCK_OFF, nf.name in have))
        failed = 0
        values = [(n, r, o, FLAG_ALWAYS_ON if on else FLAG_ALWAYS_OFF) for n, r, o, on in writes]
        # Everdark rows. follow_base: locked until you own the base expedition, then the vanilla rule (base
        # Nightlord defeated). separate_items: open exactly when you own that Everdark expedition item.
        separate = (self.slot_data or {}).get("everdark_unlocks") == "separate_items"
        for nl in NIGHTLORDS:
            if nl.everdark_row is None:
                continue
            if don_only:
                flag = FLAG_ALWAYS_OFF
            elif separate:
                flag = FLAG_ALWAYS_ON if everdark_item(nl) in have else FLAG_ALWAYS_OFF
            else:
                owned = (nl.expedition == FREE_EXPEDITION and vanilla_free) or expedition_item(nl) in have
                flag = nl.defeat_flag if owned else FLAG_ALWAYS_OFF
            values.append(("NightBossMenuParam", nl.everdark_row, NIGHTLORD_UNLOCK_OFF, flag))
        for name, row, off, flag in values:
            r = await self.dll(f"/paramset?name={name}&id={row}&off={off}&u32={flag}")
            if not r or '"ok":true' not in r:
                failed += 1
        if not failed:
            # The offline target menu consults a schedule before testing the row locks above.
            # Recheck on sync so a late manager or a list reset on return to the Hold can recover.
            rows = (self.slot_data or {}).get("expedition_rows")
            indices = [str(nl.everdark_row - 10) for nl in NIGHTLORDS
                       if nl.everdark_row is not None and (rows is None or nl.menu_row in rows)]
            if indices:
                schedule = await self.dll("/everdark?set=" + ",".join(indices))
                try:
                    reply = json.loads(schedule or "{}")
                except ValueError:
                    reply = {}
                ready = isinstance(reply, dict) and reply.get("ok") is True and bool(reply.get("list"))
                warned = getattr(self, "everdark_schedule_warned", False)
                if not ready and not warned:
                    logger.warning("Nightreign: offline Everdark schedule unavailable. Retrying automatically. "
                                   "If this persists in the Hold, check that the matching player DLL is installed.")
                elif ready and warned:
                    logger.info("Nightreign: offline Everdark schedule ready.")
                self.everdark_schedule_warned = not ready
        state = tuple(sorted(n for n in have if n))
        now = asyncio.get_running_loop().time()
        if failed:
            # Normal for ~10 s after launch (game data not loaded yet); only complain if it persists.
            if self.lock_fail_since is None:
                self.lock_fail_since = now
            elif now - self.lock_fail_since > 30 and not self.lock_fail_warned:
                logger.warning(f"Nightreign: menu locks still failing ({failed} writes). Is allow_write=1 in "
                               f"nr_ap_client.ini? Is the game fully loaded?")
                self.lock_fail_warned = True
            self.last_lock_state = None
            return
        self.lock_fail_since, self.lock_fail_warned = None, False
        if state != self.last_lock_state:
            logger.info("Nightreign: menu locks applied.")
            self.last_lock_state = state

    async def sync_currency(self, save_name, runtime):
        names = [ID_TO_ITEM.get(item.item, "") for item in self.items_received]
        amounts = (("murk", int(self.slot_data.get("murk_cache_amount", MURK_PER_CACHE)), names.count("Murk Cache")),
                   ("earth", int(self.slot_data.get("shifting_earth_sigils", 0)),
                    sum(name.startswith("Shifting Earth: ") for name in names)),
                   ("sigil", int(self.slot_data.get("sovereign_sigils_per_item", 1)), names.count("Sovereign Sigil")))
        owner = currency.scope(seed_id(self), self.team, self.slot)
        warnings = []
        if _coop(self) and _coop(self).store.get("resume_hold"):
            if not getattr(self, "coop_hold_warned", False):
                self.coop_hold_warned = True
                self.coop_hold_message()
            return  # copied save: nothing is paid until /coop resume or /coop fresh
        for kind, amount, total in amounts:
            if not total or (kind == "earth" and amount == 0):
                continue
            key = currency.KINDS[kind]
            legacy = load_state(save_name).get(key, 0)
            if not runtime:
                if total > legacy:
                    warnings.append("Currency delivery needs the matched in-game DLL and /launch for this seed.")
                continue
            if getattr(self, "currency_journal", None) is None:
                self.currency_journal = currency.Journal(INSTALL_DIR / "state")
            paid, warning = await currency.deliver(self.currency_journal, self.dll, owner, runtime, kind,
                                                   amount, total, legacy)
            if paid > legacy:
                current = load_state(save_name)
                current[key] = paid
                save_state(save_name, current)
                logger.info("Nightreign: confirmed %s credit through #%d (+%d each).", kind, paid, amount)
            if _coop(self) and paid:
                _coop(self).record_payout(kind, paid)  # D7: mirrored so a copied save can /coop resume
            if warning:
                warnings.append(warning)
        if warnings != getattr(self, "currency_warnings", []):
            for warning in dict.fromkeys(warnings):
                logger.warning(warning)
        self.currency_warnings = warnings

    async def verify_fresh_start(self, status=None) -> bool:
        """Admit a new seed save before importing any checks or changing character progression."""
        slot_data = self.slot_data
        save = context_save(self)
        player = json.loads(await self.dll("/player") or "null")
        if (not isinstance(player, dict) or player.get("map") in (None, "", "m255_255_255_255")
                or player.get("max_hp", 0) <= 0):
            return False
        defeats = [flag for boss in NIGHTLORDS for flag in (boss.defeat_flag, boss.everdark_flag) if flag]
        flags = await self.read_flags([SAVE_LOADED_FLAG, *defeats])
        if self.slot_data is not slot_data or context_save(self) != save:
            return False
        if not flags or flags.get(SAVE_LOADED_FLAG) != "1" or any(flags.get(f) not in ("0", "1") for f in defeats):
            return False
        cleared = tuple(f for f in defeats if flags[f] == "1")
        if cleared:
            if getattr(self, "precleared_warning", None) != cleared:
                logger.warning("Fresh seed sync paused. %s Nothing was sent (the loaded character already has "
                               "Nightlord clears: flags %s). Quit to the title from the in-game menu.",
                               VANILLA_COPY_MESSAGE, cleared)
                queue = getattr(self, "overlay_queue", None)
                if queue is not None:
                    queue.append((VANILLA_COPY_MESSAGE, "hint"))
                self.precleared_warning = cleared
            return False
        journal = load_state(save)
        template_start = bool(journal.pop("template_start", False))
        if status and status.get("flag_man") and isinstance(status.get("changes"), int):
            # Events seen before New Game can belong to the previously loaded character.
            journal["dll_session"] = status["flag_man"]
            journal["change_seq"] = status["changes"]
            if status.get("credit_session"):
                journal["dll_process_session"] = status["credit_session"]
        journal.pop("verify_new_save", None)
        save_state(save, journal)
        self.verify_new_save = False
        logger.info("Fresh seed verified: New AP character accepted (zero Nightlord clears). Starting sync.")
        queue = getattr(self, "overlay_queue", None)
        if queue is not None:
            queue.append(("New AP character accepted.", "hint"))
        self.arm_auto_template(save, template_start)
        return True

    def arm_auto_template(self, save: str, template_start: bool) -> None:
        """First seed without a template: remember this accepted character's save so sync_auto_template can copy it
        to the template once it reaches the Roundtable Hold. Never armed over an existing template."""
        if template_start or TEMPLATE.exists() or getattr(self, "nrhelper_active", False):
            return
        folder = save_dir() or legacy_save_directory(save)
        # Co-op seeds play from this seed's own NR0000.<seed tag> (launch_coop sets Seamless to it), never from
        # NR0000.co2, which can hold another seed's character. The template is the same container either way, and
        # the template copy only reads this file.
        name = f"NR0000.{coop.seed_save_tag(save)}" if _coop_seed(self) else f"{save}.sl2"
        src = folder / name if folder else None
        if not src or not src.is_file():
            if _coop_seed(self):
                logger.info(f"Nightreign: no template from this co-op character: {name} isn't in the save folder "
                            "(see the co-op save check).")
            return
        save_state(save + ".template", {"stage": "armed", "save_path": str(src)})
        self.auto_template_stage, self.template_sig = "armed", None
        logger.info("Nightreign: when this character reaches the Roundtable Hold, the client saves it as your "
                    "Archipelago template (only once; an existing template is never replaced).")

    async def sync_auto_template(self, game_closed: bool = False) -> None:
        """Copy the first accepted AP character to the template, once, from a quiet save file.
        armed: accepted, not yet seen in the Hold after the tutorial. hold: seen there, so the save on disk holds
        a tutorial-cleared character (Continue loaded it, or the tutorial ended there). An expedition before the
        copy ends it (missed): that save would carry the run's progress into every later seed.
        Only an expedition after the Hold counts (0.0.122): a New Game character can't start a real expedition
        without passing through the Hold, so any field map while still armed is the game's tutorial."""
        if getattr(self, "auto_template_stage", None) not in ("armed", "hold"):
            return  # the usual case: no file read per poll
        save = context_save(self)
        st = load_state(save + ".template")
        stage = self.auto_template_stage = st.get("stage")
        if stage not in ("armed", "hold"):
            return
        if TEMPLATE.exists():
            st["stage"] = "exists"
            save_state(save + ".template", st)
            self.auto_template_stage = st["stage"]
            logger.info(f"Nightreign: an Archipelago template already exists ({TEMPLATE}); it was not replaced.")
            return
        if game_closed:
            if stage != "hold":
                return
        else:
            try:
                player = json.loads(await self.dll("/player") or "null")
            except ValueError:
                return
            if not isinstance(player, dict):
                return
            area = player.get("map") or ""
            if area.startswith("m6") and stage == "hold":
                st["stage"] = "missed"
                save_state(save + ".template", st)
                self.auto_template_stage = st["stage"]
                logger.info(f"Nightreign: {TEMPLATE_MISSED_MESSAGE}")
                return
            if stage == "armed":
                if not (area.startswith(("m10_", "m11_")) and player.get("max_hp", 0) > 0
                        and await self.dll("/flags?ids=101,6011") == "101=1,6011=0"):
                    return
                st["stage"] = stage = "hold"
                save_state(save + ".template", st)
                self.auto_template_stage, self.template_sig = stage, None
        src = Path(st.get("save_path") or "")
        sig = save_signature(src)
        if sig is None:
            return
        if not game_closed:
            quiet = time.time() - max(s[1] for s in sig if s) / 1e9 >= TEMPLATE_QUIET_SECONDS
            if sig != getattr(self, "template_sig", None) or not quiet:
                self.template_sig = sig  # copy on a later poll if the file is still unchanged
                return
        try:
            copied = copy_template_from(src, lambda: save_signature(src) == sig)
        except FileExistsError:
            st["stage"] = "exists"
            save_state(save + ".template", st)
            self.auto_template_stage = st["stage"]
            logger.info(f"Nightreign: an Archipelago template already exists ({TEMPLATE}); it was not replaced.")
            return
        except (OSError, InterruptedError) as e:
            self.template_sig = None
            if getattr(self, "template_error", None) != str(e):
                logger.info(f"Nightreign: template copy will be retried ({e}).")
                self.template_error = str(e)
            return
        st.update(stage="done", copied=[str(p) for p in copied], at=time.strftime("%Y-%m-%d %H:%M:%S"))
        st["clean_pending"] = True
        save_state(save + ".template", st)
        self.auto_template_stage = "done"
        logger.info(f"Nightreign: {TEMPLATE_SAVED_MESSAGE} Copied {src} to {TEMPLATE}"
                    + (" (with its .bak)." if len(copied) > 1 else ".")
                    + " Your NR0000.sl2 was not touched. /maketemplate (game closed) replaces it later if you want.")
        queue = getattr(self, "overlay_queue", None)
        if queue is not None and not game_closed:
            queue.append((TEMPLATE_SAVED_MESSAGE, "hint"))
        # Option A for the template: only with the game closed (the live seed save is never edited while it runs).
        self.template_clean_pending = True
        if game_closed:
            self.clean_new_template()
        else:
            logger.info("Nightreign: the copy of your normal character is removed from the template once the game "
                        "has closed.")

    def clean_new_template(self) -> None:
        """Clear slot 0 of the template this session created, once the game has exited (once per template)."""
        self.template_clean_pending = False
        save = context_save(self)
        st = load_state(save + ".template")
        if not st.get("clean_pending"):
            return
        result = clean_copied_character(TEMPLATE, "your Archipelago template")
        if result is not None and result.status == "refused" and "running" in result.detail:
            self.template_clean_pending = True  # still closing: try again on a later poll
            return
        st.pop("clean_pending", None)
        st["template_clean"] = "off" if result is None else result.status
        save_state(save + ".template", st)

    async def sync_once(self) -> None:
        status = await self.dll("/status")
        if status is None:
            if getattr(self, "hero_builder", None):
                self.hero_builder.leave_hold()
            self.lock_fail_since, self.lock_fail_warned = None, False  # new game session = fresh grace period
            if (self.slot_data and getattr(self, "auto_template_stage", None) == "hold"
                    and not await asyncio.to_thread(game_running)):
                await self.sync_auto_template(game_closed=True)  # the game has exited: its save is complete
            elif (self.slot_data and getattr(self, "template_clean_pending", False)
                    and not await asyncio.to_thread(game_running_strict)):
                await asyncio.to_thread(self.clean_new_template)  # template copied in the Hold: clean it now
            if self.dll_ok is not False:
                logger.info(f"Nightreign: waiting for the in-game client at {DLL_URL} ...")
            self.dll_ok = False
            return
        info = json.loads(status)
        process_scope = info.get("credit_scope")
        if process_scope and self.slot_data and process_scope != currency.scope(seed_id(self), self.team, self.slot):
            if getattr(self, "wrong_process", None) != process_scope:
                logger.warning("Running game belongs to another AP slot or seed. Close it and use /launch here.")
            self.wrong_process = process_scope
            return
        self.wrong_process = None
        process = info.get("credit_session")
        if process_scope and process:
            if self.slot_data:
                self.overlay_process = process
            elif getattr(self, "overlay_process", None) != process:
                return  # An idle companion has never authenticated for this running game.
        if not self.dll_ok:
            logger.info("Nightreign: connected to the in-game client.")
            self.overlay_status = self.overlay_progress = None  # new game session: resend overlay header
            self.minimap_sent = None
            self.merchant_overlay_sent = None
            self.ability_sent = None  # and re-apply skill/ult locks (the DLL starts unlocked)
            self.hero_guard_sent = None  # and the hero guard
            self.native_cap_sent = self.don_depth_sent = None  # Level Unlocks cap / Deep of Night depth (0.0.115)
        self.dll_ok = True
        if self.slot_data and getattr(self, "verify_new_save", False) and not await self.verify_fresh_start(info):
            await self.push_overlay_queue()  # the New Game / vanilla-copy prompts must show while sync is paused
            return
        if self.slot_data:
            await self.sync_auto_template()
        await self.sync_overlay()
        await self.sync_minimap()
        if not self.slot_data:
            return
        if _coop(self):
            self.coop_gate()  # co-op seeds only: decides, before anything is sent, whether this build may play
        if getattr(self, "coop_blocked", False):
            # D6: block everything (no locks, caps, items, checks or payouts) until the build matches. Only the
            # roster keeps going, so the party sees this build and the block lifts by itself once it's fixed.
            _coop(self).heartbeat()
            if getattr(self, "coop_seat_last", "in") == "full" and not getattr(self, "coop_build_blocked", False):
                # Waiting for a seat (R6 P2): keep following the party's run (membership only, no events or
                # rewards), so a seat freed mid-expedition doesn't start a late separate run.
                await self.coop_track_run()
            await self.coop_flush()
            return

        have = self.received_names()
        await self.apply_locks(have)
        await self.sync_level_unlocks()
        await self.sync_abilities()
        builder = getattr(self, "hero_builder", None)
        if (self.slot_data.get("armory") or (builder and not getattr(self, "stock_hero_process", False)
                and "loadout" in builder.config["parts"])
                or getattr(self, "builder_kit_rows", None)):
            await self.sync_armory()  # also writes the seed's starting weapons
        else:
            await self.sync_starting_weapons()

        await self.sync_hero_guard()
        if getattr(self, "talkmod_launched", False) and await self.shop_session_check(status):
            await self.prime_talk_labels()
        await self.sync_remembrance_locks()
        await self.sync_chalices()
        await self.sync_garb_vouchers()

        # Flags only mean something once a save is loaded.
        loaded = await self.dll(f"/flags?ids={SAVE_LOADED_FLAG}")
        if loaded != f"{SAVE_LOADED_FLAG}=1":
            self.hold_facilities_ready = None
            if builder:
                builder.leave_hold()
            return
        # Only once a save is loaded: before that, PlayerGameData holds defaults (hero 1 = Wylder), which made the
        # locked-Nightfarer warning fire at the title screen (live 2026-11-22).
        await self.check_current_hero()
        await self.check_loadout_reset()
        if self.slot_data.get("armory"):
            await self.sync_armory_goods()
        await self.sync_solo_default(solo=not _coop(self))
        await self.check_data_profile()
        await self.sync_hold_facilities(process or info.get("flag_man"))
        await self.sync_favors()
        if self.slot_data.get("restore_cleared_rewards"):
            await self.sync_repeat_rewards(process_scope)
        await self.sync_native_heroes()
        await self.sync_revives()

        # Tutorial skip: a fresh save starts with 6011 "During tutorial" on and 101 "Tutorial cleared" off.
        if self.slot_data.get("skip_tutorial") and not self.tutorial_skip_done:
            tut = await self.dll("/flags?ids=6011,101")
            if tut == "6011=1,101=0":
                await self.dll("/set?id=101&v=1")
                await self.dll("/set?id=6011&v=0")
                self.tutorial_skip_done = True
                logger.info("Nightreign: tutorial marked as cleared. Quit to the title screen from the in-game "
                            "menu and choose Continue: Continue now loads your new AP character, in the Roundtable "
                            "Hold. (Experimental: if Continue puts you back in the tutorial, just play it through.)")
                if getattr(self, "overlay_queue", None) is not None:
                    self.overlay_queue.append(("Tutorial marked as cleared: quit to the title and choose Continue "
                                               "(it now loads your new AP character).", "hint"))

        # Unlocks that are plain save flags: enforced both ways, so vanilla progression (or a template save)
        # can't unlock them without the item.
        flag_items = dict(SHIFTING_EARTH_UNLOCK)
        if self.slot_data.get("great_hollow"):  # DLC Shifting Earth, only enforced when it's in this seed
            flag_items[f"Shifting Earth: {GREAT_HOLLOW[0]}"] = GREAT_HOLLOW[2]
        flag_items["Deep of Night"] = DEEP_OF_NIGHT_FLAG
        cur = await self.dll("/flags?ids=" + ",".join(str(f) for f in flag_items.values()))
        cur_vals = dict(p.split("=") for p in (cur or "").split(",") if "=" in p)
        for item, flag in flag_items.items():
            want = "1" if item in have else "0"
            if cur_vals.get(str(flag)) not in (None, "", want):
                await self.dll(f"/set?id={flag}&v={want}")
                if want == "1":
                    logger.info(f"Nightreign: unlocked {item}.")
        # A Shifting Earth left ACTIVE (conjured) in the save, e.g. from the template, still applies without its
        # item (live 2026-11-21: a stray 6070 = The Crater). Force the active flag off unless the item is owned.
        active = {f"Shifting Earth: {n}": f for n, f in SHIFTING_EARTH}
        active[f"Shifting Earth: {GREAT_HOLLOW[0]}"] = GREAT_HOLLOW[1]
        cur = await self.dll("/flags?ids=" + ",".join(str(f) for f in active.values()))
        cur_vals = dict(p.split("=") for p in (cur or "").split(",") if "=" in p)
        for item, flag in active.items():
            if item not in have and cur_vals.get(str(flag)) == "1":
                await self.dll(f"/set?id={flag}&v=0")
                logger.info(f"Nightreign: {item} was active without its item - turned off.")

        await self.sync_death_link()
        await self.sync_counters(context_save(self))
        if _coop(self):
            await self.sync_coop()  # after the counters: replayed kills land in the run they belong to
        await self.sync_layout()
        self.probe_talkmod()
        if not await self.reset_custom_flags(context_save(self)):
            return  # save not ready / a flag wouldn't clear: no shop, orb or check work until it has
        await self.sync_shop()
        await self.sync_talkmenu()
        await self.sync_orbs()
        await pickups.sync(self)
        await self.sync_scarab()

        save_name = context_save(self)
        if not getattr(self, "coop_blocked", False):  # D6: no payouts while the co-op build doesn't match (they catch up afterwards)
            await self.sync_currency(save_name, info.get("credit_session") if process_scope else None)

        # Checks.
        ids = list(self.location_flags.items())
        new_checks = []
        st_pending = load_state(save_name)
        pending = {int(x) for x in st_pending.get("pending_locs", [])} - set(self.checked_locations)
        for start in range(0, len(ids), 150):
            chunk = ids[start:start + 150]
            r = await self.dll("/flags?ids=" + ",".join(str(f) for _, f in chunk))
            if not r:
                return
            values = dict(p.split("=") for p in r.split(",") if "=" in p)
            for loc, flag in chunk:
                if values.get(str(flag)) == "1" and loc not in self.checked_locations:
                    new_checks.append(loc)
        # Journal what we saw before telling the server, and resend until acknowledged: an expedition-local flag
        # (e.g. a shop stock flag) can reset when the run ends, before a dropped connection comes back.
        new_checks = sorted(set(new_checks) | pending)
        if set(new_checks) != {int(x) for x in st_pending.get("pending_locs", [])}:
            st_pending = load_state(save_name)
            st_pending["pending_locs"] = new_checks
            save_state(save_name, st_pending)
        if new_checks:
            await self.send_msgs([{"cmd": "LocationChecks", "locations": new_checks}])

        # Goal (a Deep of Night goal is judged in sync_stats instead).
        if (not self.goal_sent and not getattr(self, "coop_blocked", False)
                and not (self.slot_data.get("deep_of_night") or {}).get("goal")):
            goal = int(self.slot_data.get("goal", 2))
            if goal == 4:  # boss_count: any N of the slot's boss defeat flags
                goal_flags = self.slot_data.get("boss_flags", [])
                need = int(self.slot_data.get("goal_boss_count", len(goal_flags)))
            else:
                goal_flags = GOAL_FLAGS.get(goal, [])
                need = len(goal_flags)
            r = await self.dll("/flags?ids=" + ",".join(map(str, goal_flags))) if goal_flags else None
            if r and sum(1 for p in r.split(",") if p.endswith("=1")) >= need > 0:
                await self.send_msgs([{"cmd": "StatusUpdate", "status": ClientStatus.CLIENT_GOAL}])
                self.goal_sent = True
                logger.info("Nightreign: goal complete!")


async def game_loop(ctx: NightreignContext) -> None:
    watcher = asyncio.create_task(ctx.watch_deep_night(), name="deep night watch")
    try:
        while not ctx.exit_event.is_set():
            try:
                await ctx.sync_once()
            except Exception as e:  # keep the loop alive; report and retry
                logger.exception(f"Nightreign sync error: {e}")
            await asyncio.sleep(2)
    finally:
        watcher.cancel()


def launch(*args: str) -> None:
    async def main(parsed) -> None:
        ctx = NightreignContext(parsed.connect, parsed.password)
        if getattr(parsed, "name", None):
            ctx.auth = parsed.name
        ctx.server_task = asyncio.create_task(server_loop(ctx), name="server loop")
        if gui_enabled and not getattr(parsed, "nogui", False):
            ctx.run_gui()
        ctx.run_cli()
        loop_task = asyncio.create_task(game_loop(ctx), name="game loop")
        await ctx.exit_event.wait()
        loop_task.cancel()
        await ctx.shutdown()

    parser = get_base_parser(description="Nightreign Archipelago client")
    parser.add_argument("url", nargs="?", help="archipelago://name:password@host:port")
    parser.add_argument("--name", default=None, help="Slot name to connect as.")
    parsed = handle_url_arg(parser.parse_args(args), parser=parser)
    Utils.init_logging("NightreignClient", exception_logger="Client")
    import colorama
    colorama.just_fix_windows_console()
    asyncio.run(main(parsed))
    colorama.deinit()
