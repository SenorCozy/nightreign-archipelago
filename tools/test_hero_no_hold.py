"""0.0.122: the Hero Builder never holds a skill/ultimate by itself; Empty = the Nightfarer's own; the editor is pre-filled.

Dev AP venv: python -I -B tools/test_hero_no_hold.py <Archipelago-src> [<apworld parent dir>]
Default APWorld: this checkout's apworld/. Offline only: INSTALL_DIR and every DLL call are mocked.
Live case (PC 2, 0.0.120): ability_locks off, skill/ultimate unlocks inherit, Hero Builder default categories, slots
Empty -> GET /abilities showed skill_lock flag, ult_lock zero (both disabled).
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
APWORLD = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else ROOT / "apworld"
os.environ["AP_TEST_WORLDS"] = "generic"
os.environ["SKIP_REQUIREMENTS_UPDATE"] = "1"
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(APWORLD.resolve()))
from worlds.nightreign import client, herobuilder as rules
from worlds.nightreign.game_data import NIGHTFARERS
from worlds.nightreign.hero_session import HeroSession

assert Path(client.__file__).resolve().is_relative_to(APWORLD.resolve()), client.__file__
SEED = "no-hold-seed"
HOLD = client.ABILITY_HOLD_DEFAULT
OFF = "/abilities?skill_lock=off&ult_lock=off"
HELD = f"/abilities?skill_lock={HOLD['skill']}&ult_lock={HOLD['ult']}"
GATES_OFF = {"skill": "off", "ultimate": "off", "passive": "off"}


def hero_id(name):
    return [n.name for n in NIGHTFARERS].index(name) + 1


class Harness:
    def __init__(self, tmp, slot_data, received=(), hero="Wylder", api=None):
        self.sent, self.received, self.hero = [], set(received), hero
        self.ctx = SimpleNamespace(slot_data=slot_data, hero_builder=api, dll=self.dll,
                                   received_names=lambda: set(self.received), ability_sent=None,
                                   builder_holds_active=False, server_seed_name=SEED, team=0, slot=1,
                                   overlay_queue=[], trial_for_process=lambda nonce: None)
        self.ctx.announce_ability_holds = lambda *a: client.NightreignContext.announce_ability_holds(self.ctx, *a)
        self.tmp = tmp

    async def dll(self, path):
        self.sent.append(path)
        if path == "/herotrial":
            return ""
        if path == "/hero":
            return json.dumps({"hero": hero_id(self.hero)})
        return '{"ok":true}'

    def sync(self):
        with patch.object(client, "INSTALL_DIR", Path(self.tmp)):
            asyncio.run(client.NightreignContext.sync_abilities(self.ctx))
        return [p for p in self.sent if p.startswith("/abilities")]


def session(tmp, config, received=()):
    api = HeroSession(config, SEED, 0, 1, Path(tmp) / "state", read_area=lambda: "hold")
    api.update_receipts(received)
    return api


def rows(snapshot, kind, part):
    return [r.split("\t")[2:] for r in snapshot.splitlines() if r.startswith(f"{kind}\t{part}\t")]


class NoBuilderHold(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())

    def test_fieldguide_uses_borrowed_guide_for_the_confirmed_trial(self):
        from worlds.nightreign import hero_package

        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER, rules.ALL_PARTS, access="all_unlocked")
        api = session(self.tmp, cfg, {"Revenant"})
        api.saved.update(appearance="Revenant", movement="Revenant", skill="Recluse",
                         ultimate="Guardian", loadout="Raider")
        h = Harness(self.tmp, {"hero_builder": cfg}, {"Revenant"}, "Revenant", api)
        nonce = "f" * 64
        recipe = hero_package._recipe(SEED, 0, 1, cfg, api.saved)
        ticket = hero_package.TrialTicket(nonce, hero_package._runtime_recipe_hash(recipe),
                                          ("passive", "skill", "ultimate", "movement"), Path(self.tmp), "Revenant")
        h.ctx.trial_for_process = lambda _: ticket
        token = ""
        async def dll(path):
            return token if path == "/herotrial" else await h.dll(path)
        h.ctx.dll = dll
        # Give every input field a unique value, so copying the wrong donor or
        # guide slot is visible even if the displayed icons happen to match.
        edits = {}
        writes = []
        async def read(table, row, offsets):
            return {o: edits.get((table, row, o), row * 1000 + o) for o in offsets}
        async def write(table, fields):
            for row, off, kind, value in fields:
                self.assertEqual(kind, "u32")
                edits[table, row, off] = value
            writes.append(table)
            return True
        h.ctx._param_words, h.ctx.param_writes = read, write
        h.sync()
        self.assertFalse(edits)
        token = nonce
        h.sync()
        expected = {}
        for offset in (0x1C, 0x20, 0x24, 0x8C, 0xA0):
            expected["HeroParam", 6, offset] = 7000 + offset
        for offset in (0x28, 0x2C, 0x30, 0x90, 0xA4):
            expected["HeroParam", 6, offset] = 2000 + offset
        for offset in (8, 12, 16):
            expected["HeroOperationExplanationParam", 601, offset] = 701000 + offset
            expected["HeroOperationExplanationParam", 602, offset] = 202000 + offset
        self.assertEqual(edits, expected)
        self.assertEqual(h.ctx.hero_guide_nonce, nonce)
        writes.clear()
        h.sync()
        self.assertFalse(writes)

    def test_passive_only_sync_reports_current_actor_on_first_sample_and_switch(self):
        from worlds.nightreign import hero_package

        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER, ["passive"], access="all_unlocked")
        api = session(self.tmp, cfg)
        h = Harness(self.tmp, {"hero_builder": cfg}, hero="Revenant", api=api)
        self.assertEqual(h.sync(), [])
        self.assertEqual(api.status["passive"], "Empty: Revenant's own passive remains active")
        self.assertEqual(h.sent.count("/hero"), 1)
        api.saved["passive"] = "Guardian"
        nonce = "a" * 64
        recipe = hero_package._recipe(SEED, 0, 1, cfg, api.saved)
        ticket = hero_package.TrialTicket(nonce, hero_package._runtime_recipe_hash(recipe),
                                          ("passive",), Path(self.tmp))
        h.ctx.trial_for_process = lambda _: ticket
        h.ctx.hero_guide_nonce = nonce
        async def dll(path):
            return nonce if path == "/herotrial" else await h.dll(path)
        h.ctx.dll = dll
        self.assertEqual(h.sync(), [])
        self.assertIn("Choose Wylder", api.status["passive"])
        self.assertIn("playing Revenant", api.status["passive"])
        h.hero = "Wylder"
        self.assertEqual(h.sync(), [])
        self.assertEqual(api.status["passive"], "This build loaded the selected passive for Wylder.")

    # ---- seeds without hero_builder never enter the Builder path ---------------------------------------------
    def test_no_hero_builder_locks_off_makes_no_game_call(self):
        h = Harness(self.tmp, {"ability_locks": "off", "ability_gates": GATES_OFF})
        self.assertEqual(h.sync(), [])
        self.assertEqual(h.sent, [])  # not even /hero or /herotrial
        self.assertEqual(h.ctx.overlay_queue, [])

    def test_no_hero_builder_per_nightfarer_still_locks_by_item(self):
        gates = {"skill": "per_nightfarer", "ultimate": "per_nightfarer", "passive": "off"}
        h = Harness(self.tmp, {"ability_locks": "per_nightfarer", "ability_gates": gates})
        self.assertEqual(h.sync(), [HELD])
        self.assertNotIn("/herotrial", h.sent)
        self.assertEqual([t for t, _ in h.ctx.overlay_queue],
                         ["Ability lock: Wylder's Character Skill locked until you receive Wylder's Character Skill",
                          "Ability lock: Wylder's Ultimate Art locked until you receive Wylder's Ultimate Art"])
        h.received.add("Wylder's Ultimate Art")
        with self.assertLogs(client.logger, "INFO") as logs:
            self.assertEqual(h.sync()[-1], f"/abilities?skill_lock={HOLD['skill']}&ult_lock=off")
        self.assertIn("Ability lock: Wylder's Ultimate Art released", "\n".join(logs.output))

    # ---- Hero Builder on, ability locks off: never held -------------------------------------------------------
    def test_pc2_live_case_empty_slots_locks_off_releases_both(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)  # legacy v1, default categories (PC2)
        api = session(self.tmp, cfg)
        sd = {"hero_builder": cfg, "ability_locks": "off", "ability_gates": GATES_OFF}
        h = Harness(self.tmp, sd, api=api)
        self.assertEqual(h.sync(), [OFF])
        self.assertEqual(api.status["skill"], "Empty: Wylder's own Character Skill (Claw Shot) is active")
        self.assertEqual(api.status["ultimate"], "Empty: Wylder's own Ultimate Art (Onslaught Stake) is active")
        self.assertEqual(api.status["passive"], "Empty: Wylder's own passive remains active")
        self.assertEqual(h.ctx.overlay_queue, [])  # nothing was ever locked

    def test_every_access_mode_and_hero_locks_off_never_holds(self):
        for access in (None, *rules.ACCESS_MODES):
            for nf in NIGHTFARERS:
                if nf.dlc:
                    continue
                with self.subTest(access=access, hero=nf.name):
                    cfg = rules.slot_config(nf.name, rules.BASE_ROSTER, rules.ALL_PARTS, access=access,
                                            ability_gates=GATES_OFF if access else None)
                    tmp = tempfile.mkdtemp(dir=self.tmp)
                    api = session(tmp, cfg)
                    h = Harness(tmp, {"hero_builder": cfg, "ability_locks": "off", "ability_gates": GATES_OFF},
                                api=api, hero=nf.name)
                    self.assertEqual(h.sync(), [OFF])

    def test_foreign_donor_without_trial_keeps_own_ability(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)
        guard = rules.component_item("skill", "Guardian")
        api = session(self.tmp, cfg, {guard})
        api.edit_draft(api.scope, str(api.revision), "skill", "Guardian")
        api.finish_draft(api.scope, str(api.revision), apply=True)
        h = Harness(self.tmp, {"hero_builder": cfg, "ability_locks": "off", "ability_gates": GATES_OFF},
                    received={guard}, api=api)
        self.assertEqual(h.sync(), [OFF])
        self.assertIn("Guardian's action will load on the next /launch", api.status["skill"])
        self.assertIn("Wylder's own Character Skill (Claw Shot) is active", api.status["skill"])

    def test_unknown_hero_with_locks_off_still_releases(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)
        api = session(self.tmp, cfg)
        h = Harness(self.tmp, {"hero_builder": cfg, "ability_locks": "off", "ability_gates": GATES_OFF}, api=api)

        async def title_screen(path):
            h.sent.append(path)
            return "" if path == "/herotrial" else ('{"hero":0}' if path == "/hero" else '{"ok":true}')
        h.ctx.dll = title_screen
        self.assertEqual(h.sync(), [OFF])

    # ---- Hero Builder on, ability locks on: the documented item locks ----------------------------------------
    def test_legacy_builder_per_nightfarer_locks_follow_component_items(self):
        gates = {"skill": "per_nightfarer", "ultimate": "per_nightfarer", "passive": "off"}
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)  # legacy: locks ceded to the component receipts
        api = session(self.tmp, cfg)
        h = Harness(self.tmp, {"hero_builder": cfg, "ability_locks": "per_nightfarer", "ability_gates": gates},
                    api=api)
        self.assertEqual(h.sync(), [HELD])
        self.assertEqual(api.status["skill"],
                         "Empty: Wylder's own Character Skill (Claw Shot) stays locked until you receive "
                         "Wylder's Character Skill")
        self.assertIn(("Ability lock: Wylder's Character Skill locked until you receive Wylder's Character Skill",
                       "hint"), h.ctx.overlay_queue)
        skill = rules.component_item("skill", "Wylder")
        h.received.add(skill)
        api.update_receipts({skill})
        self.assertEqual(h.sync()[-1], f"/abilities?skill_lock=off&ult_lock={HOLD['ult']}")
        self.assertIn(("Ability lock: Wylder's Character Skill released", "hint"), h.ctx.overlay_queue)
        self.assertEqual(api.status["skill"], "Empty: Wylder's own Character Skill (Claw Shot) is active")
        h.hero = "Raider"  # the lock follows whoever is played
        self.assertEqual(h.sync()[-1], HELD)
        self.assertEqual(api.own(), "Raider")

    def test_v3_global_locks_use_the_shared_items(self):
        gates = {"skill": "global", "ultimate": "global", "passive": "off"}
        cfg = rules.slot_config("Duchess", rules.BASE_ROSTER, access="all_unlocked", ability_gates=gates)
        api = session(self.tmp, cfg)
        h = Harness(self.tmp, {"hero_builder": cfg, "ability_locks": "global", "ability_gates": gates},
                    api=api, hero="Duchess")
        self.assertEqual(h.sync(), [HELD])
        h.received.add("Ultimate Art")
        self.assertEqual(h.sync()[-1], f"/abilities?skill_lock={HOLD['skill']}&ult_lock=off")
        self.assertIn("stays locked until you receive Character Skill", api.status["skill"])

    def test_skill_exempt_hero_is_never_skill_locked(self):
        gates = {"skill": "per_nightfarer", "ultimate": "off", "passive": "off"}
        cfg = rules.slot_config("Recluse", rules.BASE_ROSTER)
        api = session(self.tmp, cfg)
        h = Harness(self.tmp, {"hero_builder": cfg, "ability_locks": "per_nightfarer", "ability_gates": gates,
                               "skill_lock_exempt": ["Recluse"]}, api=api, hero="Recluse")
        self.assertEqual(h.sync(), [OFF])

    # ---- pre-filled editor -----------------------------------------------------------------------------------
    def test_editor_opens_prefilled_with_own_parts(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)
        api = session(self.tmp, cfg)
        snap = api.snapshot(editor=True)
        for part in ("passive", "skill", "ultimate", "loadout"):
            self.assertEqual(rows(snap, "selected", part), [["Wylder"]], part)
            self.assertEqual(rows(snap, "choice", part)[0][0], "Wylder")
            self.assertTrue(rows(snap, "choice", part)[0][1].startswith("Own: "), part)
        self.assertIn(["Wylder", "Own: Claw Shot"], rows(snap, "choice", "skill"))
        self.assertIn(["Wylder", "Own: Wylder starting equipment"], rows(snap, "choice", "loadout"))
        self.assertIn("draft\tclean", snap)

    def test_choosing_own_is_a_noop_and_needs_no_item(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)
        api = session(self.tmp, cfg)
        before = api.revision
        snap = api.edit_draft(api.scope, str(api.revision), "skill", "Wylder")
        self.assertIn("draft\tclean", snap)
        self.assertEqual(api.revision, before)
        api.finish_draft(api.scope, str(api.revision), apply=True)
        self.assertFalse(api.path.exists())  # nothing to apply, nothing written
        self.assertIsNone(api.selection()["skill"])

    def test_back_to_own_from_a_donor_clears_the_slot(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)
        guard = rules.component_item("skill", "Guardian")
        api = session(self.tmp, cfg, {guard})
        api.edit_draft(api.scope, str(api.revision), "skill", "Guardian")
        api.finish_draft(api.scope, str(api.revision), apply=True)
        self.assertEqual(rows(api.snapshot(editor=True), "selected", "skill"), [["Guardian"]])
        api.edit_draft(api.scope, str(api.revision), "skill", "Wylder")
        api.finish_draft(api.scope, str(api.revision), apply=True)
        self.assertIsNone(api.selection()["skill"])
        self.assertEqual(rows(api.snapshot(editor=True), "selected", "skill"), [["Wylder"]])

    def test_received_own_component_is_listed_once_and_stays_explicit(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER)
        own = rules.component_item("skill", "Wylder")
        api = session(self.tmp, cfg, {own})
        donors = [r[0] for r in rows(api.snapshot(editor=True), "choice", "skill")]
        self.assertEqual(donors.count("Wylder"), 1)

    def test_snapshot_invariants_match_the_overlay_parser(self):
        # hero_panel.rs rejects duplicate choices and a selected donor that is not a choice.
        for access in (None, *rules.ACCESS_MODES):
            cfg = rules.slot_config("Ironeye", rules.BASE_ROSTER, rules.ALL_PARTS, access=access,
                                    ability_gates=GATES_OFF if access else None)
            tmp = tempfile.mkdtemp(dir=self.tmp)
            names = set(rules.relevant_items(cfg)) | set(rules.BASE_ROSTER)
            for received in (set(), names):
                api = session(tmp, cfg, received)
                api.own_hero = "Raider"
                for editor in (False, True):
                    snap = api.snapshot(editor=editor)
                    for part in cfg["parts"]:
                        donors = [r[0] for r in rows(snap, "choice", part)]
                        self.assertEqual(len(donors), len(set(donors)), (access, part))
                        for sel in rows(snap, "selected", part):
                            self.assertIn(sel[0], donors)
                    self.assertEqual(rows(snap, "selected", "skill"), [["Raider"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
