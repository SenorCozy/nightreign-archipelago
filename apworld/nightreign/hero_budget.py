"""Persist the active build and rebuild spending in one per-recipient transaction."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile


TOKEN = "Hero Rebuild Token"


def load(path, blank):
    """Read a legacy plain recipe or a token-bearing active build."""
    record = json.loads(path.read_text(encoding="utf-8"))
    budget = {}
    if isinstance(record, dict) and "rebuilds" in record:
        if (set(record) != {"version", "recipe", "rebuilds"} or type(record["version"]) is not int
                or record["version"] != 1):
            raise ValueError("Unrecognized Hero Builder budget format.")
        count = record["rebuilds"]
        if type(count) is not int or count < 0:
            raise ValueError("Invalid Hero Builder rebuild count.")
        budget = {"rebuilds": count}
        record = record["recipe"]
    if not isinstance(record, dict) or set(record) != set(blank):
        raise ValueError("Invalid saved Hero Builder selection.")
    return record, budget


def summary(config, receipts, extras):
    if config.get("rebuild_cost", "unlimited") != "token":
        return ""
    rebuilds = extras.get("rebuilds", 0)
    available = max(0, receipts - max(0, rebuilds - 1))
    cost = "first build free" if not rebuilds else "1 token per changed build"
    return f"Rebuild tokens: {available} ({cost})"


@contextmanager
def _writing(path):
    # Hold the lock on a separate file: atomic replacement changes the recipe inode.
    with path.with_suffix(".lock").open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield  # Closing the descriptor releases the lock, also after a crash.


def _effective(config, selected):
    effective = dict(selected)
    for part in ("stats", "appearance", "movement"):
        if part in effective and effective[part] is None:
            effective[part] = config["base"]
    return effective


def rebuild_cost(config, previous, updated, extras):
    if config.get("rebuild_cost") != "token" or not extras.get("rebuilds", 0):
        return 0
    return int(_effective(config, previous) != _effective(config, updated))


def commit(path, scope, config, receipts, previous, updated, extras):
    """Persist a validated Apply or raise without consuming a token."""
    mode = config.get("rebuild_cost", "unlimited")
    if mode not in ("unlimited", "token") or type(receipts) is not int or receipts < 0:
        raise ValueError("Invalid Hero Builder budget.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _writing(path):
        try:
            stored, budget = load(path, previous)
        except FileNotFoundError:
            if extras:
                raise ValueError("The saved Hero Builder budget is missing.")
        else:
            if stored != previous or extras != budget:
                raise ValueError("Another client changed this build. Reconnect before applying edits.")
        if previous == updated:
            return extras
        payload = updated
        if mode == "token":
            count = extras.get("rebuilds", 0)
            cost = rebuild_cost(config, previous, updated, extras)
            if cost and receipts < count:
                raise ValueError("This rebuild needs one Hero Rebuild Token.")
            if cost or (count == 0 and _effective(config, previous) != _effective(config, updated)):
                count += 1
            extras = {"rebuilds": count}
            payload = {"version": 1, "recipe": updated, **extras}
        # Keep the unlimited-mode file readable by older development clients.
        candidate = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
                candidate = Path(temp.name)
                json.dump(payload, temp)
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(candidate, path)
        except (OSError, TypeError, ValueError):
            if candidate is not None:
                candidate.unlink(missing_ok=True)
            raise
        return extras
