"""Run a lab test with worlds.nightreign loaded from this checkout's apworld/ (nothing is installed or copied).
Usage: <Archipelago-src>/.venv/Scripts/python.exe -I -B tools/labs/run_lab_test.py <Archipelago-src> <test.py> <state dir>
  e.g. tools/labs/armory_lab_test.py, pick_lab_test.py, relic_lab_test.py (each runs the fixed "work" variant)."""
import atexit
import os
from pathlib import Path
import runpy
import sys
from importlib.machinery import PathFinder

WORLD = str(Path(__file__).resolve().parents[2] / "apworld")
src, test, state = sys.argv[1], sys.argv[2], sys.argv[3]
os.environ.setdefault("SKIP_REQUIREMENTS_UPDATE", "1")
sys.path.insert(0, src)


class OnlyNightreign:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "worlds.nightreign":
            return PathFinder.find_spec(fullname, [WORLD])


sys.meta_path.insert(0, OnlyNightreign())


@atexit.register
def where():
    print("[lab] world:", getattr(sys.modules.get("worlds.nightreign"), "__file__", None), flush=True)


sys.argv = [test, src, state, "work"]
runpy.run_path(test, run_name="__main__")
