"""Empty Hero Builder slot = keep the stock ability.

Dev AP venv: python -I -B tools/test_hero_empty_stock.py <Archipelago-src> [<apworld parent dir>]
Default APWorld: this checkout's apworld/. Offline only: INSTALL_DIR, DLL calls and launches are mocked.
The real-compiler case needs the private stock action script and tools/hero_runtime_hks.py from the
development workspace (NIGHTREIGN_WORKSPACE, default two folders above this checkout); it skips otherwise.
"""
import asyncio
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = Path(os.environ.get("NIGHTREIGN_WORKSPACE") or ROOT.parents[1])
sys.path.insert(0, sys.argv.pop(1))
APWORLD = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else ROOT / "apworld"
os.environ["AP_TEST_WORLDS"] = "generic"
os.environ["SKIP_REQUIREMENTS_UPDATE"] = "1"
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(APWORLD.resolve()))
from worlds.nightreign import client, hero_package as pkg, herobuilder as rules, mappage
from worlds.nightreign.game_data import NIGHTFARERS
from worlds.nightreign.hero_session import HeroSession

assert Path(pkg.__file__).resolve().is_relative_to(APWORLD.resolve()), pkg.__file__
SEED = "empty-stock-seed"
ULT = rules.component_item("ultimate", "Executor")  # "Executor's Ultimate Art"


def session(tmp, config, received):
    api = HeroSession(config, SEED, 0, 1, Path(tmp) / "state", read_area=lambda: "hold")
    api.update_receipts(received)
    return api


class EmptyKeepsStock(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        # Case: default categories, Executor starter, only Executor's ultimate received.
        self.cfg = rules.slot_config("Executor", rules.BASE_ROSTER)
        self.api = session(self.tmp, self.cfg, {ULT})

    def test_live_case_ultimate_only_is_not_blocked(self):
        sel = {**rules.blank_selection(), "ultimate": "Executor"}
        self.assertIsNone(pkg.apply_blocker(self.cfg, sel, {ULT}))
        self.api.edit_draft(self.api.scope, str(self.api.revision), "ultimate", "Executor")
        snap = self.api.snapshot(editor=True)
        self.assertNotIn("blocked\t", snap)
        self.api.finish_draft(self.api.scope, str(self.api.revision), apply=True)
        self.assertEqual(self.api.selection()["ultimate"], "Executor")
        self.assertIsNone(self.api.selection()["passive"])
        self.assertTrue(self.api.path.is_file())

    def test_every_empty_slot_on_every_base_applies(self):
        for nf in NIGHTFARERS:
            if nf.dlc:
                continue
            cfg = rules.slot_config(nf.name, rules.BASE_ROSTER, rules.ALL_PARTS)
            self.assertIsNone(pkg.apply_blocker(cfg, rules.blank_selection(2), set()), nf.name)

    def test_own_ability_preview_follows_draft_movement(self):
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER, rules.ALL_PARTS)
        receipts = {"Revenant", rules.component_item("movement", "Revenant"),
                    rules.component_item("passive", "Guardian")}
        api = session(self.tmp, cfg, receipts)
        api.own_hero = "Wylder"
        api.edit_draft(api.scope, str(api.revision), "movement", "Revenant")
        view = api.snapshot(editor=True)
        self.assertIn("target_actor\tRevenant\n", view)
        self.assertIn("choice\tpassive\tRevenant\tOwn: Necromancy\n", view)
        self.assertIn("selected\tskill\tRevenant\n", view)
        api.edit_draft(api.scope, str(api.revision), "passive", "Guardian")
        self.assertIn("Applied selection: Wylder's own (Sixth Sense)", api.snapshot(editor=True))
        # The movement actor's own passive is available even without a component receipt.
        api.edit_draft(api.scope, str(api.revision), "passive", "Revenant")
        self.assertNotIn("passive", api.draft)
        self.assertIsNone(api.selection()["passive"])
        api.finish_draft(api.scope, str(api.revision), apply=False)
        self.assertIn("choice\tpassive\tWylder\tOwn: Sixth Sense\n", api.snapshot(editor=True))

    def test_real_foreign_passive_is_still_checked(self):
        revenant = rules.component_item("passive", "Revenant")
        sel = {**rules.blank_selection(), "passive": "Revenant"}
        self.assertIn("Unsupported passive trial on Executor: Revenant", pkg.apply_blocker(self.cfg, sel, {revenant}))
        api = session(self.tmp + "/g", self.cfg, {revenant})
        api.edit_draft(api.scope, str(api.revision), "passive", "Revenant")
        self.assertIn("blocked\tUnsupported passive trial", api.snapshot(editor=True))
        with self.assertRaisesRegex(ValueError, "Unsupported passive"):
            api.finish_draft(api.scope, str(api.revision), apply=True)

    def test_trial_compiles_empty_as_native(self):
        calls = []

        def builder(stock, actor, skill, ultimate, passive, **kw):
            calls.append((actor, skill, ultimate, passive))
            return b"out:" + repr(calls[-1]).encode()

        stock = b"fixture stock"
        cfg = rules.slot_config("Duchess", rules.BASE_ROSTER)
        names = {"Guardian's Character Skill"}
        sel = {**rules.blank_selection(), "skill": "Guardian"}
        with patch.object(pkg, "STOCK_HASH", pkg._digest(stock)):
            def regulation(actor, passive, appearance, stats, *, dlc, resident, body, ability_donors):
                self.assertEqual(ability_donors, {"skill": "Guardian", "ultimate": "native", "passive": "native"})
                return b"guide and equipment fixture"
            ticket = pkg.stage_trial(SEED, 0, 1, cfg, names, sel, Path(self.tmp) / "t", stock, builder,
                                     make_regulation=regulation)
            self.assertEqual((ticket.package / pkg.REGULATION).read_bytes(), b"guide and equipment fixture")
            self.assertEqual(calls, [("Duchess", "Guardian", "native", "native")])
            self.assertEqual(ticket.applied_parts, ("passive", "skill", "ultimate"))
            # Ultimate only on Executor (live case): nothing becomes a blank removal.
            pkg.stage_trial(SEED, 0, 1, self.cfg, {ULT}, {**rules.blank_selection(), "ultimate": "Executor"},
                            Path(self.tmp) / "t", stock, builder)
            self.assertEqual(calls[-1], ("Executor", "native", "Executor", "native"))
            with self.assertRaisesRegex(ValueError, "needs no static trial"):
                pkg.stage_trial(SEED, 0, 1, cfg, set(), rules.blank_selection(), Path(self.tmp) / "t", stock, builder)
        self.assertEqual(len(calls), 2)

    def test_paid_preflight_skips_all_empty_build(self):
        cfg = rules.slot_config("Executor", rules.BASE_ROSTER)
        self.assertIsNone(pkg.prepare_trial(self.api, SEED, 0, 1, cfg, {ULT}, Path(self.tmp) / "p",
                                            proposed=rules.blank_selection()))

    def test_native_preflight_failure_keeps_draft_and_first_free_build(self):
        cfg = rules.slot_config("Duchess", rules.BASE_ROSTER, ["skill"], access="all_unlocked")
        cfg["rebuild_cost"] = "token"
        api = session(self.tmp, cfg, {"Guardian", "Duchess"})
        api.edit_draft(api.scope, str(api.revision), "skill", "Guardian")
        compiler = Mock(side_effect=ValueError("fixture missing input"))
        api.paid_preflight = compiler
        with self.assertRaisesRegex(ValueError, "fixture missing input"):
            api.finish_draft(api.scope, str(api.revision), apply=True)
        self.assertFalse(api.path.exists())
        self.assertEqual(api.draft, {"skill": "Guardian"})
        compiler.side_effect = None
        api.finish_draft(api.scope, str(api.revision), apply=True)
        self.assertEqual(compiler.call_count, 2)
        self.assertEqual((api.budget["rebuilds"], api.budget["next_launch"]), (1, 1))
        self.assertEqual(api.launch_choice(), "hero-trial")

    def test_away_draft_and_discard_cannot_change_active_template(self):
        api = self.api
        api.read_area = lambda: "away"
        api.edit_draft(api.scope, str(api.revision), "ultimate", "Executor")
        self.assertIsNone(api.selection()["ultimate"])
        with self.assertRaisesRegex(ValueError, "Return to the Roundtable"):
            api.finish_draft(api.scope, str(api.revision), apply=True)
        self.assertFalse(api.path.exists())
        api.finish_draft(api.scope, str(api.revision), apply=False)
        self.assertEqual(api.draft, {})
        api.edit_draft(api.scope, str(api.revision), "ultimate", "Executor")
        api.read_area = lambda: "hold"
        api.snapshot(editor=True)
        api.finish_draft(api.scope, str(api.revision), apply=True, library=True)
        self.assertEqual(api.selection()["ultimate"], "Executor")
        self.assertEqual(api.launch_choice(), "")

    def test_expedition_editing_requires_a_panel_that_supports_it(self):
        self.api.read_area = lambda: "away"
        state = self.api.snapshot(editor=True)
        for headers, expected in (({"X-NR-Hero-Builder": "3"}, "away"),
                                  ({"X-NR-Hero-Builder": "4"}, "away"),
                                  ({"X-NR-Hero-Builder": "4", "X-NR-Expedition-Draft": "1"}, "draft")):
            handler = SimpleNamespace(headers=headers, hero_reply=Mock())
            mappage._Handler.hero_state_reply(handler, state)
            code, body = handler.hero_reply.call_args.args
            self.assertEqual(code, 200)
            self.assertIn(f"access\t{expected}\n", body)

    def test_legacy_paid_template_reconnect_and_free_recall(self):
        cfg = rules.slot_config("Duchess", rules.BASE_ROSTER, ["skill"], access="all_unlocked")
        cfg["rebuild_cost"] = "token"
        received = {"Guardian", "Raider", "Duchess", "Hero Rebuild Token"}
        api = session(self.tmp, cfg, received)
        recipe = {**api.saved, "skill": "Guardian"}
        api.path.parent.mkdir(exist_ok=True)
        api.path.write_text(json.dumps({"version": 1, "recipe": recipe, "rebuilds": 1}))
        api = session(self.tmp, cfg, received)
        self.assertEqual(api.launch_choice(), "hero-trial")
        api.edit_draft(api.scope, str(api.revision), "skill", "Raider")
        api.finish_draft(api.scope, str(api.revision), apply=True)
        self.assertEqual(api.budget["rebuilds"], 2)
        api.template_action(api.scope, str(api.revision), "defaults", 0)
        api = session(self.tmp, cfg, received)
        self.assertEqual(api.launch_choice(), "stock")
        api.template_action(api.scope, str(api.revision), "activate", 1)
        self.assertEqual(api.selection()["skill"], "Raider")
        self.assertEqual(api.launch_choice(), "hero-trial")
        self.assertEqual(api.selection(), recipe)
        self.assertEqual(api.budget["rebuilds"], 2)

    def test_real_compiler_matches_explicit_native(self):
        tool = WORKSPACE / "tools/hero_runtime_hks.py"
        stock_path = WORKSPACE / "gamedata/astra-offline/hero-actions" / pkg.ASSET
        if not tool.is_file() or not stock_path.is_file():
            self.skipTest("private stock action script not present")
        build = runpy.run_path(str(tool))["build_trial"]
        stock = stock_path.read_bytes()
        self.assertEqual(pkg._digest(stock), pkg.STOCK_HASH)
        cfg = rules.slot_config("Duchess", rules.BASE_ROSTER)
        names = {"Guardian's Character Skill"}
        sel = {**rules.blank_selection(), "skill": "Guardian"}
        ticket = pkg.stage_trial(SEED, 0, 1, cfg, names, sel, Path(self.tmp) / "real", stock, build,
                                 make_regulation=lambda *args, **kwargs: b"guide and equipment fixture")
        out = (ticket.package / pkg.ASSET).read_bytes()
        self.assertEqual(out, build(stock, "Duchess", "Guardian", "native", "native"))
        self.assertNotEqual(out, build(stock, "Duchess", "Guardian", None, None))  # the old removal
        self.assertEqual(build(stock, "Executor", "native", "Executor", "native"), stock)

    def test_statuses_and_holds(self):
        api = self.api
        api.edit_draft(api.scope, str(api.revision), "ultimate", "Executor")
        api.finish_draft(api.scope, str(api.revision), apply=True)
        sent = []

        async def dll(path):
            sent.append(path)
            if path == "/herotrial":
                return ""
            if path == "/hero":
                return json.dumps({"hero": [n.name for n in NIGHTFARERS].index("Executor") + 1})
            return '{"ok":true}'

        ctx = SimpleNamespace(slot_data={"hero_builder": self.cfg}, hero_builder=api, dll=dll,
                              received_names=lambda: {ULT}, ability_sent=None, builder_holds_active=False,
                              server_seed_name=SEED, team=0, slot=1)
        ctx.trial_for_process = lambda nonce: None
        ctx.overlay_queue = []
        ctx.announce_ability_holds = lambda *a: client.NightreignContext.announce_ability_holds(ctx, *a)
        with patch.object(client, "INSTALL_DIR", Path(self.tmp)):
            asyncio.run(client.NightreignContext.sync_abilities(ctx))
        # no ability locks on this seed, so the Builder holds nothing; Empty keeps the own skill.
        self.assertEqual(sent[-1], "/abilities?skill_lock=off&ult_lock=off")
        self.assertEqual(api.status["passive"], "Empty: Executor's own passive remains active")
        self.assertEqual(api.status["ultimate"],
                         "Executor's own Ultimate Art (Aspects of the Crucible: Beast) is active")
        self.assertEqual(api.status["skill"], "Empty: Executor's own Character Skill (Cursed Sword) is active")


if __name__ == "__main__":
    unittest.main(verbosity=2)
