"""Relic builder (relic_mode: relic_builder). Runs inside the AP client; the map page server calls it from its own
thread, so state changes are guarded by a lock and persisted in the per-seed state file.

- Unlocked effect groups = received "Relic Effects: <group>" items.
- Builds available = received "Relic Build" items + builds bought with Murk - builds used.
- Rules mode uses the shell's weighted tables and compatibility groups. Free mode uses unlocked effects
  across shells. Super Free makes the full catalog available. Buying calls /murk?spend=N.
"""
from __future__ import annotations

import json
import threading
from typing import Callable, Dict, List, Optional

from itertools import permutations

from .relic_data import RELIC_EFFECTS, RELIC_GROUPS
from .relic_builder_data import CURSES, EFFECT_KEYS, NO_SELF_STACK, SHELLS, TABLES

COLOURS = ["Burning", "Drizzly", "Luminous", "Tranquil"]
RELIC_SHELLS = {name: v[0] for name, v in SHELLS.items()}  # name -> shell id (older code / tests)


def rules_error(shell: str, pairs: List[tuple], dlc: bool) -> Optional[str]:
    """relic_mode relic_builder_rules: could the game roll this relic? Port of Astra's reference validator
    (tools/relic_loadout_rules.py relic_error): pairs = 3 (positive, curse) tuples in roll order (None = empty);
    every slot the game would fill is filled, each positive comes from a slot table with positive weight, Deep cursed
    slots carry a curse from their curse table, no two effects share a compatibility group."""
    sid, _colour, deep, slots = SHELLS[shell]
    keys = [(2147483647, -1) if e is None else (EFFECT_KEYS[e][0], e) for e, _c in pairs]
    if keys != sorted(keys):
        return "roll order"
    w = 2 if dlc else 1
    pools = {t: {r[0] for r in TABLES[t] if r[w] > 0} for pair in slots for t in pair if t is not None}

    def possible(order) -> bool:
        taken, blocked = set(), set()
        for side in range(2):  # all positives first, then the curse pass (as the game rolls them)
            for slot, pair in zip(slots, order):
                eid = pair[side]
                cands = pools.get(slot[side], ()) if side == 0 or deep else ()
                allowed = {e for e in cands if e not in taken and EFFECT_KEYS.get(e, (0, -1))[1] not in blocked}
                if eid is None:
                    if allowed:
                        return False
                elif eid in allowed:
                    taken.add(eid)
                    g = EFFECT_KEYS[eid][1]
                    if g >= 0:
                        blocked.add(g)
                else:
                    return False
        return True

    return None if any(possible(o) for o in permutations(pairs)) else "slot table, curse or compatibility"


def roll_sorted(pairs: List[tuple]) -> List[tuple]:
    """Order (positive, curse) pairs the way the game stores them (empty positives last)."""
    return sorted(pairs, key=lambda pc: (2147483647, -1) if pc[0] is None else (EFFECT_KEYS.get(pc[0], (0, 0))[0], pc[0]))

RELIC_BUILD = "Relic Build"
GROUP_PREFIX = "Relic Effects: "


class RelicBuilder:
    def __init__(self, received_names: Callable[[], List[str]], slot_data: Callable[[], dict],
                 load_state: Callable[[], dict], save_state: Callable[[dict], None],
                 dll_get: Callable[[str], Optional[str]]):
        self.received_names = received_names  # every received item name, with repeats
        self.slot_data = slot_data
        self.load_state = load_state
        self.save_state = save_state
        self.dll_get = dll_get
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ state
    def enabled(self) -> bool:
        return (self.slot_data() or {}).get("relic_mode") in ("relic_builder", "relic_builder_rules", "relic_builder_super_free")

    def super_free(self) -> bool:
        return (self.slot_data() or {}).get("relic_mode") == "relic_builder_super_free"

    def rules(self) -> bool:
        """relic_mode: relic_builder_rules: only relics the game itself could roll."""
        return (self.slot_data() or {}).get("relic_mode") == "relic_builder_rules"

    def unlocked_groups(self) -> List[str]:
        if self.super_free():
            return list(RELIC_GROUPS)
        names = set(self.received_names())
        return [g for g in RELIC_GROUPS if GROUP_PREFIX + g in names]

    def counts(self, st: dict) -> Dict[str, int]:
        received = sum(1 for n in self.received_names() if n == RELIC_BUILD)
        used, bought = st.get("relic_builds_used", 0), st.get("relic_builds_bought", 0)
        return {"received": received, "bought": bought, "used": used, "available": received + bought - used}

    def purchase_limit(self) -> Optional[int]:
        """Max Murk purchases for the seed; None = unlimited (seeds made before the option existed)."""
        v = (self.slot_data() or {}).get("relic_build_purchase_limit")
        return None if v is None else int(v)

    def murk(self) -> Optional[int]:
        r = self.dll_get("/murk")
        try:
            return json.loads(r).get("murk") if r else None
        except ValueError:
            return None

    def snapshot(self, with_murk: bool = True) -> dict:
        st = self.load_state()
        groups = self.unlocked_groups()
        dlc = bool((self.slot_data() or {}).get("forsaken_hollows", True))
        w = 2 if dlc else 1
        rules = self.rules()
        allowed = {e for e, (_l, g, _c) in RELIC_EFFECTS.items() if g in groups}
        shells = {}
        for name, (sid, colour, deep, slots) in SHELLS.items():
            info = []
            for pt, ct in slots:
                pos = sorted(r[0] for r in TABLES[pt] if r[w] > 0 and r[0] in allowed) if rules else None
                curse = (sorted(r[0] for r in TABLES[ct] if r[w] > 0) if rules else sorted(CURSES)) if ct else None
                if self.super_free():
                    curse = sorted(CURSES)
                info.append({"pos": pos, "curse": curse})
            shells[name] = {"deep": deep, "colour": COLOURS[colour], "slots": info}
        return {
            "enabled": self.enabled(),
            "counts": self.counts(st),
            "cost": int((self.slot_data() or {}).get("relic_build_murk_cost", 0)),
            "purchase_limit": self.purchase_limit(),
            "murk": self.murk() if with_murk else None,
            "groups": groups,
            "all_groups": RELIC_GROUPS,
            "shells": shells,
            # 5th field (0.0.88, Astra 35): 1 = the effect doesn't stack with itself across equipped relics
            "effects": [[eid, label, group, compat, int(eid in NO_SELF_STACK)]
                        for eid, (label, group, compat) in RELIC_EFFECTS.items() if group in groups],
            "curses": [[eid, name] for eid, name in sorted(CURSES.items())],
            "curse_compat": {eid: EFFECT_KEYS[eid][1] for eid in CURSES},
            "super_free": self.super_free(),
            "rules": rules,
            "history": st.get("relic_history", [])[-10:],
        }

    # ------------------------------------------------------------------ actions
    def pairs(self, effect_ids: List[int], curse_ids: Optional[List[int]] = None) -> List[tuple]:
        """3 (positive, curse) pairs from the page's per-slot picks (0 / -1 = empty), in the game's roll order."""
        eff = (list(effect_ids) + [0, 0, 0])[:3]
        cur = (list(curse_ids or []) + [0, 0, 0])[:3]
        return roll_sorted([(e if e and e > 0 else None, c if c and c > 0 else None) for e, c in zip(eff, cur)])

    def validate(self, shell: str, effect_ids: List[int], curse_ids: Optional[List[int]] = None) -> Optional[str]:
        if not self.enabled():
            return "The relic builder isn't enabled for this seed (relic_mode)."
        if shell not in SHELLS:
            return f"Unknown relic '{shell}'."
        pairs = self.pairs(effect_ids, curse_ids)
        ids = [e for e, _c in pairs if e]
        if not ids:
            return "Pick at least one effect."
        if not self.super_free() and len(set(ids)) != len(ids):
            return "The same effect twice."
        groups = set(self.unlocked_groups())
        for e in ids:
            if e not in RELIC_EFFECTS:
                return f"Unknown effect {e}."
            label, group, _compat = RELIC_EFFECTS[e]
            if group not in groups:
                return f"'{label}' is in a locked group ({group})."
        for _e, c in pairs:
            if c is not None and c not in CURSES:
                return f"Unknown curse {c}."
        if not self.rules():
            return None  # no rules: any relic you like from your unlocked effects
        deep = SHELLS[shell][2]
        if not deep and any(c for _e, c in pairs):
            return "Standard relics carry no curses."
        err = rules_error(shell, pairs, bool((self.slot_data() or {}).get("forsaken_hollows", True)))
        if err:
            n_cursed = sum(1 for _p, ct in SHELLS[shell][3] if ct)
            return ("Not a relic the game could roll (relic rules are on): fill every slot from its own effect list"
                    + (f", give the {n_cursed} cursed slot(s) a curse" if n_cursed else "")
                    + ", and don't combine effects that exclude each other. (" + err + ")")
        return None

    def craft(self, shell: str, effect_ids: List[int], curse_ids: Optional[List[int]] = None) -> dict:
        with self.lock:
            err = self.validate(shell, effect_ids, curse_ids)
            if err:
                return {"ok": False, "error": err}
            st = self.load_state()
            if self.counts(st)["available"] <= 0:
                return {"ok": False, "error": "No Relic Builds left (receive one, or buy one with Murk)."}
            pairs = self.pairs(effect_ids, curse_ids)
            ids = [e if e else -1 for e, _c in pairs]
            cs = [c if c else -1 for _e, c in pairs]
            r = self.dll_get(f"/give_relic?id={SHELLS[shell][0]}&e={ids[0]},{ids[1]},{ids[2]}"
                             f"&c={cs[0]},{cs[1]},{cs[2]}")
            try:
                res = json.loads(r) if r else None
            except ValueError:
                res = None
            if not res or not res.get("ok"):
                return {"ok": False, "error": f"The game didn't accept it: {r or 'in-game client not reachable'}"}
            st["relic_builds_used"] = st.get("relic_builds_used", 0) + 1
            st.setdefault("relic_history", []).append(
                {"shell": shell, "effects": [RELIC_EFFECTS[e][0] for e in ids if e > 0]
                 + [f"(curse) {CURSES[c]}" for c in cs if c > 0]})
            self.save_state(st)
            return {"ok": True, "result": res, "counts": self.counts(st)}

    def buy(self) -> dict:
        with self.lock:
            if not self.enabled():
                return {"ok": False, "error": "The relic builder isn't enabled for this seed."}
            cost = int((self.slot_data() or {}).get("relic_build_murk_cost", 0))
            limit = self.purchase_limit()
            if cost <= 0 or limit == 0:
                return {"ok": False, "error": "Buying Relic Builds is off for this seed."}
            if limit is not None and self.load_state().get("relic_builds_bought", 0) >= limit:
                return {"ok": False, "error": f"Purchase limit reached ({limit} for this seed)."}
            r = self.dll_get(f"/murk?spend={cost}")
            try:
                res = json.loads(r) if r else None
            except ValueError:
                res = None
            if not res or not res.get("ok"):
                return {"ok": False, "error": (res or {}).get("error") or f"Couldn't spend Murk: {r or 'game not reachable'}"}
            st = self.load_state()
            st["relic_builds_bought"] = st.get("relic_builds_bought", 0) + 1
            self.save_state(st)
            return {"ok": True, "murk": res.get("murk"), "counts": self.counts(st)}
