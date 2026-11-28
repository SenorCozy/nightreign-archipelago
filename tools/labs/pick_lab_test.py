"""In-game Armory pick (Small Jar Bazaar talk menu): a pick must change the loadout exactly once, even when the
in-game client drops out while its flag is being reset, or the companion stops in the middle.

  <ap venv python> pick_lab_test.py <ap src> <state dir> base|work      (run_lab.py runs it for both)
base: scenarios marked BUG must reproduce; work: all must pass.
Setup follows tools/tests/talkmenu_test.py (fake in-game client, real NightreignContext.sync_talkmenu).
"""
import asyncio
import os
import shutil
import sys
import urllib.parse

os.environ["NIGHTREIGN_AP_DIR"] = sys.argv[2]
shutil.rmtree(sys.argv[2], ignore_errors=True)
sys.path.insert(0, sys.argv[1])
VARIANT = sys.argv[3]
from worlds.nightreign import client as C, armory, mappage, talkmenu, LOCATION_TABLE, SHOP_AP_SLOTS  # noqa: E402
from worlds.nightreign.armory_data import ARMORY_GOODS, ARMORY_TALISMANS, ARMORY_WEAPONS  # noqa: E402

flags, rows, state = {}, {}, {}
W = sorted(ARMORY_WEAPONS)[:3]
received = [f"Armory: {ARMORY_WEAPONS[g][0]}" for g in W] + ["Armory Slot", "Armory Slot"]
MODE = {"set": "ok", "read_one": "ok"}   # set: ok / fail (no answer, no effect) / noop (old client) / crash
RESULTS = []


async def dll(path):
    if path.startswith("/flags?ids="):
        ids = path.split("=", 1)[1].split(",")
        if len(ids) == 1 and MODE["read_one"] == "fail":
            return None
        return ",".join(f"{i}={flags.get(int(i), 0)}" for i in ids)
    if path.startswith("/set?"):
        q = dict(p.split("=") for p in path.split("?", 1)[1].split("&"))
        fid = int(q["id"])
        if fid in PICK_FLAGS:
            if MODE["set"] == "fail":
                return None
            if MODE["set"] == "noop":
                return '{"ok":true}'
            if MODE["set"] == "crash":
                raise SystemExit("companion stopped")
        flags[fid] = int(q["v"])
        return '{"ok":true}'
    if path.startswith("/paramsetmany?"):
        q = dict(p.split("=", 1) for p in path.split("?", 1)[1].split("&"))
        items = q["w"].split(";")
        for item in items:
            r, o, _k, v = item.split(".")
            rows[(int(r), int(o))] = int(v)
        return '{"ok":true,"done":%d}' % len(items)
    if path == "/hero":
        return '{"ok":true,"hero":1}'
    if path == "/status":
        return '{"flag_man":"0x1234"}'
    return '{"ok":true}'


def _get(path, timeout=3.0):
    return '{"ok":true,"tables":1,"text":"x"}'


C._get = _get
api = armory.Armory(received_names=lambda: received, slot_data=lambda: {"armory": True, "armory_starting_slots": 0},
                    load_state=lambda: state, save_state=lambda st: state.update(st),
                    heroes=lambda: [(1, "Wylder")])
mappage.ARMORY_API = api


class Ctx(C.NightreignContext):
    def __init__(self):
        pass


bz = SHOP_AP_SLOTS["bazaar"][2]
ctx = Ctx()
ctx.slot = 1
ctx.slot_data = {"shop_ap": {"bazaar": {"block": 10000, "flags": bz[:1], "goods": 66, "price": 1000}}}
ctx.location_flags = {LOCATION_TABLE["Small Jar Bazaar: Archipelago Item 1"]: bz[0]}
ctx.checked_locations = set()
ctx.locations_info = {}
ctx.shop_assigned, ctx.shop_texts, ctx.shop_icons, ctx.shop_text_failed = {}, {}, False, False
ctx.talkmod_launched, ctx.talk_written, ctx.talk_labels_done = True, {}, False
ctx.overlay_queue = []
ctx.dll = dll
ctx.server_seed_name = "T"
ctx.shop_session, ctx.shop_touched = None, set()
R0 = talkmenu.PAGE_ROWS["weapon"][0]
PICK = talkmenu.ROW_FLAG[R0]
PICK_FLAGS = set(range(PICK, PICK + 10))


def record(name, ok, detail, bug_in_base=True):
    RESULTS.append((name, ok, bug_in_base))
    print(f"{'ok  ' if ok else 'BUG '} {name}: {detail}")


def reset(restart=False):
    state.clear()
    MODE.update(set="ok", read_one="ok")
    ctx.overlay_queue.clear()
    for f in PICK_FLAGS:
        flags[f] = 0
    if restart:  # a restarted companion has none of the in-memory pick bookkeeping
        for k in ("armory_stuck", "armory_unconfirmed"):
            ctx.__dict__.pop(k, None)


async def sync():
    try:
        await ctx.sync_talkmenu()
    except SystemExit:
        return "stopped"


def loadout():
    return api.loadouts().get(1, {})


async def run():
    await ctx.sync_talkmenu()  # writes the Armory rows
    assert flags[talkmenu.ARMORY_MENU_FLAG] == 1

    reset()
    flags[PICK] = 1
    await sync()
    await sync()
    record("normal pick: in once", loadout() == {"R2": W[0]} and flags[PICK] == 0 and len(ctx.overlay_queue) == 1,
           f"loadout {loadout()}", bug_in_base=False)

    reset()
    flags[PICK] = 1
    MODE.update(set="fail", read_one="fail")   # in-game client drops out while the pick's flag is reset
    await sync()
    MODE.update(set="ok", read_one="ok")       # ... and is back for the next sync
    await sync()
    await sync()
    record("in-game client drops out during the reset: still in once", loadout() == {"R2": W[0]},
           f"loadout {loadout()} after {len(ctx.overlay_queue)} message(s) "
           f"({' / '.join(m.split('(')[0].strip() for m, _k in ctx.overlay_queue)})")

    reset()
    flags[PICK] = 1
    MODE.update(read_one="fail")               # the reset lands but its read-back is lost
    await sync()
    MODE.update(read_one="ok")
    await sync()
    await sync()
    record("reset lands, read-back lost: still in once", loadout() == {"R2": W[0]} and flags[PICK] == 0,
           f"loadout {loadout()}, messages {len(ctx.overlay_queue)}", bug_in_base=False)

    reset()
    flags[PICK] = 1
    MODE.update(set="crash")                   # companion stops in the middle of the pick
    stopped = await sync()
    MODE.update(set="ok")                      # restart: loadout and game flags stay, in-memory bookkeeping is gone
    for k in ("armory_stuck", "armory_unconfirmed"):
        ctx.__dict__.pop(k, None)
    await sync()
    await sync()
    record("companion stops mid-pick, restarts: in once", stopped == "stopped" and loadout() == {"R2": W[0]},
           f"loadout after restart {loadout()}")

    reset()
    flags[PICK] = 1
    MODE.update(set="noop")                    # old in-game client: the flag can't be cleared
    for _ in range(3):
        await sync()
    record("old in-game client (flag stays up): applied once, then ignored", loadout() == {"R2": W[0]}
           and len(ctx.overlay_queue) == 1, f"loadout {loadout()}, messages {len(ctx.overlay_queue)}",
           bug_in_base=False)

    reset(restart=True)
    flags[PICK] = 1
    await sync()
    flags[PICK] = 1                            # the player takes it again: put back
    await sync()
    record("taking it again puts it back", loadout() == {} and len(ctx.overlay_queue) == 2,
           f"loadout {loadout()}", bug_in_base=False)


asyncio.run(run())
if VARIANT == "base":
    wrong = [n for n, ok, bug in RESULTS if ok == bug]
    print(f"\nbase: {sum(1 for _, ok, bug in RESULTS if bug and not ok)} bugs reproduced"
          + (f"; unexpected: {wrong}" if wrong else ""))
else:
    wrong = [n for n, ok, _b in RESULTS if not ok]
    print(f"\nwork: {len(RESULTS) - len(wrong)}/{len(RESULTS)} pass" + (f"; failing: {wrong}" if wrong else ""))
sys.exit(1 if wrong else 0)
