"""Exercise the Windows player package in disposable installation directories, without starting the game."""
import hashlib
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from shutil import copytree


def main():
    player = Path(__file__).resolve().parents[1] / "player"
    with TemporaryDirectory(prefix="nightreign-install-") as scratch:
        root = Path(scratch).resolve()
        bundle = root / "Downloads" / "Nightreign AP [test]"
        local = root / "Local"
        program_data = root / "ProgramData"
        default_ap = program_data / "Archipelago"
        second_ap = root / "Alternate Launcher"
        world = Path("custom_worlds/nightreign.apworld")
        installed = local / "NightreignAP"
        env = dict(os.environ, LOCALAPPDATA=str(local), APPDATA=str(root / "Roaming"),
                   PROGRAMDATA=str(program_data), NIGHTREIGN_AP_ME3="")
        env["PATH"] = os.pathsep.join(str(Path(os.environ["SystemRoot"]) / rel) for rel in (
            "System32", "System32/WindowsPowerShell/v1.0"))
        # The batch installer starts Windows PowerShell 5.1, including when this
        # harness runs from pwsh 7 or a development shell with its own module path.
        env["PSModulePath"] = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/Modules")
        copytree(player, bundle)

        def run(args, expected=0, keypress=None):
            result = subprocess.run(args, cwd=bundle, env=env, input=keypress, capture_output=True,
                                    text=True, errors="replace", timeout=45)
            output = result.stdout + result.stderr
            assert result.returncode == expected, (result.returncode, output)
            return output

        def action(name, ap, expected=0):
            return run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(bundle / f"{name}.ps1"), "-ArchipelagoDir", str(ap)], expected)

        for ap in (default_ap, second_ap):
            ap.mkdir(parents=True)
            (ap / "ArchipelagoLauncher.exe").touch()
        action("install", root / "missing", expected=1)
        assert not installed.exists() and not (default_ap / world).exists()

        output = run(["cmd.exe", "/d", "/c", "Install.bat"], keypress="\n")
        assert "Install me3 before using /launch" in output
        for source, target in (
            (bundle / "nightreign.apworld", default_ap / world),
            (bundle / "nr_ap_client/nr_ap_client.dll", installed / "nr_ap_client.dll"),
            (bundle / "nrpause/nrpause.dll", installed / "nrpause/nrpause.dll"),
            (bundle / "nrpause/nrpause.ini", installed / "nrpause/nrpause.ini"),
            (bundle / "template-base/base_template.sl2", installed / "template-base/base_template.sl2"),
        ):
            assert hashlib.sha256(source.read_bytes()).digest() == hashlib.sha256(target.read_bytes()).digest()
        for file in (bundle / "hero-runtime").iterdir():
            assert (installed / "hero-runtime" / file.name).read_bytes() == file.read_bytes()
        assert hashlib.sha256((bundle / "template-base/base_template.sl2").read_bytes()).hexdigest() == \
            "a3358d40a2cc22662761d86efecdefe3e51db054a897c982fe7e3d6b735e698c"
        # 0.0.123: the installer only copies the base template; it never creates or replaces the player's template,
        # and never writes to the (fake) %APPDATA%\Nightreign save folders.
        assert not (installed / "template").exists()
        saves = root / "Roaming" / "Nightreign" / "76561198000000011"
        saves.mkdir(parents=True)
        (saves / "NR0000.sl2").write_bytes(b"fake vanilla save")
        own = installed / "template" / "NR_AP_template.sl2"
        own.parent.mkdir()
        own.write_bytes(b"player's own template")

        # The official me3 installer (0.13.0) puts me3 here, and its PATH entry only reaches windows opened later.
        official = local / "Programs" / "garyttierney" / "me3" / "bin" / "me3.exe"
        official.parent.mkdir(parents=True)
        official.touch()
        output = run(["cmd.exe", "/d", "/c", "Install.bat"], keypress="\n")
        assert str(official) in output and "Install me3 before using /launch" not in output, output
        official.unlink()

        marker = "user settings from before upgrade"
        (installed / "nr_ap_client.ini").write_text(marker)
        (installed / "nrpause/nrpause.ini").write_text("custom pause setting")
        me3 = root / "Tools" / "me3.exe"
        me3.parent.mkdir()
        me3.touch()  # Only discovery is exercised.
        env["NIGHTREIGN_AP_ME3"] = str(me3)
        for _ in range(2):
            assert str(me3) in action("install", second_ap)
            assert (installed / "nr_ap_client.ini.bak").read_text() == marker
            assert (installed / "nrpause/nrpause.ini").read_text() == "custom pause setting"
        assert (second_ap / world).read_bytes() == (bundle / "nightreign.apworld").read_bytes()

        state = installed / "state" / "sample.json"
        state.parent.mkdir()
        state.write_text("{}")
        assert own.read_bytes() == b"player's own template"
        assert sorted(p.name for p in saves.iterdir()) == ["NR0000.sl2"]
        action("uninstall", second_ap)
        assert not (installed / "hero-runtime").exists()
        assert state.is_file() and not (second_ap / world).exists() and (default_ap / world).is_file()
        assert own.read_bytes() == b"player's own template" and not (installed / "template-base").exists()
        assert (saves / "NR0000.sl2").read_bytes() == b"fake vanilla save"

        # A genuinely fresh PC without AP should receive the install instructions and a failure code.
        env["PROGRAMDATA"] = str(root / "No Launcher")
        output = run(["cmd.exe", "/d", "/c", "Install.bat"], expected=1, keypress="\n")
        assert "Archipelago not found" in output and "Done. Restart" not in output
        print("Packaged installer passed clean setup, paths with spaces/brackets, dependency discovery, "
              "custom AP paths, repeat upgrades, scoped uninstall and missing-launcher status.")


if __name__ == "__main__":
    main()
