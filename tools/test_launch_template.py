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


if __name__ == "__main__":
    unittest.main(verbosity=1)
