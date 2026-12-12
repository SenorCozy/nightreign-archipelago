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
        version = record.get("version")
        keys = {"version", "recipe", "rebuilds"}
        if version == 2:
            keys.update(("templates", "next_launch"))
        if type(version) is not int or version not in (1, 2) or set(record) != keys:
            raise ValueError("Unrecognized Hero Builder budget format.")
        count = record["rebuilds"]
        if type(count) is not int or count < 0:
            raise ValueError("Invalid Hero Builder rebuild count.")
        budget = {"rebuilds": count}
        if version == 2:
            templates, target = record["templates"], record["next_launch"]
            if (not isinstance(templates, list) or any(not isinstance(t, dict) or set(t) != set(blank)
                    or any(v is not None and not isinstance(v, str) for v in t.values()) for t in templates)
                    or not (target == "stock" or type(target) is int and 1 <= target <= len(templates))):
                raise ValueError("Invalid Hero Builder templates.")
            budget.update(templates=templates, next_launch=target)
        record = record["recipe"]
    if not isinstance(record, dict) or set(record) != set(blank):
        raise ValueError("Invalid saved Hero Builder selection.")
    return record, budget


def summary(config, receipts, extras):
    if config.get("rebuild_cost", "unlimited") != "token":
        return ""
    rebuilds = extras.get("rebuilds", 0)
    available = balance(receipts, extras)
    cost = "first build free" if not rebuilds else "1 token per new build"
    return f"Rebuild tokens: {available} ({cost})"


def balance(receipts, extras):
    return max(0, receipts - max(0, extras.get("rebuilds", 0) - 1))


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
    wanted = _effective(config, updated)
    if wanted == _effective(config, previous):
        return 0
    return int(all(_effective(config, saved) != wanted for saved in extras.get("templates", ())))


def templates(previous, extras):
    saved = list(extras.get("templates", []))
    if any(previous.values()) and previous not in saved:
        saved.append(previous)
    return saved


def commit(path, scope, config, receipts, previous, updated, extras, *, library=False, next_launch=None):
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
        if previous == updated and next_launch is None:
            return extras
        payload = updated
        saved = templates(previous, extras) if library else []
        count = extras.get("rebuilds", 0)
        if mode == "token":
            cost = rebuild_cost(config, previous, updated, extras)
            if cost > balance(receipts, extras):
                raise ValueError("This rebuild needs one Hero Rebuild Token.")
            if cost or (count == 0 and _effective(config, previous) != _effective(config, updated)):
                count += 1
            extras = {"rebuilds": count}
            payload = {"version": 1, "recipe": updated, **extras}
        if library:
            if previous != updated and updated not in saved:
                saved.append(updated)
            target = next_launch if next_launch is not None else saved.index(updated) + 1
            if target != "stock" and (type(target) is not int or not 1 <= target <= len(saved)):
                raise ValueError("Unknown saved template.")
            extras = {"rebuilds": count, "templates": saved, "next_launch": target}
            payload = {"version": 2, "recipe": updated, **extras}
        # Replace the recipe, library and spending together.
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
