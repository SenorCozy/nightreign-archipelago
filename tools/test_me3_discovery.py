"""The companion's me3 discovery (client.find_me3) without Archipelago: NIGHTREIGN_AP_ME3 first, then the official
me3 installer's folder (%LOCALAPPDATA%\\Programs\\garyttierney\\me3\\bin), then a manual unpack, then PATH.
The functions are taken from client.py with ast, so the test needs no Archipelago install.
Usage: python tools/test_me3_discovery.py [path to client.py]"""
import ast
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from typing import Optional

client = Path(sys.argv[1] if len(sys.argv) > 1 else
              Path(__file__).resolve().parents[1] / "apworld" / "nightreign" / "client.py")
tree = ast.parse(client.read_text(encoding="utf-8"))
wanted = {"_user_path_me3", "me3_candidates", "find_me3"}
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in wanted]
assert {n.name for n in nodes} == wanted, "client.py no longer has the me3 discovery functions"
ns = {"os": os, "Path": Path, "shutil": shutil, "Optional": Optional}
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(client), "exec"), ns)
# The registry user PATH belongs to this PC; the test covers the fixed candidates only.
ns["_user_path_me3"] = lambda: ""

with TemporaryDirectory(prefix="nightreign-me3-") as scratch:
    root = Path(scratch)
    os.environ["LOCALAPPDATA"] = str(root)
    os.environ["NIGHTREIGN_AP_ME3"] = ""
    os.environ["PATH"] = str(root / "nothing-here")
    assert ns["find_me3"]() is None
    manual = root / "Programs" / "me3" / "bin" / "me3.exe"
    official = root / "Programs" / "garyttierney" / "me3" / "bin" / "me3.exe"
    custom = root / "Custom" / "me3.exe"
    for exe in (manual, official, custom):
        exe.parent.mkdir(parents=True)
    manual.touch()
    assert ns["find_me3"]() == str(manual)
    official.touch()
    assert ns["find_me3"]() == str(official), "the official installer's folder comes before a manual unpack"
    official.unlink()
    manual.unlink()
    assert ns["find_me3"]() is None
    official.touch()
    assert ns["find_me3"]() == str(official), "official installer only"
    custom.touch()
    os.environ["NIGHTREIGN_AP_ME3"] = str(custom)
    assert ns["find_me3"]() == str(custom), "NIGHTREIGN_AP_ME3 wins"
    os.environ["NIGHTREIGN_AP_ME3"] = ""
    official.unlink()
    os.environ["PATH"] = str(custom.parent)
    assert ns["find_me3"]() is not None and Path(ns["find_me3"]()).name.lower() == "me3.exe", "PATH fallback"
print("me3 discovery: env override, official installer, manual unpack and PATH fallback ok")
