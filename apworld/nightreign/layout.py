"""Live map-layout detection and POI lists (pure logic; no Archipelago or game imports).

How it works (see DESIGN-NOTES.md, "Map patterns"):
- At expedition start the game turns ON a few event flags for the rolled layout (pattern), e.g. run1:
  7535 (Gladius night), 7600, 8010 (buried-treasure group). Exact match of the ON set against each pattern's
  signature (LotResultMapPatternFlag) leaves 1-4 candidates (14 at worst over all 520).
- Field-boss encounter flags turn ON at a kill and reset each expedition, so every boss killed this run must be
  on a tile of the true layout: that narrows the candidates further.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Set, Tuple

from .encounter_selections import BOSS_BY_FLAG, SELECTED
from .game_data import NIGHTLORDS
from .map_data import FLAG_TILE, NIGHT_BY_PATTERN, PATTERNS, SIGNATURE_FLAGS, SLOTS, TILE_BOSSES
from .minimap_data import EARTH_LANDMARKS, MAP_SLOT_POSITIONS, MAP_TILE_TYPES
from .shifted_data import PATTERN_EARTH
from . import hollow
from .tier_data import CASTLE_BASEMENT_SLOTS, CASTLE_ROOF_SLOTS

NIGHT_TILES = {b for v in NIGHT_BY_PATTERN.values() for b in v if b > 0}
LEVELS = ["off", "presence", "category", "check", "full"]


def poi_type(tile: int) -> str:
    """Readable POI type for a small-base tile id (family labels; cf. soulsmodding's NR map-name list)."""
    fam, sub = tile // 100, tile % 100
    if tile in (4650, 4660, 4670, 4680):
        return "Evergaol"
    if tile == 4940:
        return "Scale-Bearing Merchant"
    if tile in (4941, 4942, 4943):
        return "Castle"
    if tile in (4552, 4553, 4555, 4678):
        return "Event"
    simple = {30: "Fort", 32: "Main Encampment", 34: "Ruins", 38: "Great Church", 40: "Sorcerer's Rise",
              41: "Church", 43: "Small Camp", 44: "Small Camp", 47: "Night Boss", 48: "Night Boss",
              50: "DLC POI", 51: "DLC POI", 52: "DLC Night Boss", 53: "DLC POI"}
    if fam == 37 and sub == 90:
        return "Township"
    if fam == 45:
        return "Field Boss" if sub >= 50 else "Small Camp"
    if fam == 46:
        if sub <= 6:
            return "Night Horde"
        return "Basement Boss" if sub >= 81 else "Field Boss"
    if fam == 49:
        return "Night Boss"
    return simple.get(fam, "POI")


def tile_kind(tile: int) -> str:
    if is_flask_church(tile):
        return "church"
    if tile in NIGHT_TILES:
        return "night boss"
    names = TILE_BOSSES.get(tile, ())
    if names and all(n.startswith("Evergaol: ") for n in names):
        return "Evergaol"
    return "boss" if names else "poi"

NIGHTLORD_BY_ROW = {nl.menu_row: nl for nl in NIGHTLORDS}
PATTERN_TILES = {p: {t for _, t in v[3]} for p, v in PATTERNS.items()}
LAYOUT_TILES = set().union(*PATTERN_TILES.values())
FIELD_TILES = LAYOUT_TILES - NIGHT_TILES
TILE_FLAGS: Dict[int, List[int]] = {}
for _f, _t in FLAG_TILE.items():
    TILE_FLAGS.setdefault(_t, []).append(_f)


def pattern_label(p: int) -> str:
    tb, pset = PATTERNS[p][0], PATTERNS[p][1]
    nl = NIGHTLORD_BY_ROW.get(tb)
    name = f"{nl.expedition} ({nl.boss})" if nl else f"target {tb}"
    variant = pset % 10  # 0 = normal; 1-5 = Shifting Earth variants (sets X1..X5)
    return name + ("" if variant == 0 else f", Shifting Earth set {variant}")


def detect(on_flags: Set[int], field_on: Iterable[int], night_kills=(), *, include_supersets=False) -> Tuple[List[int], str]:
    """Return (candidate pattern ids, how) for the current expedition; ([], "") when not in an expedition."""
    on_sig = {f for f in SIGNATURE_FLAGS if f in on_flags}
    if not on_sig:
        return [], ""
    exact = [p for p, v in PATTERNS.items() if set(v[2]) == on_sig]
    how = "exact"
    if not exact or include_supersets:  # other signature flags can still be arriving
        how = "exact" if exact else "partial"
        exact = [p for p, v in PATTERNS.items() if on_sig <= set(v[2])]
    killed_tiles = {FLAG_TILE[f] for f in field_on if f in FLAG_TILE and FLAG_TILE[f] in FIELD_TILES}
    narrowed = [p for p in exact if killed_tiles <= PATTERN_TILES[p]]
    if narrowed and len(narrowed) < len(exact):
        how += f"+kills({len(killed_tiles)})"
    elif killed_tiles and not narrowed:
        how += ", kills don't match any candidate"
    candidates = narrowed or exact
    for day, tile in night_kills:
        # Keep both the primary and extra arena listed for this day in the catalog.
        matches = [p for p in candidates if tile in NIGHT_BY_PATTERN[p][day::2]]
        if matches and len(matches) < len(candidates):
            candidates = matches
            how += f"+night{day + 1}"
        elif not matches:
            how += ", night kill doesn't match any candidate"
    return sorted(candidates), how


def candidates_for_native(candidates, player, pinned_seed=0):
    """A transition, mismatched pin, or unrecognized native pattern cannot override current map evidence."""
    pattern = player.get("layout_pattern")
    seed = player.get("layout_seed")
    if (type(pattern) is int and pattern in candidates and type(seed) is int and 0 < seed <= 0xffffffff
            and (not pinned_seed or seed == pinned_seed)):
        return [pattern]
    return candidates


def candidates_for_target(candidates, stats):
    """Resolve display-only ambiguity when the current session confirms the rolled Nightlord."""
    target = stats.get("target")
    if type(target) is not int or not 0 <= target <= 9 or stats.get("session_target") != target:
        return candidates
    return [p for p in candidates if PATTERNS[p][0] == target] or candidates


def night_pairs(cands: Iterable[int]) -> list:
    pairs = []
    for p in cands:
        arenas = NIGHT_BY_PATTERN[p]
        pair = []
        for day in range(2):
            names = [", ".join(TILE_BOSSES.get(t, (f"m{t // 100}_{t % 100:02d}",)))
                     for t in dict.fromkeys(arenas[day::2]) if t > 0]
            pair.append(" or ".join(names) or "unknown")
        if pair not in pairs:
            pairs.append(pair)
    return pairs


def pois(p: int) -> List[dict]:
    """POIs of pattern p: slot, world x/z, tile, boss names and their encounter flags."""
    out = []
    for slot, tile in PATTERNS[p][3]:
        x, z = SLOTS.get(slot, (0.0, 0.0))
        out.append({"slot": slot, "x": x, "z": z, "tile": tile, "type": poi_type(tile),
                    "map": f"m{tile // 100:02d}_{tile % 100:02d}",
                    "bosses": list(TILE_BOSSES.get(tile, ())), "flags": TILE_FLAGS.get(tile, [])})
    return out


def bounds() -> Tuple[float, float, float, float]:
    xs = [v[0] for v in SLOTS.values()]
    zs = [v[1] for v in SLOTS.values()]
    return min(xs), max(xs), min(zs), max(zs)


def build_state(cands: List[int], how: str, field_on: Set[int], flag_checks: Dict[int, List[int]],
                checked: Set[int], loc_names: Dict[int, str],
                kill_pos: Optional[Dict[int, Tuple[float, float]]] = None,
                church_locs: Optional[Dict[int, Tuple[float, float]]] = None,
                church_visited: Optional[List[Tuple[float, float]]] = None) -> dict:
    """JSON-able state for the map page. flag_checks: encounter flag -> AP location ids that flag completes.
    kill_pos: encounter flag -> player world (x, z) at the kill. Encounter flags belong to the tile, so when a
    layout uses the same tile in several slots, the kill is shown only at the slot nearest to that position."""
    kill_pos = kill_pos or {}
    state = {"in_expedition": bool(cands), "how": how, "candidates": cands, "pattern": None, "label": "",
             "pois": [], "bounds": bounds()}
    if not cands:
        return state

    def near(a, b, r: float) -> bool:
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 <= r * r

    church_visited = church_visited or []
    terrains = {PATTERN_EARTH.get(c, 7600) for c in cands}
    p = cands[0]
    if len(cands) > 1 and church_visited:
        # The map needs one representative while the expedition is still ambiguous.
        # Prefer a layout that can display the flask pickups the player witnessed.
        def church_matches(candidate):
            sites = [map_position(slot, SLOTS[slot], {PATTERN_EARTH.get(candidate, 7600)}) for slot, tile in PATTERNS[candidate][3]
                     if slot in SLOTS and MAP_TILE_TYPES.get(tile) == "Church"]
            return sum(any(near(visit, site, 90.0) for site in sites) for visit in church_visited)

        p = max(cands, key=church_matches)
    state["pattern"] = p if len(cands) == 1 else None
    state["label"] = " / ".join(dict.fromkeys(pattern_label(c) for c in cands))
    state["night_pairs"] = night_pairs(cands)
    state["night"] = state["night_pairs"][0] if len(state["night_pairs"]) == 1 else ["", ""]
    others_agree = all(PATTERNS[c][3] == PATTERNS[p][3] for c in cands)
    state["ambiguous"] = len(cands) > 1 and not others_agree
    all_pois = pois(p)
    slots_of_flag: Dict[int, List[dict]] = {}
    for poi in all_pois:
        slot = poi["slot"]
        selected = {SELECTED.get(c, {}).get(slot) for c in cands}
        if selected and selected <= set(poi["flags"]):
            poi["flags"] = sorted(selected)
            poi["bosses"] = sorted({BOSS_BY_FLAG[f] for f in selected})
        for flag in poi["flags"]:
            slots_of_flag.setdefault(flag, []).append(poi)

    def killed_here(poi: dict) -> bool:
        for f in poi["flags"]:
            if f not in field_on:
                continue
            same = slots_of_flag[f]
            if len(same) == 1:
                return True
            if f not in kill_pos:
                continue  # A shared flag alone cannot identify which site was cleared.
            kx, kz = kill_pos[f]
            nearest = min(same, key=lambda q: (q["x"] - kx) ** 2 + (q["z"] - kz) ** 2)
            if nearest is poi:
                return True
        return False

    church_locs = church_locs or {}

    for poi in all_pois:
        open_checks, done_checks = [], []
        certain = all((poi["slot"], poi["tile"]) in PATTERNS[c][3] for c in cands)
        outcomes = [set(flag_checks.get(f, ())) for f in poi["flags"]]
        guaranteed = set.intersection(*outcomes) if certain and outcomes else set()
        possible_checks = []
        for loc in sorted(set().union(*outcomes)):
            if loc in checked:
                done_checks.append(loc_names.get(loc, str(loc)))
            else:
                bucket = open_checks if loc in guaranteed else possible_checks
                bucket.append(loc_names.get(loc, str(loc)))
        poi["all_named_done"] = bool(certain and outcomes and all(locs and locs <= checked for locs in outcomes))
        poi["shared_sites"] = len({site["slot"] for f in poi["flags"] for site in slots_of_flag[f]})
        poi["possible_checks"] = possible_checks
        poi["killed"] = killed_here(poi)
        poi["kind"] = tile_kind(poi["tile"])
        if is_flask_church(poi["tile"]):
            if not poi["bosses"]:
                poi["bosses"] = ["Church (flask)"]
            here = map_position(poi["slot"], (poi["x"], poi["z"]), terrains)
            for loc, pos in church_locs.items():
                if near(pos, here, 5.0):
                    (done_checks if loc in checked else open_checks).append(loc_names.get(loc, str(loc)))
                    if certain and loc in checked:
                        poi["all_named_done"] = True
            poi["killed"] = any(near(v, here, 90.0) for v in church_visited)
        if not certain:
            poi["possible_checks"].extend(open_checks)
            open_checks = []
        poi["open_checks"] = sorted(set(open_checks))
        poi["done_checks"] = sorted(set(done_checks) - set(open_checks))
        poi["certain"] = certain
        state["pois"].append(poi)
    return state


def marker_status(poi: dict) -> str:
    if poi.get("open_checks"):
        return "c"
    if poi.get("possible_checks") and not poi.get("killed"):
        return "u"
    if poi.get("killed") or poi.get("milestones_complete") or (poi.get("done_checks") and poi.get("all_named_done", True)):
        return "d"
    return "b" if poi.get("bosses") else "p"


def castle_direction(slot, candidates):
    """A compass bearing relative to the castle, when all viable layouts agree."""
    if not candidates or slot in (*CASTLE_BASEMENT_SLOTS, *CASTLE_ROOF_SLOTS) or slot not in SLOTS:
        return ""
    directions = set()
    for c in candidates:
        anchor = next((s for s, _ in PATTERNS[c][3] if s in CASTLE_ROOF_SLOTS and s in SLOTS), None)
        if anchor is None:
            return ""
        terrain = {PATTERN_EARTH.get(c, 7600)}
        x, z = map_position(slot, SLOTS[slot], terrain)
        cx, cz = map_position(anchor, SLOTS[anchor], terrain)
        dx, dz = x - cx, z - cz
        if dx * dx + dz * dz < 50 * 50:
            return ""
        # Compass sectors are 45 degrees wide (tan(22.5 degrees) ~= 0.4142).
        ns = ("north" if dz > 0 else "south") if abs(dz) > 0.4142 * abs(dx) else ""
        ew = ("east" if dx > 0 else "west") if abs(dx) > 0.4142 * abs(dz) else ""
        directions.add(ns + ew)
    return directions.pop() + " of the castle" if len(directions) == 1 else ""


def site_name(kind, bosses, direction=""):
    names = [name for name in bosses if name != kind]
    if direction:
        kind += " " + direction
    if len(names) > 1:
        return f"{kind} (possible encounters: {', '.join(names)})"
    return f"{kind} — {names[0]}" if names else kind


def assignment_kind(spot, candidates):
    if spot.get("kind") == "night":
        return "night boss"
    if spot.get("kind") == "encounter":
        return "boss encounter"
    slot, tile = spot.get("slot"), spot.get("tile")
    if not candidates or not all((slot, tile) in PATTERNS[c][3] for c in candidates):
        return "Unconfirmed location"
    kind = MAP_TILE_TYPES.get(tile) or poi_type(tile)
    if slot in CASTLE_ROOF_SLOTS:
        kind = "Castle rooftop"
    elif slot in CASTLE_BASEMENT_SLOTS:
        kind = "Castle basement"
    return kind


def assignment_site(spot, candidates):
    """Describe the physical encounter only if this binding has a known site in this run."""
    slot, tile = spot.get("slot"), spot.get("tile")
    kind = assignment_kind(spot, candidates)
    if kind == "Unconfirmed location":
        return kind
    rolls = [SELECTED.get(c, {}).get(slot) for c in candidates]
    names = (sorted({BOSS_BY_FLAG[f] for f in rolls}) if all(f in BOSS_BY_FLAG for f in rolls)
             else TILE_BOSSES.get(tile, ()))
    return site_name(kind, names, castle_direction(slot, candidates))


def marker_hover(poi, level):
    """Build a short label after candidate agreement, reveal and map-info redaction."""
    status = {"c": "Open check", "u": "Possible check", "d": "Done"}.get(poi["status"], "")
    if level == "presence":
        return status or "Map marker"
    kind = poi.get("type", "Map marker")
    name = site_name(kind, poi.get("bosses", []), poi.get("direction", "")) if level in ("check", "full") else kind
    return "\n".join(part for part in (name, status) if part)


def hint_site(state, label):
    """Resolve a requested AP hint against the same visible evidence as the map."""
    if not state.get("in_expedition") or state.get("level") not in ("check", "full"):
        return ""
    for assignment in state.get("pool", ()):
        if assignment["label"] == label:
            return assignment["where"]
    confirmed, possible = [], []
    for poi in state.get("pois", ()):
        name = site_name(poi["type"], poi["bosses"], poi.get("direction", ""))
        if label in poi["open_checks"] or label in poi["done_checks"]:
            confirmed.append(name)
        elif label in poi.get("possible_checks", ()):
            possible.append(name)
    if confirmed:
        return " / ".join(dict.fromkeys(confirmed))
    if possible:
        return "Possible location: " + " / ".join(dict.fromkeys(possible))
    return ""


def is_flask_church(tile):
    return MAP_TILE_TYPES.get(tile) == "Church"


def map_position(slot, fallback, terrains):
    pos = MAP_SLOT_POSITIONS.get(slot)
    if pos and (pos[0] == 0 or terrains == {7600 + pos[0] // 10}):
        return pos[1], pos[2]
    return fallback


def apply_native_map_points(state: dict, on: Set[int]) -> None:
    """Finish display coordinates and categories after all gameplay joins using the attach positions."""
    candidates = state.get("candidates") or []
    if not candidates:
        return
    terrains = {PATTERN_EARTH.get(c, 7600) for c in candidates}
    for poi in state["pois"]:
        poi["x"], poi["z"] = map_position(poi["slot"], (poi["x"], poi["z"]), terrains)
        native_type = MAP_TILE_TYPES.get(poi["tile"])
        if native_type and poi["type"] not in ("Church (no flask)", "Formidable Field Boss", "Possible formidable field boss"):
            poi["type"] = native_type
            if native_type == "Site of Grace" and poi["bosses"] == ["Church (flask)"]:
                poi["bosses"] = []
        if poi["slot"] in CASTLE_ROOF_SLOTS and poi["type"] == "Formidable Field Boss":
            poi["type"] = "Castle rooftop boss"
        elif poi["slot"] in CASTLE_BASEMENT_SLOTS and poi.get("tier") == "B":
            poi["type"] = "Castle basement boss"
        elif poi["type"] == "Township":
            poi["type"] = "Wandering merchant (township)"

    if len(terrains) == 1:
        terrain, = terrains
        for ident, kind, x, z, hide_flag in EARTH_LANDMARKS.get(terrain, ()):
            if hide_flag and hide_flag in on:
                continue
            state["pois"].append({"slot": -ident, "type": kind, "x": x, "z": z, "fixed": True,
                                  "tile": 0, "map": "", "tier": "N", "certain": True, "killed": False,
                                  "flags": [], "bosses": [], "open_checks": [], "done_checks": []})
        if terrain == 7604:
            hollow.add_elevations(state)
    if state["pois"]:
        x0, x1, z0, z1 = state["bounds"]
        xs = [p["x"] for p in state["pois"]]
        zs = [p["z"] for p in state["pois"]]
        state["bounds"] = (min(x0, min(xs)), max(x1, max(xs)), min(z0, min(zs)), max(z1, max(zs)))


def redact(state: dict, level: str, *, labels_are_plain=False, hollow_band=None) -> dict:
    """Trim the map state to the player's chosen information level (see the map_info_level option)."""
    candidates = state.get("candidates", [])
    if state.get("ambiguous") and len(candidates) > 1:
        layouts = [dict(PATTERNS[c][3]) for c in candidates]
        display = []
        for poi in state["pois"]:
            if (poi.get("certain") or poi.get("fixed")
                    or (poi.get("killed") and poi["type"] == "Church")):
                display.append(poi)
                continue
            tiles = [slots.get(poi["slot"]) for slots in layouts]
            if None in tiles:
                continue  # This location might be empty.
            types = {MAP_TILE_TYPES.get(t) or poi_type(t) for t in tiles}
            if len(types) == 1:
                # A representative layout can know its boss while the other layout rolls a different one.
                display.append(dict(poi, type=next(iter(types)), tile=0, map="", bosses=[], flags=[],
                                    open_checks=[], done_checks=[], killed=False, shared_sites=0,
                                    possible_checks=[]))
            else:
                display.append(dict(poi, type="Unconfirmed location", kind="other", tile=0, map="", bosses=[],
                                    flags=[], open_checks=[], done_checks=[], possible_checks=[], killed=False))
        state = {**state, "pois": display}
    lv = LEVELS.index(level) if level in LEVELS else 4
    if lv and state.get("earth") == "Great Hollow":
        state = hollow.display_markers(state, hollow_band)
    if lv >= 3 and candidates:
        state = {**state, "pois": [dict(p, direction=castle_direction(p["slot"], candidates))
                                   if p.get("bosses") else p for p in state["pois"]]}
    def check_name(text):
        return text if labels_are_plain else strip_item(text)

    if lv >= 4 or not state.get("in_expedition"):
        markers = [dict(p, status=marker_status(p)) for p in state.get("pois", [])]
        for poi in markers:
            poi["hover"] = marker_hover(poi, LEVELS[lv])
        return {**state, "level": LEVELS[lv], "pois": markers}
    out = {k: v for k, v in state.items() if k != "pois"}
    out["level"] = LEVELS[lv]
    if lv < 3:
        out["night_pairs"] = []
    if "pool" in state:  # this run's expedition checks
        if lv == 0:
            out["pool"] = []
        elif lv == 1:
            out["pool"] = [{"label": "an expedition check", "where": "somewhere on this map", "done": p["done"]}
                           for p in state["pool"]]
        elif lv == 2:
            out["pool"] = [{"label": "an expedition check", "where": p.get("category", "marked location"),
                            "done": p["done"]} for p in state["pool"]]
        else:
            out["pool"] = [{**p, "label": check_name(p["label"])} for p in state["pool"]]
    if lv == 0:
        out["pois"] = []
        out["night"] = ["", ""]
        return out
    if lv < 3:
        out["night"] = ["", ""]
    pois = []
    for poi in state["pois"]:
        q = dict(poi)
        has = bool(poi["open_checks"])
        if lv < 3:
            q.pop("shared_sites", None)
            q["map"] = ""
        possible = poi.get("possible_checks", [])
        q["possible_checks"] = ([check_name(c) for c in possible] if lv == 3
                                else ["possible check"] if possible else [])
        if lv == 3:   # exact checks, no items
            q["open_checks"] = [check_name(c) for c in poi["open_checks"]]
            q["done_checks"] = [check_name(c) for c in poi["done_checks"]]
        elif lv == 2:  # what kind of spot holds a check
            q["bosses"] = [poi["type"]] if has else []
            q["open_checks"] = [f"a check at this {poi['type']}"] if has else []
            q["done_checks"] = ["collected"] if poi["done_checks"] else []
        else:          # presence only
            q["type"] = "Map marker"
            q["bosses"] = ["?"] if has else []
            q["open_checks"] = ["something here"] if has else []
            q["done_checks"] = ["collected"] if poi["done_checks"] else []
            q["map"] = ""
        q["status"] = marker_status(q)
        q["hover"] = marker_hover(q, LEVELS[lv])
        pois.append(q)
    out["pois"] = pois
    return out


def strip_item(check: str) -> str:
    """'Defeat a Fire Monk: Master Ball (Bob)' -> 'Defeat a Fire Monk'; 'Church Flask: North: X (you)' -> ..."""
    if check.endswith(")") and ": " in check:
        head, _, tail = check.rpartition(": ")
        if "(" in tail:
            return head
    return check


def text_summary(state: dict) -> str:
    if not state.get("in_expedition"):
        return "Not in an expedition (no layout flags set)."
    title = f"pattern {state['pattern']}" if state["pattern"] is not None else "unresolved pattern"
    lines = [f"Layout: {title}: {state['label']} "
             f"(candidates {state['candidates']}, {state['how']})"]
    lines.extend(f"  Night 1: {first} / Night 2: {second}" for first, second in state.get("night_pairs", []))
    for poi in sorted(state["pois"], key=lambda q: (not q["open_checks"], not q["bosses"], q["map"])):
        if not poi["bosses"]:
            continue
        mark = {"c": "CHECK  ", "u": "MAYBE  ", "d": "DONE   "}.get(marker_status(poi), "       ")
        unsure = "" if poi["certain"] else " (maybe)"
        lines.append(f"  {mark}{poi['map']}{unsure}: {', '.join(poi['bosses'])}"
                     + (f"  -> {', '.join(poi['open_checks'])}" if poi["open_checks"] else ""))
    return "\n".join(lines)
