"""Co-op /launch on player 0.0.123 with per-seed Seamless saves (2026-11-29): Seamless only loads
NR0000.<save_file_extension>, so /launch sets that extension to this seed's tag in our own Seamless copy and the
seed's co-op save is NR0000.<tag>. A new one is prepared as <save>.<tag> (from the shipped base template, the player's
own template, or this seed's solo save; bound to this Steam account; cleaned; starting Nightfarer) and copied once.

Dev AP venv: python -I -B tools/test_coop_launch_template.py <Archipelago-src> [<apworld parent dir or .apworld>]
Same sandbox as tools/test_launch_template.py: INSTALL_DIR, TEMPLATE, SEAMLESS_DLL, COOP_HOME, %APPDATA% and the
Steam account lookup are redirected into temp folders, me3 is never started (subprocess.Popen is mocked), and the real
save folders and %LOCALAPPDATA%\\NightreignAP are never read or written.
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import MethodType, SimpleNamespace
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
from worlds.nightreign import coop
from worlds.nightreign import nr_save as N

assert Path(client.__file__).resolve().is_relative_to(APWORLD.resolve()), client.__file__
MAIN, SPARE = 76561198000000011, 76561199000000022   # fake SteamID64s (temp folder names only)
BASE = ROOT / "player" / "template-base" / "base_template.sl2"
SAVE = "NR_AP_fixture"
TAG = coop.seed_save_tag(SAVE)
LIVE, STAGE = f"NR0000.{TAG}", f"{SAVE}.{TAG}"
INI = "[GAMEPLAY]\r\n\r\n[SAVE]\r\n\r\n;Your save file extension. Use any alphanumeric characters (limit = 120)\r\n" \
      "save_file_extension = co2"


class CoopLaunchTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = BASE.read_bytes()

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="nrcooplaunch-")))
        self.install = self.tmp / "NightreignAP"
        (self.install / "template-base").mkdir(parents=True)
        shutil.copyfile(BASE, self.install / "template-base" / "base_template.sl2")  # what install.ps1 puts there
        (self.install / "nr_ap_client.dll").touch()
        self.coop_home = self.tmp / "NightreignAP-coop"
        seamless = self.coop_home / "seamless" / "SeamlessCoop"
        seamless.mkdir(parents=True)
        (seamless / "nrsc.dll").write_bytes(b"stand-in")
        self.ini = seamless / "nrsc_settings.ini"
        self.ini.write_bytes(INI.encode("latin-1"))
        self.appdata = self.tmp / "Roaming"
        self.enterContext(patch.dict(os.environ, {"APPDATA": str(self.appdata), "NIGHTREIGN_AP_CLEAN_SEED_SAVES": ""}))
        self.enterContext(patch.object(client, "INSTALL_DIR", self.install))
        self.template = self.install / "template" / "NR_AP_template.sl2"
        self.enterContext(patch.object(client, "TEMPLATE", self.template))
        self.enterContext(patch.object(client, "SEAMLESS_DLL", seamless / "nrsc.dll"))
        self.enterContext(patch.object(client, "COOP_HOME", self.coop_home))
        self.enterContext(patch.object(client, "context_save", return_value=SAVE))
        self.enterContext(patch.object(client, "legacy_save_directory", return_value=None))
        self.active = None
        self.enterContext(patch.object(client, "steam_active_account", lambda: self.active))
        self.enterContext(patch.object(client, "game_running_strict", lambda: False))

    def account(self, sid):
        d = self.appdata / "Nightreign" / str(sid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "NR0000.sl2").write_bytes(b"vanilla save: never read")
        (d / "NR0000.co2").write_bytes(b"normal Seamless play: never read")
        return d

    def untouched(self, d):
        self.assertEqual((d / "NR0000.sl2").read_bytes(), b"vanilla save: never read")
        self.assertEqual((d / "NR0000.co2").read_bytes(), b"normal Seamless play: never read")

    def launch(self, start="Wylder", expect=True):
        ctx = SimpleNamespace(slot=1, team=0, server_seed_name="fixture", overlay_queue=[],
                              slot_data={"skip_tutorial": 1, "coop_mode": "shared_slot", "starting_nightfarer": start})
        with patch.object(client, "find_me3", return_value="mock-me3"), \
                patch.object(client, "write_boot_params", return_value=None), \
                patch.object(client, "game_running", return_value=False), \
                patch.object(client.subprocess, "Popen") as popen, \
                self.assertLogs(client.logger, "INFO") as logs:
            client.save_state(SAVE, {})
            proc = SimpleNamespace(ctx=ctx)
            proc.launch_coop = MethodType(client.NightreignCommandProcessor.launch_coop, proc)
            self.assertEqual(client.NightreignCommandProcessor._cmd_launch(proc, ""), expect)
        self.assertEqual(popen.call_count, 1 if expect else 0)
        if expect:
            profile = (self.install / "profiles" / f"{SAVE}.coop.me3").read_text(encoding="utf-8")
            self.assertIn(f'savefile = "{STAGE}"', profile)
            self.assertEqual(self.ini.read_bytes(), INI.replace("= co2", f"= {TAG}").encode("latin-1"))
            self.assertEqual((self.ini.parent / "nrsc_settings.ini.before-ap").read_bytes(), INI.encode("latin-1"))
        return ctx, "\n".join(logs.output)

    def test_fresh_pc_installs_the_shipped_template_and_the_seed_file_starts_from_it(self):
        main = self.account(MAIN)
        ctx, log = self.launch("Recluse")
        self.assertEqual(self.template.read_bytes(), N.rebind_bytes(self.base, MAIN))
        self.assertEqual(client.shipped_template_steamid(), MAIN)
        self.assertIn(f"installed the Archipelago template for Steam account {MAIN}", log)
        live = (main / LIVE).read_bytes()
        self.assertEqual(live, (main / STAGE).read_bytes())
        self.assertEqual((main / f"{LIVE}.bak").read_bytes(), (main / f"{STAGE}.bak").read_bytes())
        co2 = N.Save(live)
        self.assertEqual(co2.steamid(), MAIN)
        self.assertEqual(co2.occupancy()[0], 1)
        self.assertEqual(sum(co2.occupancy()), 1)
        cur = N.current_hero(co2)
        self.assertEqual((cur["slot"], cur["hero"]), (0, 7))  # Recluse, as solo 0.0.123
        self.assertIn("this seed's save starts as Recluse", log)
        self.assertIn("co-op save holds one character", log)
        self.assertIn(f"made this seed's co-op save {LIVE}", log)
        self.assertIn(f"save_file_extension = {TAG}", log)
        self.assertNotIn("left as it was", log)          # Option A not run (it would refuse)
        self.assertNotIn("another Steam account", log)   # same account: no rebind
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)
        self.assertNotIn(client.NEW_SEED_MESSAGE, log)
        self.assertTrue(client.load_state(SAVE)["verify_new_save"])
        self.untouched(main)
        self.assertFalse((main / f"{SAVE}.sl2").exists())  # the solo seed save is never made by a co-op launch

    def test_reconnect_probe_reads_the_coop_profile(self):
        # live 2026-11-29 (PC 2): the probe read <save>.me3, found nothing for a co-op seed and turned the launched
        # AP icons off, so the orb card showed the vanilla icon. It must read <save>.coop.me3 for a co-op seed.
        profiles = self.install / "profiles"
        profiles.mkdir(parents=True)
        (profiles / f"{SAVE}.coop.me3").write_text('[[packages]]\nid = "nightreign-ap-icons"\n', encoding="utf-8")
        probe = client.NightreignContext.probe_talkmod
        with patch.object(client, "game_running", return_value=True):
            ctx = SimpleNamespace(slot_data={"coop_mode": "shared_slot"}, talkmod_launched=False, ap_icon_launched=True)
            probe(ctx)
            self.assertTrue(ctx.ap_icon_launched)
            self.assertFalse(ctx.talkmod_launched)
            solo = SimpleNamespace(slot_data={}, talkmod_launched=False, ap_icon_launched=True)
            probe(solo)  # solo reads <save>.me3, which isn't there: icons off, as before
            self.assertFalse(solo.ap_icon_launched)

    def test_ironeye_starts_with_his_full_kit_in_the_live_save(self):
        main = self.account(MAIN)
        ctx, log = self.launch("Ironeye")
        save = N.Save((main / LIVE).read_bytes())
        hero = N.HERO_NAMES.index("Ironeye") + 1
        self.assertEqual(N.current_hero(save)["hero"], hero)
        self.assertEqual({k: row[0] for k, row in N.current_kit(save).items()}, N.default_kit(hero))
        self.assertIn("this seed's save starts as Ironeye", log)
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)

    def test_other_account_gets_the_base_bound_to_it(self):
        main, spare = self.account(MAIN), self.account(SPARE)
        self.active = MAIN
        self.launch()
        template = self.template.read_bytes()
        self.active = SPARE
        ctx, log = self.launch()
        self.assertEqual(self.template.read_bytes(), template)  # never replaced
        self.assertEqual((spare / LIVE).read_bytes(), N.rebind_bytes(self.base, SPARE))
        self.assertEqual((spare / f"{LIVE}.bak").read_bytes(), N.rebind_bytes(self.base, SPARE))
        self.assertEqual((main / LIVE).read_bytes(), N.rebind_bytes(self.base, MAIN))  # the other account's own file
        self.assertIn(client.TEMPLATE_START_MESSAGE, log)
        self.assertNotIn("couldn't build", log)
        self.untouched(spare)

    def test_own_template_from_another_account_is_bound_to_this_one(self):
        # live 2026-11-29 (PC 1): JP's own template (main account) copied for the spare account -> "Failed to load
        # save data". The prepared save must belong to the save folder's account before it is copied to NR0000.<tag>.
        spare = self.account(SPARE)
        self.active = SPARE
        own = N.rebind_bytes(self.base, MAIN)   # a real one-character save of the main account, no shipped marker
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(own)
        self.template.with_name(self.template.name + ".bak").write_bytes(own)
        self.assertIsNone(client.shipped_template_steamid())
        ctx, log = self.launch()
        live = N.Save((spare / LIVE).read_bytes())
        self.assertEqual(live.steamid(), SPARE)
        self.assertEqual(live.steamid_locations(MAIN), [])
        self.assertEqual(N.Save((spare / f"{LIVE}.bak").read_bytes()).steamid(), SPARE)
        self.assertTrue((spare / f"{STAGE}.pre-rebind").is_file())   # the unbound copy is kept
        self.assertIn(f"it now belongs to {SPARE}", log)
        self.assertEqual(self.template.read_bytes(), own)              # the template itself is never changed
        self.untouched(spare)

    def test_rebind_extensions(self):
        out = self.tmp / "NR_AP_x.co2"
        self.assertEqual(N.rebind(BASE, SPARE, out).status, "refused")  # default: sl2 only (solo unchanged)
        self.assertFalse(out.exists())
        self.assertEqual(N.rebind(BASE, SPARE, out, exts=("co2",)).status, "written")
        self.assertEqual(N.rebind(BASE, SPARE, self.tmp / "NR0000.co2", exts=("co2",)).status, "refused")
        self.assertEqual(N.rebind(BASE, SPARE, self.tmp / "NR_AP_y.sl2", exts=("co2",)).status, "refused")

    def test_rebind_save_guards(self):
        d = self.tmp / "saves"
        d.mkdir()
        mine = d / STAGE
        mine.write_bytes(N.rebind_bytes(self.base, MAIN))
        live = d / LIVE
        live.write_bytes(N.rebind_bytes(self.base, MAIN))
        self.assertEqual(N.rebind_save(live, [d], lambda: False, SPARE, exts=(TAG,)).status, "refused")  # NR0000.*
        self.assertEqual(N.rebind_save(mine, [d], lambda: True, SPARE, exts=(TAG,)).status, "refused")  # game runs
        self.assertEqual(N.rebind_save(mine, [d], lambda: False, SPARE).status, "refused")  # sl2 only by default
        self.assertEqual(N.rebind_save(mine, [self.tmp], lambda: False, SPARE, exts=(TAG,)).status, "refused")
        self.assertEqual(N.rebind_save(mine, [d], lambda: False, MAIN, exts=(TAG,)).status, "exists")
        self.assertEqual(N.Save(live.read_bytes()).steamid(), MAIN)
        self.assertEqual(N.rebind_save(mine, [d], lambda: False, SPARE, exts=(TAG,)).status, "written")
        self.assertEqual(N.Save(mine.read_bytes()).steamid(), SPARE)
        self.assertEqual(mine.read_bytes(), N.rebind_bytes(self.base, SPARE))  # same records as a bind from the base

    def test_own_template_with_the_vanilla_copy_is_cleaned(self):
        main = self.account(MAIN)
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(b"JP's own template")
        with patch.object(client, "save_characters", return_value=[0, 1]), \
                patch.object(client, "clean_copied_character",
                             return_value=SimpleNamespace(ok=True, status="cleaned")) as clean, \
                patch.object(client, "set_seed_hero", return_value=None) as hero, \
                patch.object(N, "rebind_save", return_value=N.RebindResult("exists")):
            ctx, log = self.launch()
        self.assertEqual(clean.call_args.kwargs["exts"], (TAG,))
        self.assertEqual(clean.call_args.args[0], main / STAGE)   # edits only ever touch the NR_AP_ copy
        self.assertEqual(hero.call_args.kwargs["exts"], (TAG,))
        self.assertEqual(hero.call_args.args[0], main / STAGE)
        self.assertIn(client.CLEANED_SEED_MESSAGE, log)
        self.assertEqual(self.template.read_bytes(), b"JP's own template")
        self.assertEqual((main / LIVE).read_bytes(), b"JP's own template")
        self.assertFalse(client.template_origin_path().exists())

    def test_solo_save_is_copied_and_a_one_character_copy_is_not_cleaned(self):
        main = self.account(MAIN)
        (main / f"{SAVE}.sl2").write_bytes(N.rebind_bytes(self.base, MAIN))
        with patch.object(client, "clean_copied_character") as clean, \
                patch.object(client, "set_seed_hero") as hero:
            ctx, log = self.launch()
        self.assertEqual((main / LIVE).read_bytes(), (main / f"{SAVE}.sl2").read_bytes())
        clean.assert_not_called()
        hero.assert_not_called()  # the solo save already got its hero at its own /launch
        self.assertIn("from its solo save", log)
        self.assertFalse(self.template.exists())  # a solo save exists: no shipped template install on this launch

    def test_kept_seed_save_is_never_touched(self):
        main = self.account(MAIN)
        (main / LIVE).write_bytes(b"played co-op save")
        with patch.object(client, "clean_copied_character") as clean, \
                patch.object(client, "set_seed_hero") as hero:
            ctx, log = self.launch()
        self.assertEqual((main / LIVE).read_bytes(), b"played co-op save")
        self.assertFalse((main / STAGE).exists())
        clean.assert_not_called()
        hero.assert_not_called()
        self.assertFalse(self.template.exists())
        self.untouched(main)

    def test_prepared_copy_is_promoted_once(self):
        main = self.account(MAIN)
        prepared = N.rebind_bytes(self.base, MAIN)
        (main / STAGE).write_bytes(prepared)
        with patch.object(client, "clean_copied_character") as clean:
            ctx, log = self.launch()
        self.assertEqual((main / LIVE).read_bytes(), prepared)
        clean.assert_not_called()

    def test_prepared_copy_that_cannot_be_read_is_used_as_it_is(self):
        # nr_save can't read it (e.g. no AES backend, a changed format): as before this check, the game decides
        main = self.account(MAIN)
        (main / STAGE).write_bytes(b"not a save")
        ctx, log = self.launch()
        self.assertEqual((main / LIVE).read_bytes(), b"not a save")
        self.assertIn("couldn't read the Steam account", log)

    def test_prepared_copy_that_cannot_be_bound_is_kept_and_new_game_offered(self):
        spare = self.account(SPARE)
        self.active = SPARE
        foreign = N.rebind_bytes(self.base, MAIN)
        (spare / STAGE).write_bytes(foreign)
        failed = N.RebindResult("failed", "disk full")
        with patch.object(N, "rebind_save", return_value=failed):
            ctx, log = self.launch()
        self.assertEqual((spare / STAGE).read_bytes(), foreign)  # a player's file is never removed
        self.assertFalse((spare / LIVE).exists())
        self.assertIn("couldn't bind", log)
        self.assertIn(client.NEW_SEED_MESSAGE, log)
        self.assertTrue(client.load_state(SAVE)["verify_new_save"])

    def test_prepared_copy_from_another_account_is_bound_before_promotion(self):
        # a co-op save brought from another PC/account and renamed to <save>.<tag> (what the kept-save error says)
        spare = self.account(SPARE)
        self.active = SPARE
        (spare / STAGE).write_bytes(N.rebind_bytes(self.base, MAIN))
        (spare / f"{STAGE}.bak").write_bytes(N.rebind_bytes(self.base, MAIN))
        ctx, log = self.launch()
        self.assertEqual((spare / LIVE).read_bytes(), N.rebind_bytes(self.base, SPARE))
        self.assertEqual((spare / f"{LIVE}.bak").read_bytes(), N.rebind_bytes(self.base, SPARE))
        self.assertIn(f"it now belongs to {SPARE}", log)
        self.untouched(spare)

    def test_kept_save_of_another_account_is_reported_not_edited(self):
        spare = self.account(SPARE)
        self.active = SPARE
        foreign = N.rebind_bytes(self.base, MAIN)
        (spare / LIVE).write_bytes(foreign)
        ctx, log = self.launch()
        self.assertEqual((spare / LIVE).read_bytes(), foreign)   # never edited
        self.assertIn(f"belongs to another Steam account ({MAIN})", log)
        self.assertIn(f"rename {LIVE} to {STAGE}", log)
        self.assertFalse((spare / STAGE).exists())

    def test_kept_save_of_this_account_says_nothing(self):
        main = self.account(MAIN)
        (main / LIVE).write_bytes(N.rebind_bytes(self.base, MAIN))
        ctx, log = self.launch()
        self.assertNotIn("another Steam account", log)

    def test_promote_never_replaces_and_only_takes_a_seed_tag(self):
        main = self.account(MAIN)
        (main / STAGE).write_bytes(b"new")
        (main / LIVE).write_bytes(b"old")
        self.assertFalse(client.promote_coop_save(main, STAGE, TAG))
        self.assertEqual((main / LIVE).read_bytes(), b"old")
        (main / f"{SAVE}.co2").write_bytes(b"x")
        for stage, tag in ((f"{SAVE}.co2", "co2"), (f"{SAVE}.sl2", "sl2"), ("NR0000.x", TAG), (STAGE, "co2")):
            with self.assertRaises(ValueError):
                client.promote_coop_save(main, stage, tag)
        self.untouched(main)

    def test_failed_template_copy_falls_back_to_new_game(self):
        main = self.account(MAIN)
        self.template.parent.mkdir(parents=True)
        self.template.write_bytes(b"JP's own template")
        with patch.object(client, "copy_template_to_seed", return_value=False):
            ctx, log = self.launch()
        self.assertFalse((main / LIVE).exists())
        self.assertIn(client.NEW_SEED_MESSAGE, log)
        self.assertNotIn(client.TEMPLATE_START_MESSAGE, log)

    def test_a_seamless_outside_our_folder_is_never_changed(self):
        main = self.account(MAIN)
        other = self.tmp / "Games" / "SeamlessCoop"
        other.mkdir(parents=True)
        (other / "nrsc.dll").write_bytes(b"the player's normal Seamless")
        (other / "nrsc_settings.ini").write_bytes(INI.encode("latin-1"))
        with patch.object(client, "SEAMLESS_DLL", other / "nrsc.dll"):
            ctx, log = self.launch(expect=False)
        self.assertEqual((other / "nrsc_settings.ini").read_bytes(), INI.encode("latin-1"))
        self.assertFalse((other / "nrsc_settings.ini.before-ap").exists())
        self.assertIn("only uses its own copy", log)
        self.assertFalse((main / LIVE).exists())
        self.untouched(main)


if __name__ == "__main__":
    unittest.main(verbosity=1)
