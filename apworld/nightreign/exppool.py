"""Nightlord-locked expedition checks ("expedition pool"). Pure logic, no Archipelago or game imports.

Each included expedition owns N abstract locations ("Sentient Pest Expedition: Check 03"). When a run of that
expedition starts and its layout is known, the client binds up to `per_run` still-open checks of that expedition to
random eligible spots on THIS run's map (seeded, so a restart of the client reproduces the same binding). A bound
check completes when its spot is done during the same run; when the run ends, open bindings are dropped and the next
run of that Nightlord re-rolls them onto its own map.

Spot kinds:
  tile   - a boss / Evergaol POI slot: done when one of the tile's encounter flags turns on (and, when the layout uses
           that tile twice, the kill happened nearest this slot)
  church - a small church: done when a flask charge is taken within CHURCH_RADIUS of it
  night  - the Day 1 / Day 2 night boss: done when 7502 / 7507 turns on
"""
from __future__ import annotations

import math
import random
import zlib
from itertools import groupby
from pathlib import Path
import json
from typing import Dict, Iterable, List, Optional, Set, Tuple

from . import layout
from .map_data import DLC_TILES, FLAG_TILE, NIGHT_BY_PATTERN, PATTERNS, SLOTS, TILE_BOSSES
from .layout import TILE_FLAGS, poi_type
from .tier_data import TIER
from .shifted_data import SHIFTED_POIS

NIGHT_FLAGS = (7502, 7507)  # Day 1 / Day 2 night boss defeated
CHURCH_RADIUS = 90.0
KINDS_ALL = ("field", "evergaol", "church", "night")
DAY_STARTS = {7500, 7505, 7510}
DEPLOY = 9012
FLASK_BITS = (9041, 9042, 9043, 9044)
FLASK_REQUEST = 9040
NIGHT_REWARD_WINDOW_MS = 20000
TRACKED = set(FLAG_TILE) | set(layout.SIGNATURE_FLAGS) | set(NIGHT_FLAGS) | DAY_STARTS | {DEPLOY} | set(FLASK_BITS)
TRACKED.add(FLASK_REQUEST)
# Common event 1312 records the targeted Nightlord at game over or victory, including both DLC lords.
RESULT_ROWS = {9090 + n: n for n in range(10)}
TRACKED.update({7512, 7516}, RESULT_ROWS)
REVEAL_FLAG = 7517  # Day 2: the game reveals the formidable (red) field bosses (Astra: common event 1104)
TRACKED.add(REVEAL_FLAG)
# Per-spot map reveal (live 2026-11-23: at the Day-2 reveal 73753 / 73761 / 73762 turned on = 73000 + this layout's
# formidable slots 753 / 761 / 762). Expected to also be what the game sets when you find a red boss up close.
SLOT_REVEAL_BASE = 73000
SLOT_REVEAL_SLOTS = tuple(range(750, 764))
TRACKED.update(SLOT_REVEAL_BASE + s for s in SLOT_REVEAL_SLOTS)
# Shifting Earth fixed bosses / set pieces (shifted_data): their reveal, kill and acquisition flags
TRACKED.update(f for _pois in SHIFTED_POIS.values() for e in _pois for f in (e[5], *e[6]) if f)
TRACKED.update(row[4] for rows in layout.EARTH_LANDMARKS.values() for row in rows if row[4])
TIER_MODES = ("any", "prefer_hard", "hard_only")


def spot_tier(pattern: int, slot: int) -> str:
    """H formidable (incl. castle rooftop), B castle basement, N ordinary / unresolved."""
    return TIER.get(pattern, {}).get(slot, "N")


def is_hard(spot: dict, basement_hard: bool = True) -> bool:
    t = spot.get("tier", "N")
    return t == "H" or (basement_hard and t == "B")


def eligible_spots(pattern: int, kinds: Iterable[str] = KINDS_ALL, certain_tiles: Optional[Set[int]] = None) -> List[dict]:
    """Spots on this layout that can hold a check. certain_tiles: when the layout is still ambiguous, only tiles every
    candidate has (None = all)."""
    kinds = set(kinds)
    spots: List[dict] = []
    for slot, tile in PATTERNS[pattern][3]:
        if certain_tiles is not None and tile not in certain_tiles:
            continue
        x, z = SLOTS.get(slot, (0.0, 0.0))
        ptype = poi_type(tile)
        if layout.is_flask_church(tile):
            if "church" in kinds:
                if layout.PATTERN_EARTH.get(pattern) == 7604:
                    x, z = layout.map_position(slot, (x, z), {7604})
                spots.append({"kind": "church", "slot": slot, "tile": tile, "x": x, "z": z, "label": "Church"})
            continue
        if not TILE_FLAGS.get(tile) or not TILE_BOSSES.get(tile):
            continue
        kind = "evergaol" if ptype == "Evergaol" else "field" if ptype in ("Field Boss", "Basement Boss", "Fort",
                                                                           "Main Encampment", "Ruins", "Great Church",
                                                                           "Castle", "Small Camp") else None
        # Named DLC camps and field bosses have their own tile families. m53_00 is an incursion.
        if tile in DLC_TILES and tile // 100 in (50, 53) and tile != 5300 and tile not in layout.NIGHT_TILES:
            kind = "field"
        if kind and kind in kinds:
            names = TILE_BOSSES[tile]
            label = names[0] if len(names) == 1 else f"{ptype} ({' / '.join(names[:2])}{'…' if len(names) > 2 else ''})"
            tier = spot_tier(pattern, slot)
            if tier == "H":
                label = f"formidable {label}"
            elif tier == "B":
                label = f"castle basement {label}"
            spots.append({"kind": "tile", "sub": kind, "slot": slot, "tile": tile, "x": x, "z": z, "label": label,
                          "tier": tier})
    if "night" in kinds:
        day = NIGHT_BY_PATTERN.get(pattern, (-1, -1, -1, -1))
        for i, t in enumerate(day[:2]):
            if t > 0:
                spots.append({"kind": "night", "flag": NIGHT_FLAGS[i], "tile": t,
                              "label": f"Day {i + 1} night boss ({', '.join(TILE_BOSSES.get(t, ('?',)))})"})
    return spots


def run_seed(seed_name: str, slot: int, expedition: str, run_index: int) -> int:
    return zlib.crc32(f"{seed_name}|{slot}|{expedition}|{run_index}".encode())


def bind(open_locs: List[int], spots: List[dict], per_run: int, seed: int, tier_mode: str = "any",
         prog: Iterable[int] = (), basement_hard: bool = True, permits=()) -> Dict[int, dict]:
    """Bind the lowest-numbered open checks (up to per_run) to distinct random spots.

    tier_mode (expedition_check_difficulty): any = random spots; prefer_hard = formidable / castle spots first, then
    the rest; hard_only = only formidable / castle spots (fewer checks this run if the map has fewer).
    prog (progression_on_hard_bosses): checks holding progression take the hard spots first, in any mode."""
    rng = random.Random(seed)
    permits = set(permits)
    locs = sorted(open_locs, key=lambda loc: (loc not in permits, loc))
    if tier_mode == "any" and not prog:  # unchanged draw: same bindings as before for existing seeds
        chosen = rng.sample(spots, min(per_run, len(spots), len(open_locs)))
        return {loc: spot for loc, spot in zip(locs, chosen)}
    hard = [s for s in spots if is_hard(s, basement_hard)]
    easy = [s for s in spots if not is_hard(s, basement_hard)]
    rng.shuffle(hard)
    rng.shuffle(easy)
    prog = set(prog)
    if tier_mode == "hard_only":
        order, pool = hard, hard
    elif tier_mode == "prefer_hard":
        order, pool = hard + easy, hard + easy
    else:
        order, pool = hard + easy, easy + hard
    n = min(per_run, len(order), len(locs))
    take = sorted(locs, key=lambda l: (l not in permits, l not in prog, l))[:n]
    out: Dict[int, dict] = {}
    free = list(pool)
    for loc in sorted(take, key=lambda l: (l not in prog, l)):
        want = order if loc in prog else pool
        spot = next(s for s in want if s in free)
        free.remove(spot)
        out[loc] = spot
    return out


def consensus_hard_tiles(patterns: Iterable[int], kinds: Iterable[str], basement_hard: bool = True) -> Set[int]:
    """Tiles that sit on a hard slot in EVERY candidate layout and on no ordinary slot in any (Astra's review: a tile
    missing from one candidate can't be promised)."""
    common: Optional[Set[int]] = None
    soft: Set[int] = set()
    for c in patterns:
        hard_c: Set[int] = set()
        for s in eligible_spots(c, kinds):
            if s["kind"] == "tile":
                (hard_c if is_hard(s, basement_hard) else soft).add(s["tile"])
        common = hard_c if common is None else common & hard_c
    return (common or set()) - soft


def spot_done(spot: dict, pattern: int, field_on: Set[int], kill_pos: Dict[int, Tuple[float, float]],
              church_visited: List[Tuple[float, float]], flags_on: Set[int]) -> bool:
    kind = spot["kind"]
    if kind == "night":
        return spot["flag"] in flags_on
    if kind == "church":
        return any((cx - spot["x"]) ** 2 + (cz - spot["z"]) ** 2 <= CHURCH_RADIUS ** 2 for cx, cz in church_visited)
    from .physical_encounter_data import SITES as PHYSICAL_SITES
    if spot.get("slot") in PHYSICAL_SITES.get(pattern, {}) and PHYSICAL_SITES[pattern][spot["slot"]][0] == spot["tile"]:
        return False  # Physical assignments are queued by the native-keyed encounter observer.
    # tile: any of the tile's encounter flags on; if the layout uses this tile in several slots and we know where
    # the kill happened, it must be nearest to this slot
    same = [(s, SLOTS.get(s, (0.0, 0.0))) for s, t in PATTERNS[pattern][3] if t == spot["tile"]]
    for f in TILE_FLAGS.get(spot["tile"], []):
        if f not in field_on:
            continue
        if len(same) == 1:
            return True
        if f not in kill_pos:
            continue
        kx, kz = kill_pos[f]
        nearest = min(same, key=lambda sv: (sv[1][0] - kx) ** 2 + (sv[1][1] - kz) ** 2)
        if nearest[0] == spot["slot"]:
            return True
    return False


def journal_path(directory: Path, seed: str, slot: int, team: int = 0) -> Path:
    # Team zero retains the full-seed, pre-team check journal.
    from hashlib import sha256
    room = sha256(seed.encode()).hexdigest()
    group = f"_t{team}" if team else ""
    return directory / "state" / f"expeditions_{room}{group}_{slot}.json"


def load_journal(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_journal(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def same_session(book, manager, process):
    """Legacy journals may have only a manager address or no saved identity."""
    return all(not saved or not current or saved == current for saved, current in
               ((book.get("session"), manager), (book.get("process_session"), process)))


def change_position(columns):
    """Read the optional world position without dropping a flag whose position is unreadable."""
    if len(columns) < 7 or not columns[5] or not columns[6]:
        return None
    try:
        pos = (float(columns[5]), float(columns[6]))
    except ValueError:
        return None
    return pos if all(math.isfinite(v) for v in pos) else None


def change_batches(raw: str, since: int):
    """Keep DLL poll passes together. Counter bits and the day's arena can flip in any order within one pass."""
    records = []
    for line in raw.splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) < 4:
            continue
        seq, ms, flag, value = map(int, cols[:4])
        if seq <= since:
            continue
        pos = change_position(cols)
        records.append((ms, seq, flag, bool(value), pos))
    return [(ms, list(group)) for ms, group in groupby(records, key=lambda entry: entry[0])]


def church_flask_gain(state, ms, entries, previous, value):
    """Attribute one watcher pass for both named checks and expedition-pool church visits."""
    completed = False
    grant_pos = None
    for flag, on, pos in entries:
        if flag in NIGHT_FLAGS and on:
            state["night_boss_ms"] = ms
        if flag in FLASK_BITS and pos is not None:
            grant_pos = pos
        if flag == FLASK_REQUEST:
            if on:
                state["flask_request"] = [ms, pos]
            else:
                completed = True
    request = state.get("flask_request")
    if completed or value != previous:
        state.pop("flask_request", None)
    # Run19: 9040 rose 250 ms before clearing in the same pass as the 3 -> 4 counter transition.
    if previous <= 0 or value <= previous:
        return 0, None
    night_ms = state.get("night_boss_ms")
    if (completed and request and (grant_pos or request[1]) and value == previous + 1 and 0 <= ms - request[0] <= 1500
            and (night_ms is None or request[0] > night_ms)):
        return 1, grant_pos or tuple(request[1])
    # A night reward can arrive several seconds later with valid coordinates inside a church radius.
    if night_ms is not None and 0 <= ms - night_ms < NIGHT_REWARD_WINDOW_MS:
        return 0, None
    return value - previous, grant_pos


def complete_spots(book, attempt, p, checked):
    """Mark every bound spot of this attempt that is done as pending (p = the attempt's map pattern)."""
    kills, clears = set(attempt["kills"]), set(attempt["clears"])
    kill_pos = {int(f): pos for f, pos in attempt["positions"].items()}
    pending = set(book.get("pending", ()))
    for key, spot in attempt["binds"].items():
        loc = int(key)
        if loc in checked or loc in pending:
            continue
        if spot["kind"] != "encounter" and p is None:
            continue  # no map pattern to judge a tile spot by (never bound that way; damaged data)
        done = (len(attempt.get("hard_tiles" if spot.get("hard") else "boss_tiles", [])) >= spot["count"]
                if spot["kind"] == "encounter" else
                spot_done(spot, p, kills, kill_pos, attempt["churches"], clears))
        if done:
            pending.add(loc)
    book["pending"] = sorted(pending)


def release_unconfirmed(book, checked):
    """Co-op (R6 P1-2): the attempt is about to be dropped or replaced while the party's choice never arrived.
    Complete it on its own spots, as solo would, rather than earn nothing."""
    attempt = book.get("attempt")
    if attempt and attempt.pop("unconfirmed", None):
        complete_spots(book, attempt, attempt.get("pattern"), checked)


def fallback_tiles(patterns, kinds, dlc_map):
    return {s["tile"] for c in patterns for s in eligible_spots(c, kinds) if s["kind"] == "tile"
            and (dlc_map or s["tile"] not in DLC_TILES)}


def encounter_objective(target, hard, kinds, current=None):
    if hard:
        where = "against formidable or castle bosses"
    elif "field" not in kinds:
        where = "in Evergaols"
    elif "evergaol" not in kinds:
        where = "in the field or at landmarks"
    else:
        where = "in the field, at landmarks, or in Evergaols"
    count = "one boss encounter" if target == 1 else f"{target} different boss encounters"
    progress = f" ({min(current, target)}/{target})" if current is not None else ""
    return f"Win {count} {where} this expedition{progress}."


def mark_fallback_spots(state, attempt, binds, checked, kinds, dlc_map, basement_hard, patterns=None):
    """A distinct tile can contribute to the next count, without guaranteeing a check at that site."""
    spots = [s for loc, s in binds.items() if loc not in checked and s["kind"] == "encounter"]
    if patterns is None:
        patterns = state["candidates"]
    if not spots or not patterns:
        return
    eligible = fallback_tiles(patterns, kinds, dlc_map)
    for hard in (False, True):
        credited = set(attempt.get("hard_tiles" if hard else "boss_tiles", ()))
        remaining = [s["count"] for s in spots if bool(s.get("hard")) == hard and s["count"] > len(credited)]
        if not remaining:
            continue
        tiles = (eligible & consensus_hard_tiles(patterns, kinds, basement_hard) if hard else eligible) - credited
        label = encounter_objective(min(remaining), hard, kinds, len(credited))
        for poi in state["pois"]:
            if poi["tile"] in tiles:
                poi.setdefault("possible_checks", []).append(label)


def observe(book, on, positions, pool, kinds, limit, seed, slot, dlc_map, checked,
            candidates=None, visits=(), baseline=False, allowed_rows=None, in_hold=False, tier_mode="any",
            prog=(), basement_hard=True, forced_binds=None, hold=False, permits=()):
    """Apply one chronological observation; all persisted values are JSON-native. Return the map and new bindings.

    Co-op (D20; solo passes neither argument): hold=True marks bindings made here as unconfirmed (attempt
    "unconfirmed") and completes nothing while they are; forced_binds = {"row", "pattern", "binds"} is the party's
    stored choice (first writer wins in AP DataStorage). It replaces unconfirmed local bindings on the same row, so
    every companion in the run uses the same spots."""
    previous = set(book.get("on", ()))
    fresh = set() if baseline or "on" not in book else on - previous
    book["on"] = sorted(on)
    has_map = bool(on.intersection(layout.SIGNATURE_FLAGS)) if candidates is None else bool(candidates)
    if in_hold or (not has_map and not on.intersection(DAY_STARTS | {DEPLOY})):
        if in_hold or candidates is not None or book.get("attempt", {}).get("result"):
            release_unconfirmed(book, checked)
            book.pop("attempt", None)
        elif "attempt" in book:
            book["on"] = sorted(previous)  # a missing sample must not create fresh kill edges on respawn
        return [], "", {}
    attempt = book.get("attempt")
    redeploy = attempt and ((DEPLOY in fresh and (attempt.get("deployed") or attempt["kills"] or attempt["clears"])) or
                            (7500 in fresh and attempt.get("result")))
    if not attempt or redeploy:
        if attempt:
            release_unconfirmed(book, checked)
        book["number"] = book.get("number", 0) + 1
        attempt = book["attempt"] = {"binds": {}, "kills": [], "arenas": [[], []], "clears": [],
                                     "positions": {}, "churches": [], "boss_tiles": []}
        # A flag carried into deployment provides no proof of a kill in this attempt.
        fresh = set()
    attempt["deployed"] = attempt.get("deployed", False) or DEPLOY in on
    attempt["day_one"] = attempt.get("day_one", False) or 7500 in on
    kills = set(attempt["kills"]) | (fresh & FLAG_TILE.keys())
    attempt["kills"] = sorted(kills)
    attempt["positions"].update({str(f): list(pos) for f, pos in positions.items() if f in kills and pos})
    clears = set(attempt["clears"])
    # An arena may turn on before or just after the generic clear. Day 2 start disambiguates a late Day 1 edge.
    attempt["day_two"] = attempt.get("day_two", False) or bool({7505, 7507} & on)
    day = int(attempt["day_two"])
    if not baseline:
        arena = {FLAG_TILE[f] for f in fresh & FLAG_TILE.keys() if FLAG_TILE[f] in layout.NIGHT_TILES}
        attempt["arenas"][day] = sorted(set(attempt["arenas"][day]) | arena)
    clears.update(fresh.intersection(NIGHT_FLAGS))
    attempt["clears"] = sorted(clears)
    for pos in visits:
        if list(pos) not in attempt["churches"]:
            attempt["churches"].append(list(pos))
    evidence = [(i, tile) for i, flag in enumerate(NIGHT_FLAGS) if flag in clears for tile in attempt["arenas"][i]]
    cands, how = layout.detect(on, kills, evidence) if candidates is None else (candidates, "exact")
    if fresh.intersection({7512, 7516}):
        attempt["result"] = True
    result_flags = fresh.intersection(RESULT_ROWS)
    if attempt.get("result") and len(result_flags) == 1:
        attempt["result_row"] = RESULT_ROWS[result_flags.pop()]
    if "result_row" in attempt:
        cands = [p for p in cands if PATTERNS[p][0] == attempt["result_row"]]
    if not cands or not how.startswith("exact") or "don't match" in how or "doesn't match" in how:
        return cands, how, {}
    if candidates is None and not (attempt["day_one"] or attempt["day_two"] or 7510 in on):
        return cands, how, {}  # signature flags can arrive in stages during deployment
    possible = cands
    if candidates is None:
        possible, _ = layout.detect(on, kills, evidence, include_supersets=True)
        if "result_row" in attempt:
            possible = [p for p in possible if PATTERNS[p][0] == attempt["result_row"]]
    rows = {PATTERNS[p][0] for p in possible}
    if not rows:
        return cands, how, {}
    global_scope = -1 in pool.values()
    if len(rows) > 1 and not global_scope:
        attempt["deferred"] = True
    if allowed_rows is not None and not rows <= set(allowed_rows):
        # A disabled DLC Nightlord is never required. Mixed row evidence does not identify a per-lord bag.
        if rows.isdisjoint(allowed_rows) or not global_scope:
            return cands, how, {}
    row = -1 if global_scope else next(iter(rows)) if len(rows) == 1 else None
    if row is None:
        return cands, how, {}

    binds = attempt["binds"]
    p = cands[0]
    if binds and (attempt["row"] != row or
                  (attempt.get("pattern") is not None and possible != [attempt["pattern"]])):
        # Detection can temporarily lose certainty. Never apply earlier coordinates on a different map.
        return cands, how, {}
    pending = set(book.get("pending", ()))
    new_bindings = {}
    fb = forced_binds if isinstance(forced_binds, dict) and isinstance(forced_binds.get("binds"), dict) else None
    if fb and (not binds or attempt.get("unconfirmed")):
        if fb.get("row") == row and (fb.get("pattern") is None or fb.get("pattern") in possible):
            adopted = {str(k): v for k, v in fb["binds"].items()}
            if adopted != binds or attempt.get("unconfirmed"):  # our own held spots won: announce them now (R6 P1-1)
                new_bindings = {int(k): v for k, v in adopted.items()}
            binds.clear()
            binds.update(adopted)
            attempt["row"], attempt["pattern"] = row, fb.get("pattern")
            attempt.pop("unconfirmed", None)
        elif attempt.get("unconfirmed"):
            attempt.pop("unconfirmed", None)  # the party's choice is for another map: keep ours rather than none
            new_bindings = {int(k): v for k, v in binds.items()}  # and announce them (R6 P1-1)
    if not binds:
        open_ids = sorted(loc for loc, owner in pool.items() if owner == row and loc not in checked | pending)
        if not open_ids:
            return cands, how, {}
        draw_seed = run_seed(seed, slot, str(row), book["number"])
        permit_ids = set(permits).intersection(open_ids)
        if permit_ids:
            if global_scope:
                random.Random(draw_seed).shuffle(open_ids)
            open_ids = sorted(open_ids, key=lambda loc: loc not in permit_ids)[:limit]
        elif global_scope:
            open_ids = random.Random(draw_seed).sample(open_ids, min(limit, len(open_ids)))
        if possible == [p] and not attempt.get("deferred"):
            spots = [s for s in eligible_spots(p, kinds) if dlc_map or s["tile"] not in DLC_TILES]
            # Avoid already cleared encounters when joining mid-expedition.
            spots = [s for s in spots if not (set(TILE_FLAGS.get(s["tile"], ())) & on or s.get("flag") in on)]
            new_bindings = bind(open_ids, spots, limit, draw_seed, tier_mode, prog, basement_hard, permit_ids)
        exact = possible == [p] and not attempt.get("deferred")
        if not new_bindings and not (tier_mode == "hard_only" and exact):
            # No map coordinates are asserted. Each distinct eligible boss tile can count once this attempt.
            # hard_only: only tiles that are formidable / castle on EVERY candidate layout count (Astra's review:
            # the generic count used to accept a Great Church kill on ambiguous patterns 2/12/17).
            # prefer_hard / progression_on_hard_bosses: also hard, when every candidate agrees on some hard bosses
            # (live 2026-11-23: pattern 36 vs its superset 35 gave plain generic checks under prefer_hard)
            n_cons = len(consensus_hard_tiles(possible, kinds, basement_hard))
            has_hard = n_cons > 0
            progset = set(prog)
            new_bindings = {}
            n_hard = n_any = 0
            for loc in open_ids[:limit]:
                hard = tier_mode == "hard_only" or (has_hard and (tier_mode == "prefer_hard" or loc in progset))
                if hard and n_hard >= n_cons:
                    # Astra's review: never ask for more distinct hard bosses than every candidate layout has
                    # (hard_only with none: no check this run; otherwise fall back to an ordinary count)
                    if tier_mode == "hard_only":
                        continue
                    hard = False
                if hard:
                    n_hard += 1
                else:
                    n_any += 1
                n = n_hard if hard else n_any
                new_bindings[loc] = {"kind": "encounter", "count": n, "hard": hard,
                                     "label": encounter_objective(n, hard, kinds, 0)}
        # (hard_only on an exact layout without a free hard spot: no checks this run; they wait for the next one)
        attempt["row"] = row
        attempt["pattern"] = p if any(s["kind"] != "encounter" for s in new_bindings.values()) else None
        binds.update({str(k): v for k, v in new_bindings.items()})
        if hold and new_bindings:
            attempt["unconfirmed"] = True  # co-op: published by the caller, adopted or replaced by the party's choice

    if any(s["kind"] == "encounter" for s in binds.values()):
        tiles = fallback_tiles(possible, kinds, dlc_map)
        killed = {FLAG_TILE[f] for f in kills}
        attempt["boss_tiles"] = sorted(set(attempt["boss_tiles"]) | killed & tiles)
        if any(s.get("hard") for s in binds.values()):
            hard_tiles = consensus_hard_tiles(possible, kinds, basement_hard) & tiles
            attempt["hard_tiles"] = sorted(set(attempt.get("hard_tiles", [])) | killed & hard_tiles)
    if attempt.get("unconfirmed") and attempt.get("result"):
        # co-op: the expedition ended with no party choice: complete on our own spots (R6 P1-2) and announce them.
        # A party choice arriving later is ignored for this attempt.
        attempt.pop("unconfirmed", None)
        new_bindings = {int(k): v for k, v in binds.items()}
    if attempt.get("unconfirmed"):
        return cands, how, {}  # co-op: nothing completes on spots the party hasn't confirmed yet
    complete_spots(book, attempt, p, checked)
    return cands, how, new_bindings
