"""Armory shared state-file race: the client's sync loop loads the whole per-seed state, awaits the game, then saves
its older copy (client.py sync_counters ~1245 -> ~1467). A loadout saved from the map page meanwhile is undone.

  python -I -B staging/armory-state-lab/run_lab.py --ap <private Archipelago copy>
  <ap venv python> armory_lab_test.py <ap src> <state dir> base|work
base: scenarios marked BUG must reproduce; work: all must pass.
"""
import inspect
import os
import shutil
import sys
from pathlib import Path

SRC, STATE, VARIANT = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
os.environ["NIGHTREIGN_AP_DIR"] = str(STATE)
sys.path.insert(0, SRC)
os.chdir(SRC)
from worlds.nightreign import armory, client  # noqa: E402

NEW = "load_journal" in inspect.signature(armory.Armory).parameters
RECEIVED = ["Armory: Blasphemous Blade", "Armory: Wending Grace", "Armory: Fire Pot", "Armory Slot", "Wylder"]
SD = {"armory": True, "armory_starting_slots": 2, "armory_main_hand": False, "armory_loadout_reset": True}
HEROES = lambda: [(1, "Wylder"), (5, "Raider")]  # noqa: E731
PICK = {"R2": 3140000, "I1": 700}
RESULTS = []


def record(name, ok, detail, bug_in_base=True):
    RESULTS.append((name, ok, bug_in_base))
    print(f"{'ok  ' if ok else 'BUG '} {name}: {detail}")


def fresh(name):
    d = STATE / name
    shutil.rmtree(d, ignore_errors=True)
    client.INSTALL_DIR = d
    return "AP_LAB_" + name


def make(save):
    kw = dict(received_names=lambda: RECEIVED, slot_data=lambda: SD, load_state=lambda: client.load_state(save),
              save_state=lambda st: client.save_state(save, st), heroes=HEROES)
    if NEW:  # the wiring staged in work/client.py
        kw.update(load_journal=lambda: client.load_state(save + ".armory"),
                  save_journal=lambda st: client.save_state(save + ".armory", st))
    return armory.Armory(**kw)


def page_race():
    save = fresh("page")
    a = make(save)
    sync_state = client.load_state(save)                 # sync loop: state = load_state(save_name)
    v0 = a.version
    r = a.save(1, PICK)                                  # player picks on the Armory page meanwhile
    sync_state["change_seq"] = 5
    client.save_state(save, sync_state)                  # sync loop: save_state(save_name, state)
    got = make(save).effective().get(1, {})
    record("a page pick survives the sync loop's save", r["ok"] and got == PICK and a.version == v0 + 1,
           f"saved ok={r['ok']}, after the sync save Wylder's loadout = {got}")


def reset_race():
    save = fresh("reset")
    a = make(save)
    a.save(1, PICK)
    sync_state = client.load_state(save)
    cleared = a.clear_all()                              # armory_loadout_reset on return to the Hold
    client.save_state(save, sync_state)
    got = make(save).effective().get(1, {})
    record("an after-expedition reset stays reset", cleared and got == {},
           f"clear_all={cleared}, after the sync save Wylder's loadout = {got} (non-empty = applied to the next run)")


def main_untouched():
    if not NEW:
        return
    save = fresh("main")
    client.save_state(save, {"change_seq": 10})
    a = make(save)
    a.journal()
    before = client.load_state(save)
    a.save(1, PICK)
    a.clear_all()
    record("the Armory no longer writes the main state file", client.load_state(save) == before,
           f"main state stays {before}", bug_in_base=False)


def migration():
    if not NEW:
        return
    save = fresh("migrate")
    client.save_state(save, {"armory_loadout": {"5": {"R2": 3140000}}, "change_seq": 3})
    first = make(save).effective()
    client.save_state(save, {"armory_loadout": {}, "change_seq": 4})  # a stale main-state save later
    second = make(save).effective()
    record("existing seeds: loadouts move to the Armory journal once", first == second == {5: {"R2": 3140000}},
           f"first {first}, after a stale main save {second}", bug_in_base=False)


def reconnect():
    save = fresh("reconnect")
    a = make(save)
    a.save(5, {"R2": 3140000})
    b = make(save)                                       # Connected builds a new Armory
    record("reconnect keeps the loadout", b.effective() == {5: {"R2": 3140000}}, f"{b.effective()}",
           bug_in_base=False)


def toggle_path():
    save = fresh("toggle")
    a = make(save)
    ok, msg = a.toggle(1, "goods", 700)
    again, msg2 = a.toggle(1, "goods", 700)
    record("in-game pick then pick again: in, then back out", ok and again and make(save).effective().get(1) == {},
           f"{msg} / {msg2}", bug_in_base=False)


for f in (page_race, reset_race, main_untouched, migration, reconnect, toggle_path):
    f()
if VARIANT == "base":
    wrong = [n for n, ok, bug in RESULTS if ok == bug]
    print(f"\nbase: {sum(1 for _, ok, bug in RESULTS if bug and not ok)} bugs reproduced"
          + (f"; unexpected: {wrong}" if wrong else ""))
else:
    wrong = [n for n, ok, _b in RESULTS if not ok]
    print(f"\nwork: {len(RESULTS) - len(wrong)}/{len(RESULTS)} pass" + (f"; failing: {wrong}" if wrong else ""))
sys.exit(1 if wrong else 0)
