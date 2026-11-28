"""Relic Builder token lab: one token from AP receipt to crafted relic, then duplicates, reconnect, failed crafts,
lost answers and the sync-loop race, against the CURRENT code (base/) and the staged fix (work/).

  python -I -B staging/relic-builder-lab/run_lab.py        (installs each variant into the private AP copy, runs this)
  <ap venv python> relic_lab_test.py <ap src> <state dir> base|work

base: every scenario marked BUG is expected to reproduce (exit 0 when they all do).
work: every scenario must pass.
"""
import asyncio
import http.server
import inspect
import json
import os
import shutil
import socket
import sys
import threading
import time
from pathlib import Path

SRC, STATE, VARIANT = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
os.environ["NIGHTREIGN_AP_DIR"] = str(STATE)
sys.path.insert(0, SRC)
os.chdir(SRC)
from CommonClient import CommonContext, process_server_cmd  # noqa: E402
from NetUtils import NetworkItem  # noqa: E402
from worlds.nightreign import client, relics  # noqa: E402
from worlds.nightreign.relic_data import RELIC_EFFECTS  # noqa: E402

ITEM = {v: k for k, v in client.ID_TO_ITEM.items()}
SD = {"relic_mode": "relic_builder", "relic_build_murk_cost": 15000}
GROUP = "Attack Power"
EFFECTS = [e for e, (_l, g, _c) in RELIC_EFFECTS.items() if g == GROUP][:1]
NEW = "load_journal" in inspect.signature(relics.RelicBuilder).parameters
RESULTS = []


def record(name, fixed_when, detail, bug_in_base=True):
    """fixed_when: True if behaviour is correct. base expects False for BUG scenarios, work expects True."""
    RESULTS.append((name, fixed_when, bug_in_base, detail))
    print(f"{'ok  ' if fixed_when else 'BUG '} {name}: {detail}")


class FakeDLL:
    """The in-game client: relics actually created, Murk balance, and how the answer travels back."""

    def __init__(self):
        self.created, self.murk, self.mode, self.during = [], 40000, "ok", None

    def handle(self, path):
        """-> (what the game did, reply kind): kind ok / reject / down / lost."""
        mode = self.mode
        if mode == "down":
            return "refused", None
        if path.startswith("/give_relic"):
            if mode == "reject":
                return "answer", json.dumps({"ok": False, "error": "relic functions not found"})
            if mode == "lost_before":  # timed out before the game acted
                return "unknown", None
            self.created.append(path)
            if self.during:
                self.during()
            body = json.dumps({"ok": True, "handle": f"0x{len(self.created)}", "read_back": {}})
            return ("unknown", None) if mode == "lost_after" else ("answer", body)
        if path.startswith("/murk?spend="):
            n = int(path.split("=")[1])
            if n > self.murk:
                return "answer", json.dumps({"ok": False, "murk": self.murk, "error": "not enough Murk"})
            self.murk -= n
            if self.during:
                self.during()
            return ("unknown", None) if mode == "lost_after" else ("answer", json.dumps({"ok": True, "murk": self.murk}))
        if path == "/murk":
            return "answer", json.dumps({"ok": True, "murk": self.murk})
        return "answer", "{}"

    def get(self, path):  # the client's _get: None for any failure
        kind, body = (self.handle(path) if path != "/murk" or self.mode != "down" else ("refused", None))
        return body if kind == "answer" else None

    def request(self, path):
        if path == "/murk":  # balance reads always get through in these scenarios
            return "answer", 200, json.dumps({"ok": True, "murk": self.murk})
        kind, body = self.handle(path)
        return (kind, 200 if kind == "answer" else None, body)


def fresh(name):
    d = STATE / name
    shutil.rmtree(d, ignore_errors=True)
    os.environ["NIGHTREIGN_AP_DIR"] = str(d)
    client.INSTALL_DIR = d
    return "AP_LAB_" + name


def builder(save, received, dll):
    kw = dict(received_names=lambda: [client.ID_TO_ITEM.get(i.item, "") for i in received()], slot_data=lambda: SD,
              load_state=lambda: client.load_state(save), save_state=lambda st: client.save_state(save, st),
              dll_get=dll.get)
    if NEW:  # the client wiring staged in work/client.py
        kw.update(load_journal=lambda: client.load_state(save + ".relics"),
                  save_journal=lambda st: client.save_state(save + ".relics", st), dll_request=dll.request)
    return relics.RelicBuilder(**kw)


def items(*names):
    return [NetworkItem(ITEM[n], 0, 1, 0) for n in names]


LOOP = asyncio.new_event_loop()
asyncio.set_event_loop(LOOP)
run = LOOP.run_until_complete


async def _context():
    return CommonContext(None, None)


def ctx_with(*names):
    ctx = run(_context())
    run(process_server_cmd(ctx, {"cmd": "ReceivedItems", "index": 0, "items": items(*names)}))
    return ctx


def counts(b):
    return b.snapshot(with_murk=False)["counts"]


def trace():
    save = fresh("trace")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    c0 = counts(b)
    r = b.craft("Burning", EFFECTS)
    c1 = counts(b)
    files = sorted(p.name for p in (STATE / "trace" / "state").glob("*.json"))
    ok = c0["available"] == 1 and r["ok"] and len(dll.created) == 1 and c1 == {"received": 1, "bought": 0, "used": 1,
                                                                               "available": 0}
    record("trace: one receipt -> one craft", ok, f"before {c0}, craft ok={r['ok']} {dll.created[:1]}, after {c1}, "
           f"journal files {files}", bug_in_base=False)


def duplicates():
    save = fresh("dup")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    pkt = {"cmd": "ReceivedItems", "index": 0, "items": items("Relic Build", "Relic Effects: " + GROUP)}
    run(process_server_cmd(ctx, dict(pkt)))          # the same packet again (index 0 = full resend)
    stale = {"cmd": "ReceivedItems", "index": 1, "items": items("Relic Build")}
    run(process_server_cmd(ctx, stale))              # a stale partial resend: index != len -> Sync, ignored
    a = counts(b)["available"]
    run(process_server_cmd(ctx, {"cmd": "ReceivedItems", "index": 2, "items": items("Relic Build")}))
    record("duplicate receipts count once; a real second copy counts", a == 1 and counts(b)["available"] == 2,
           f"after resends {a}, after a genuine second copy {counts(b)['available']}", bug_in_base=False)


def reconnect():
    save = fresh("reconnect")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    b.craft("Burning", EFFECTS)
    ctx.reset_server_state()                                  # disconnect: received list is empty
    gap = b.craft("Burning", EFFECTS)
    b2 = builder(save, lambda: ctx.items_received, dll)       # Connected builds a new RelicBuilder
    run(process_server_cmd(ctx, {"cmd": "ReceivedItems", "index": 0,
                                         "items": items("Relic Build", "Relic Build", "Relic Effects: " + GROUP)}))
    c = counts(b2)
    record("reconnect keeps spent builds spent", not gap["ok"] and c["used"] == 1 and c["available"] == 1
           and len(dll.created) == 1, f"craft while disconnected ok={gap['ok']}; after reconnect {c}", bug_in_base=False)


def failed_definite():
    save = fresh("failed")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    out = []
    for mode in ("reject", "down"):
        dll.mode = mode
        out.append(b.craft("Burning", EFFECTS)["ok"])
    dll.mode = "ok"
    retry = b.craft("Burning", EFFECTS)
    c = counts(b)
    record("refused / rejected craft spends nothing; the retry makes one relic", out == [False, False] and retry["ok"]
           and len(dll.created) == 1 and c["used"] == 1, f"failures {out}, retry ok={retry['ok']}, relics "
           f"{len(dll.created)}, {c}", bug_in_base=False)


def lost_answer():
    save = fresh("lost")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    dll.mode = "lost_after"                                   # the game made the relic; its answer never came back
    first = b.craft("Burning", EFFECTS)
    dll.mode = "ok"
    retry = b.craft("Burning", EFFECTS)                       # the player presses Craft again
    if NEW and first.get("pending"):
        b.resolve(True)
    c = counts(b)
    record("lost answer + retry: one token can't make two relics", len(dll.created) == 1 and c["used"] == 1,
           f"first ok={first['ok']} pending={bool(first.get('pending'))}, retry ok={retry['ok']}: {len(dll.created)} "
           f"relics for {c['received']} build(s), {c}")
    if NEW:  # with builds to spare, a retry while the first answer is open must wait for the player's answer
        save = fresh("lost3")
        dll = FakeDLL()
        ctx3 = ctx_with("Relic Build", "Relic Build", "Relic Effects: " + GROUP)
        b = builder(save, lambda: ctx3.items_received, dll)
        dll.mode = "lost_after"
        b.craft("Burning", EFFECTS)
        dll.mode = "ok"
        retry = b.craft("Burning", EFFECTS)
        held = (len(dll.created), counts(b)["available"])
        b.resolve(True)
        after = b.craft("Burning", EFFECTS)
        record("spare builds: a retry waits until the open craft is answered", not retry["ok"] and held == (1, 1)
               and after["ok"] and len(dll.created) == 2 and counts(b)["used"] == 2,
               f"retry ok={retry['ok']} (relics, available) = {held}; after 'It arrived' craft ok={after['ok']}",
               bug_in_base=False)
    if NEW:  # the other answer: the request died before the game acted -> the build comes back
        save = fresh("lost2")
        dll = FakeDLL()
        b = builder(save, lambda: ctx.items_received, dll)
        dll.mode = "lost_before"
        p = b.craft("Burning", EFFECTS)
        mid = counts(b)
        r = b.resolve(False)
        dll.mode = "ok"
        again = b.craft("Burning", EFFECTS)
        record("lost before the game acted: 'did not arrive' returns the build", p.get("pending") and
               mid["available"] == 0 and r["ok"] and again["ok"] and len(dll.created) == 1,
               f"reserved {mid}, resolve {r}, then craft ok={again['ok']}", bug_in_base=False)


def sync_race():
    save = fresh("race")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    sync_state = client.load_state(save)                      # client sync: state = load_state(save_name) (l.1245)
    b.craft("Burning", EFFECTS)                               # map page thread crafts meanwhile
    sync_state["change_seq"] = 5
    client.save_state(save, sync_state)                       # ... save_state(save_name, state) (l.1467)
    second = b.craft("Burning", EFFECTS)
    c = counts(b)
    record("sync loop saving its older copy can't refund a craft", len(dll.created) == 1 and not second["ok"],
           f"after the sync save {c}; second craft ok={second['ok']}: {len(dll.created)} relics from 1 build")


def reverse_race():
    save = fresh("reverse")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    client.save_state(save, {"change_seq": 10})

    def sync_commits():                                       # the sync loop commits while /give_relic is in flight
        st = client.load_state(save)
        st["change_seq"] = 11
        client.save_state(save, st)
    dll.during = sync_commits
    b.craft("Burning", EFFECTS)
    seq = client.load_state(save).get("change_seq")
    record("a craft can't undo the sync loop's save made during it", seq == 11, f"change_seq after craft = {seq} "
           "(10 = the change-log cursor rewound, its events replay)")


def buy_lost():
    save = fresh("buy")
    dll = FakeDLL()
    ctx = ctx_with("Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    start = dll.murk
    dll.mode = "lost_after"                                   # Murk spent, answer lost
    first = b.buy()
    dll.mode = "ok"
    retry = b.buy() if not first["ok"] else {"ok": None}
    c = counts(b)
    spent = start - dll.murk
    record("lost answer on a purchase: Murk is never spent twice for one build", spent == 15000 * c["bought"],
           f"first ok={first['ok']}, retry ok={retry['ok']}: spent {spent} Murk for {c['bought']} build(s)")
    if NEW:
        save = fresh("buy2")
        dll = FakeDLL()
        b = builder(save, lambda: ctx.items_received, dll)
        dll.mode = "lost_after"
        dll.during = lambda: setattr(dll, "murk", dll.murk + 1234)  # a pickup lands at the same moment
        p = b.buy()
        dll.during = None
        blocked = b.craft("Burning", EFFECTS)
        r = b.resolve(True)
        record("balance can't settle it -> pending, player answers", p.get("pending") and not blocked["ok"] and
               r["ok"] and counts(b)["bought"] == 1, f"buy pending={bool(p.get('pending'))}, resolve -> "
               f"{counts(b)}", bug_in_base=False)


def buy_race():
    save = fresh("buyrace")
    dll = FakeDLL()
    ctx = ctx_with("Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    sync_state = client.load_state(save)
    b.buy()
    client.save_state(save, sync_state)
    c = counts(b)
    record("sync loop can't erase a purchase (Murk gone, build lost)", c["bought"] == 1,
           f"after the sync save {c}, Murk {dll.murk}")


def crash_window():
    if not NEW:
        return
    save = fresh("crash")
    dll = FakeDLL()
    ctx = ctx_with("Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)

    def companion_dies(path):
        raise KeyboardInterrupt  # the companion process stops between the reservation and the game's answer
    b.dll_request = companion_dies
    try:
        b.craft("Burning", EFFECTS)
    except KeyboardInterrupt:
        pass
    b2 = builder(save, lambda: ctx.items_received, dll)       # companion restarted
    snap = b2.snapshot(with_murk=False)
    blocked = b2.craft("Burning", EFFECTS)
    b2.resolve(False)
    again = b2.craft("Burning", EFFECTS)
    record("companion stops mid-craft: the build stays reserved and is asked about after restart",
           snap["pending"] and snap["counts"]["available"] == 0 and not blocked["ok"] and again["ok"]
           and len(dll.created) == 1, f"after restart {snap['counts']} pending={bool(snap['pending'])}; "
           f"after 'did not arrive' craft ok={again['ok']}", bug_in_base=False)


def migration():
    if not NEW:
        return
    save = fresh("migrate")
    dll = FakeDLL()
    client.save_state(save, {"relic_builds_used": 2, "relic_builds_bought": 1, "relic_history": [{"shell": "x",
                                                                                                 "effects": []}],
                             "change_seq": 7})
    ctx = ctx_with("Relic Build", "Relic Build", "Relic Effects: " + GROUP)
    b = builder(save, lambda: ctx.items_received, dll)
    c = counts(b)
    client.save_state(save, {"relic_builds_used": 0, "change_seq": 8})  # the sync loop's stale copy later
    c2 = counts(builder(save, lambda: ctx.items_received, dll))
    record("existing seeds: counters move to the relic journal once", c == c2 == {"received": 2, "bought": 1,
                                                                                  "used": 2, "available": 1},
           f"first {c}, after a stale main-state save {c2}", bug_in_base=False)


def http_classes():
    if not NEW:
        return

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/slow"):
                time.sleep(1.5)
            code, body = (403, b"writes disabled") if self.path.startswith("/deny") else (200, b'{"ok":true}')
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    closed = f"http://127.0.0.1:{s.getsockname()[1]}"
    s.close()
    call = relics.http_request(base, timeout=0.5)
    got = [call("/ok")[:2], call("/deny")[:2], call("/slow")[0], relics.http_request(closed, 0.5)("/x")[0]]
    srv.shutdown()
    want = [("answer", 200), ("answer", 403), "unknown", "refused"]
    outs = [relics._outcome(("answer", 200, '{"ok":true}'))[0], relics._outcome(("answer", 403, "writes disabled"))[0],
            relics._outcome(("answer", 200, "garbage"))[0], relics._outcome(("answer", 200, '{"ok":false}'))[0]]
    record("http_request tells answered / refused / lost apart", got == want and outs == ["done", "failed", "unknown",
                                                                                          "failed"],
           f"{got}; outcomes {outs}", bug_in_base=False)


for f in (trace, duplicates, reconnect, failed_definite, lost_answer, sync_race, reverse_race, buy_lost, buy_race,
          crash_window, migration, http_classes):
    f()

if VARIANT == "base":
    wrong = [n for n, ok, bug, _ in RESULTS if ok == bug]
    print(f"\nbase: {sum(1 for _, ok, bug, _ in RESULTS if bug and not ok)} bugs reproduced"
          + (f"; unexpected: {wrong}" if wrong else ""))
else:
    wrong = [n for n, ok, _b, _ in RESULTS if not ok]
    print(f"\nwork: {len(RESULTS) - len(wrong)}/{len(RESULTS)} pass" + (f"; failing: {wrong}" if wrong else ""))
sys.exit(1 if wrong else 0)
