"""Optional local mods, built on the PLAYER's machine from their own game files (nothing game-derived ships).

`/buildmods` in the Nightreign client runs `build_talk_menu`: the Small Jar Bazaar (Roundtable Hold) gets the
Archipelago menu (Archipelago Armory pages, Archipelago Shop, Change Nightfarer). The vanilla talk script is read
from the player's own game archives, patched with OUR edit below, and recompiled with esdtool. Output: an me3 package
folder (`%LOCALAPPDATA%\\NightreignAP\\talkmod`) that `/launch` loads when it exists.

Third-party tools, never bundled (licenses checked 2026-11-22):
- esdtool / ESDLang (thefifthmatt, https://github.com/thefifthmatt/ESDLang): no license file, so players download it
  themselves. It needs oo2core_6_win64.dll (Oodle) next to it; its README says to copy it from the Elden Ring folder.
- WitchyBND (GPL-3.0) is NOT needed for the talk menu (only for the icon archives, not built here yet).

Standalone module (no package imports): tools/talkmod/build_talkmod.py loads it by path for the dev build.
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List, Optional

GAME_SUBDIR = Path("steamapps") / "common" / "ELDEN RING NIGHTREIGN" / "Game"
ER_SUBDIR = Path("steamapps") / "common" / "ELDEN RING" / "Game"
OODLE = "oo2core_6_win64.dll"
TALK_BND = "/script/talk/m10_00_00_00.talkesdbnd.dcx"
# esdtool loads the text archives and regulation.bin from its -basedir as well
EXTRACT = [TALK_BND, "/msg/engus/item_dlc01.msgbnd.dcx", "/msg/engus/menu_dlc01.msgbnd.dcx",
           "/msg/engus/ngword.msgbnd.dcx"]

ESD = "t605001000"  # the Small Jar Bazaar's talk script
SIGNBOARD_ESD = "t618001000"
MENU = '''
def t605001000_x50():
    """Archipelago menu (added by Nightreign AP). Returns 1 = open the vanilla Bazaar, 0 = leave."""
    while True:
        ClearTalkListData()
        ClearPreviousMenuSelection()
        # action:20000010:"Purchase"
        AddTalkListData(1, 20000010, -1)
        # 26100001 / 26100002: "Archipelago Armory" / "Archipelago Shop" (text written in memory by the client)
        AddTalkListDataIf(GetEventFlag(67001), 2, 26100001, -1)
        AddTalkListDataIf(GetEventFlag(67002), 3, 26100002, -1)
        # 26100003: "Change Nightfarer" (the game's Character Selection, so the Roundtable model refreshes)
        AddTalkListData(4, 26100003, -1)
        # action:20000009:"Leave"
        AddTalkListData(99, 20000009, -1)
        ShowShopMessage(TalkOptionsType.Regular)
        assert not (CheckSpecificPersonMenuIsOpen(1, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        if GetTalkListEntryResult() == 1:
            return 1
        elif GetTalkListEntryResult() == 2:
            assert t605001000_x51()
        elif GetTalkListEntryResult() == 3:
            SetEventFlag(67006, FlagState.On)
            OpenJarShop(600000, 600999)
            assert not (CheckSpecificPersonMenuIsOpen(38, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        elif GetTalkListEntryResult() == 4:
            OpenChangeCharacterMenu()
            assert not (CheckSpecificPersonMenuIsOpen(35, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        else:
            return 0


def t605001000_x51():
    """Archipelago Armory pages (added by Nightreign AP): Weapons / Talismans / Items, each its own shop page."""
    while True:
        ClearTalkListData()
        ClearPreviousMenuSelection()
        # 26100004 / 05 / 06: "Weapons" / "Talismans" / "Items"; shown only when that page has entries (67003-67005)
        AddTalkListDataIf(GetEventFlag(67003), 1, 26100004, -1)
        AddTalkListDataIf(GetEventFlag(64890), 4, 26100007, -1)
        AddTalkListDataIf(GetEventFlag(67004), 2, 26100005, -1)
        AddTalkListDataIf(GetEventFlag(67005), 3, 26100006, -1)
        # action:26100029:"Cancel"
        AddTalkListData(99, 26100029, -1)
        ShowShopMessage(TalkOptionsType.Regular)
        assert not (CheckSpecificPersonMenuIsOpen(1, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        if GetTalkListEntryResult() == 1:
            SetEventFlag(64900, FlagState.Off)
            assert not GetEventFlag(64910) or not GetEventFlag(64890)
            OpenRegularShop(100000, 100599)
            assert not (CheckSpecificPersonMenuIsOpen(5, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        elif GetTalkListEntryResult() == 2:
            OpenRegularShop(100600, 100749)
            assert not (CheckSpecificPersonMenuIsOpen(5, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        elif GetTalkListEntryResult() == 3:
            OpenRegularShop(100750, 100999)
            assert not (CheckSpecificPersonMenuIsOpen(5, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        elif GetTalkListEntryResult() == 4:
            SetEventFlag(64900, FlagState.On)
            assert GetEventFlag(64910) or not GetEventFlag(64890)
            OpenRegularShop(100000, 100599)
            assert not (CheckSpecificPersonMenuIsOpen(5, 0) and not CheckSpecificPersonGenericDialogIsOpen(0))
        else:
            return 0
'''
OLD = '''    SetEventFlag(10001915, FlagState.On)
    """State 1"""
    OpenJarShop(10000, 10999)
'''
# ESD needs an explicit if/else here: a bare "if" before the next state compiles as "wait until" (seen 2026-11-22).
NEW = '''    SetEventFlag(10001915, FlagState.On)
    if GetEventFlag(67001) or GetEventFlag(67002):
        call = t605001000_x50()
        if call.Get() == 0:
            return 0
        elif call.Get() == 1:
            pass
    else:
        pass
    """State 1"""
    OpenJarShop(10000, 10999)
'''


def patch_script(src: str) -> str:
    """The vanilla Bazaar script + our menu. Raises if the vanilla script changed (game patch)."""
    if src.count(OLD) != 1:
        raise RuntimeError("the vanilla Bazaar talk script changed (game patch?): this version can't patch it")
    return src.replace(OLD, NEW, 1).rstrip("\n") + "\n" + MENU


def patch_signboard(src: str) -> str:
    """Include the fifth Earth in the native parent Conjure option. Check the exact action before editing."""
    func, = (node for node in ast.parse(src).body if isinstance(node, ast.FunctionDef)
             and node.name == SIGNBOARD_ESD + "_x6")
    calls = [n for n in ast.walk(func) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "AddTalkListDataAltIf" and len(n.args) == 6
             and all(isinstance(v, (ast.Constant, ast.UnaryOp)) for v in n.args[1:])
             and [ast.literal_eval(v) for v in n.args[1:]] == [3, 26100020, -1, 0, False]]
    if len(calls) != 1:
        raise ValueError("Unrecognized Signboard Conjure action")
    predicate = calls[0].args[0]
    expected = " or ".join(f"GetEventFlag({n})" for n in range(140, 144))
    desired = expected + " or GetEventFlag(144)"
    syntax = ast.dump(predicate)
    if syntax == ast.dump(ast.parse(desired, mode="eval").body):
        return src
    if syntax != ast.dump(ast.parse(expected, mode="eval").body):
        raise ValueError("Unrecognized Signboard Conjure condition")
    # AST columns are UTF-8 byte offsets. Preserve all other bytes in this decompilation.
    lines = src.encode("utf8").splitlines(keepends=True)
    i = predicate.end_lineno - 1
    pos = predicate.end_col_offset
    lines[i] = lines[i][:pos] + b" or GetEventFlag(144)" + lines[i][pos:]
    return b"".join(lines).decode("utf8")


def steam_libraries() -> List[Path]:
    roots = [Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"]
    out: List[Path] = []
    for root in roots:
        vdf = root / "steamapps" / "libraryfolders.vdf"
        out.append(root)
        if vdf.is_file():
            out += [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(errors="ignore"))]
    seen, uniq = set(), []
    for p in out:
        if str(p).lower() not in seen:
            seen.add(str(p).lower())
            uniq.append(p)
    return uniq


def find_game(hint: str = "") -> Optional[Path]:
    cands = [Path(hint)] if hint else []
    cands += [lib / GAME_SUBDIR for lib in steam_libraries()]
    return next((c for c in cands if (c / "nightreign.exe").is_file()), None)


def find_esdtool(hint: str = "") -> Optional[Path]:
    cands = [Path(hint)] if hint else []
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "esdtool"
    if base.is_dir():
        cands += sorted(base.rglob("esdtool.exe"))
    for c in cands:
        exe = c if c.suffix.lower() == ".exe" else c / "esdtool.exe"
        if exe.is_file():
            return exe
    return None


def ensure_oodle(esdtool: Path, log: Callable[[str], None]) -> bool:
    """esdtool needs Oodle next to it (its README: copy it from your Elden Ring folder)."""
    if (esdtool.parent / OODLE).is_file():
        return True
    for lib in steam_libraries():
        src = lib / ER_SUBDIR / OODLE
        if src.is_file():
            shutil.copy2(src, esdtool.parent / OODLE)
            log(f"Copied {OODLE} from your Elden Ring install next to esdtool (as its README asks).")
            return True
    log(f"esdtool needs {OODLE} in its folder ({esdtool.parent}). Copy it from your Elden Ring game folder "
        "(or another tool that ships it) and run /buildmods again.")
    return False


def _data_file(name: str) -> bytes:
    here = Path(__file__).parent / "localmods_data" / name
    if here.is_file():
        return here.read_bytes()
    import pkgutil  # inside the .apworld zip
    data = pkgutil.get_data(__package__ or "worlds.nightreign", f"localmods_data/{name}")
    if data is None:
        raise FileNotFoundError(name)
    return data


def extract(game: Path, out_dir: Path, paths: List[str], log: Callable[[str], None]) -> None:
    """Read files out of the game's encrypted archives (read-only on the game folder) with our extractor."""
    tools = out_dir.parent / "extractor"
    tools.mkdir(parents=True, exist_ok=True)
    for name in ("Extract-NrFiles.ps1", "bhd_extract.cs"):
        (tools / name).write_bytes(_data_file(name))
    q = lambda s: "'" + str(s).replace("'", "''") + "'"  # noqa: E731
    cmd = (f"& {q(tools / 'Extract-NrFiles.ps1')} -GameDir {q(game)} -SmithboxDir {q(tools / 'none')} "
           f"-Pattern '^$' -ExtraPaths @({','.join(q(p) for p in paths)}) -OutDir {q(out_dir)}")
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                       capture_output=True, text=True)
    for line in (r.stdout or "").splitlines()[-4:]:
        log(line)
    missing = [p for p in paths if not (out_dir / p.lstrip("/")).is_file()]
    if r.returncode != 0 or missing:
        raise RuntimeError(f"extraction failed ({r.stderr.strip()[-300:] or missing})")


def build_talk_menu(out_pkg: Path, work: Path, log: Callable[[str], None], game_hint: str = "",
                    esdtool_hint: str = "") -> bool:
    """The Bazaar menu into out_pkg/script/talk. True on success; every failure is explained through log()."""
    game = find_game(game_hint)
    if not game:
        log("Nightreign wasn't found in your Steam libraries: /buildmods game=<path to ...\\Game>")
        return False
    esdtool = find_esdtool(esdtool_hint)
    if not esdtool:
        log("Bazaar menu skipped: it needs esdtool, an optional tool that isn't included (the rest of /buildmods and "
            "the game work without it). To add the menu, download esdtool (https://github.com/thefifthmatt/ESDLang, "
            "Releases), unzip it to %LOCALAPPDATA%\\Programs\\esdtool, then /buildmods again (or /buildmods "
            "esdtool=<path to esdtool.exe>).")
        return False
    if not ensure_oodle(esdtool, log):
        return False
    base = work / "base"
    if base.exists():
        shutil.rmtree(base)
    log(f"Reading the Roundtable talk scripts from your game ({game}) ...")
    extract(game, base, EXTRACT, log)
    shutil.copy2(game / "regulation.bin", base / "regulation.bin")
    bnd = base / TALK_BND.lstrip("/")
    py_dir = work / "py"
    if py_dir.exists():
        shutil.rmtree(py_dir)
    py_dir.mkdir(parents=True)
    run = lambda args: subprocess.run([str(esdtool), "-nr", "-basedir", str(base), *args],  # noqa: E731
                                      cwd=str(esdtool.parent), capture_output=True, text=True,
                                      env={"DOTNET_ROLL_FORWARD": "Major", **os.environ})
    r = run(["-i", str(bnd), "-f", ESD, SIGNBOARD_ESD, "-writepy", str(py_dir / "%e.py")])
    src_py, board_py = (py_dir / f"{name}.py" for name in (ESD, SIGNBOARD_ESD))
    if not all(p.is_file() for p in (src_py, board_py)):
        r = run(["-i", str(bnd), "-writepy", str(py_dir / "%e.py")])  # older esdtool: no -f filter
    if not all(p.is_file() for p in (src_py, board_py)):
        log(f"esdtool couldn't decompile the Bazaar and Signboard: {(r.stderr or r.stdout)[-300:]}")
        return False
    src_py.write_text(patch_script(src_py.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    board_py.write_text(patch_signboard(board_py.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    # Compile into a fresh staging folder and only replace the live file once a non-empty binder came out
    # (Astra's review: compiling straight into the package let an old file pass the existence check, and a failed
    # build could leave a broken menu in place).
    stage = work / "out"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    r = run(["-i", str(bnd), "-i", str(src_py), str(board_py), "-writebnd", str(stage.resolve())])
    built = stage / bnd.name
    if r.returncode != 0 or not built.is_file() or built.stat().st_size < 1024:
        log(f"esdtool couldn't build the menu: {(r.stderr or r.stdout)[-300:]}")
        return False
    talk = out_pkg / "script" / "talk"
    talk.mkdir(parents=True, exist_ok=True)
    tmp = talk / (bnd.name + ".new")
    shutil.copy2(built, tmp)
    os.replace(tmp, talk / bnd.name)
    log(f"Built the Archipelago Bazaar menu: {talk / bnd.name}")
    return True


# Pain: Level Unlocks (0.0.115). The Site of Grace's "Level up" branch (t000001000_x26 in m00_00_00_00) also needs
# LEVEL_GATE_FLAG; the companion keeps the flag on while the player may still level (and always on for seeds
# without Level Unlocks, so this package never blocks an ordinary seed). Lab-verified 2026-11-26/27
# (seeds/level-cap-lab). The DLL's native cap (/levelcap) is what stops an open Level Up menu; this edit only adds
# the "Already at highest level" prompt at the grace.
GRACE_BND = "/script/talk/m00_00_00_00.talkesdbnd.dcx"
GRACE_ESD = "t000001000"
LEVEL_GATE_FLAG = 69980
_GATE_COND = f"GetPlayerStat(PlayerStat.RuneLevel) <= GetMaxRuneLevel() and GetEventFlag({LEVEL_GATE_FLAG})"
_GATE_X26 = f'''def t000001000_x26():
    """State 0"""
    while True:
        """State 1"""
        if {_GATE_COND}:
            """State 2"""
            SetWorkValue(0, 0)
            def ExitPause():
                SetWorkValue(0, 0)
            assert t000001000_x28() or not ({_GATE_COND})
        else:
            """State 3"""
            assert t000001000_x27() or ({_GATE_COND})
    """Unused"""
    """State 4"""
    return 0
'''


def _functions(text: str) -> dict:
    import ast
    return {n.name: n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)}


def build_grace_gate(out_pkg: Path, work: Path, log: Callable[[str], None], game_hint: str = "",
                     esdtool_hint: str = "") -> bool:
    """The Level Unlocks grace edit into out_pkg/script/talk. True on success; failures are explained via log()."""
    import ast
    game = find_game(game_hint)
    esdtool = find_esdtool(esdtool_hint)
    if not game or not esdtool or not ensure_oodle(esdtool, log):
        log("Level Unlocks: the optional grace prompt was skipped; it needs the game folder and esdtool (see the "
            "Bazaar menu message). The level cap works without it.")
        return False
    base = work / "grace-base"
    if base.exists():
        shutil.rmtree(base)
    extract(game, base, [GRACE_BND, *EXTRACT[1:]], log)
    shutil.copy2(game / "regulation.bin", base / "regulation.bin")
    bnd = base / GRACE_BND.lstrip("/")
    run = lambda args: subprocess.run([str(esdtool), "-nr", "-noannotate", "-basedir", str(base), *args],  # noqa: E731
                                      cwd=str(esdtool.parent), capture_output=True, text=True,
                                      env={"DOTNET_ROLL_FORWARD": "Major", **os.environ})
    py_dir = work / "grace-py"
    for d in (py_dir, work / "grace-check"):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    run(["-i", str(bnd), "-f", GRACE_ESD, "-writepy", str(py_dir / "%e.py")])
    src_py = py_dir / f"{GRACE_ESD}.py"
    if not src_py.is_file():
        log("Level Unlocks: esdtool couldn't decompile the Site of Grace script.")
        return False
    text = src_py.read_text(encoding="utf-8-sig")
    funcs = _functions(text)
    node = funcs.get(GRACE_ESD + "_x26")
    body = ast.get_source_segment(text, node) if node else ""
    if not ("GetMaxRuneLevel()" in body and "t000001000_x28()" in body and "t000001000_x27()" in body):
        log("Level Unlocks: the Site of Grace script isn't the reviewed version (game update?); grace edit skipped.")
        return False
    lines = text.splitlines(keepends=True)
    lines[node.lineno - 1:node.end_lineno] = [_GATE_X26]
    src_py.write_text("".join(lines), encoding="utf-8", newline="\n")
    stage = work / "grace-out"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    r = run(["-i", str(bnd), "-i", str(src_py), "-writebnd", str(stage.resolve())])
    built = stage / bnd.name
    if r.returncode != 0 or not built.is_file() or built.stat().st_size < 1024:
        log(f"Level Unlocks: esdtool couldn't build the grace edit: {(r.stderr or r.stdout)[-300:]}")
        return False
    run(["-i", str(built), "-f", GRACE_ESD, "-writepy", str(work / "grace-check" / "%e.py")])
    check = (work / "grace-check" / f"{GRACE_ESD}.py")
    checked = check.read_text(encoding="utf-8-sig") if check.is_file() else ""
    got = _functions(checked) if checked else {}
    seg = ast.get_source_segment(checked, got[GRACE_ESD + "_x26"]) if GRACE_ESD + "_x26" in got else ""
    if f"GetEventFlag({LEVEL_GATE_FLAG})" not in seg or set(got) != set(funcs):
        log("Level Unlocks: the built grace edit didn't round-trip; not installed.")
        return False
    talk = out_pkg / "script" / "talk"
    talk.mkdir(parents=True, exist_ok=True)
    tmp = talk / (bnd.name + ".new")
    shutil.copy2(built, tmp)
    os.replace(tmp, talk / bnd.name)
    log(f"Level Unlocks: built the Site of Grace edit: {talk / bnd.name}")
    return True
