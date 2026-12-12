"""Run the regression checks against the APWorld and DLL staged for players."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
WORLD = ROOT / "player/nightreign.apworld"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archipelago", type=Path, help="Archipelago source directory for the test venv")
    parser.add_argument("--with-game", action="store_true", help="also build mixed recipes from installed Steam files")
    parser.add_argument("--player-zip", type=Path, help="verify every shipped file against the enclosing release")
    args = parser.parse_args()
    archipelago = args.archipelago.resolve()
    if not (archipelago / "Utils.py").is_file():
        parser.error("Supply the Archipelago source directory containing Utils.py.")
    if args.player_zip:
        player = ROOT / "player"
        with ZipFile(args.player_zip) as archive:
            members = [item for item in archive.infolist() if not item.is_dir()]
            files = {path.relative_to(player).as_posix(): path for path in player.rglob("*") if path.is_file()}
            if len(members) != len(files) or {item.filename for item in members} != files.keys():
                raise ValueError("Release file list differs from the staged player directory.")
            for item in members:
                path = files[item.filename]
                staged, released = path.read_bytes(), archive.read(item)
                if path.suffix.lower() in {".ini", ".md", ".txt", ".yaml", ".ps1", ".bat"}:
                    staged, released = (data.replace(b"\r\n", b"\n") for data in (staged, released))
                if staged != released:
                    raise ValueError(f"Release differs from staged file {item.filename}.")
        print(f"Verified {len(members)} files in {args.player_zip}.", flush=True)
    env = dict(os.environ, SKIP_REQUIREMENTS_UPDATE="1")
    # These operation messages disappeared when the native modules were built only in the lab.
    # Check the actual player DLL as well as the packaged Python compiler.
    native = (ROOT / "player/nr_ap_client/nr_ap_client.dll").read_bytes()
    for marker in (b"HUD assigned to hero", b"Summon Spirit:", b"Claw Shot: contact gate",
                   b"Cursed Sword weapon watcher ready", b"Enhanced Trance: hit predicate",
                   b"Necromancy: ghost-on-kill owner gate"):
        if marker not in native:
            raise ValueError(f"Missing Hero Builder runtime in the player DLL: {marker.decode()}")
    commands = [("build_world.py", "--check")]
    for suite in ("hero_empty_stock", "hero_no_hold", "launch_template", "coop_launch_template",
                  "hold_facilities", "armory_page_cache", "merchant_badges", "deepnight_text", "deep_goals", "quit_outs"):
        commands.append((f"test_{suite}.py", archipelago, WORLD))
    for suite in ("church_overlay", "hollow_markers", "player_installer"):
        commands.append((f"test_{suite}.py",))
    if args.with_game:
        commands.append(("test_hero_player_compiler.py", archipelago, "--apworld", WORLD, "--extended"))
    for script, *arguments in commands:
        print(f"Running {script}", flush=True)
        subprocess.run([sys.executable, "-I", "-B", TOOLS / script, *arguments], cwd=ROOT, env=env, check=True)
    print(f"Passed {len(commands)} candidate checks.")


if __name__ == "__main__":
    main()
