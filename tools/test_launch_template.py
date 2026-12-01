"""0.0.123: /launch prepares the seed save from the Archipelago template and says Continue.

Dev AP venv: python -I -B tools/test_launch_template.py <Archipelago-src> [<apworld parent dir or .apworld>]
Offline only. INSTALL_DIR, TEMPLATE, %APPDATA% and the Steam registry lookup are all redirected into temp folders;
me3 is never started (subprocess.Popen is mocked). The real save folders and %LOCALAPPDATA%\\NightreignAP are never
read or written.
Live case (0.0.122, smoke-122, Nov 28): this PC had Nightreign saves for two Steam accounts (JP's main and a spare
test account), save_dir() returned None, so /launch printed the New Game prompt although a template existed.
"""
import os
from pathlib import Path
import shutil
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
from worlds.nightreign import client

assert Path(client.__file__).resolve().is_relative_to(APWORLD.resolve()), client.__file__
MAIN, SPARE = 76561198000000011, 76561199000000022   # fake SteamID64s (temp folder names only)


class LaunchTemplateBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="nrlaunch-")))
        self.install = self.tmp / "NightreignAP"
        self.install.mkdir()
        self.appdata = self.tmp / "Roaming"
        self.enterContext(patch.dict(os.environ, {"APPDATA": str(self.appdata), "NIGHTREIGN_AP_CLEAN_SEED_SAVES": ""}))
        self.enterContext(patch.object(client, "INSTALL_DIR", self.install))
        self.template = self.install / "template" / "NR_AP_template.sl2"
        self.enterContext(patch.object(client, "TEMPLATE", self.template))
        self.enterContext(patch.object(client, "context_save", return_value="NR_AP_fixture"))
        self.enterContext(patch.object(client, "legacy_save_directory", return_value=None))
        self.active = None
        self.enterContext(patch.object(client, "steam_active_account", lambda: self.active))
        self.enterContext(patch.object(client, "game_running_strict", lambda: False))
        (self.install / "nr_ap_client.dll").touch()

    def account(self, sid):
        d = self.appdata / "Nightreign" / str(sid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "NR0000.sl2").write_bytes(b"vanilla save: never read")
        return d

    def launch(self, slot_data=None):
        ctx = SimpleNamespace(slot=1, team=0, server_seed_name="fixture", slot_data=slot_data or {"skip_tutorial": 1},
                              overlay_queue=[])
        with patch.object(client, "find_me3", return_value="mock-me3"), \
                patch.object(client, "prepare_nrhelper", return_value=None), \
                patch.object(client, "write_boot_params", return_value=None), \
                patch.object(client, "game_running", return_value=False), \
                patch.object(client.subprocess, "Popen") as popen, \
                self.assertLogs(client.logger, "INFO") as logs:
            client.save_state("NR_AP_fixture", {})
            self.assertTrue(client.NightreignCommandProcessor._cmd_launch(SimpleNamespace(ctx=ctx), ""))
        self.assertEqual(popen.call_count, 1)
        return ctx, "\n".join(logs.output)


class SaveFolderAndMessageTests(LaunchTemplateBase):
    def test_save_dir_one_account(self):
        d = self.account(MAIN)
        self.assertEqual(client.save_dir(), d)

    def test_save_dir_several_accounts_follows_the_logged_in_one(self):
        main, spare = self.account(MAIN), self.account(SPARE)
        (self.appdata / "Nightreign" / "76561198999999999").mkdir()  # no NR0000.sl2: not a save folder
        self.assertIsNone(client.save_dir())
        self.active = SPARE
        self.assertEqual(client.save_dir(), spare)
        self.active = MAIN
        self.assertEqual(client.save_dir(), main)
        self.active = 76561198999999999
        self.assertIsNone(client.save_dir())
        self.assertEqual(client.save_folders(), [main, spare])

    def test_no_save_folder(self):
        self.assertIsNone(client.save_dir())
        self.active = MAIN
        self.assertIsNone(client.save_dir())

    def put_template(self, data=b"template"):
        self.template.parent.mkdir(parents=True, exist_ok=True)
        self.template.write_bytes(data)

    def test_two_accounts_logged_in_main_uses_the_template_and_says_continue(self):
        main, spare = self.account(MAIN), self.account(SPARE)
        self.active = MAIN
        self.put_template()
        ctx, log = self.launch()
        self.assertEqual((main / "NR_AP_fixture.sl2").read_bytes(), b"template")
        self.assertFalse((spare / "NR_AP_fixture.sl2").exists())
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)
        self.assertNotIn(client.NEW_SEED_MESSAGE, log)
        self.assertEqual(ctx.overlay_queue, [(client.TEMPLATE_START_MESSAGE, "hint")])
        self.assertTrue(client.load_state("NR_AP_fixture")["template_start"])

    def test_two_accounts_steam_unknown_warns_and_asks_for_new_game(self):
        main, spare = self.account(MAIN), self.account(SPARE)
        self.put_template()
        ctx, log = self.launch()
        self.assertIn("several Steam accounts", log)
        self.assertIn(client.NEW_SEED_MESSAGE, log)
        self.assertNotIn(client.TEMPLATE_START_MESSAGE, log)
        self.assertFalse(client.load_state("NR_AP_fixture")["template_start"])
        self.assertFalse(any(p.name.startswith("NR_AP_") for d in (main, spare) for p in d.iterdir()))

    def test_template_copy_failure_falls_back_to_new_game(self):
        main = self.account(MAIN)
        self.put_template()
        self.template.with_name(self.template.name + ".bak").write_bytes(b"bak")
        real = shutil.copy2

        def flaky(src, dst, *a, **k):
            if str(dst).endswith(".bak"):
                raise PermissionError("simulated: access denied")
            return real(src, dst, *a, **k)
        with patch.object(client.shutil, "copy2", flaky):
            ctx, log = self.launch()
        self.assertFalse((main / "NR_AP_fixture.sl2").exists())  # the half copy was removed
        self.assertIn("couldn't copy your Archipelago template", log)
        self.assertIn(client.NEW_SEED_MESSAGE, log)
        self.assertEqual(ctx.overlay_queue, [(client.NEW_SEED_MESSAGE, "hint")])
        self.assertFalse(client.load_state("NR_AP_fixture")["template_start"])

    def test_relaunch_of_an_unverified_template_save_still_says_continue(self):
        main = self.account(MAIN)
        self.put_template()
        self.launch()
        ctx = SimpleNamespace(slot=1, team=0, server_seed_name="fixture", slot_data={}, overlay_queue=[],
                              verify_new_save=True)
        with patch.object(client, "find_me3", return_value="mock-me3"), \
                patch.object(client, "prepare_nrhelper", return_value=None), \
                patch.object(client, "write_boot_params", return_value=None), \
                patch.object(client, "game_running", return_value=False), \
                patch.object(client.subprocess, "Popen"), self.assertLogs(client.logger, "INFO") as logs:
            self.assertTrue(client.NightreignCommandProcessor._cmd_launch(SimpleNamespace(ctx=ctx), ""))
        log = "\n".join(logs.output)
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)
        self.assertNotIn(client.NEW_SEED_MESSAGE, log)
        self.assertEqual((main / "NR_AP_fixture.sl2").read_bytes(), b"template")


BASE = ROOT / "player" / "template-base" / "base_template.sl2"


class ShippedTemplateTests(LaunchTemplateBase):
    """0.0.123: the shipped base template, bound to the player's SteamID on the first /launch (live PASS Nov 28:
    the rebound template loaded as "Nightfarer" on JP's main account)."""

    @classmethod
    def setUpClass(cls):
        from worlds.nightreign import nr_save
        cls.N = nr_save
        cls.base = BASE.read_bytes()
        assert client.BASE_TEMPLATE_SHA256 == __import__("hashlib").sha256(cls.base).hexdigest()

    def setUp(self):
        super().setUp()
        tb = self.install / "template-base"
        tb.mkdir()
        shutil.copyfile(BASE, tb / "base_template.sl2")  # what install.ps1 puts there

    def seed(self, folder):
        return folder / "NR_AP_fixture.sl2"

    def test_fresh_player_gets_a_bound_template_and_continue_as_the_starter(self):
        main = self.account(MAIN)
        vanilla = (main / "NR0000.sl2").read_bytes()
        ctx, log = self.launch({"skip_tutorial": 1, "starting_nightfarer": "Recluse"})
        N = self.N
        t = self.template.read_bytes()
        self.assertEqual(t, N.rebind_bytes(self.base, MAIN))
        self.assertEqual(self.template.with_name(self.template.name + ".bak").read_bytes(), t)
        self.assertEqual(client.shipped_template_steamid(), MAIN)
        self.assertIn(f"installed the Archipelago template for Steam account {MAIN}", log)
        seed = N.Save(self.seed(main).read_bytes())
        self.assertEqual(seed.steamid(), MAIN)
        cur = N.current_hero(seed)
        self.assertEqual((cur["slot"], cur["hero"], cur["row"]), (0, 7, 50600))
        self.assertEqual(N.slot_name(seed, 0).decode("utf-16le"), "Nightfarer")
        for k, want in N.default_kit(7).items():
            self.assertEqual(N.current_kit(seed)[k][0], want, k)
        self.assertEqual(N.unbind_bytes((main / "NR_AP_fixture.sl2.pre-hero").read_bytes()), self.base)
        self.assertIn("this seed's save starts as Recluse", log)
        self.assertIn("one character, no copy of your normal character", log)
        self.assertNotIn("left as it was", log)  # Option A is not run on it (it would refuse: only one character)
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)
        self.assertNotIn(client.NEW_SEED_MESSAGE, log)
        self.assertEqual(ctx.overlay_queue, [(client.TEMPLATE_START_MESSAGE, "hint")])
        self.assertTrue(client.load_state("NR_AP_fixture")["template_start"])
        self.assertEqual((main / "NR0000.sl2").read_bytes(), vanilla)
        self.assertEqual(sorted(p.name for p in main.iterdir()),
                         sorted(["NR0000.sl2", "NR_AP_fixture.sl2", "NR_AP_fixture.sl2.bak", "NR_AP_fixture.sl2.pre-hero",
                                 "NR_AP_fixture.sl2.bak.pre-hero"]))
        self.assertFalse(any(".pre-clean" in p.name for p in main.iterdir()))

    def test_next_seed_copies_the_installed_template(self):
        main = self.account(MAIN)
        self.launch({"starting_nightfarer": "Wylder"})
        first = self.seed(main).read_bytes()
        self.assertEqual(first, self.template.read_bytes())  # Wylder: nothing to change
        for p in list(main.iterdir()):
            if p.name.startswith("NR_AP_"):
                p.unlink()
        before = self.template.read_bytes()
        ctx, log = self.launch({"starting_nightfarer": "Guardian"})
        self.assertNotIn("installed the Archipelago template", log)
        self.assertEqual(self.template.read_bytes(), before)
        self.assertEqual(self.N.current_hero(self.N.Save(self.seed(main).read_bytes()))["hero"], 2)

    def test_existing_template_is_never_replaced(self):
        main = self.account(MAIN)
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(b"JP's own template")
        ctx, log = self.launch({"starting_nightfarer": "Recluse"})
        self.assertEqual(self.template.read_bytes(), b"JP's own template")
        self.assertFalse(client.template_origin_path().exists())
        self.assertEqual(self.seed(main).read_bytes(), b"JP's own template")
        self.assertNotIn("installed the Archipelago template", log)

    def test_starters_with_different_equipment_slots_get_their_full_kit(self):
        main = self.account(MAIN)
        for start in ("Executor", "Ironeye", "Revenant"):
            for p in list(main.iterdir()):
                if p.name.startswith("NR_AP_"):
                    p.unlink()
            ctx, log = self.launch({"starting_nightfarer": start})
            save = self.N.Save(self.seed(main).read_bytes())
            hero = self.N.HERO_NAMES.index(start) + 1
            self.assertEqual(self.N.current_hero(save)["hero"], hero, start)
            self.assertEqual({k: row[0] for k, row in self.N.current_kit(save).items()}, self.N.default_kit(hero))
            self.assertIn(f"this seed's save starts as {start}", log)
            self.assertIn(client.TEMPLATE_START_MESSAGE, log)

    def test_ambiguous_accounts_install_nothing(self):
        main, spare = self.account(MAIN), self.account(SPARE)
        ctx, log = self.launch({"starting_nightfarer": "Recluse"})
        self.assertFalse(self.template.exists())
        self.assertIn("several Steam accounts", log)
        self.assertIn(client.NEW_SEED_MESSAGE, log)
        self.active = SPARE  # Steam running: the logged-in account gets the template
        ctx, log = self.launch({"starting_nightfarer": "Recluse"})
        self.assertEqual(self.N.Save(self.template.read_bytes()).steamid(), SPARE)
        self.assertTrue(self.seed(spare).is_file())
        self.assertFalse(self.seed(main).exists())

    def test_other_account_on_the_same_pc_gets_its_own_binding(self):
        main, spare = self.account(MAIN), self.account(SPARE)
        self.active = MAIN
        self.launch({"starting_nightfarer": "Wylder"})
        template = self.template.read_bytes()
        self.active = SPARE
        ctx, log = self.launch({"starting_nightfarer": "Wylder"})
        self.assertEqual(self.template.read_bytes(), template)  # still bound to MAIN, never replaced
        self.assertEqual(self.seed(spare).read_bytes(), self.N.rebind_bytes(self.base, SPARE))
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)

    def test_own_template_from_another_account_is_bound_to_this_one(self):
        # The co-op PC 1 failure (2026-11-29), solo path: a player's OWN template (no shipped marker) made on the
        # main account, used by the spare account on the same PC. The new seed save must belong to the spare account.
        spare = self.account(SPARE)
        self.active = SPARE
        own = self.N.rebind_bytes(self.base, MAIN)
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(own)
        self.template.with_name(self.template.name + ".bak").write_bytes(own)
        self.assertIsNone(client.shipped_template_steamid())
        ctx, log = self.launch({"starting_nightfarer": "Wylder"})
        seed = self.N.Save(self.seed(spare).read_bytes())
        self.assertEqual(seed.steamid(), SPARE)
        self.assertEqual(seed.steamid_locations(MAIN), [])
        self.assertEqual(self.N.Save((spare / "NR_AP_fixture.sl2.bak").read_bytes()).steamid(), SPARE)
        self.assertEqual((spare / "NR_AP_fixture.sl2.pre-rebind").read_bytes(), own)
        self.assertIn(f"it now belongs to {SPARE}", log)
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)
        self.assertEqual(self.template.read_bytes(), own)  # the template itself is never changed

    def test_own_template_of_this_account_is_not_rebound(self):
        main = self.account(MAIN)
        own = self.N.rebind_bytes(self.base, MAIN)
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(own)
        ctx, log = self.launch({"starting_nightfarer": "Wylder"})
        self.assertEqual(self.seed(main).read_bytes(), own)
        self.assertFalse((main / "NR_AP_fixture.sl2.pre-rebind").exists())
        self.assertNotIn("another Steam account", log)

    def test_own_template_that_cannot_be_bound_falls_back_to_new_game(self):
        spare = self.account(SPARE)
        self.active = SPARE
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(self.N.rebind_bytes(self.base, MAIN))
        with patch.object(self.N, "rebind_save", return_value=self.N.RebindResult("failed", "disk full")):
            ctx, log = self.launch({"starting_nightfarer": "Wylder"})
        self.assertFalse(self.seed(spare).exists())  # the copy this launch made is removed
        self.assertIn("couldn't bind this seed's save", log)
        self.assertIn(client.NEW_SEED_MESSAGE, log)
        self.assertFalse(client.load_state("NR_AP_fixture")["template_start"])

    def test_failures_fall_back_to_new_game_and_leave_nothing(self):
        main = self.account(MAIN)
        cases = {
            "tampered base": lambda: (self.install / "template-base" / "base_template.sl2").write_bytes(
                self.base[:-1] + bytes([self.base[-1] ^ 1])),
            "missing base": lambda: (self.install / "template-base" / "base_template.sl2").unlink(),
        }
        for label, breaker in cases.items():
            self.setUp_base()
            breaker()
            ctx, log = self.launch({"starting_nightfarer": "Recluse"})
            self.assertFalse(self.template.exists(), label)
            self.assertFalse(client.template_origin_path().exists(), label)
            self.assertIn(client.NEW_SEED_MESSAGE, log, label)
            if label == "tampered base":
                self.assertIn("couldn't install the shipped Archipelago template", log)
            self.assertFalse(self.seed(main).exists(), label)
        self.setUp_base()
        with patch.object(self.N, "is_rebound_base", return_value=False):  # read-back verification fails
            ctx, log = self.launch({"starting_nightfarer": "Recluse"})
        self.assertIn("did not verify", log)
        self.assertFalse(self.template.exists() or self.template.with_name(self.template.name + ".bak").exists())
        self.assertIn(client.NEW_SEED_MESSAGE, log)
        self.setUp_base()
        with patch.dict(os.environ, {"NIGHTREIGN_AP_SHIPPED_TEMPLATE": "0"}):
            ctx, log = self.launch({"starting_nightfarer": "Recluse"})
        self.assertIn("shipped_template is off", log)
        self.assertFalse(self.template.exists())

    def setUp_base(self):
        shutil.copyfile(BASE, self.install / "template-base" / "base_template.sl2")
        for p in (self.appdata / "Nightreign" / str(MAIN)).iterdir():
            if p.name.startswith("NR_AP_"):
                p.unlink()

    def test_unknown_folder_name_installs_nothing(self):
        d = self.appdata / "Nightreign" / "not-a-steamid"
        d.mkdir(parents=True)
        (d / "NR0000.sl2").write_bytes(b"x")
        ctx, log = self.launch({"starting_nightfarer": "Recluse"})
        self.assertIn("can't tell the Steam account", log)
        self.assertFalse(self.template.exists())

    def test_marker_follows_the_file(self):
        self.account(MAIN)
        self.launch({"starting_nightfarer": "Wylder"})
        self.assertEqual(client.shipped_template_steamid(), MAIN)
        self.template.write_bytes(self.template.read_bytes()[:-1] + b"\0")  # e.g. /maketemplate replaced it
        self.assertIsNone(client.shipped_template_steamid())


if __name__ == "__main__":
    unittest.main(verbosity=1)
