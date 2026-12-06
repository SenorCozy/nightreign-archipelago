"""Deep of Night helpers for the companion (staged lab, Opus Nov 27): unlocked depth range, the player's chosen depth,
the AP-side result history and the Deep of Night goal. Pure functions, no game or network access, so the offline
tests can drive them directly."""
from __future__ import annotations

import time
from typing import Iterable, List, Optional, Tuple

HISTORY_KEY = "results"  # per-seed state: list of finished expeditions, oldest first
HISTORY_CAP = 300        # keep the state file small; the oldest entries drop off first

# Base engus CL_Dialogues.fmg, verified from its binary header and message 138200.
RESULT_DIALOG = (45, 364, 138200)
RESULT_DIALOG_ORIGINAL = "Cannot show result history in offline mode"


def journal_text(entries: list) -> str:
    """Short enough for the Journal's offline Result History message box."""
    lines = ["Archipelago expedition results"]
    for e in reversed(entries[-3:]):
        target = str(e.get("target") or "Expedition")
        outcome = "Quit" if e.get("quit") else "Win" if e.get("won") else "Loss"
        depth = f" D{e['depth']}" if e.get("don") and e.get("depth") else ""
        lines.append(f"{target}{depth} - {outcome}, Day {e.get('day', 1)}, {e.get('kills', 0)} felled")
    if not entries:
        lines.append("No expeditions recorded for this seed yet.")
    lines.append("Detailed save records: /results native in the AP client")
    return "\n".join(lines)


def unlocked_range(dn: dict, depth_items: int, rating: int, *, shared_slot: bool = False) -> Tuple[int, int]:
    """(lowest, highest) depth the player may choose this seed.
    progressive_items / ap_rating: any depth from 1 up to the highest unlocked one (start + items, or the rating's
    depth), capped at the limit. fixed: only the start depth."""
    start, limit = int(dn["start_depth"]), int(dn["depth_limit"])
    model = dn.get("depth_model")
    if model == "progressive_items":
        hi = start + depth_items
    elif model == "ap_rating":
        hi = sum(1 for v in dn["ratings"] if rating >= v)
        if shared_slot:
            hi = max(start, hi)
    else:
        return start, start
    hi = max(1, min(limit, hi))
    return 1, hi


def chosen_depth(lo: int, hi: int, choice) -> int:
    """The depth to write: the player's choice clamped to the unlocked range; no choice ("max"/None) = highest."""
    if choice in (None, "", "max"):
        return hi
    try:
        return max(lo, min(hi, int(choice)))
    except (TypeError, ValueError):
        return hi


def parse_choice(arg: str, lo: int, hi: int):
    """'/depth N' argument -> stored choice. 'max'/'auto' = follow the highest unlocked depth. Returns (choice, error)."""
    a = (arg or "").strip().lower()
    if a in ("max", "auto", "highest"):
        return "max", None
    if not a.isdigit():
        return None, f"Use /depth <{lo}-{hi}> or /depth max."
    n = int(a)
    if not 1 <= n <= 5:
        return None, "Depths go from 1 to 5."
    if not lo <= n <= hi:
        return None, f"Depth {n} isn't unlocked; you can choose {lo}-{hi}" + (" (only one depth)." if lo == hi else ".")
    return n, None


def _entry_key(e: dict):
    """Finished runs are keyed by the game's expedition number; quit-outs (which the game never counts) by their own
    sequence number."""
    return ("quit", e["quit"]) if e.get("quit") else ("n", e.get("n"))


def loss_points(dn: dict, depth: int, day: int) -> int:
    """Rating lost for a Deep of Night loss (or quit-out, 0.0.123) at depth on day. vanilla Day 1 / 2 / 3 loss:
    Depth 2 200/100/0 ... Depth 5 800/700/600 (3-4 interpolated); gentle halves it; none = 0."""
    loss = {"vanilla": 1.0, "gentle": 0.5}.get(dn.get("loss_penalty"), 0.0)
    base_loss = (0, 0, 200, 400, 600, 800)[max(0, min(5, int(depth or 0)))]
    return int(loss * (max(0, base_loss - 100 * (max(1, int(day)) - 1)) if base_loss else 0))


# The departure notices and the native chaos-rating request use these flags.
HIDDEN_FLAGS = {7811: "hidden map", 7812: "hidden Nightlord"}


def score_solo_result(dn, state, counters, entry, rating, observed):
    """Store one result's points and rank protection in the same seed journal as its expedition."""
    depth, day = entry["depth"], entry["day"]
    thresholds = dn["ratings"]
    rank = sum(rating >= threshold for threshold in thresholds)
    hidden = [label for flag, label in HIDDEN_FLAGS.items() if depth >= 3 and flag in (observed or ())]
    base = 200 if entry["won"] else -loss_points(dict(dn, loss_penalty="vanilla"), depth, day)
    bonus = len(hidden) * (100 if entry["won"] else 200)
    delta = base + bonus
    if delta < 0:
        if dn["loss_penalty"] == "gentle":
            delta //= 2
        elif dn["loss_penalty"] == "none":
            delta = 0
    floor = thresholds[1] if dn.get("depth_floor") and counters.get("don_depth", 0) >= 2 else 0
    after = max(floor, rating + delta)
    used = state.get("don_protection_used", 0)
    protected = rank >= 3 and after < thresholds[rank - 1] and used < (1 if rank == 3 else 2)
    if protected:
        after = thresholds[rank - 1]
        used += 1
    elif rank != sum(after >= threshold for threshold in thresholds):
        used = 0
    state["don_protection_used"] = used
    state["don_rating"] = after
    entry["rating"] = dict(before=rating, after=after, base=base, bonus=bonus, hidden=hidden,
                           observed=depth < 3 or observed is not None, protected=protected)
    return after


def record_result(state: dict, entry: dict, cap: int = HISTORY_CAP) -> bool:
    """Append a finished expedition (or a quit-out) to the per-seed history unless it is already there."""
    hist = state.setdefault(HISTORY_KEY, [])
    if any(_entry_key(e) == _entry_key(entry) for e in hist):
        return False
    hist.append(entry)
    del hist[:-cap]
    return True


def make_entry(n: int, won: bool, don: bool, depth: Optional[int], day: int, kills: int, great_kills: int,
               target=None, map_name=None, layout: Optional[str] = None, missed: int = 0,
               now: Optional[float] = None) -> dict:
    e = {"n": n, "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(now if now is not None else time.time())),
         "won": bool(won), "don": bool(don), "day": int(day), "kills": max(0, int(kills)),
         "great_kills": max(0, int(great_kills))}
    if don and depth:
        e["depth"] = int(depth)
    for k, v in (("target", target), ("map", map_name), ("layout", layout)):
        if v not in (None, "", -1):
            e[k] = v
    if missed > 0:
        e["missed"] = missed  # expeditions finished while the companion was closed (not in the history)
    return e


def make_quit_entry(q: int, don: bool, depth: Optional[int], day: int, kills: int, great_kills: int, target=None,
                    map_name=None, layout: Optional[str] = None, now: Optional[float] = None) -> dict:
    """A quit-out (quit to title or desktop mid-run): the game's expedition counter did not rise, so the game itself
    never records it (live 0.0.122, smoke-122). q = this seed's quit-out sequence number (1, 2, ...)."""
    e = make_entry(0, False, don, depth, day, kills, great_kills, target, map_name, layout, now=now)
    del e["n"]
    e["quit"] = int(q)
    return e


def describe(e: dict) -> str:
    kind = f"Deep of Night D{e['depth']}" if e.get("don") and e.get("depth") else \
        "Deep of Night" if e.get("don") else "Expedition"
    where = " · ".join(str(e[k]) for k in ("target", "map", "layout") if e.get(k))
    if e.get("quit"):
        s = (f"Q{e['quit']} {e.get('time', '')} {kind}: quit out (Day {e.get('day', 1)}, "
             f"{e.get('kills', 0)} felled / {e.get('great_kills', 0)} great)")
        return s + (f" · {where}" if where else "")
    s = (f"#{e['n']} {e.get('time', '')} {kind}: {'WIN' if e.get('won') else 'loss'} (Day {e.get('day', 1)}), "
         f"{e.get('kills', 0)} felled / {e.get('great_kills', 0)} great")
    if where:
        s += f" · {where}"
    if e.get("missed"):
        s += f" (+{e['missed']} earlier run(s) not recorded)"
    return s


# In-game Expeditions menu, Deep of Night row: CL_MenuText (172 groups / 2919 strings), 131150 = row name,
# 131151 = its description panel (found in memory on the live game Nov 27; written with the DLL's /text).
MENU_FMG = (172, 2919)
MENU_NAME_ID, MENU_DESC_ID = 131150, 131151


def rating_display(dn: dict, rating: int) -> str:
    thresholds = dn["ratings"]
    rank = max(1, sum(rating >= floor for floor in thresholds))
    floor = thresholds[rank - 1]
    ceiling = thresholds[rank] if rank < len(thresholds) else max(9999, thresholds[-1])
    percent = min(100, max(0, 100 * (rating - floor) // max(1, ceiling - floor)))
    return f"Rank {rank}  |  Rating {rating:,} / {ceiling:,} ({percent}%)"


def result_display(dn: dict, entry: dict) -> str:
    result = entry["rating"]
    delta = result["after"] - result["before"]
    change = f"{delta:+d}" if delta else "0"
    notes = []
    if result["hidden"]:
        notes.append(f"{', '.join(result['hidden'])}, +{result['bonus']}")
    if not result["observed"]:
        notes.append("concealment unobserved")
    if result["protected"]:
        notes.append("rank protected")
    detail = "".join(f" ({note})" for note in notes)
    outcome = "quit" if entry.get("quit") else "win" if entry["won"] else "loss"
    return f"Depth {entry['depth']} {outcome}: {change}{detail}  |  {rating_display(dn, result['after'])}"


def menu_text(dn: dict, lo: int, hi: int, depth: int, c: dict, rating: int,
              goal_text: Optional[str] = None) -> Tuple[str, str]:
    """(row name, description) for the Deep of Night row: the next run's depth, the unlocked range and the score."""
    name = f"The Deep of Night (Depth {depth})"
    limit = int(dn.get('depth_limit', hi))
    # one unlocked depth: "(limit 3)", not "(; limit 3)" (0.0.120 live, smoke-120)
    lines = [f"Archipelago: next run at Depth {depth}"
             + (f" (choose {lo}-{hi} with /depth; limit {limit})." if hi > lo else f" (limit {limit}).")]
    score = f"Wins: {int(c.get('don_wins', 0))}"
    if c.get("don_depth_won"):
        score += f", deepest win: Depth {int(c['don_depth_won'])}"
    if dn.get("depth_model") == "ap_rating":
        score += f", rating {max(0, int(rating))}"
    lines.append(score + ".")
    if goal_text:
        lines.append(f"Goal: {goal_text}.")
    lines.append("")
    lines.append("The darkness extends unto infinity.")
    return name, "\n".join(lines)


def summary(entries: Iterable[dict]) -> dict:
    entries = list(entries)
    don = [e for e in entries if e.get("don")]
    return {"runs": len(entries), "wins": sum(1 for e in entries if e.get("won")),
            "don_runs": len(don), "don_wins": sum(1 for e in don if e.get("won")),
            "quits": sum(1 for e in entries if e.get("quit"))}


def goal_status(dn: dict, c: dict, done_ids: Iterable[int]) -> Tuple[bool, str]:
    """Deep of Night goal (only mode): wins / depth / nightlords. Returns (met, progress text)."""
    goal = dn.get("goal")
    if goal == "wins":
        need, have = int(dn.get("goal_wins", 1)), int(c.get("don_wins", 0))
        return have >= need, f"Deep of Night wins {min(have, need)}/{need}"
    if goal == "depth":
        need, have = int(dn.get("goal_depth", 1)), int(c.get("don_depth_won", 0))
        return have >= need, f"best Deep of Night win at Depth {have or '-'} (goal: Depth {need}+)"
    if goal == "nightlords":
        ids = [int(k) for k in (dn.get("checklist") or {})]
        done = set(done_ids)
        have = sum(1 for i in ids if i in done)
        return bool(ids) and have >= len(ids), f"Deep of Night Nightlord checklist {have}/{len(ids)}"
    return False, ""


def checklist_match(checklist: dict, target) -> List[int]:
    """Checklist location ids matching a /stats "target" (a boss / expedition name, or a NightBossMenuParam row)."""
    if target in (None, "", -1):
        return []
    out = []
    for loc, entry in checklist.items():
        names, rows = entry.get("names", []), entry.get("rows", [])
        if isinstance(target, str) and any(target.lower() == n.lower() for n in names) \
                or isinstance(target, int) and target in rows:
            out.append(int(loc))
    return out
