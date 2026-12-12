"""Build and read back one player's exact showcase recipe from the ZIP and installed game."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
import unittest  # enables the Archipelago test-world import filter

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archipelago", type=Path)
    parser.add_argument("--apworld", type=Path, help="actual candidate; default makes a fresh archive from source")
    parser.add_argument("--extended", action="store_true",
                        help="also compile base and DLC samples covering passive and equipment changes")
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from build_world import package
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        archive = args.apworld
        if archive is None:
            archive = work / "nightreign.apworld"
            archive.write_bytes(package())
        sys.path.insert(0, str(args.archipelago))
        os.environ.update(AP_TEST_WORLDS="generic", SKIP_REQUIREMENTS_UPDATE="1",
                          NIGHTREIGN_AP_HERO_DEV_ROOT=str(work / "absent"))
        import Utils
        Utils.user_path.cached_path = Utils.local_path()
        import worlds
        worlds.__path__.insert(0, str(archive.resolve()))
        from worlds.nightreign import herobuilder as rules, hero_package as pkg
        from worlds.nightreign.hero_session import HeroSession
        assert str(archive.resolve()) in pkg.__file__, pkg.__file__
        cfg = rules.slot_config("Wylder", rules.BASE_ROSTER, rules.ALL_PARTS, access="all_unlocked")
        received = set(rules.BASE_ROSTER)
        api = HeroSession(cfg, "showcase", 0, 1, work / "state", read_area=lambda: "hold")
        api.update_receipts(received)
        selection = dict(cfg["initial"], movement="Revenant", appearance="Revenant", passive="Revenant",
                         skill="Recluse", ultimate="Guardian", loadout="Raider")
        ticket = pkg.prepare_trial(api, "showcase", 0, 1, cfg, received, work / "builds", proposed=selection)
        assert ticket and pkg.matching_config(ticket, ticket.nonce, "showcase", 0, 1, cfg, selection,
                                              received=received)
        for asset in (pkg.ASSET, pkg.REGULATION):
            data = (ticket.package / asset).read_bytes()
            print(f"{asset}: {len(data):,} bytes, SHA256 {pkg._digest(data)}")
        from unittest.mock import patch
        from worlds.nightreign import hero_inputs
        with patch.object(hero_inputs, "regulation_for", side_effect=AssertionError("cache rebuilt")):
            again = pkg.prepare_trial(api, "showcase", 0, 1, cfg, received, work / "builds", proposed=selection)
        assert again.package == ticket.package and again.nonce != ticket.nonce
        print("PASS: player APWorld, Steam input, donor action, HUD, guide, equipment and stats package")
        if args.extended:
            for old_parts in (rules.PARTS, rules.ALL_PARTS):
                legacy = rules.slot_config("Duchess", rules.BASE_ROSTER, old_parts)
                received = {rules.component_item("skill", "Ironeye"), rules.component_item("ultimate", "Guardian")}
                api = HeroSession(legacy, "legacy", 0, 1, work / "legacy", read_area=lambda: "hold")
                api.update_receipts(received)
                selected = dict(legacy["initial"], skill="Ironeye", ultimate="Guardian")
                ticket = pkg.prepare_trial(api, "legacy", 0, 1, legacy, received, work / "builds", proposed=selected)
                assert (ticket.package / pkg.REGULATION).is_file()
                print(f"PASS: schema {legacy['version']} room compiles donor guide, hidden gear and HUD")
            cfg = rules.slot_config("Wylder", rules.FULL_ROSTER, rules.ALL_PARTS, access="all_unlocked")
            received = set(rules.FULL_ROSTER)
            api = HeroSession(cfg, "coverage", 0, 1, work / "state", read_area=lambda: "hold")
            api.update_receipts(received)
            for actor, skill in (("Executor", "Revenant"), ("Recluse", "Revenant"),
                                 ("Guardian", "Wylder"), ("Wylder", "Executor"),
                                 ("Undertaker", "Scholar"), ("Ironeye", "Undertaker")):
                selected = dict(cfg["initial"], movement=actor, loadout=actor, skill=skill)
                ticket = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds", proposed=selected)
                assert ticket and (ticket.package / pkg.REGULATION).is_file()
                assert pkg.matching_config(ticket, ticket.nonce, "coverage", 0, 1, cfg, selected, received=received)
                print(f"PASS: roster skill {skill} on {actor} from the packaged player compiler")
            for actor in rules.FULL_ROSTER:
                if actor == "Recluse":
                    continue
                selected = dict(cfg["initial"], movement=actor, appearance=actor, loadout=actor,
                                passive="Recluse", skill="Recluse")
                unpaired = dict(selected, skill=None)
                assert "Magic Cocktail" in pkg.apply_blocker(cfg, unpaired, received)
                ticket = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds", proposed=selected)
                assert (ticket.package / pkg.REGULATION).is_file()
                print(f"PASS: coupled Elemental Defense / Magic Cocktail on {actor}")
            for passive, skill, ultimate in (("Guardian", "Executor", "Ironeye"),
                                             ("Undertaker", "Ironeye", "Guardian")):
                selection = dict(cfg["initial"], passive=passive, skill=skill, ultimate=ultimate,
                                 stats="Guardian", appearance="Duchess")
                ticket = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds",
                                           proposed=selection)
                assert (ticket.package / pkg.REGULATION).is_file()
                print(f"PASS: {passive} passive / {skill} skill / {ultimate} art on Wylder")
            # Duchess | Necromancy. The DLL owner gate supplies the donor trigger (ticket.necromancy feeds
            # the launch environment); the compiled script clears the displaced Magnificent Poise exactly
            # as a blank passive would, and leaves Revenant's own movement and every other actor stock.
            from worlds.nightreign import hero_actions
            stock, _ = hero_inputs.game_inputs(work / "builds")
            duchess = dict(cfg["initial"], movement="Duchess", appearance="Duchess", loadout="Duchess",
                           skill=None, ultimate=None)
            necro = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds",
                                      proposed=dict(duchess, passive="Revenant"))
            assert necro.necromancy == 4, necro
            assert pkg.matching_config(necro, necro.nonce, "coverage", 0, 1, cfg, dict(duchess, passive="Revenant"),
                                       received=received)
            script = (necro.package / pkg.ASSET).read_bytes()
            blank = hero_actions.build_trial(stock, "Duchess", "native", "native", None, dlc=True)
            poise = hero_actions.build_trial(stock, "Duchess", "native", "native", "native", dlc=True)
            assert script == blank and script != poise, "displaced Duchess passive not cleared like blank"
            print("PASS: Duchess | Necromancy compiles; Magnificent Poise cleared like a blank passive")
            again = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds",
                                      proposed=dict(duchess, passive="Revenant"))
            assert again.package == necro.package and again.necromancy == 4
            # Wylder | Necromancy (0.0.137 candidate). Wylder is the slot base, so only the passive is
            # covered. The same DLL gate names hero 1; the displaced Sixth Sense clears through the
            # PlayerCommonParam override in the local regulation and the script matches a blank passive.
            wylder = dict(cfg["initial"], movement="Wylder", appearance="Wylder", loadout="Wylder",
                          skill=None, ultimate=None)
            raised = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds",
                                       proposed=dict(wylder, passive="Revenant"))
            assert raised.necromancy == 1, raised
            assert raised.movement_anchor is None and "passive" in raised.applied_parts, raised
            assert pkg.matching_config(raised, raised.nonce, "coverage", 0, 1, cfg, dict(wylder, passive="Revenant"),
                                       received=received)
            assert (raised.package / pkg.REGULATION).is_file(), "Sixth Sense suppression needs the local regulation"
            from worlds.nightreign import hero_resident
            assert hero_resident.native_table("Wylder", None, False) == "PlayerCommonParam.param"
            script = (raised.package / pkg.ASSET).read_bytes()
            blank = hero_actions.build_trial(stock, "Wylder", "native", "native", None, dlc=True,
                                             resident_armor=True)
            assert script == blank, "displaced Wylder passive not compiled like blank"
            print("PASS: Wylder | Necromancy compiles; Sixth Sense cleared by PlayerCommonParam like a blank passive")
            again = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds",
                                      proposed=dict(wylder, passive="Revenant"))
            assert again.package == raised.package and again.necromancy == 1
            controls = (dict(duchess, passive="Duchess"), dict(duchess, passive="Guardian"),
                        dict(wylder, passive="Wylder"), dict(wylder, passive="Guardian"),
                        dict(cfg["initial"], movement="Revenant", appearance="Revenant", loadout="Revenant", passive="Revenant"),
                        dict(cfg["initial"], movement="Revenant", appearance="Revenant", loadout="Revenant", passive="Guardian"))
            for selected in controls:
                ticket = pkg.prepare_trial(api, "coverage", 0, 1, cfg, received, work / "builds", proposed=selected)
                # Stock Wylder on the Wylder slot needs no template (ordinary /launch): no ticket at all.
                assert (ticket is None if selected == dict(wylder, passive="Wylder")
                        else ticket and ticket.necromancy is None), (selected, ticket)
            for actor in set(rules.FULL_ROSTER) - {"Wylder", "Duchess", "Revenant"}:
                blocked = pkg.apply_blocker(cfg, dict(cfg["initial"], movement=actor, loadout=actor, passive="Revenant"), received)
                assert blocked and blocked.startswith(f"Unsupported passive trial on {actor}: Revenant."), (actor, blocked)
            print("PASS: Necromancy owner is named only for Wylder and Duchess; cache reuse, stock controls and "
                  "other actors stay blocked")


if __name__ == "__main__":
    main()
