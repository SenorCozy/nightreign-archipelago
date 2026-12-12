"""Build Hero Builder packages from the player's supported Steam installation."""
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from . import hero_actions, hero_body, hero_resident, localmods
from .weapon_data import STARTING_KITS

REGULATION_HASH = "876a3ca279a4561d0c69f81fe5e510c75c59ab9a8a201694f8cf4a42c91e0268"
ACTION = "/action/script/c0000.hks"
log = logging.getLogger("Nightreign")


def game_inputs(directory):
    game = localmods.find_game(os.environ.get("NIGHTREIGN_AP_GAME", ""))
    if game is None:
        raise ValueError("Nightreign was not found in your Steam libraries. "
                         "For a custom installation set NIGHTREIGN_AP_GAME to its Game folder.")
    regulation = game / "regulation.bin"
    if hashlib.sha256(regulation.read_bytes()).hexdigest() != REGULATION_HASH:
        raise ValueError("The installed Nightreign regulation differs from the supported game version.")
    cache = Path(directory) / "inputs"
    script = cache / (hero_actions.STOCK_HASH + ".hks")
    if script.is_file():
        stock = script.read_bytes()
        if hashlib.sha256(stock).hexdigest() == hero_actions.STOCK_HASH:
            return stock, regulation
    cache.mkdir(parents=True, exist_ok=True)
    log.info("Preparing Hero Builder from your installed Nightreign game files.")
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        base = Path(temp) / "game"
        localmods.extract(game, base, [ACTION], log.info)
        extracted = base / ACTION.lstrip("/")
        stock = extracted.read_bytes()
        if hashlib.sha256(stock).hexdigest() != hero_actions.STOCK_HASH:
            raise ValueError("The installed Nightreign action script differs from the supported game version.")
        os.replace(extracted, script)
    return stock, regulation


def _run(command, work, env):
    try:
        result = subprocess.run(command, cwd=work, env=env, capture_output=True, text=True,
                                errors="replace", timeout=120,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Hero Builder timed out preparing the local regulation.") from exc
    if result.returncode:
        raise ValueError("Hero Builder could not prepare the regulation: " +
                         (result.stderr or result.stdout).strip()[-1500:])


def _smithbox():
    default = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Smithbox"
    folders = [Path(os.environ.get("NIGHTREIGN_AP_SMITHBOX") or default)]
    bundled = Path(os.environ.get("LOCALAPPDATA", "")) / "NightreignAP" / "hero-runtime"
    if (bundled / "Andre.SoulsFormats.dll").is_file():
        return bundled.resolve()
    for exe_name in ("Smithbox.Vulkan.exe", "Smithbox.OpenGL.exe"):
        exe = shutil.which(exe_name)
        if exe:
            folders.append(Path(exe).parent)
    for folder in folders:
        for library_dir in (folder / "Libs", folder):
            if (library_dir / "Andre.SoulsFormats.dll").is_file():
                return library_dir.resolve()
    raise ValueError("This build needs Smithbox to process your game's regulation. Extract Smithbox to "
                     "%LOCALAPPDATA%\\Programs\\Smithbox, or set NIGHTREIGN_AP_SMITHBOX to the folder "
                     "containing Andre.SoulsFormats.dll. Restart the client after changing an environment variable.")


def _merge(stock, first, second):
    if first == stock:
        return second
    if len(first) != len(stock) or len(second) != len(stock):
        raise ValueError("Hero Builder tables changed size unexpectedly.")
    result = bytearray(second)
    for offset, (before, a, b) in enumerate(zip(stock, first, second)):
        if a != before:
            if b not in (before, a):
                raise ValueError("Hero Builder components disagree on a regulation field.")
            result[offset] = a
    return bytes(result)


def regulation_for(packed, actor, passive, appearance, stats, *, dlc, resident, body, ability_donors):
    smithbox = _smithbox()
    dotnet = shutil.which("dotnet")
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not dotnet or not csc.is_file():
        raise ValueError("Install the Windows x64 .NET 10 runtime and enable .NET Framework 4.x for Hero Builder.")
    env = dict(os.environ, PATH=str(smithbox) + os.pathsep + os.environ.get("PATH", ""),
               DOTNET_CLI_TELEMETRY_OPTOUT="1")
    names = set()
    if body:
        names.update((hero_body.STATUS, hero_body.PROTECTOR))
    native = hero_resident.native_table(actor, passive, False)
    if native:
        names.add(native)
    confluence = hero_resident.changes_confluence(actor, passive, False)
    if confluence:
        names.add(hero_body.EFFECT)
    sword = ability_donors and ability_donors["skill"] == "Executor" and actor != "Executor"
    if resident or sword:
        names.add(hero_body.PROTECTOR)
    if ability_donors:
        names.update((hero_body.ABILITY, hero_body.OPERATIONS))
        if any(ability_donors[p] not in ("native", None, actor) for p in ("skill", "ultimate")):
            names.add(hero_body.ACTION_EQUIPMENT)
        if hero_body.changes_charge_relics(actor, ability_donors["skill"]):
            names.update((hero_body.ATTACH, hero_body.EFFECT))

    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        helper = work / "HeroRegulation.exe"
        source = work / "hero_regulation.cs"
        source.write_bytes(localmods._data_file("hero_regulation.cs"))
        _run([str(csc), "/nologo", "/out:" + str(helper), str(source)], work, env)
        runtime = {"runtimeOptions": {"tfm": "net10.0", "framework": {
            "name": "Microsoft.NETCore.App", "version": "10.0.0"}}}
        helper.with_suffix(".runtimeconfig.json").write_text(json.dumps(runtime), encoding="utf8")
        command = [dotnet, str(helper), str(smithbox), str(packed)]
        _run(command + ["extract", str(work), *sorted(names)], work, env)
        stock = {name: (work / name).read_bytes() for name in names}
        edits = hero_body.build_body_trial(stock, actor, appearance, stats, dlc=dlc) if body else {}
        if native:
            edits[native] = hero_resident.replace_native(stock[native], actor)
        if confluence:
            edits[hero_body.EFFECT] = hero_resident.build_confluence(stock[hero_body.EFFECT], actor)
        if ability_donors:
            edits[hero_body.ABILITY] = hero_body.build_ability_row(stock, actor, **ability_donors)
            edits[hero_body.OPERATIONS] = hero_body.build_operation_rows(stock, actor, **ability_donors)
            if hero_body.ACTION_EQUIPMENT in names:
                edits[hero_body.ACTION_EQUIPMENT] = hero_body.build_action_equipment(
                    stock, STARTING_KITS, actor, ability_donors["skill"], ability_donors["ultimate"])
            for name, data in hero_body.build_charge_relics(stock, actor, ability_donors["skill"]).items():
                edits[name] = _merge(stock[name], data, edits.get(name, stock[name]))
        if resident or sword:
            armor = stock[hero_body.PROTECTOR]
            changed = hero_resident.build_resident_trial(armor, actor, passive) if resident else armor
            if sword:
                changed = hero_resident.add_sword_charge(armor, changed, actor)
            edits[hero_body.PROTECTOR] = _merge(armor, changed, edits.get(hero_body.PROTECTOR, armor))
        output = work / "regulation.bin"
        args = [str(output)]
        for name, data in sorted(edits.items()):
            dest = work / (name + ".updated")
            dest.write_bytes(data)
            args.extend((name, str(work / name), str(dest)))
        _run(command + args, work, env)
        return output.read_bytes()
