"""Shared-slot co-op: pure logic (Claude 2, 2026-11-27; design in staging/coop/DESIGN.md, JP decisions D1-D17 in
staging/coop/COOP-PLAN.md, Claude 1's review in staging/coop/reports/2026-11-27-2017-review-wiring.md).

Several players connect their own companion to ONE AP slot (slot data coop_mode = shared_slot, fixed at generation,
D1). The AP server already shares items and dedupes checks. This module adds, on top of AP DataStorage:
- who is playing (a random local player id + display name; no Steam id or PC name),
- one agreed run per expedition, elected by SERVER ARRIVAL ORDER (a list key), so client clocks never decide,
- pooled counters that count a shared kill once, however many companions saw it,
- per-player profiles (D2/D3) and the same-build gate (D6).

No game, network or Archipelago imports. CoopSession turns events into Set/Get packets and consumes Retrieved /
SetReply; the companion sends what drain() returns. Solo seeds never create a CoopSession.

Idempotency rule: every write is a dict `update` into an entry that one writer owns, or that every writer writes
with the same value, or a list `update` (append-unique). Totals are recomputed from the records.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

SCHEMA = 1
RUN_WINDOW_MS = 10 * 60 * 1000   # departures within 10 min (server time) join one run
ONLINE_MS = 10 * 60 * 1000       # a roster entry seen within this long counts as "in the party now" (D6 gate)
HEARTBEAT_MS = 60 * 1000          # roster refresh while connected
CONNECTED_MS = 150 * 1000         # seen within this long = connected right now (overlay 'Party 2/3', D22)
ID_HEX = 12
RUN_HEX = 8
CLOSE_MARK = "x:"  # "x:<run>:<player>" in the order list: that player closed that run (R5 P0-2)
# Counters pooled across the party. Shared world events are stored as f:<counter>:<unit>, one key per unit.
SHARED_COUNTERS = ("field", "night", "evergaol", "rise", "condemned", "castle_basement", "castle_rooftop",
                   "ruins", "great_church", "camp", "fort", "chest", "poi_boss")
POOLED = SHARED_COUNTERS + ("kills",)
# Everything else in the local counters stays per player: flask (D4, churches only), don_* (D12 later), level.
KILLS_RULES = ("sum", "max")
OPERATIONS = ("replace", "default", "update", "max")  # the only ones we send (an unknown one drops the connection)


# --- keys and Set packets -------------------------------------------------------------------------------------

def key(team: int, slot: int, name: str) -> str:
    return f"nrap_coop_{int(team)}_{int(slot)}_{name}"


def set_update(k: str, entries, want_reply: bool = False) -> dict:
    """Dict: shallow-merge `entries`. List: append the entries not already present (AP update_container_unique).
    The default is always sent: AP starts from 0 for a missing key otherwise, and 0.update() raises."""
    default = [] if isinstance(entries, list) else {}
    value = list(entries) if isinstance(entries, list) else dict(entries)
    return {"cmd": "Set", "key": k, "default": default, "want_reply": want_reply,
            "operations": [{"operation": "update", "value": value}]}


def set_default(k: str, value, want_reply: bool = True) -> dict:
    """Create k with value if it has none; never overwrite (first writer wins). The reply's `value` is the winner."""
    return {"cmd": "Set", "key": k, "default": value, "want_reply": want_reply,
            "operations": [{"operation": "default", "value": None}]}


def get(keys: Iterable[str]) -> dict:
    return {"cmd": "Get", "keys": sorted(set(keys))}


# --- identity -------------------------------------------------------------------------------------------------

def new_identity(token_hex=secrets.token_hex) -> dict:
    pid = token_hex(ID_HEX // 2)
    return {"player_id": pid, "name": f"Player-{pid[:4]}", "named": False}


def valid_player_id(pid) -> bool:
    return isinstance(pid, str) and len(pid) == ID_HEX and all(c in "0123456789abcdef" for c in pid)


def load_identity(path: Path, token_hex=secrets.token_hex) -> dict:
    """Read the local identity, creating it on first use. A damaged file gets a fresh id (and keeps the name)."""
    data: dict = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not valid_player_id(data.get("player_id")):
        fresh = new_identity(token_hex)
        name = data.get("name") if isinstance(data.get("name"), str) and data.get("name") else fresh["name"]
        data = {**data, "player_id": fresh["player_id"], "name": name, "named": bool(data.get("named"))}
        save_identity(path, data)
    return data


def save_identity(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def clean_name(name) -> str:
    """Display names: printable, trimmed, at most 24 characters."""
    name = "".join(ch for ch in str(name) if ch.isprintable()).strip()
    return name[:24]


def player_entry(identity: Mapping, build: Mapping, now_ms: int, online_since: Optional[int] = None) -> dict:
    """This companion's roster entry (first_seen lives in its own key, so a re-register can't reset it).
    online_since: when this player's current stretch online began (kept across short dips; orders the D18 cap)."""
    return {"name": clean_name(identity.get("name", "")), "last_seen_ms": int(now_ms), "seat": identity.get("seat"),
            "profile": identity.get("profile"), "build": dict(build),
            "online_since": int(now_ms if online_since is None else online_since)}


def register(team: int, slot: int, identity: Mapping, build: Mapping, now_ms: int,
             online_since: Optional[int] = None) -> List[dict]:
    pid = identity["player_id"]
    return [set_default(key(team, slot, f"first_{pid}"), int(now_ms), want_reply=False),
            set_update(key(team, slot, "players"), {pid: player_entry(identity, build, now_ms, online_since)})]


def online_since(previous: Optional[Mapping], now_ms: int, window_ms: int = None) -> int:
    """Keep the start of the current stretch online if this player was seen within the window (a dip or a
    companion restart keeps their place in the party); otherwise the stretch starts now."""
    window_ms = ONLINE_MS if window_ms is None else window_ms
    if isinstance(previous, dict):
        seen, since = previous.get("last_seen_ms"), previous.get("online_since")
        if isinstance(seen, int) and isinstance(since, int) and now_ms - seen <= window_ms:
            return since
    return int(now_ms)


def party_order(players: Optional[Mapping], now_ms: int, kicked: Iterable[str] = (),
                window_ms: int = None) -> List[str]:
    """Online, not-removed players, longest online first (ties by id). The first `cap` are in the party (D18);
    every companion computes the same order from the same roster."""
    window_ms = ONLINE_MS if window_ms is None else window_ms
    kicked = set(kicked)
    out = []
    for pid, e in (players or {}).items():
        if not isinstance(e, dict) or pid in kicked:
            continue
        seen = e.get("last_seen_ms")
        if not isinstance(seen, int) or now_ms - seen > window_ms:
            continue
        since = e.get("online_since") if isinstance(e.get("online_since"), int) else seen
        out.append((since, pid))
    return [pid for _, pid in sorted(out)]


def active_kicks(kicks: Optional[Mapping], host: Optional[str]) -> Dict[str, dict]:
    """Removals that count: made by the current host and not lifted (D19; cooperative, see COOP-PLAN D10)."""
    out = {}
    for pid, e in (kicks or {}).items():
        if isinstance(e, dict) and e.get("by") == host and host and not e.get("lifted"):
            out[pid] = e
    return out


# --- runs -----------------------------------------------------------------------------------------------------

def assign_runs(order, runs: Mapping, closed: Mapping, window_ms: int = RUN_WINDOW_MS) -> Dict[str, str]:
    """Map every proposal in server arrival order to its run (the group leader's id). A proposal joins the earliest
    open group whose leader has a compatible target (None matches any) and opened within the window of it; otherwise
    it leads a new group. The answer for a proposal depends only on the list up to it (append-only, the same for
    every reader) and the headers and closes its entries name (each written before its list entry), so companions
    agree.

    Run closes are close markers "x:<run>:<player>" in the same list (R5 P0-2). After a run's first marker, a later
    proposal joins it only if it opened strictly before the earliest close whose marker came before it: a member who
    departed with the party but whose proposal was queued offline still joins; a departure after the end does not.
    The separate `closed` key is read only for the ended_ms of a marker already in the list, never on its own."""
    runs = runs if isinstance(runs, Mapping) else {}
    closed = closed if isinstance(closed, Mapping) else {}
    ended_at: Dict[str, int] = {}  # run -> earliest ended_ms among closes whose marker is in the prefix so far
    groups: List[Tuple[str, object, int]] = []  # (leader, target, opened_ms)
    out: Dict[str, str] = {}
    for rid in order if isinstance(order, list) else ():
        if isinstance(rid, str) and rid.startswith(CLOSE_MARK):
            run, _, who = rid[len(CLOSE_MARK):].partition(":")
            c = closed.get(f"{run}:{who}")
            end = c.get("ended_ms") if isinstance(c, dict) and isinstance(c.get("ended_ms"), int) else None
            if end is None:
                end = -1  # a marker without its close entry (damaged): closed to every later proposal
            ended_at[run] = min(ended_at.get(run, end), end)
            continue
        h = runs.get(rid)
        if not isinstance(rid, str) or not isinstance(h, dict) or not isinstance(h.get("opened_ms"), int):
            continue
        t, opened = h.get("target"), h["opened_ms"]
        leader = None
        for lead, lt, lo in groups:
            if abs(opened - lo) > window_ms:
                continue
            if lead in ended_at and opened >= ended_at[lead]:
                continue  # closed in list order for proposals made after it ended; earlier ones keep their run
            if t is not None and lt is not None and t != lt:
                continue
            leader = lead
            break
        if leader is None:
            groups.append((rid, t, opened))
            leader = rid
        out[rid] = leader
    return out


def run_ids(order) -> List[str]:
    """The run proposals in the order list, without close markers."""
    return [r for r in (order if isinstance(order, list) else ()) if isinstance(r, str) and not r.startswith(CLOSE_MARK)]


def party_outcome(run_state: Mapping) -> Optional[dict]:
    """D31 (JP, 2026-11-28): one outcome per expedition for the whole party ("you can't win or lose separately").
    A member's early results screen is only their part. Settled as soon as any member's end is a win, otherwise as a
    loss once every member of the run (m:<pid>, or end:<pid> for one whose m: entry was lost) has ended. Returns
    {"won", "day", "ended_ms", "ends"} with the latest day and end time among the members' ends, or None while the
    run isn't settled. Every reader gets the same answer from the same record."""
    if not isinstance(run_state, Mapping):
        return None
    members, ends = set(), {}
    for k, v in run_state.items():
        if not isinstance(k, str):
            continue
        if k.startswith("m:"):
            members.add(k[2:])
        elif k.startswith("end:") and isinstance(v, Mapping):
            ends[k[4:]] = v
    if not ends:
        return None
    won = any(bool(e.get("won")) for e in ends.values())
    if not won and not members.issubset(ends):
        return None  # someone is still inside: they may yet win
    def num(e, f, low):
        try:
            return max(low, int(e.get(f, low)))
        except (TypeError, ValueError):
            return low
    return {"won": won, "day": max(num(e, "day", 1) for e in ends.values()),
            "ended_ms": max(num(e, "ended_ms", 0) for e in ends.values()), "ends": len(ends)}


def elect_in_order(order, runs: Mapping, closed: Mapping, proposed: str,
                   window_ms: int = RUN_WINDOW_MS) -> Optional[str]:
    """The run a companion's own proposal belongs to (None until the proposal is in the list)."""
    return assign_runs(order, runs, closed, window_ms).get(proposed)


def run_header(target, player_id: str, now_ms: int) -> dict:
    return {"target": target, "opened_ms": int(now_ms), "opened_by": player_id}


def member_entry(identity: Mapping, now_ms: int) -> dict:
    """D8: seat and name are frozen into the run, so kills-by-seat survive a later seat change."""
    return {"joined_ms": int(now_ms), "seat": identity.get("seat"), "name": clean_name(identity.get("name", ""))}


# --- contributions and pooled totals --------------------------------------------------------------------------

def shared_event(counter: str, unit) -> str:
    if counter not in SHARED_COUNTERS:
        raise ValueError(f"not a shared counter: {counter}")
    return f"f:{counter}:{unit}"


def counter_units(counter: str, value: int) -> List[str]:
    """A per-run counter that reached `value` (Evergaols cleared this run = 3) as one key per unit, so two
    companions reporting 2 and 3 pool to 3, not 5."""
    return [shared_event(counter, n) for n in range(1, int(value) + 1)]


def legacy_entries(counters: Mapping[str, int]) -> Dict[str, int]:
    """Solo progress from before co-op (D5), frozen once. Only pooled counters (flask stays per player)."""
    out = {}
    for k, v in counters.items():
        try:
            v = int(v)
        except (TypeError, ValueError):
            continue
        if k in POOLED and v > 0:
            out[f"c:{k}"] = v
    return out


def pooled_totals(states: Mapping[str, Mapping], kills_rule: str = "sum") -> Dict[str, int]:
    """Totals over every run record and legacy record. Shared events count once per (run, key); kills per run by
    kills_rule; legacy c: entries add once per player."""
    if kills_rule not in KILLS_RULES:
        raise ValueError(f"kills_rule must be one of {KILLS_RULES}")
    totals = {c: 0 for c in POOLED}
    for state in (states or {}).values():
        if not isinstance(state, Mapping):
            continue
        kills = []
        for k, v in state.items():
            if not isinstance(k, str) or isinstance(v, bool):
                continue
            if k.startswith("f:"):
                parts = k.split(":", 2)
                if len(parts) == 3 and parts[1] in SHARED_COUNTERS and v:
                    totals[parts[1]] += 1
            elif k.startswith("k:") and isinstance(v, int) and v > 0:
                kills.append(v)
            elif (k.startswith("c:") or k.startswith("o:")) and isinstance(v, int) and v > 0:
                counter = k[2:]  # c: frozen solo progress (D5), o: kills made with the companion closed (D22)
                if k.startswith("o:") and kills_rule != "sum":
                    continue  # under max every game sees the party's kills: summing o: would count them per player
                if counter in totals:
                    totals[counter] += v
        if kills:
            totals["kills"] += sum(kills) if kills_rule == "sum" else max(kills)
    return totals


def milestone_totals(local: Mapping[str, int], pooled: Mapping[str, int]) -> Dict[str, int]:
    """What count_locations are compared with in co-op: local counters, with each pooled counter raised to the pool.
    max() (not replace): before DataStorage has answered, the local count still works and can never exceed the pool's
    true value (every shared event this companion saw is in the pool too). Non-pooled keys (flask, don_*) stay local."""
    out = {k: v for k, v in local.items()}
    for k in POOLED:
        out[k] = max(int(local.get(k, 0) or 0), int(pooled.get(k, 0) or 0))
    return out


def due_count_checks(count_locations: Mapping, totals: Mapping[str, int], done: Iterable[int]) -> List[int]:
    """slot_data count_locations {loc: [counter, n]} that the totals have reached and nobody sent yet."""
    done = set(done)
    out = []
    for loc, spec in (count_locations or {}).items():
        try:
            counter, n = spec
            loc = int(loc)
        except (TypeError, ValueError):
            continue
        if loc not in done and totals.get(counter, 0) >= int(n):
            out.append(loc)
    return sorted(out)


# --- per-player profile gate (D2, D3) -------------------------------------------------------------------------

def resolve_profile(party_profiles: Optional[Mapping], identity: Mapping) -> dict:
    """Local override > named profile > seat profile > default (D2: YAML seat defaults, local override)."""
    profiles = party_profiles or {}
    out = dict(profiles.get("default") or {})
    seat = identity.get("seat")
    if seat is not None:
        out.update(profiles.get(f"seat{seat}") or {})
    named = identity.get("profile")
    if named:
        out.update(profiles.get(named) or {})
    out.update(identity.get("overrides") or {})
    return out


def applies(feature: str, profile: Mapping, slot_default: bool) -> bool:
    """Whether this companion enforces an individual-difficulty feature (e.g. level_unlocks)."""
    v = profile.get(feature)
    return slot_default if v is None else bool(v)


# --- same-build gate (D6) -------------------------------------------------------------------------------------

BUILD_PARTS = {  # part -> (label, how to fix it)
    "world_version": ("Nightreign APWorld + companion", "install the same co-op package the host generated with"),
    "apworld_sha256": ("Nightreign APWorld file", "install the same co-op package as the rest of the party"),
    "dll_sha256": ("in-game client DLL", "install the same co-op package as the rest of the party"),
    "seamless_sha256": ("Seamless Co-op", "install the same co-op package as the rest of the party"),
    "game_build": ("Nightreign game version", "update Nightreign in Steam (or ask the others to)"),
    "data_profile": ("game data / mods", "add or remove the mod so everyone runs the same game data"),
}


def online_others(players: Optional[Mapping], my_id: str, now_ms: int, window_ms: int = ONLINE_MS) -> List[dict]:
    out = []
    for pid, e in (players or {}).items():
        if pid == my_id or not isinstance(e, dict):
            continue
        seen = e.get("last_seen_ms")
        if isinstance(seen, int) and now_ms - seen <= window_ms:
            out.append({"name": e.get("name", "?"), **(e.get("build") or {})})
    return out


def short(value) -> str:
    """Versions as they are; SHA-256 hashes as their first 12 characters (enough to compare by eye or report)."""
    s = str(value)
    return s[:12] if len(s) == 64 and all(c in "0123456789abcdef" for c in s.lower()) else s


def build_report(mine: Mapping, slot_data: Mapping, others: Iterable[Mapping], who: Mapping) -> List[str]:
    """Copyable lines for /coop report: every build part of this PC, what the seed expects, and each online player."""
    lines = [f"Nightreign AP co-op build report ({who.get('name', '?')}, id {who.get('player_id', '?')})",
             f"  seed expects: APWorld {slot_data.get('world_version', '?')}, game data "
             f"{slot_data.get('data_profile', 'vanilla')}"]
    parts = list(BUILD_PARTS) + ["ap_version"]
    lines.append("  this PC: " + ", ".join(f"{p}={mine.get(p) if mine.get(p) is not None else '-'}" for p in parts))
    for o in others:
        lines.append(f"  {o.get('name', '?')}: " + ", ".join(f"{p}={o.get(p) if o.get(p) is not None else '-'}"
                                                         for p in parts))
    return lines


PACKAGE_PARTS = ("dll_sha256", "seamless_sha256")  # checked against the co-op package's own manifest


def build_gate(mine: Mapping, slot_data: Mapping, others: Iterable[Mapping] = (),
               manifest: Optional[Mapping] = None) -> Tuple[str, List[str]]:
    """D6 (JP, 21:15): BLOCK only on facts about this PC's own install, checked against references that don't depend
    on other players, so only the player who is actually out of date is paused and a connection dip can't do it:
      - APWorld version and game data against what the seed was generated with (slot data);
      - the in-game DLL and Seamless against the manifest shipped inside the same co-op package (coop_package.json).
    Differences from other online players are WARNINGS that name who and what. Returns (verdict, reasons)."""
    reasons, warns = [], []
    want_wv = slot_data.get("world_version")
    if want_wv is not None and mine.get("world_version") != want_wv:
        label, fix = BUILD_PARTS["world_version"]
        reasons.append(f"{label}: you have {mine.get('world_version')}, the seed was made with {want_wv}. Fix: {fix}.")
    want_dp = slot_data.get("data_profile", "vanilla")
    if mine.get("data_profile") is not None and mine.get("data_profile") != want_dp:
        label, fix = BUILD_PARTS["data_profile"]
        reasons.append(f"{label}: you run {mine.get('data_profile')}, the seed expects {want_dp}. Fix: {fix}.")
    manifest = manifest or {}
    for part in PACKAGE_PARTS:
        want = manifest.get(part)
        if not want:
            continue
        label, _fix = BUILD_PARTS[part]
        have = mine.get(part)
        if have is None:
            warns.append(f"{label}: not found where the companion looks, so it can't be checked against this "
                         f"package (expected {short(want)}).")
        elif have != want:
            reasons.append(f"{label}: yours {short(have)}, this co-op package ships {short(want)}. "
                           "Fix: reinstall the co-op package (its installer puts the matching files in place).")
    if not manifest and (mine.get("dll_sha256") or mine.get("seamless_sha256")):
        warns.append("This APWorld has no co-op package manifest, so the DLL and Seamless files can't be verified "
                     "(a development build?).")
    for o in others:
        who = o.get("name", "?")
        for part, (label, fix) in BUILD_PARTS.items():
            a, b = mine.get(part), o.get(part)
            if a and b and a != b:
                warns.append(f"{label} differs from {who}'s: yours {short(a)}, theirs {short(b)}. "
                             f"One of you needs to: {fix}. (/coop report shows the details to compare.)")
        if mine.get("ap_version") and o.get("ap_version") and mine["ap_version"] != o["ap_version"]:
            warns.append(f"Archipelago {mine['ap_version']} here, {o['ap_version']} for {who}. "
                         "Fix: update Archipelago so everyone matches.")
    if reasons:
        return "block", reasons + warns
    return ("warn", warns) if warns else ("ok", [])


# --- the session ----------------------------------------------------------------------------------------------

def _now_ms() -> int:
    return int(time.time() * 1000)


class CoopSession:
    """One companion's view of the party. `store` is a plain dict the companion persists (its per-seed journal), so a
    restart resumes the same run and resends its contributions. All output goes through drain()."""

    def __init__(self, team: int, slot: int, identity: dict, build: dict, store: dict,
                 kills_rule: str = "sum", clock_ms: Callable[[], int] = _now_ms,
                 token_hex: Callable[[int], str] = secrets.token_hex, manifest: Optional[Mapping] = None):
        self.team, self.slot = int(team), int(slot)
        self.identity, self.build = identity, dict(build)
        self.manifest = dict(manifest or {})  # coop_package.json shipped in the APWorld (D6 own-install check)
        self.store = store
        self.store.setdefault("schema", SCHEMA)
        self.store.setdefault("events", [])
        self.store.setdefault("kills", 0)
        self.kills_rule = kills_rule
        self.clock, self.token_hex = clock_ms, token_hex
        self.offset = 0
        self.cache: Dict[str, object] = {}
        self.out: List[dict] = []
        self.registered_at: Optional[int] = None
        self.since: Optional[int] = None
        self.retrieved_states = False

    # keys
    @property
    def pid(self) -> str:
        return self.identity["player_id"]

    def k(self, name: str) -> str:
        return key(self.team, self.slot, name)

    def now(self) -> int:
        return self.clock() + self.offset

    def notify_keys(self) -> List[str]:
        return [self.k(n) for n in ("players", "runs", "order", "closed", "host", "kick", "ledger")]

    def state_keys(self) -> List[str]:
        order = self.cache.get(self.k("order")) or []
        players = self.cache.get(self.k("players")) or {}
        keys = [self.k(f"run_{r}") for r in run_ids(order)]
        keys += [self.k(f"legacy_{p}") for p in players if isinstance(p, str)]
        if self.store.get("run"):
            keys.append(self.k(f"run_{self.store['run']}"))
        return sorted(set(keys))

    # connection
    def on_room_info(self, server_time_s, at_local_ms: Optional[int] = None) -> None:
        """RoomInfo.time (server epoch seconds, once per socket, before Connected): every time we write or compare is
        server time. at_local_ms = our clock when RoomInfo arrived (default: now)."""
        try:
            local = self.clock() if at_local_ms is None else int(at_local_ms)
            self.offset = int(float(server_time_s) * 1000) - local
        except (TypeError, ValueError):
            self.offset = 0

    def on_connected(self) -> None:
        self.cache.clear()
        self.registered_at = None
        self.since = None
        self.retrieved_states = False
        self.out.append(get(self.notify_keys()))
        self.out.append({"cmd": "SetNotify", "keys": self.notify_keys()})
        if self.store.get("closes"):  # run closes written while disconnected: BEFORE any re-proposal (R5 P0-2)
            closes = dict(self.store["closes"])
            self.out.append(set_update(self.k("closed"), closes))  # each entry lands before its marker
            self.out.append(set_update(self.k("order"), [CLOSE_MARK + c for c in closes]))
        if self.store.get("proposed") and not self.store.get("run"):
            self._propose()  # the proposal may never have reached the server: send it again (idempotent)
        self.resend()
        if self.store.get("run"):
            self._watch_run(self.store["run"])
        elif self.store.get("last_run"):
            self._watch_run(self.store["last_run"])  # its party outcome may settle after our own end (D31)
        if self.store.get("ledger"):  # a payout update dropped while disconnected (R6 P1-5); only raises, idempotent
            self.out.append(set_update(self.k("ledger"), {self.pid: dict(self.store["ledger"])}))

    def on_package(self, cmd: str, args: Mapping) -> None:
        if cmd == "Retrieved":
            keys = args.get("keys") or {}
            self.cache.update(keys)
            if self.k("players") in keys and self.registered_at is None:
                self.heartbeat(force=True)
            if any(k.startswith(self.k("run_")) or k.startswith(self.k("legacy_")) for k in keys):
                self.retrieved_states = True
            self._try_elect()
            if self.k("order") in keys and not self.retrieved_states:
                self.refresh()
        elif cmd == "SetReply":
            k = args.get("key")
            if isinstance(k, str):
                self.cache[k] = args.get("value")
                self._try_elect()

    def heartbeat(self, force: bool = False) -> None:
        now = self.now()
        if force or self.registered_at is None or now - self.registered_at >= HEARTBEAT_MS:
            if self.since is None:  # first register of this connection: keep the place if we were online moments ago
                mine = (self.cache.get(self.k("players")) or {}).get(self.pid)
                self.since = online_since(mine, now)
            self.out += register(self.team, self.slot, self.identity, self.build, now, self.since)
            self.registered_at = now

    # party: cap (D18), host and removal (D19), "players connected" (D22)
    def host(self) -> Optional[str]:
        h = self.cache.get(self.k("host"))
        return h.get("pid") if isinstance(h, dict) and isinstance(h.get("pid"), str) else None

    def kicks(self) -> Dict[str, dict]:
        return active_kicks(self.cache.get(self.k("kick")), self.host())

    def claim_host(self) -> None:
        """/coop host: this player becomes the party's host (an explicit command; the last claim wins)."""
        self.out.append({"cmd": "Set", "key": self.k("host"), "default": None, "want_reply": True,
                         "operations": [{"operation": "replace", "value": {"pid": self.pid, "at_ms": self.now()}}]})

    def kick(self, pid: str, lift: bool = False) -> bool:
        """/coop kick|allow <name>: only the host's entries count (each companion checks that itself)."""
        if self.host() != self.pid or pid == self.pid:
            return False
        self.out.append(set_update(self.k("kick"), {pid: {"by": self.pid, "at_ms": self.now(), "lifted": bool(lift)}},
                                   want_reply=True))
        return True

    def party(self, cap: int) -> Tuple[List[str], List[str]]:
        """(in the party, waiting because it's full): online players in party_order, the first `cap` are in."""
        players = dict(self.cache.get(self.k("players")) or {})
        if self.registered_at is not None:
            # our own entry as we last sent it (the server's echo may not be back yet): its real online_since, so a
            # player who kept their place through a dip never flashes "party full" while reconnecting
            players[self.pid] = {**(players.get(self.pid) or {}), "last_seen_ms": self.now(),
                                 "online_since": self.since if self.since is not None else self.now()}
        order = party_order(players, self.now(), self.kicks())
        cap = max(1, int(cap))
        return order[:cap], order[cap:]

    def my_status(self, cap: int) -> str:
        """'removed' (the host's /coop kick), 'full' (beyond the cap) or 'in'."""
        if self.pid in self.kicks():
            return "removed"
        inside, waiting = self.party(cap)
        return "full" if self.pid in waiting else "in"

    # D12: one Deep of Night rating for the party, replayed from the shared run results
    def record_don(self, won: bool, depth: int, day: int) -> None:
        """A Deep of Night run's result, into the current run (or the one that just ended). Each member writes its own
        'don:<pid>' entry: under Seamless a member's expedition can end before another's with a different result
        (2026-11-28), and one shared key would keep whichever arrived last. The party counts the best one (D30)."""
        rid = self.store.get("run") or self.store.get("last_run")
        if not rid:
            return
        entry = {"won": bool(won), "depth": int(depth), "day": int(day)}
        self.out.append(set_update(self.k(f"run_{rid}"), {f"don:{self.pid}": entry}))
        self.cache.setdefault(self.k(f"run_{rid}"), {})
        if isinstance(self.cache[self.k(f"run_{rid}")], dict):
            self.cache[self.k(f"run_{rid}")][f"don:{self.pid}"] = entry  # count it now, before the server echoes it

    def party_don_rating(self, dn: Mapping) -> Optional[int]:
        """The party's ap_rating (None until the run records have been read): the solo formula replayed over every
        Deep of Night run in server order."""
        if not self.retrieved_states:
            return None
        order = self.cache.get(self.k("order")) or []
        results = []
        for rid in run_ids(order):
            st = self.cache.get(self.k(f"run_{rid}"))
            best = best_don_result(st) if isinstance(st, dict) else None
            if best is not None:
                results.append(best)
        return don_rating(dn, results)

    # D7: payout ledger, so a save copied to another PC can resume instead of being paid twice
    def record_payout(self, kind: str, paid: int) -> None:
        """This player's confirmed payout count per kind (murk / earth / sigil), mirrored for /coop resume."""
        ledger = dict(self.store.get("ledger") or {})
        if int(paid) <= int(ledger.get(kind, 0)):
            return
        ledger[kind] = int(paid)
        self.store["ledger"] = ledger
        self.out.append(set_update(self.k("ledger"), {self.pid: ledger}))

    def resume_candidate(self, name: str) -> Tuple[Optional[str], Optional[dict], str]:
        """(player id, their ledger, '') to resume as, or (None, None, why not)."""
        pid = self.find_player(name)
        if not pid:
            return None, None, f"no single player named {name!r} in this party's roster"
        if pid == self.pid:
            return None, None, "that's already you on this PC"
        e = (self.cache.get(self.k("players")) or {}).get(pid) or {}
        seen = e.get("last_seen_ms")
        if isinstance(seen, int) and self.now() - seen <= ONLINE_MS:
            return None, None, (f"{e.get('name', name)} was online in the last {ONLINE_MS // 60000} minutes. Close "
                                "the companion on the old PC first (two PCs must never play as one player)")
        ledger = (self.cache.get(self.k("ledger")) or {}).get(pid)
        if not isinstance(ledger, dict):
            return None, None, f"no payout record for {e.get('name', name)} (they never received a payout)"
        return pid, {k: int(v) for k, v in ledger.items() if isinstance(v, int)}, ""

    # D28: split AP choices (shop listings, orb cards) between players so nobody sees the same one
    def share(self, mode: Optional[str], cap: int) -> Optional[Tuple[int, int]]:
        """(my index, number of shares), or None = see everything. by_online: among the players online now (alone:
        everything); by_seat: my seat out of the cap (no seat set: my place in the party)."""
        if mode not in ("by_online", "by_seat"):
            return None
        inside, _waiting = self.party(cap)
        if self.pid not in inside:
            return None  # paused (party full / removed): nothing is offered anyway
        if mode == "by_online":
            return (inside.index(self.pid), len(inside)) if len(inside) > 1 else None
        cap = max(1, int(cap))
        seat = self.identity.get("seat")
        idx = int(seat) - 1 if isinstance(seat, int) and 1 <= seat <= cap else inside.index(self.pid)
        return (idx % cap, cap) if cap > 1 else None

    def mine(self, items: Iterable, mode: Optional[str], cap: int) -> list:
        """The items (in their given order) that belong to this player: item i goes to share i % n."""
        items = list(items)
        s = self.share(mode, cap)
        return items if s is None else [x for i, x in enumerate(items) if i % s[1] == s[0]]

    def find_player(self, name: str) -> Optional[str]:
        """A roster player id by name (case-insensitive) or id prefix."""
        players = self.cache.get(self.k("players")) or {}
        name = clean_name(name).lower()
        hits = [pid for pid, e in players.items() if isinstance(e, dict)
                and (str(e.get("name", "")).lower() == name or (len(name) >= 4 and pid.startswith(name)))]
        return hits[0] if len(hits) == 1 else None

    def refresh(self) -> None:
        """Re-read every run / legacy record (the caller does this every ~30 s and after each run)."""
        keys = self.state_keys()
        if keys:
            self.out.append(get(keys))

    # runs
    def depart(self, target=None) -> None:
        """The local player left the Roundtable on an expedition. Always propose a run, then elect (no race)."""
        if self.store.get("run") or self.store.get("proposed"):
            return
        rid = self.token_hex(RUN_HEX // 2)
        self._bank_kills()  # a previous run that ended while this companion was closed
        self.store.update(proposed=rid, target=target, depart_ms=self.now(), kills=0,
                          events=list(self.store.pop("unassigned", [])),
                          base=dict(self.store.get("raw") or {}))  # per-run counters count from here
        self._propose()

    def _propose(self) -> None:
        rid = self.store["proposed"]
        header = run_header(self.store.get("target"), self.pid, int(self.store["depart_ms"]))
        self.out.append(set_update(self.k("runs"), {rid: header}))
        self.out.append(set_update(self.k("order"), [rid]))
        self.out.append(get([self.k("order"), self.k("runs"), self.k("closed")]))

    def _try_elect(self) -> None:
        proposed = self.store.get("proposed")
        if not proposed or self.store.get("run"):
            return
        order, runs = self.cache.get(self.k("order")), self.cache.get(self.k("runs"))
        if not isinstance(order, list) or proposed not in order or not isinstance(runs, dict) or proposed not in runs:
            return  # our own proposal hasn't come back yet (header and list entry both needed)
        closed = self.cache.get(self.k("closed")) or {}
        prefix = order[:order.index(proposed)]
        if any(isinstance(m, str) and m.startswith(CLOSE_MARK) and m[len(CLOSE_MARK):] not in closed for m in prefix):
            self.out.append(get([self.k("closed")]))  # a marker arrived before its entry did (R9): fetch it, elect later
            return
        rid = elect_in_order(order, runs, closed, proposed)
        if rid is None:
            return
        self.store["run"] = rid
        self.store.pop("proposed", None)
        self._watch_run(rid)
        self.resend()

    def _watch_run(self, rid: str) -> None:
        keys = [self.k(f"run_{rid}"), self.binds_key(rid)]
        self.out.append(get(keys))
        self.out.append({"cmd": "SetNotify", "keys": keys})

    # expedition-check spots (D20): the first companion that knows the layout stores them, everyone uses them
    def binds_key(self, rid: Optional[str] = None) -> Optional[str]:
        rid = rid or self.store.get("run")
        return self.k(f"binds_{rid}") if rid else None

    def party_binds(self) -> Optional[dict]:
        """The run's stored spots {"row", "pattern", "binds"}, once the server has answered (None before)."""
        k = self.binds_key()
        v = self.cache.get(k) if k else None
        return v if isinstance(v, dict) and isinstance(v.get("binds"), dict) else None

    def offer_binds(self, row, pattern, binds: Mapping) -> None:
        """Propose this companion's spots for the run; the reply's value is the party's choice (first writer wins).
        Resent every call until the server has answered, so a lost packet or a reconnect can't strand them."""
        k = self.binds_key()
        if not k or self.party_binds() is not None:
            return
        self.out.append(set_default(k, {"row": row, "pattern": pattern, "binds": dict(binds)}))

    def resend(self) -> None:
        """Everything this companion knows about its current run, again (idempotent)."""
        rid = self.store.get("run")
        if not rid:
            return
        entries = {f"m:{self.pid}": member_entry(self.identity, int(self.store.get("depart_ms", self.now())))}
        entries.update({e: 1 for e in self.store.get("events", [])})
        if int(self.store.get("kills", 0)) > 0:
            entries[f"k:{self.pid}"] = int(self.store["kills"])
        self.out.append(set_update(self.k(f"run_{rid}"), entries))

    def in_run(self) -> bool:
        return bool(self.store.get("run") or self.store.get("proposed"))

    def run_outcome(self, rid: Optional[str] = None) -> Optional[dict]:
        """The party's outcome for a run (default: the current one, else the one that just ended), from the cached
        run record; None while it isn't settled. See party_outcome."""
        rid = rid or self.store.get("run") or self.store.get("last_run")
        st = self.cache.get(self.k(f"run_{rid}")) if rid else None
        return party_outcome(st) if isinstance(st, Mapping) else None

    def add_events(self, events: Iterable[str]) -> None:
        """Flag-based shared events (field / night / castle kills). Outside a run they wait in `unassigned` until the
        departure is seen (a companion started mid-run), and are dropped in the Roundtable (discard_unassigned)."""
        if not self.in_run():
            pend = self.store.setdefault("unassigned", [])
            pend += [e for e in events if e not in pend]
            return
        new = [e for e in events if e not in self.store["events"]]
        if not new:
            return
        self.store["events"] += new
        if self.store.get("run"):
            self.out.append(set_update(self.k(f"run_{self.store['run']}"), {e: 1 for e in new}))

    def discard_unassigned(self) -> None:
        self.store.pop("unassigned", None)

    def set_counter(self, counter: str, raw: int) -> None:
        """A per-expedition game counter (kills from /stats, Evergaols / Rises / condemned from their flag bits), raw.
        The run's value is measured from the raw value seen at departure, so a value left over from the previous
        expedition never leaks into this one; a drop below that baseline means the game reset it (baseline 0)."""
        try:
            raw = int(raw)
        except (TypeError, ValueError):
            return
        self.store.setdefault("raw", {})[counter] = raw
        if not self.in_run():
            return
        base = self.store.setdefault("base", {})
        if raw < int(base.get(counter, 0)):
            base[counter] = 0
        value = raw - int(base.get(counter, 0))
        if counter == "kills":
            if value <= int(self.store.get("kills", 0)):
                return
            self.store["kills"] = value
            if self.store.get("run"):
                self.out.append(set_update(self.k(f"run_{self.store['run']}"), {f"k:{self.pid}": value}))
        elif counter in SHARED_COUNTERS:
            new = [e for e in counter_units(counter, min(value, 15)) if e not in self.store["events"]]
            if new:
                self.store["events"] += new
                if self.store.get("run"):
                    self.out.append(set_update(self.k(f"run_{self.store['run']}"), {e: 1 for e in new}))

    def set_kills(self, kills: int) -> None:
        self.set_counter("kills", kills)

    def end(self, won: bool, day: int = 1) -> None:
        """The expedition ended for THIS player: their results screen, seen as back in the Roundtable or the game's
        expedition counter rising (a death or a downed state never calls this). Under Seamless a dead player's
        expedition ends on their PC while the others play on (2026-11-28), so this records `end:<pid>` and closes the
        run only to later departures; members still inside keep it. The party's one outcome is `party_outcome`."""
        rid = self.store.get("run")
        if rid:
            now = self.now()
            self.resend()
            self.out.append(set_update(self.k(f"run_{rid}"),
                                       {f"end:{self.pid}": {"won": bool(won), "day": int(day), "ended_ms": now}}))
            entry = {"by": self.pid, "won": bool(won), "ended_ms": now}
            self.out.append(set_update(self.k("closed"), {f"{rid}:{self.pid}": entry}))
            self.out.append(set_update(self.k("order"), [f"{CLOSE_MARK}{rid}:{self.pid}"]))  # after its entry
            closes = dict(self.store.get("closes") or {})
            closes[f"{rid}:{self.pid}"] = entry
            self.store["closes"] = dict(list(closes.items())[-5:])  # resent on reconnect; the last few are enough
        self._bank_kills()
        if rid:
            self.store["last_run"] = rid  # a Deep of Night result read after the Roundtable still finds its run
        for k in ("run", "proposed", "target", "depart_ms", "base", "unassigned"):
            self.store.pop(k, None)
        self.store["events"], self.store["kills"] = [], 0
        self.refresh()

    def _bank_kills(self) -> None:
        """Move this run's pooled kills into the running total of everything this player has pooled."""
        self.store["own_kills_done"] = int(self.store.get("own_kills_done", 0)) + int(self.store.get("kills", 0))
        self.store["kills"] = 0

    def offline_kills(self, life_total: int) -> None:
        """D22: kills made while this companion was closed. life_total = the save's lifetime kills (/stats). The
        first call takes the baseline (nothing unexplained yet); later, lifetime growth that this player's pooled
        kills don't explain is written as legacy_<player> o:kills, which only grows, so it can't count twice.
        Off under kills_rule max (R6 P1-3): each closed companion's lifetime growth would be the party's kills, and
        adding them up per player overcounts. L3 (live 2026-11-29): every game counts the party's kills, so max is
        the default; kills made while every companion was closed are then not pooled (any open one sees them)."""
        if self.kills_rule != "sum":
            return
        try:
            life_total = int(life_total)
        except (TypeError, ValueError):
            return
        if self.in_run():
            # Only between expeditions: the game may update its lifetime total only when a run ends, and a mid-run
            # reading would then look like "fewer kills than pooled" and re-baseline, counting the run twice later.
            return
        pooled = int(self.store.get("own_kills_done", 0))  # every finished run's pooled kills (banked at its end)
        base = self.store.get("life_base")
        if not isinstance(base, int) or life_total < base:  # first call, or another / restored save
            self.store["life_base"] = life_total - pooled
            return
        if life_total - base < pooled:
            # The lifetime total hasn't caught up with a run we already banked (R6 P1-4). Wait; never lower the
            # baseline here, or those kills come back later as o:kills and the run counts twice. Nothing is lost:
            # the pooled kills are already in the run records.
            return
        unexplained = life_total - base - pooled
        if unexplained > int(self.store.get("offline_written", 0)):
            self.store["offline_written"] = unexplained
            self.out.append(set_update(self.k(f"legacy_{self.pid}"), {"o:kills": unexplained}))

    def legacy(self, counters: Mapping[str, int]) -> None:
        """D5: carry solo progress into the pool once, frozen (Claude 1 P0-4)."""
        if self.store.get("legacy_done"):
            return
        entries = legacy_entries(counters)
        if entries:
            self.out.append(set_update(self.k(f"legacy_{self.pid}"), entries))
        self.store["legacy_done"] = True

    # reading
    def states(self) -> Dict[str, Mapping]:
        prefix_run, prefix_leg = self.k("run_"), self.k("legacy_")
        return {k: v for k, v in self.cache.items()
                if isinstance(v, Mapping) and (k.startswith(prefix_run) or k.startswith(prefix_leg))}

    def totals(self, local: Mapping[str, int]) -> Dict[str, int]:
        return milestone_totals(local, pooled_totals(self.states(), self.kills_rule))

    def gate(self, slot_data: Mapping) -> Tuple[str, List[str]]:
        return build_gate(self.build, slot_data, online_others(self.cache.get(self.k("players")), self.pid, self.now()),
                          self.manifest)

    def drain(self) -> List[dict]:
        out, self.out = self.out, []
        for p in out:  # never send an operation the server doesn't know (it drops the connection)
            assert all(op["operation"] in OPERATIONS for op in p.get("operations", ())), p
        return out


# --- Deep of Night party rating (D12, D30) --------------------------------------------------------------------

def best_don_result(run_state: Mapping) -> Optional[dict]:
    """The party's result for one Deep of Night run (D30, JP: best result): every member's 'don:<pid>' entry (and the
    pre-D30 shared 'don'), best first: a win beats any loss, then the later day (a smaller loss). None if no member
    recorded one. Ties keep the first in key order, so every reader agrees."""
    best, best_key = None, None
    for k in sorted(run_state):
        r = run_state[k]
        if not (k == "don" or k.startswith("don:")) or not isinstance(r, Mapping):
            continue
        try:
            key = (bool(r.get("won")), max(1, int(r.get("day", 1))))
        except (TypeError, ValueError):
            continue
        if best_key is None or key > best_key:
            best, best_key = dict(r), key
    return best


def don_rating(dn: Mapping, results: Iterable[Mapping]) -> int:
    """The companion's ap_rating rule (client.py sync_stats, 0.0.117) applied to a list of run results in order:
    start at the start depth's rating; a win adds 200; a loss subtracts the depth/day penalty scaled by loss_penalty
    (vanilla 1.0, gentle 0.5, else none); depth_floor keeps it at Depth 2's rating once a run has reached depth 2.
    (Solo uses the highest depth unlocked so far for the floor; the party uses the highest depth played.)"""
    ratings = list(dn.get("ratings") or [0])
    start = int(dn.get("start_depth", 1))
    rating = int(ratings[max(0, min(len(ratings) - 1, start - 1))])
    loss = {"vanilla": 1.0, "gentle": 0.5}.get(dn.get("loss_penalty"), 0.0)
    deepest = start
    for r in results:
        try:
            depth, day, won = int(r.get("depth", 1)), max(1, int(r.get("day", 1))), bool(r.get("won"))
        except (TypeError, ValueError, AttributeError):
            continue
        deepest = max(deepest, depth)
        if won:
            rating += 200
        else:
            base_loss = (0, 0, 200, 400, 600, 800)[max(0, min(5, depth))]
            rating -= int(loss * (max(0, base_loss - 100 * (day - 1)) if base_loss else 0))
        floor = ratings[1] if dn.get("depth_floor") and deepest >= 2 and len(ratings) > 1 else 0
        rating = max(rating, floor)
    return rating


# --- co-op launch (Seamless Co-op + our DLL under me3; staging/coop-seamless/make_coop_profile.py's rules) -----

DEFAULT_SAVE_EXT = "co2"


def seamless_extension(ini_text: Optional[str]) -> str:
    """save_file_extension from nrsc_settings.ini (1-120 alphanumerics; never sl2). Anything else: co2."""
    for line in (ini_text or "").splitlines():
        line = line.split(";", 1)[0].split("#", 1)[0].strip()
        if "=" not in line:
            continue
        k, v = (s.strip() for s in line.split("=", 1))
        if k.lower() == "save_file_extension":
            v = v.strip("\"'")
            if 1 <= len(v) <= 120 and v.isalnum() and v.isascii() and v.lower() != "sl2":
                return v
    return DEFAULT_SAVE_EXT


SEED_TAG_RE = re.compile(r"ap[0-9a-f]{16}")


def seed_save_tag(save: str) -> str:
    """This seed's Seamless save extension. Seamless 1.1.3 always reads and writes NR0000.<save_file_extension>,
    whatever me3's savefile says (live 2026-11-29 on both PCs), and its ini allows 1-120 alphanumerics. So each seed
    gets its own extension: 'ap' + 16 hex of the per-seed save name (seed, team and slot). It is never sl2 or co2, so a
    player's vanilla NR0000.sl2 and the NR0000.co2 of their normal Seamless play are never used (JP, 2026-11-29)."""
    if not save.startswith("NR_AP_"):
        raise ValueError(f"refusing save name {save!r}: only per-seed NR_AP_* saves")
    return "ap" + hashlib.sha256(save.encode("utf-8")).hexdigest()[:16]


def is_seed_tag(ext: str) -> bool:
    return isinstance(ext, str) and SEED_TAG_RE.fullmatch(ext) is not None


def with_save_extension(ini_text: Optional[str], ext: str) -> str:
    """nrsc_settings.ini text with save_file_extension = ext; every other line kept byte for byte (line endings too).
    Adds the key under [SAVE] (or a new [SAVE] section) if it is missing."""
    if not is_seed_tag(ext):
        raise ValueError(f"refusing save extension {ext!r}")
    text = ini_text or ""
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in text else "\n"
    found = False
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        key = body.split(";", 1)[0].split("#", 1)[0].split("=", 1)[0].strip()
        if "=" in body.split(";", 1)[0].split("#", 1)[0] and key.lower() == "save_file_extension":
            lines[i] = f"save_file_extension = {ext}" + line[len(body):]
            found = True
    if found:
        return "".join(lines)
    for i, line in enumerate(lines):
        if line.strip().lower() == "[save]":
            lines.insert(i + 1, f"save_file_extension = {ext}{eol}")
            return "".join(lines)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += eol
    return "".join(lines) + f"[SAVE]{eol}save_file_extension = {ext}{eol}"


def coop_save_source(save: str, ext: str, existing: Iterable[str], template_available: bool) -> Tuple[str, str]:
    """Where this seed's co-op save comes from (ext = seed_save_tag(save)). Returns (action, source):
    ("keep", "NR0000.<ext>") the game's file for this seed exists (never overwritten or edited);
    ("promote", "<save>.<ext>") the prepared copy exists but the game's file doesn't: copy it once;
    ("copy", "<save>.sl2") this seed's own solo save, so a character and its already-paid rewards carry over;
    ("template", "") the AP template; ("new", "") a new character (New Game).
    Refuses anything that isn't a per-seed NR_AP_* save or a seed tag (never sl2/co2, never the vanilla NR0000)."""
    if not save.startswith("NR_AP_") or save.upper().startswith("NR0000"):
        raise ValueError(f"refusing save name {save!r}: only per-seed NR_AP_* saves")
    if not is_seed_tag(ext):
        raise ValueError(f"refusing save extension {ext!r}: only a seed tag")
    names = set(existing)
    if f"NR0000.{ext}" in names:
        return "keep", f"NR0000.{ext}"
    if f"{save}.{ext}" in names:
        return "promote", f"{save}.{ext}"
    if f"{save}.sl2" in names:
        return "copy", f"{save}.sl2"
    return ("template", "") if template_available else ("new", "")


def coop_profile_text(save: str, seamless_dll: str, ap_dll: str, packages: str = "",
                      ext: str = DEFAULT_SAVE_EXT) -> str:
    """me3 profile for a co-op seed: Seamless first with load_early (its own error text asks for that), then our DLL,
    the same packages as solo. No nrpause (F9 is solo only), no layout helper (pins are host-only, not built), and
    never start_online (FromSoftware's servers are never used).

    savefile is the co-op name <save>.<ext>, not the solo <save>.sl2, so if me3's redirect ever applies, the co-op
    character can't land in the SOLO seed save. It doesn't apply: Seamless writes NR0000.<save_file_extension> (R10,
    and live 2026-11-29 on both PCs). launch_coop sets that extension to this seed's tag, so NR0000.<tag> is the seed's
    own file; coop_save_written lets the companion say which file the game really writes."""
    if not save.startswith("NR_AP_"):
        raise ValueError(f"refusing save name {save!r}")
    if not (1 <= len(ext) <= 120 and ext.isalnum() and ext.isascii() and ext.lower() != "sl2"):
        raise ValueError(f"refusing save extension {ext!r}")
    text = ('profileVersion = "v1"\n'
            f'savefile = "{save}.{ext}"\n\n'
            '[[supports]]\ngame = "nightreign"\n\n' + packages
            + f'[[natives]]\npath = {json.dumps(seamless_dll)}\nload_early = true\n\n'
            + f'[[natives]]\npath = {json.dumps(ap_dll)}\n')
    assert "start_online" not in text
    return text


def coop_save_written(mtimes: Mapping[str, float], save: str, ext: str, since: float) -> List[Tuple[str, str]]:
    """Which save a co-op session is really writing: [(kind, name)] for the candidates modified at or after `since`
    (the launch time), kind "seed" (NR0000.<ext> with ext = this seed's tag, as designed, or the prepared <save>.<ext>
    if me3's redirect ever applies), "shared" (NR0000.co2: Seamless's default name, so our extension setting didn't
    apply) or "solo" (<save>.sl2: this seed's solo save). `mtimes` maps file names in the save folder to their
    modification times; the vanilla NR0000.sl2 is never a candidate."""
    cands = (("seed", f"NR0000.{ext}"), ("seed", f"{save}.{ext}"), ("shared", f"NR0000.{DEFAULT_SAVE_EXT}"),
             ("solo", f"{save}.sl2"))
    return [(kind, name) for kind, name in cands
            if isinstance(mtimes.get(name), (int, float)) and mtimes[name] >= since]


# --- fake DataStorage (tests and offline simulation only) -----------------------------------------------------

class FakeDataStorage:
    """AP 0.6.8 Set semantics for the operations we use, as read from MultiServer.py by Claude 1 (R1 answer):
    start value = stored value or the packet's `default` (0 if absent); original_value = that start value;
    `update` = dict.update or list append-unique; `default` keeps the start value. One packet at a time."""

    def __init__(self):
        self.data: Dict[str, object] = {}

    def get(self, *keys):
        return {k: json.loads(json.dumps(self.data.get(k))) for k in keys}

    def apply(self, packet: dict) -> dict:
        assert packet.get("cmd") == "Set"
        k = packet["key"]
        value = json.loads(json.dumps(self.data.get(k, packet.get("default", 0))))
        original = json.loads(json.dumps(value))
        for op in packet.get("operations", []):
            name, arg = op["operation"], op.get("value")
            if name == "replace":
                value = arg
            elif name == "default":
                pass
            elif name == "update":
                if isinstance(value, list):
                    value.extend(e for e in arg if e not in value)
                else:
                    value.update(arg)  # raises on 0, like the server
            elif name == "max":
                value = max(value, arg)
            else:
                raise KeyError(name)  # the server drops the connection on an unknown operation
        self.data[k] = value
        return {**packet, "cmd": "SetReply", "value": value, "original_value": original}

    def handle(self, packet: dict) -> Optional[dict]:
        """Process one client packet; return what the server sends back to that client (or None)."""
        if packet["cmd"] == "Set":
            reply = self.apply(packet)
            return reply if packet.get("want_reply") else None
        if packet["cmd"] == "Get":
            return {"cmd": "Retrieved", "keys": self.get(*packet["keys"])}
        return None  # SetNotify: the fake doesn't push
