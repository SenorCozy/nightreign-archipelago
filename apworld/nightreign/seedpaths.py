"""Choose a stable filename for an AP seed/team/slot, including pre-team saves."""
from contextlib import closing
from functools import lru_cache
import hashlib
import json
import logging
import re
import sqlite3

if __package__:
    from .currency import scope
else:  # standalone workspace tools
    from currency import scope


def legacy_name(seed, slot):
    label = re.sub(r"[^A-Za-z0-9]", "", seed)[:12] or "seed"
    return f"NR_AP_{label}_{slot}"


def has_files(root, name, game_saves=None):
    candidates = [root / "state" / f"{name}.json", root / "state" / f"{name}.json.bak",
                  root / "profiles" / f"{name}.me3", root / "profiles" / f"{name}.coop.me3", root / "setpieces" / name]
    if game_saves:  # co2: co-op seeds' Seamless saves
        candidates.extend(game_saves / f"{name}.{ext}" for ext in ("sl2", "sl2.bak", "nrap", "nrap.bak", "co2", "co2.bak"))
    return any(p.exists() for p in candidates)


def _session(file, key):
    try:
        return json.loads(file.read_text(encoding="utf-8")).get(key)
    except (FileNotFoundError, ValueError, AttributeError):
        return None


def verified_legacy(root, seed, slot, legacy):
    # Old generic state lacks a room ID. The expedition journal has the FULL
    # seed hash and records the same flag-manager session as the counter journal.
    directory = root / "state"
    session = _session(directory / f"{legacy}.json", "dll_session")
    room = hashlib.sha256(seed.encode()).hexdigest()
    witness = directory / f"expeditions_{room}_{slot}.json"
    if not session or _session(witness, "session") != session:
        return False
    return not any(_session(path, "session") == session for path in directory.glob(f"expeditions_*_{slot}.json")
                   if path != witness)


def _resolve(root, seed, team, slot, game_saves, adopt):
    owner = scope(seed, team, slot)
    # The digest includes the unmodified full seed, including case/Unicode,
    # as well as team and slot. This stem also fits the lab's NR_AP_*_<slot> parser.
    canonical = f"NR_AP_v{owner}_{slot}"
    if not seed or not slot:
        return canonical
    directory = root / "state"
    directory.mkdir(parents=True, exist_ok=True)
    legacy = legacy_name(seed, slot)
    with closing(sqlite3.connect(directory / "seed_paths.sqlite3", timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS saves (owner TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE NOT NULL)")
        row = db.execute("SELECT name FROM saves WHERE owner=?", (owner,)).fetchone()
        if row and (not adopt or row[0] == legacy):
            return row[0]
        taken = db.execute("SELECT owner FROM saves WHERE name=?", (legacy,)).fetchone()
        existing = has_files(root, legacy, game_saves)
        if adopt:
            if taken or not existing or has_files(root, canonical, game_saves):
                raise ValueError("The legacy path is already claimed, has no files, or this slot already has new progress.")
            chosen = legacy
        elif team == 0 and not taken and existing and verified_legacy(root, seed, slot, legacy):
            chosen = legacy
        elif team == 0 and not taken and not existing and re.fullmatch("[A-Za-z0-9]{1,12}", seed):
            chosen = legacy  # keep clean short names, reserving their case-insensitive paths
        else:
            chosen = canonical
            if existing and not taken and team == 0:
                logging.getLogger("Client").warning("Old save %s has no conclusive owner. If it belongs to this "
                    "slot, close the game and use /legacysave before launching a fresh save.", legacy)
        if row:
            db.execute("UPDATE saves SET name=? WHERE owner=?", (chosen, owner))
        else:
            db.execute("INSERT INTO saves (owner,name) VALUES (?,?)", (owner, chosen))
        return chosen


@lru_cache(maxsize=128)
def resolve(root, seed, team, slot, save_directory):
    # Only short, unverified team-zero scopes can reuse a legacy spelling with
    # no identity witness. Check for a loose save in that case as well.
    saves = save_directory(legacy_name(seed, slot)) if team == 0 and re.fullmatch("[A-Za-z0-9]{1,12}", seed) else None
    return _resolve(root, seed, team, slot, saves, False)


def adopt(root, seed, team, slot, game_saves):
    result = _resolve(root, seed, team, slot, game_saves, True)
    resolve.cache_clear()
    return result
