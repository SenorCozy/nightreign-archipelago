"""Offline tests for apworld/nightreign/coop.py (shared-slot co-op pure logic). Plain Python, no Archipelago:
    python -I tools/tests/test_coop.py
coop.py is loaded by file path because the package __init__ imports Archipelago. Claude 1's
staging/coop/tools/real_ds_check.py reruns these against AP 0.6.8's real Set handler (it swaps FakeDataStorage)."""
import importlib.util
import itertools
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("coop", HERE.parents[1] / "apworld" / "nightreign" / "coop.py")
coop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coop)

T, S = 0, 1  # team, slot
A_ID, B_ID, C_ID = "aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"
BUILD = {"world_version": "0.0.116", "dll_sha256": "d1", "seamless_sha256": "s1", "data_profile": "vanilla"}
MANIFEST = {"dll_sha256": "d1", "seamless_sha256": "s1"}  # the co-op package this test build "shipped" with


def hexes(*values):
    it = iter(values)
    return lambda n: next(it)


class Clock:
    def __init__(self, t=1_000_000):
        self.t = t

    def __call__(self):
        return self.t


def session(pid, ids=("11111111",), clock=None, store=None, seat=None):
    ident = {"player_id": pid, "name": f"P-{pid[:2]}", "seat": seat}
    return coop.CoopSession(T, S, ident, BUILD, {} if store is None else store, clock_ms=clock or Clock(),
                            token_hex=hexes(*ids), manifest=MANIFEST)


def pump(server, sess, packets=None):
    """Send a session's packets to the server one by one, delivering each reply at once (worst case: a companion
    acts on its own reply before any other companion's write lands)."""
    for p in (sess.drain() if packets is None else packets):
        r = server.handle(p)
        if r:
            sess.on_package(r["cmd"], r)


def settle(server, *sessions, rounds=6):
    for _ in range(rounds):
        for s in sessions:
            pump(server, s)


def connect(server, *sessions):
    for s in sessions:
        s.on_connected()
    settle(server, *sessions)


def merges(a, b):
    """Every interleaving of two packet lists that keeps each list's own order."""
    n = len(a) + len(b)
    for pos in itertools.combinations(range(n), len(a)):
        out, ia, ib = [], 0, 0
        for i in range(n):
            if i in pos:
                out.append(("a", a[ia])); ia += 1
            else:
                out.append(("b", b[ib])); ib += 1
        yield out


# --- identity -----------------------------------------------------------------------------------------------

def test_identity_created_once_and_reused():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "state" / "coop_identity.json"
        a = coop.load_identity(p, token_hex=hexes("a1b2c3d4e5f6"))
        b = coop.load_identity(p, token_hex=hexes("ffffffffffff"))
        assert a == b and a["player_id"] == "a1b2c3d4e5f6" and a["name"] == "Player-a1b2" and not a["named"]


def test_identity_damaged_file_gets_new_id_keeps_name():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "coop_identity.json"
        p.write_text('{"player_id": "bad", "name": "JP", "named": true}', encoding="utf-8")
        a = coop.load_identity(p, token_hex=hexes("0123456789ab"))
        assert a["player_id"] == "0123456789ab" and a["name"] == "JP" and a["named"]
        p.write_text("{not json", encoding="utf-8")
        assert coop.valid_player_id(coop.load_identity(p, token_hex=hexes("abcdefabcdef"))["player_id"])


def test_clean_name():
    assert coop.clean_name("  Bob\x00\n the Great and Powerful Wizard  ") == "Bob the Great and Powerf"


def test_register_keeps_first_seen_and_cleans_name():
    ds = coop.FakeDataStorage()
    clock = Clock(1000)
    a = session(A_ID, clock=clock)
    a.identity["name"] = " Bad\x07Name "
    connect(ds, a)
    clock.t = 9000
    a.heartbeat(force=True)
    pump(ds, a)
    assert ds.data[coop.key(T, S, f"first_{A_ID}")] == 1000
    e = ds.data[coop.key(T, S, "players")][A_ID]
    assert e["last_seen_ms"] == 9000 and e["name"] == "BadName" and "first_seen_ms" not in e


# --- runs -----------------------------------------------------------------------------------------------------

def test_two_departures_join_one_run():
    ds = coop.FakeDataStorage()
    a, b = session(A_ID, ["aaaa0001"]), session(B_ID, ["bbbb0001"])
    connect(ds, a, b)
    a.depart(1); settle(ds, a)
    b.depart(1); settle(ds, b)
    assert a.store["run"] == b.store["run"] == "aaaa0001"
    members = {k for k in ds.data[coop.key(T, S, "run_aaaa0001")] if k.startswith("m:")}
    assert members == {f"m:{A_ID}", f"m:{B_ID}"}


def test_split_race_cannot_happen_in_any_interleaving():
    """Claude 1 P0-1: A confirms right after its own write, before B's header lands. Every interleaving of the two
    departure batches, every reply delivered immediately, and B's clock earlier than A's."""
    seen = 0
    for clock_a, clock_b in ((1_000_500, 1_000_000), (1_000_000, 1_000_500)):
        a0, b0 = session(A_ID, ["aaaa0000"], Clock(clock_a)), session(B_ID, ["bbbb0000"], Clock(clock_b))
        a0.depart(1); b0.depart(1)
        pa, pb = a0.drain(), b0.drain()
        for order in merges(pa, pb):
            ds = coop.FakeDataStorage()
            a = session(A_ID, ["aaaa0000"], Clock(clock_a), store=dict(a0.store))
            b = session(B_ID, ["bbbb0000"], Clock(clock_b), store=dict(b0.store))
            for who, p in order:
                s = a if who == "a" else b
                r = ds.handle(p)
                if r:
                    s.on_package(r["cmd"], r)
            settle(ds, a, b)
            assert a.store["run"] == b.store["run"], (order, a.store, b.store)
            seen += 1
    assert seen == 40


def test_three_companions_agree():
    ds = coop.FakeDataStorage()
    ss = [session(A_ID, ["r0000001"]), session(B_ID, ["r0000002"]), session(C_ID, ["r0000003"])]
    for s in ss:
        s.depart(None)
    batches = [s.drain() for s in ss]
    for i in range(max(map(len, batches))):  # round-robin, one packet each
        for s, batch in zip(ss, batches):
            if i < len(batch):
                pump(ds, s, [batch[i]])
    settle(ds, *ss)
    assert len({s.store["run"] for s in ss}) == 1


def test_window_target_and_closed_runs():
    ds = coop.FakeDataStorage()
    clock = Clock(0)
    a, b = session(A_ID, ["aaaa0001", "aaaa0002"], clock), session(B_ID, ["bbbb0001", "bbbb0002", "bbbb0003"], clock)
    a.depart(1); settle(ds, a)
    b.depart(2); settle(ds, b)
    assert b.store["run"] == "bbbb0001"  # other target
    b.end(False); settle(ds, b)
    clock.t = coop.RUN_WINDOW_MS + 1
    b.depart(1); settle(ds, b)
    assert b.store["run"] == "bbbb0002"  # too late for aaaa0001
    a.end(True); b.end(True); settle(ds, a, b)
    clock.t += 1000
    a.depart(1); settle(ds, a)
    b.depart(None); settle(ds, b)
    assert a.store["run"] == b.store["run"] == "aaaa0002"  # closed runs skipped; target None matches any


def test_end_closes_run_for_everyone():
    ds = coop.FakeDataStorage()
    clock = Clock()
    a, b = session(A_ID, ["aaaa0001", "aaaa0002"], clock), session(B_ID, ["bbbb0001", "bbbb0002"], clock)
    a.depart(1); settle(ds, a); b.depart(1); settle(ds, b)
    clock.t += 60_000
    a.end(False, 1); settle(ds, a)
    assert f"aaaa0001:{A_ID}" in ds.data[coop.key(T, S, "closed")]
    b.end(False, 1); settle(ds, b)
    clock.t += 60_000  # a quick re-queue on the same target: within the window, but after the close
    a.depart(1); settle(ds, a); b.depart(1); settle(ds, b)
    assert a.store["run"] == b.store["run"] == "aaaa0002"


def test_church_flask_stays_with_the_player_who_took_it():
    """Smoke test 2026-11-28 (D4): the guest took the Inner South church flask; the host's companion saw nothing.
    In the shared slot the taker's own count fires the flask milestone; the field-boss count is pooled for both."""
    pooled = {"field": 2, "rise": 1, "kills": 16}
    guest = coop.milestone_totals({"flask": 1, "field": 2, "rise": 1}, pooled)
    host = coop.milestone_totals({"flask": 0, "field": 2, "rise": 1}, pooled)
    assert guest["flask"] == 1 and host["flask"] == 0
    assert guest["field"] == host["field"] == 2 and guest["rise"] == host["rise"] == 1
    cl = {"900": ["flask", 1]}
    assert coop.due_count_checks(cl, guest, done=()) == [900] and coop.due_count_checks(cl, host, done=()) == []


def test_party_outcome_rules():
    """D31: one outcome per run. Any win settles it at once; a loss only once every member has ended."""
    m = {"since": 1}
    assert coop.party_outcome({}) is None
    st = {f"m:{A_ID}": m, f"m:{B_ID}": m, f"end:{A_ID}": {"won": False, "day": 1, "ended_ms": 10}}
    assert coop.party_outcome(st) is None  # B is still inside and may win
    st[f"end:{B_ID}"] = {"won": False, "day": 2, "ended_ms": 30}
    assert coop.party_outcome(st) == {"won": False, "day": 2, "ended_ms": 30, "ends": 2}  # the last member's day
    st[f"end:{B_ID}"] = {"won": True, "day": 3, "ended_ms": 30}
    assert coop.party_outcome(st)["won"] is True
    early_win = {f"m:{A_ID}": m, f"m:{B_ID}": m, f"end:{B_ID}": {"won": True, "day": 3, "ended_ms": 5}}
    assert coop.party_outcome(early_win)["won"] is True  # a seen win doesn't wait for the others
    lost_m = {f"m:{A_ID}": m, f"end:{A_ID}": {"won": False}, f"end:{B_ID}": {"won": False, "day": "x"}}
    assert coop.party_outcome(lost_m) == {"won": False, "day": 1, "ended_ms": 0, "ends": 2}  # bad fields: defaults


def test_party_outcome_waits_for_the_last_member():
    """Seamless, 2026-11-28: A's expedition ended (died) while B played on. A's own loss isn't the party's."""
    ds, clock = coop.FakeDataStorage(), Clock()
    a, b = session(A_ID, ["aaaa0001"], clock), session(B_ID, ["bbbb0001"], clock)
    connect(ds, a, b)
    a.depart(1); settle(ds, a); b.depart(1); settle(ds, b)
    rid = a.store["run"]
    assert b.store["run"] == rid
    clock.t += 600_000
    a.end(False, 2); settle(ds, a)
    a.refresh(); settle(ds, a)
    assert a.run_outcome() is None and a.store["last_run"] == rid
    clock.t += 300_000
    b.end(True, 3); settle(ds, b)
    a.refresh(); settle(ds, a)
    assert a.run_outcome(rid)["won"] is True and b.run_outcome()["won"] is True


def test_reconnect_watches_the_last_run_for_its_outcome():
    ds, clock = coop.FakeDataStorage(), Clock()
    sa = {}
    a = session(A_ID, ["aaaa0001"], clock, store=sa)
    connect(ds, a)
    a.depart(1); settle(ds, a)
    a.end(False, 1); settle(ds, a)
    a2 = session(A_ID, ["aaaa0002"], clock, store=sa)
    a2.on_connected()
    sent = a2.drain()
    assert any(p.get("cmd") == "SetNotify" and coop.key(T, S, "run_aaaa0001") in p["keys"] for p in sent)
    pump(ds, a2, sent); settle(ds, a2)
    assert a2.run_outcome() == {"won": False, "day": 1, "ended_ms": clock.t, "ends": 1}


def test_close_markers_decide_in_list_order():
    """R5 P0-2: a close counts only from its marker's place in the order list, the same for every reader. The
    `closed` entries alone (no marker yet) change nothing; a later member's close changes nothing either."""
    runs = {"r1": {"target": 1, "opened_ms": 0}, "r2": {"target": 1, "opened_ms": 5000},
            "r3": {"target": 1, "opened_ms": 2000}}
    closed = {"r1:a": {"ended_ms": 3000}, "r1:b": {"ended_ms": 9000}}
    assert coop.assign_runs(["r1", "r2"], runs, closed)["r2"] == "r1"  # closes without markers: not closed yet
    assert coop.assign_runs(["r1", "r2", "x:r1:a"], runs, closed)["r2"] == "r1"  # marker after it: keeps its run
    assert coop.assign_runs(["r1", "x:r1:a", "r2"], runs, closed)["r2"] == "r2"  # departed after the end
    assert coop.assign_runs(["r1", "x:r1:a", "x:r1:b", "r2"], runs, closed)["r2"] == "r2"  # earliest close counts
    assert coop.assign_runs(["r1", "x:r1:b", "x:r1:a", "r2"], runs, closed)["r2"] == "r2"
    # a member who departed before the end but whose proposal was queued offline still joins its party's run
    assert coop.assign_runs(["r1", "x:r1:a", "r3"], runs, closed)["r3"] == "r1"
    # a departure in the same millisecond as the close (a run found ended on restart, then a new one) is a new run
    runs["r4"] = {"target": 1, "opened_ms": 3000}
    assert coop.assign_runs(["r1", "x:r1:a", "r4"], runs, closed)["r4"] == "r4"
    # a marker whose close entry is missing (damaged data) closes the run to every later proposal
    assert coop.assign_runs(["r1", "x:r1:z", "r3"], runs, closed)["r3"] == "r3"
    assert coop.run_ids(["r1", "x:r1:a", "r2", 5]) == ["r1", "r2"]


def _offline(sess):
    sess.drain()  # disconnected: the packets never reach the server


def _outage_party(n):
    """n companions in one run, then everyone drops; each ends and departs again offline inside the window."""
    ds, clock = coop.FakeDataStorage(), Clock()
    pids = [A_ID, B_ID, C_ID][:n]
    stores = [{} for _ in pids]
    ss = [session(pid, [f"{i}aaa000{j}" for j in range(1, 5)], clock, store=st)
          for i, (pid, st) in enumerate(zip(pids, stores))]
    connect(ds, *ss)
    for s in ss:
        s.depart(1); settle(ds, s)
    first = ss[0].store["run"]
    assert {s.store["run"] for s in ss} == {first}
    clock.t += 120_000
    for s in ss:
        s.end(False, 1); _offline(s)
    clock.t += 60_000
    for s in ss:
        s.depart(1); _offline(s)
    return ds, clock, pids, stores, first


def test_outage_end_and_redepart_offline_never_joins_the_old_run():
    for reconnect_order in ((0, 1), (1, 0)):
        ds, clock, pids, stores, first = _outage_party(2)
        ss = [session(pid, ["ffff0001"], clock, store=st) for pid, st in zip(pids, stores)]  # fresh per Connected
        for i in reconnect_order:
            connect(ds, ss[i])
        settle(ds, *ss)
        runs = {s.store["run"] for s in ss}
        assert len(runs) == 1 and first not in runs, (reconnect_order, runs)


def test_outage_single_member():
    ds, clock, pids, stores, first = _outage_party(1)
    a = session(pids[0], ["ffff0001"], clock, store=stores[0])
    connect(ds, a)
    assert a.store["run"] not in (None, first)


def test_non_member_departing_while_a_close_is_queued_agrees_for_everyone():
    """Claude 1's seed-286 trace: A ends L while offline (close queued); C, not in L, departs inside the window and
    lands before A's marker. Whatever C joins, every companion must name the same run for C."""
    ds, clock = coop.FakeDataStorage(), Clock()
    sa, sc = {}, {}
    a = session(A_ID, ["aaaa0001", "aaaa0002"], clock, store=sa)
    b = session(B_ID, ["bbbb0001"], clock)
    connect(ds, a, b)
    a.depart(1); settle(ds, a); b.depart(1); settle(ds, b)
    clock.t += 60_000
    a.end(False, 1); _offline(a)  # A's close is queued
    clock.t += 30_000
    c = session(C_ID, ["cccc0001"], clock, store=sc)
    connect(ds, c)
    c.depart(1); settle(ds, c)
    a2 = session(A_ID, ["aaaa0003"], clock, store=sa)
    connect(ds, a2)
    settle(ds, a2, b, c)
    order = ds.data[coop.key(T, S, "order")]
    runs, closed = ds.data[coop.key(T, S, "runs")], ds.data[coop.key(T, S, "closed")]
    # every later reader computes from the same list, so C's run can't differ between readers
    for cut in range(order.index("cccc0001") + 1, len(order) + 1):
        assert coop.assign_runs(order[:cut], runs, closed).get("cccc0001") == c.store["run"]


def test_member_whose_proposal_was_queued_still_joins_a_closed_run():
    """B departed with A but was offline; A ended the run before B's proposal reached the server."""
    ds, clock = coop.FakeDataStorage(), Clock()
    sb = {}
    a = session(A_ID, ["aaaa0001"], clock)
    b = session(B_ID, ["bbbb0001"], clock, store=sb)
    connect(ds, a)
    a.depart(1); settle(ds, a)
    clock.t += 1000
    b.depart(1); _offline(b)
    clock.t += 120_000
    a.end(False, 1); settle(ds, a)
    b2 = session(B_ID, ["zzzz0000"], clock, store=sb)
    connect(ds, b2)
    assert b2.store["run"] == "aaaa0001"


def test_marker_seen_before_its_closed_entry_waits_for_the_entry():
    """R9 (Claude 1, fuzz seed 2826): a companion's cache can hold a close marker before the closed entry it points
    to (its own Set order reply, or a snapshot taken between the leader's two Sets). It must fetch `closed` and elect
    after, not treat the marker as damaged and lead a run of its own."""
    ds, clock = coop.FakeDataStorage(), Clock()
    sa = {}
    b = session(B_ID, ["bbbb0001"], clock)
    connect(ds, b)
    b.depart(1); settle(ds, b)
    led = b.store["run"]
    clock.t += 1000
    a = session(A_ID, ["aaaa0001"], clock, store=sa)
    a.depart(1); _offline(a)  # A departs inside the window, but its proposal never reaches the server
    clock.t += 60_000
    b.end(False, 1); settle(ds, b)  # B closes the run: closed entry, then marker
    a2 = session(A_ID, ["aaaa0002"], clock, store=sa)
    a2.on_connected()
    for p in a2.drain():  # every write lands, every reply is held back
        ds.handle(p)
    for name in ("order", "runs"):
        a2.cache[coop.key(T, S, name)] = ds.data[coop.key(T, S, name)]
    a2.cache.pop(coop.key(T, S, "closed"), None)  # the stale cache: marker seen, entry not yet
    a2._try_elect()
    assert not a2.store.get("run"), "elected on a marker whose entry hadn't arrived"
    sent = a2.drain()
    assert any(p.get("cmd") == "Get" and coop.key(T, S, "closed") in p.get("keys", []) for p in sent)
    pump(ds, a2, sent)
    settle(ds, a2)
    assert a2.store["run"] == led


def test_lost_proposal_is_resent_on_reconnect():
    ds = coop.FakeDataStorage()
    a = session(A_ID, ["aaaa0001"])
    a.depart(1)
    a.drain()  # disconnected: nothing reached the server
    a.add_events([coop.shared_event("field", 3050)])
    a.drain()
    assert not a.store.get("run")
    connect(ds, a)
    assert a.store["run"] == "aaaa0001"
    assert ds.data[coop.key(T, S, "run_aaaa0001")].get("f:field:3050") == 1


def test_restart_resumes_run_from_store():
    ds = coop.FakeDataStorage()
    store = {}
    a = session(A_ID, ["aaaa0001"], store=store)
    connect(ds, a)
    a.depart(1); settle(ds, a)
    a.add_events([coop.shared_event("night", 7502)]); settle(ds, a)
    a2 = session(A_ID, ["zzzz0000"], store=store)  # companion restarted, same journal
    connect(ds, a2)
    assert a2.store["run"] == "aaaa0001" and list(ds.data[coop.key(T, S, "order")]) == ["aaaa0001"]


# --- pooling --------------------------------------------------------------------------------------------------

def _two_in_one_run():
    ds = coop.FakeDataStorage()
    clock = Clock()
    a, b = session(A_ID, ["aaaa0001", "aaaa0002"], clock), session(B_ID, ["bbbb0001", "bbbb0002"], clock)
    connect(ds, a, b)
    a.depart(1); b.depart(1); settle(ds, a, b)
    a.clock_obj = clock
    return ds, a, b


def test_shared_kill_seen_by_two_companions_counts_once():
    ds, a, b = _two_in_one_run()
    for s in (a, b):
        s.add_events([coop.shared_event("field", 3050)])
    settle(ds, a, b)
    connect(ds, a, b)  # reconnect resends everything
    a.refresh(); settle(ds, a)
    assert a.totals({})["field"] == 1


def test_events_before_election_are_buffered_then_sent():
    ds = coop.FakeDataStorage()
    a = session(A_ID, ["aaaa0001"])
    a.depart(1)
    pa = a.drain()
    a.add_events([coop.shared_event("field", 1)])  # before the election reply
    assert not any(p.get("key", "").endswith("run_aaaa0001") for p in a.drain())
    pump(ds, a, pa)
    settle(ds, a)
    assert ds.data[coop.key(T, S, "run_aaaa0001")]["f:field:1"] == 1


def test_event_before_departure_waits_then_joins():
    """A companion started mid-run sees a kill before it sees the departure: the event waits, then goes in."""
    ds, a, b = _two_in_one_run()
    c = session(C_ID, ["cccc0001"])
    connect(ds, c)
    c.add_events([coop.shared_event("field", 9)]); settle(ds, c)
    assert not c.in_run() and c.store["unassigned"] == ["f:field:9"]
    c.depart(None); settle(ds, c)
    assert c.store["run"] == a.store["run"] and ds.data[coop.key(T, S, f"run_{c.store['run']}")]["f:field:9"] == 1


def test_events_in_the_roundtable_are_dropped():
    ds = coop.FakeDataStorage()
    a = session(A_ID, ["aaaa0001"])
    a.add_events([coop.shared_event("field", 9)])
    a.discard_unassigned()
    a.depart(1); settle(ds, a)
    assert "f:field:9" not in ds.data[coop.key(T, S, "run_aaaa0001")]


def test_leftover_counter_from_last_run_never_leaks():
    """After a run the game may still show its Evergaol count / kills; the next run counts from that baseline."""
    ds = coop.FakeDataStorage()
    clock = Clock()
    a = session(A_ID, ["aaaa0001", "aaaa0002"], clock)
    a.depart(1); settle(ds, a)
    a.set_counter("evergaol", 2); a.set_kills(50); settle(ds, a)
    clock.t += 60_000
    a.end(True); settle(ds, a)
    a.set_counter("evergaol", 2); a.set_kills(50)  # still showing last run's values in the Roundtable
    clock.t += 60_000
    a.depart(1); settle(ds, a)
    a.set_counter("evergaol", 2); a.set_kills(50); settle(ds, a)  # not reset yet: nothing new
    run2 = ds.data[coop.key(T, S, "run_aaaa0002")]
    assert not any(k.startswith("f:evergaol") for k in run2) and f"k:{A_ID}" not in run2
    a.set_counter("evergaol", 1); a.set_kills(7); settle(ds, a)  # the game reset, then counted again
    run2 = ds.data[coop.key(T, S, "run_aaaa0002")]
    assert run2.get("f:evergaol:1") == 1 and "f:evergaol:2" not in run2 and run2[f"k:{A_ID}"] == 7


def test_same_flag_in_two_runs_counts_twice():
    ds, a, b = _two_in_one_run()
    a.add_events([coop.shared_event("field", 3050)]); settle(ds, a)
    a.clock_obj.t += 60_000
    a.end(False); b.end(False); settle(ds, a, b)
    a.clock_obj.t += 60_000
    a.depart(1); b.depart(1); settle(ds, a, b)
    assert a.store["run"] == b.store["run"] == "aaaa0002"
    b.add_events([coop.shared_event("field", 3050)]); settle(ds, b)
    a.refresh(); settle(ds, a)
    assert a.totals({})["field"] == 2


def test_per_run_counter_units_pool_to_max_not_sum():
    ds, a, b = _two_in_one_run()
    a.add_events(coop.counter_units("evergaol", 2))
    b.add_events(coop.counter_units("evergaol", 3))
    settle(ds, a, b)
    a.refresh(); settle(ds, a)
    assert a.totals({})["evergaol"] == 3


def test_kills_sum_and_max_rules_and_only_go_up():
    ds, a, b = _two_in_one_run()
    a.set_kills(40); b.set_kills(25); a.set_kills(30)  # lower value ignored
    settle(ds, a, b)
    a.refresh(); settle(ds, a)
    st = a.states()
    assert coop.pooled_totals(st, "sum")["kills"] == 65 and coop.pooled_totals(st, "max")["kills"] == 40
    try:
        coop.pooled_totals(st, "avg")
        raise AssertionError("bad rule accepted")
    except ValueError:
        pass


def test_legacy_frozen_once_and_never_double_counts():
    """Claude 1 P0-4: local counters keep growing during co-op; the legacy record must not follow them."""
    ds = coop.FakeDataStorage()
    a = session(A_ID, ["aaaa0001"])
    connect(ds, a)
    a.legacy({"field": 7, "kills": 300, "flask": 5})
    a.depart(1); settle(ds, a)
    a.add_events([coop.shared_event("field", 1)]); a.set_kills(10); settle(ds, a)
    a.legacy({"field": 8, "kills": 310, "flask": 6})  # second call: no-op
    connect(ds, a); a.refresh(); settle(ds, a)
    t = a.totals({"field": 8, "kills": 310, "flask": 6})
    assert t["field"] == 8 and t["kills"] == 310 and t["flask"] == 6
    assert ds.data[coop.key(T, S, f"legacy_{A_ID}")] == {"c:field": 7, "c:kills": 300}


def test_milestone_totals_keep_local_only_keys():
    """Claude 1 P0-3: flask (D4) and don_* (D12) milestones must still fire in co-op."""
    t = coop.milestone_totals({"flask": 4, "don_wins": 1, "field": 2}, {"field": 5, "kills": 9})
    cl = {"900": ["field", 5], "901": ["flask", 3], "902": ["don_wins", 1], "903": ["kills", 10], "bad": ["x"]}
    assert coop.due_count_checks(cl, t, done=()) == [900, 901, 902]
    assert coop.milestone_totals({"field": 6}, {"field": 5})["field"] == 6  # local ahead of a stale pool


def test_junk_in_datastorage_is_ignored():
    states = {"r": {"f:bogus:1": 1, "f:field": 1, 5: 1, "k:x": "lots", "c:flask": 3, "f:night:1": True}, "s": "x"}
    t = coop.pooled_totals(states)
    assert all(v == 0 for v in t.values()), t


def test_unknown_counter_rejected():
    try:
        coop.shared_event("flask", 1)
        raise AssertionError("flask must not be pooled")
    except ValueError:
        pass


def test_kills_made_with_the_companion_closed_are_pooled_once():
    """D22: lifetime kills that this player's pooled kills don't explain go in as o:kills, once."""
    ds = coop.FakeDataStorage()
    clock = Clock()
    a = session(A_ID, ["aaaa0001", "aaaa0002", "aaaa0003"], clock)
    connect(ds, a)
    a.offline_kills(1000)  # first call: baseline
    a.depart(1); settle(ds, a)
    a.set_kills(40); settle(ds, a)
    a.offline_kills(1040)  # all explained by the run
    clock.t += 60_000
    a.end(False); settle(ds, a)
    # companion closed: a whole run of 25 kills played without it, ended without end()
    a.offline_kills(1065)
    a.offline_kills(1065)  # resent: same value
    clock.t += 60_000
    a.depart(1); settle(ds, a)
    a.set_kills(5); settle(ds, a)
    a.offline_kills(1070)
    connect(ds, a); a.refresh(); settle(ds, a)
    assert ds.data[coop.key(T, S, f"legacy_{A_ID}")] == {"o:kills": 25}
    assert a.totals({})["kills"] == 40 + 5 + 25
    a.offline_kills(10)  # another / restored save: re-baseline, never subtract
    assert a.store["offline_written"] == 25


def test_lifetime_total_that_lags_during_a_run_never_double_counts():
    """If the game adds a run's kills to its lifetime total only at the end, mid-run readings must change nothing."""
    ds = coop.FakeDataStorage()
    clock = Clock()
    a = session(A_ID, ["aaaa0001"], clock)
    a.offline_kills(1000)
    a.depart(1); settle(ds, a); a.set_kills(40); settle(ds, a)
    a.offline_kills(1000)  # mid-run, lifetime not updated yet
    clock.t += 60_000
    a.end(True); settle(ds, a)
    a.offline_kills(1040)  # lifetime caught up at the end
    assert a.store.get("offline_written", 0) == 0 and a.store["life_base"] == 1000


def test_lifetime_total_that_lags_the_roundtable_waits_instead_of_rebaselining():
    """R6 P1-4: the first Roundtable pass reads lifetime before the game added the banked run. Wait, don't lower the
    baseline, or the run comes back later as o:kills."""
    ds = coop.FakeDataStorage()
    clock = Clock()
    a = session(A_ID, ["aaaa0001"], clock)
    connect(ds, a)
    a.offline_kills(1000)
    a.depart(1); settle(ds, a); a.set_kills(50); settle(ds, a)
    clock.t += 60_000
    a.end(False); settle(ds, a)
    a.offline_kills(1000)  # Roundtable, lifetime not caught up yet
    assert a.store["life_base"] == 1000
    a.offline_kills(1050)  # caught up
    assert a.store.get("offline_written", 0) == 0 and a.totals({})["kills"] == 50
    a.offline_kills(400)  # another / restored save: still re-baselines
    assert a.store["life_base"] == 400 - 50


def test_offline_kills_are_off_under_kills_rule_max():
    """R6 P1-3: under max every game counts the party's kills, so lifetime growth per closed companion can't be
    added up per player. Off until the live test (L3); and any o: entry is ignored by pooled_totals under max."""
    ds = coop.FakeDataStorage()
    a = coop.CoopSession(T, S, {"player_id": A_ID, "name": "P-aa", "seat": None}, BUILD, {}, clock_ms=Clock(),
                         token_hex=hexes("aaaa0001"), manifest=MANIFEST, kills_rule="max")
    connect(ds, a)
    a.offline_kills(1000); a.offline_kills(1100)
    assert not a.store.get("offline_written") and not a.drain()
    states = {"legacy_a": {"o:kills": 100}, "legacy_b": {"o:kills": 100}, "run_r": {"k:a": 30, "k:b": 30}}
    assert coop.pooled_totals(states, "max")["kills"] == 30
    assert coop.pooled_totals(states, "sum")["kills"] == 260


def test_ledger_dropped_while_disconnected_is_resent_on_reconnect():
    """R6 P1-5: record_payout's packet was lost; the next Connected sends the ledger again."""
    ds = coop.FakeDataStorage()
    store = {}
    a = session(A_ID, ["aaaa0001"], store=store)
    connect(ds, a)
    a.record_payout("murk", 5); settle(ds, a)
    a.record_payout("murk", 9); a.drain()  # disconnected: lost
    assert ds.data[coop.key(T, S, "ledger")][A_ID] == {"murk": 5}
    connect(ds, session(A_ID, ["zzzz0000"], store=store))
    assert ds.data[coop.key(T, S, "ledger")][A_ID] == {"murk": 9}


def test_a_run_abandoned_without_end_is_banked_on_the_next_departure():
    ds = coop.FakeDataStorage()
    clock = Clock()
    a = session(A_ID, ["aaaa0001", "aaaa0002"], clock)
    a.offline_kills(0)
    a.depart(1); settle(ds, a); a.set_kills(30); settle(ds, a)
    clock.t += 60_000
    a.depart(2)  # never saw the end of run 1 (companion closed); still in it per the store, so no new run
    assert a.store["run"] == "aaaa0001"
    a.end(False); a.depart(2); settle(ds, a)
    a.offline_kills(30)
    assert a.store.get("offline_written", 0) == 0  # those 30 were pooled in run 1


def test_resume_uses_the_old_players_ledger_and_refuses_if_they_are_online():
    """D7: a save copied to a new PC resumes from the old player's payout counts, never while they're online."""
    clock = Clock(5_000_000)
    ds, ss = _roster_party(2, clock)
    old, new = ss
    old.record_payout("murk", 12); old.record_payout("sigil", 3); old.record_payout("murk", 5)  # lower ignored
    settle(ds, old)
    new.out.append(coop.get(new.notify_keys())); settle(ds, new)
    pid, ledger, why = new.resume_candidate("P-aa")
    assert pid is None and "online" in why  # the old PC is still playing
    clock.t += coop.ONLINE_MS + 1
    pid, ledger, why = new.resume_candidate("P-aa")
    assert pid == old.pid and ledger == {"murk": 12, "sigil": 3}
    assert new.resume_candidate("nobody")[0] is None


def test_currency_journal_resume_only_raises():
    spec2 = importlib.util.spec_from_file_location("currency", HERE.parents[1] / "apworld" / "nightreign" / "currency.py")
    currency = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(currency)
    with tempfile.TemporaryDirectory() as d:
        j = currency.Journal(Path(d))
        assert j.resume("own", "murk", 12) == 12
        assert j.resume("own", "murk", 4) == 12  # never lowers
        paid, session, amount = j.prepare("own", "murk", 0, 15, "s1", 100)
        assert (paid, session) == (12, "s1")  # delivery continues from #13
        assert j.resume("own", "murk", 14) == 12  # not while an operation is unresolved
        del j  # release the SQLite file before the temp folder goes


def test_don_rating_replays_the_solo_rule():
    dn = {"ratings": [0, 1000, 2000, 3000, 4000], "start_depth": 1, "loss_penalty": "vanilla", "depth_floor": False}
    runs = [{"won": True, "depth": 1, "day": 3}, {"won": True, "depth": 2, "day": 3},
            {"won": False, "depth": 3, "day": 1}, {"won": False, "depth": 2, "day": 2}]
    assert coop.don_rating(dn, runs[:2]) == 400
    assert coop.don_rating(dn, runs) == 0  # 400 - 400 = 0, then -100 floors at 0 (never negative, as solo)
    assert coop.don_rating({**dn, "depth_floor": True}, runs) == 1000  # Depth 2's rating once depth 2 was played
    assert coop.don_rating({**dn, "loss_penalty": "gentle"}, runs) == 400 - 200 - 50
    assert coop.don_rating({**dn, "loss_penalty": "none"}, runs) == 400
    assert coop.don_rating(dn, [{"won": "x", "depth": "bad"}]) == 0  # junk ignored


def test_party_don_rating_counts_each_run_once():
    ds, a, b = _two_in_one_run()
    dn = {"ratings": [0, 1000], "start_depth": 1, "loss_penalty": "vanilla"}
    fresh = session(C_ID)
    assert fresh.party_don_rating(dn) is None  # nothing read yet: the caller keeps its own rating
    a.record_don(True, 1, 3); b.record_don(True, 1, 3)  # both members report the same run
    settle(ds, a, b)
    a.refresh(); settle(ds, a)
    assert a.party_don_rating(dn) == 200
    a.clock_obj.t += 60_000
    a.end(True); b.end(True); settle(ds, a, b)
    a.record_don(True, 1, 3)  # read after the Roundtable: still the run that just ended
    settle(ds, a); a.refresh(); settle(ds, a)
    assert a.party_don_rating(dn) == 200


def test_party_don_rating_takes_the_best_member_result():
    # D30 (JP): members' expeditions can end differently under Seamless (2026-11-28: one failed alone, one played on).
    # The party counts the best result, whatever order the entries reach the server in.
    dn = {"ratings": [0, 1000, 2000, 3000], "start_depth": 3, "loss_penalty": "vanilla"}
    for order in ("ab", "ba"):
        ds, a, b = _two_in_one_run()
        first, second = (a, b) if order == "ab" else (b, a)
        first.record_don(False, 3, 1); settle(ds, first)  # one member out on Day 1
        second.record_don(True, 3, 3); settle(ds, second)  # the other wins
        a.refresh(); b.refresh(); settle(ds, a, b)
        assert a.party_don_rating(dn) == b.party_don_rating(dn) == 2000 + 200, order
    ds, a, b = _two_in_one_run()
    a.record_don(False, 3, 1); b.record_don(False, 3, 2)  # two losses: the later day is the smaller loss
    settle(ds, a, b); a.refresh(); settle(ds, a)
    assert a.party_don_rating(dn) == 2000 - 300


def test_best_don_result_reads_old_shared_entries():
    assert coop.best_don_result({"don": {"won": False, "depth": 2, "day": 1}}) == {"won": False, "depth": 2, "day": 1}
    assert coop.best_don_result({"don:x": {"won": False, "day": 3}, "don:y": {"won": True, "day": 1}})["won"] is True
    assert coop.best_don_result({"end:x": {"won": True}, "don:y": "junk"}) is None


def _roster_party(n, clock):
    ds = coop.FakeDataStorage()
    ids = [c * 12 for c in "abcdef"[:n]]
    ss = [session(pid, clock=clock) for pid in ids]
    for s in ss:  # join one at a time, 1 s apart
        connect(ds, s)
        clock.t += 1000
    for s in ss:
        s.out.append(coop.get(s.notify_keys()))
    settle(ds, *ss)
    return ds, ss


def test_cap_first_online_keep_their_seats():
    clock = Clock(5_000_000)
    ds, ss = _roster_party(4, clock)
    assert [s.my_status(3) for s in ss] == ["in", "in", "in", "full"]
    assert ss[0].party(3) == ss[3].party(3)  # every companion computes the same seats


def test_a_dip_keeps_the_seat_a_long_absence_does_not():
    clock = Clock(5_000_000)
    ds, ss = _roster_party(4, clock)
    a = ss[0]
    clock.t += 60_000
    connect(ds, a)  # reconnect after a minute: same online_since
    for s in ss:
        s.out.append(coop.get(s.notify_keys()))
    settle(ds, *ss)
    assert a.my_status(3) == "in" and ss[3].my_status(3) == "full"
    clock.t += coop.ONLINE_MS + 1  # a is gone for good; the others keep heartbeating
    for s in ss[1:]:
        s.heartbeat(force=True)
        s.out.append(coop.get(s.notify_keys()))
    settle(ds, *ss[1:])
    assert ss[3].my_status(3) == "in"  # a seat freed up for the sub


def test_reconnect_never_flashes_party_full_before_the_echo():
    """A player who kept their place through a dip must count with their old online_since even before the server
    echoes their re-registration (otherwise they'd briefly sort last and read as 'full')."""
    clock = Clock(5_000_000)
    ds, ss = _roster_party(4, clock)
    a = ss[0]
    clock.t += 30_000
    a.on_connected()
    pump(ds, a, [p for p in a.drain() if p["cmd"] == "Get"])  # roster read back, our own register not sent yet
    a.heartbeat(force=True)  # queued, not echoed
    assert a.my_status(3) == "in"


def test_split_choices_by_online_and_by_seat():
    """D28: each player gets a disjoint share of the AP choices; together the shares cover everything."""
    clock = Clock(5_000_000)
    ds, ss = _roster_party(3, clock)
    items = list(range(10))
    shares = [s.mine(items, "by_online", 3) for s in ss]
    assert sorted(sum(shares, [])) == items and all(shares)
    assert all(set(a).isdisjoint(b) for i, a in enumerate(shares) for b in shares[i + 1:])
    assert ss[0].mine(items, "off", 3) == items
    # alone online: everything (by_online), only seat 1's share (by_seat)
    solo = session(A_ID, clock=Clock(9_000_000))
    connect(coop.FakeDataStorage(), solo)
    assert solo.mine(items, "by_online", 3) == items
    assert solo.mine(items, "by_seat", 3) == [0, 3, 6, 9]
    solo.identity["seat"] = 2
    assert solo.mine(items, "by_seat", 3) == [1, 4, 7]
    # the fourth player waits (party full): offered nothing extra, the split stays among the three
    clock2 = Clock(5_000_000)
    ds4, ss4 = _roster_party(4, clock2)
    assert ss4[3].share("by_online", 3) is None and ss4[0].share("by_online", 3) == (0, 3)


def test_only_the_host_can_remove_and_allow():
    clock = Clock(5_000_000)
    ds, ss = _roster_party(3, clock)
    a, b, c = ss
    assert not b.kick(c.pid)  # nobody is host yet
    a.claim_host(); settle(ds, a)
    for s in ss:
        s.out.append(coop.get(s.notify_keys()))
    settle(ds, *ss)
    assert not b.kick(c.pid) and a.kick(c.pid)
    settle(ds, a)
    c.out.append(coop.get(c.notify_keys())); settle(ds, c)
    assert c.my_status(3) == "removed"
    # a fake entry written by someone who isn't the host doesn't count
    ds.apply(coop.set_update(coop.key(T, S, "kick"), {b.pid: {"by": c.pid, "at_ms": 1}}))
    b.out.append(coop.get(b.notify_keys())); settle(ds, b)
    assert b.my_status(3) == "in"
    a.kick(c.pid, lift=True); settle(ds, a)
    c.out.append(coop.get(c.notify_keys())); settle(ds, c)
    assert c.my_status(3) == "in"
    assert a.find_player("P-cc") == c.pid and a.find_player("nobody") is None


def test_party_binds_first_offer_wins_for_everyone():
    """D20: both companions offer their spots; the server keeps the first; both read the same choice back."""
    ds, a, b = _two_in_one_run()
    assert a.party_binds() is None
    a.offer_binds(0, 5, {"9000": {"kind": "tile", "slot": 1}})
    b.offer_binds(0, 5, {"9000": {"kind": "church", "slot": 9}})
    settle(ds, a, b)
    b.refresh(); b.out.append(coop.get([b.binds_key()])); settle(ds, b)
    assert a.party_binds() == b.party_binds() and a.party_binds()["binds"]["9000"]["kind"] == "tile"
    before = len(a.out)
    a.offer_binds(0, 5, {"9000": {"kind": "x"}})
    assert len(a.out) == before  # answered: never offered again


def test_member_entry_records_seat_and_name():
    ds = coop.FakeDataStorage()
    a = session(A_ID, ["aaaa0001"], seat=2)
    a.depart(1); settle(ds, a)
    m = ds.data[coop.key(T, S, "run_aaaa0001")][f"m:{A_ID}"]
    assert m["seat"] == 2 and m["name"] == "P-aa"


# --- packets --------------------------------------------------------------------------------------------------

def test_every_update_sends_a_default_and_known_operations():
    ds, a, b = _two_in_one_run()
    a.add_events([coop.shared_event("field", 1)]); a.set_kills(3); a.end(True); a.legacy({"field": 1})
    for p in a.drain():
        if p["cmd"] == "Set":
            assert "default" in p and all(o["operation"] in coop.OPERATIONS for o in p["operations"]), p


def test_fake_original_value_matches_ap():
    ds = coop.FakeDataStorage()
    r = ds.apply(coop.set_default("k", {"a": 1}))
    assert r["original_value"] == {"a": 1} and r["value"] == {"a": 1}  # AP: stored value or the packet default
    r = ds.apply(coop.set_default("k", {"b": 2}))
    assert r["value"] == {"a": 1}
    try:
        ds.apply({"cmd": "Set", "key": "n", "operations": [{"operation": "update", "value": {"x": 1}}]})
        raise AssertionError("update on a missing key without default must fail like AP")
    except AttributeError:
        pass


# --- profile and build gates ----------------------------------------------------------------------------------

def test_profile_resolution_and_gate():
    profiles = {"default": {"level_unlocks": False}, "seat1": {"level_unlocks": True}, "hard": {"x": 1}}
    p1 = coop.resolve_profile(profiles, {"seat": 1})
    p2 = coop.resolve_profile(profiles, {"seat": 2})
    sub = coop.resolve_profile(profiles, {})
    assert coop.applies("level_unlocks", p1, False) and not coop.applies("level_unlocks", p2, True)
    assert not coop.applies("level_unlocks", sub, True)
    assert coop.applies("level_unlocks", coop.resolve_profile(None, {}), True)
    o = coop.resolve_profile(profiles, {"seat": 1, "overrides": {"level_unlocks": False}})
    assert not coop.applies("level_unlocks", o, True)


def test_build_gate_against_slot():
    sd = {"world_version": "0.0.116", "data_profile": "vanilla"}
    assert coop.build_gate(BUILD, sd, (), MANIFEST) == ("ok", [])
    v, why = coop.build_gate({**BUILD, "world_version": "0.0.115"}, sd, (), MANIFEST)
    assert v == "block" and "0.0.115" in why[0] and "Fix:" in why[0]
    assert coop.build_gate({**BUILD, "data_profile": "More Map Variations"}, sd, (), MANIFEST)[0] == "block"
    assert coop.build_gate(BUILD, {"data_profile": "vanilla"}, (), MANIFEST) == ("ok", [])  # no world_version


def test_build_gate_against_party_online_only():
    sd = {"world_version": "0.0.116"}
    clock = Clock(10_000_000)
    a = session(A_ID, clock=clock)
    players = {A_ID: {"name": "me", "last_seen_ms": clock.t, "build": {**BUILD, "dll_sha256": "other"}},  # own entry
               B_ID: {"name": "Bob", "last_seen_ms": clock.t - 60_000, "build": {**BUILD, "dll_sha256": "d2"}},
               C_ID: {"name": "Old", "last_seen_ms": clock.t - coop.ONLINE_MS - 1,
                      "build": {**BUILD, "world_version": "0.0.100"}}}
    a.cache[coop.key(T, S, "players")] = players
    v, why = a.gate(sd)
    # JP 21:15: another player's different build is a WARNING (it never pauses the player who is right)
    assert v == "warn" and len(why) == 1 and "Bob" in why[0] and "DLL" in why[0] and "d1" in why[0]
    players[B_ID]["build"] = {**BUILD, "ap_version": "0.6.7"}
    a.build["ap_version"] = "0.6.8"
    v, why = a.gate(sd)
    assert v == "warn" and "Archipelago" in why[0]


def test_build_gate_against_package_manifest():
    """Own DLL / Seamless against the co-op package that shipped this APWorld: only these (and the slot) block."""
    sd = {"world_version": "0.0.116", "data_profile": "vanilla"}
    man = {"dll_sha256": "d1", "seamless_sha256": "s1"}
    assert coop.build_gate(BUILD, sd, (), man) == ("ok", [])
    v, why = coop.build_gate({**BUILD, "dll_sha256": "d0"}, sd, (), man)
    assert v == "block" and "d0" in why[0] and "reinstall" in why[0]
    v, why = coop.build_gate({**BUILD, "seamless_sha256": None}, sd, (), man)
    assert v == "warn" and "not found" in why[0]  # Seamless installed elsewhere: can't check, never a pause
    v, why = coop.build_gate(BUILD, sd, (), {})
    assert v == "warn" and "no co-op package manifest" in why[0]  # development build
    v, _ = coop.build_gate({**BUILD, "dll_sha256": "d0"}, sd, [{"name": "Bob", "dll_sha256": "d0"}], man)
    assert v == "block"  # matching a friend doesn't help if both differ from the package


# --- co-op launch helpers ---------------------------------------------------------------------------------------

def test_seamless_extension():
    assert coop.seamless_extension(None) == "co2"
    assert coop.seamless_extension("[SAVE]\nsave_file_extension = co3 ; comment\n") == "co3"
    assert coop.seamless_extension("save_file_extension = sl2") == "co2"  # never the vanilla extension
    assert coop.seamless_extension("save_file_extension = ../x") == "co2"
    assert coop.seamless_extension("save_file_extension = " + "a" * 121) == "co2"


def test_seed_save_tag():
    s = "NR_AP_v" + "a" * 64 + "_1"
    tag = coop.seed_save_tag(s)
    assert coop.is_seed_tag(tag) and tag.startswith("ap") and len(tag) == 18 and tag.isalnum()
    assert tag == coop.seed_save_tag(s)                                  # same seed: same file on every PC
    assert tag != coop.seed_save_tag(s[:-1] + "2")                       # another slot: another file
    assert coop.seamless_extension(f"save_file_extension = {tag}") == tag  # Seamless's 1-120 alphanumerics
    for bad in ("co2", "sl2", "ap" + "0" * 15, "AP" + "0" * 16, "ap" + "g" * 16, ""):
        assert not coop.is_seed_tag(bad), bad
    try:
        coop.seed_save_tag("NR0000")
        raise AssertionError("NR0000 accepted")
    except ValueError:
        pass


def test_with_save_extension():
    tag = coop.seed_save_tag("NR_AP_vx_1")
    ini = ("[GAMEPLAY]\r\n\r\n[SAVE]\r\n\r\n;Your save file extension (in the vanilla game this is .sl2). Use any "
           "alphanumeric characters (limit = 120)\r\nsave_file_extension = co2")
    out = coop.with_save_extension(ini, tag)
    assert out == ini.replace("save_file_extension = co2", f"save_file_extension = {tag}")  # comment + CRLF kept
    assert coop.seamless_extension(out) == tag
    assert coop.with_save_extension(out, tag) == out                     # idempotent
    added = coop.with_save_extension("[SCALING]\nhealth_scaling = 100\n[SAVE]\n", tag)
    assert added == f"[SCALING]\nhealth_scaling = 100\n[SAVE]\nsave_file_extension = {tag}\n"
    assert coop.with_save_extension(None, tag) == f"[SAVE]\nsave_file_extension = {tag}\n"
    for bad in ("co2", "sl2", "x"):
        try:
            coop.with_save_extension(ini, bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_coop_save_source():
    s = "NR_AP_v" + "a" * 64 + "_1"
    t = coop.seed_save_tag(s)
    every = {f"NR0000.{t}", f"{s}.{t}", f"{s}.sl2", "NR0000.co2", "NR0000.sl2"}
    assert coop.coop_save_source(s, t, every, True) == ("keep", f"NR0000.{t}")
    assert coop.coop_save_source(s, t, every - {f"NR0000.{t}"}, True) == ("promote", f"{s}.{t}")
    assert coop.coop_save_source(s, t, {f"{s}.sl2", "NR0000.co2"}, True) == ("copy", f"{s}.sl2")
    assert coop.coop_save_source(s, t, {"NR0000.sl2", "NR0000.co2", f"{s}.co2"}, True) == ("template", "")
    assert coop.coop_save_source(s, t, set(), False) == ("new", "")
    for bad, ext in (("NR0000", t), ("nr0000", t), ("Other", t), (s, "co2"), (s, "sl2")):
        try:
            coop.coop_save_source(bad, ext, set(), True)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_coop_profile_text():
    s = "NR_AP_v" + "a" * 64 + "_1"
    text = coop.coop_profile_text(s, r"C:\x\nrsc.dll", r"C:\y\nr_ap_client.dll", '[[packages]]\nid = "p"\n\n')
    assert text.index("nrsc.dll") < text.index("nr_ap_client.dll") and "load_early = true" in text
    assert "start_online" not in text and "nrpause" not in text
    assert f'savefile = "{s}.co2"' in text and ".sl2" not in text  # never the solo seed save (2026-11-28, PC 1)
    assert f'savefile = "{s}.coop5"' in coop.coop_profile_text(s, "a", "b", ext="coop5")
    for bad_save, bad_ext in (("NR0000", "co2"), (s, "sl2"), (s, "SL2"), (s, "c.o2"), (s, ""), (s, "x" * 121)):
        try:
            coop.coop_profile_text(bad_save, "a", "b", ext=bad_ext)
            raise AssertionError(f"accepted {bad_save!r} / {bad_ext!r}")
        except ValueError:
            pass


def test_coop_save_written():
    s, t0 = "NR_AP_vx_1", 1000.0
    t = coop.seed_save_tag(s)
    old = {f"NR0000.{t}": 10.0, f"{s}.{t}": 10.0, "NR0000.co2": 10.0, f"{s}.sl2": 10.0, "NR0000.sl2": 2000.0}
    assert coop.coop_save_written(old, s, t, t0) == []  # nothing written since launch; NR0000.sl2 never counts
    assert coop.coop_save_written({**old, f"NR0000.{t}": 1001.0}, s, t, t0) == [("seed", f"NR0000.{t}")]
    assert coop.coop_save_written({**old, f"{s}.{t}": 1001.0}, s, t, t0) == [("seed", f"{s}.{t}")]  # me3 redirect
    assert coop.coop_save_written({**old, "NR0000.co2": 1000.0}, s, t, t0) == [("shared", "NR0000.co2")]
    assert coop.coop_save_written({f"{s}.sl2": 1500.0}, s, t, t0) == [("solo", f"{s}.sl2")]


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
