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
from unittest.mock import patch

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
from worlds.nightreign import client, hero_package as pkg, herobuilder as rules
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
        # JP's live case: default categories, Executor starter, only Executor's ultimate received.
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

    def test_real_foreign_passive_is_still_checked(self):
        guard = rules.component_item("passive", "Guardian")
        sel = {**rules.blank_selection(), "passive": "Guardian"}
        self.assertIn("Unsupported passive trial on Executor: Guardian", pkg.apply_blocker(self.cfg, sel, {guard}))
        api = session(self.tmp + "/g", self.cfg, {guard})
        api.edit_draft(api.scope, str(api.revision), "passive", "Guardian")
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
            ticket = pkg.stage_trial(SEED, 0, 1, cfg, names, sel, Path(self.tmp) / "t", stock, builder)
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
        ticket = pkg.stage_trial(SEED, 0, 1, cfg, names, sel, Path(self.tmp) / "real", stock, build)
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
        # 0.0.122 (JP): no ability locks on this seed, so the Builder holds nothing; Empty keeps the own skill.
        self.assertEqual(sent[-1], "/abilities?skill_lock=off&ult_lock=off")
        self.assertEqual(api.status["passive"], "Empty: Executor's own passive remains active")
        self.assertEqual(api.status["ultimate"],
                         "Executor's own Ultimate Art (Aspects of the Crucible: Beast) is active")
        self.assertEqual(api.status["skill"], "Empty: Executor's own Character Skill (Cursed Sword) is active")


if __name__ == "__main__":
    unittest.main(verbosity=2)
