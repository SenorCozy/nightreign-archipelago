"""Local development action-script trial, bound to one AP recipe and one me3 launch."""

from dataclasses import dataclass
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import secrets
import subprocess
import tempfile

from . import hero_resident, herobuilder


NONCE_ENV = "NIGHTREIGN_AP_HERO_TRIAL_NONCE"
DEV_ROOT_ENV = "NIGHTREIGN_AP_HERO_DEV_ROOT"
ASSET = Path("action/script/c0000.hks")
REGULATION = Path("regulation.bin")
STOCK_HASH = "5f9e1fd6b2717bae758c3b8daaf2023216807bb2b9eb1a2219bf5fcf355338da"
ACTION_PARTS = ("passive", "skill", "ultimate")


def require_game_closed():
    """A trial must start a new process. Treat an unreadable process list as unknown."""
    try:
        result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                errors="replace", check=True, timeout=10,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError("Could not verify that Nightreign is closed.") from e
    images = {r[0].casefold() for r in csv.reader(io.StringIO(result.stdout))
              if len(r) >= 2 and r[1].isdigit()}
    if not images:
        raise ValueError("Could not verify that Nightreign is closed.")
    if "nightreign.exe" in images:
        raise ValueError("Close Nightreign before launching a new Hero Builder trial.")


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _recipe(seed, team, slot, config, selection):
    if not isinstance(seed, str) or not seed or type(team) is not int or team < 0 or type(slot) is not int or slot < 1:
        raise ValueError("The connected AP room, team and slot are required for a hero trial.")
    herobuilder.validate_config(config)
    return {"version": 1, "recipient": [seed, team, slot], "config": config, "selection": selection}


def _runtime_recipe_hash(recipe):
    selection = dict(recipe["selection"])
    # The regulation compiler uses the seeded base for both blank body donors.
    # Keep the manifest and editor's explicit choices intact.
    for part in ("stats", "appearance"):
        if selection.get(part) == recipe["config"]["base"]:
            selection[part] = None
    return _digest(_encoded({**recipe, "selection": selection}))


@dataclass(frozen=True)
class TrialTicket:
    nonce: str
    recipe_hash: str
    applied_parts: tuple
    package: Path
    movement_anchor: str | None = None


def matching_config(ticket, nonce, seed, team, slot, config, selection, *, received=None):
    """Match the launched process AND current draft. This cannot attest to an in-game action."""
    if not isinstance(ticket, TrialTicket) or not isinstance(nonce, str) or nonce != ticket.nonce:
        return False
    try:
        movement = selection.get("movement") if isinstance(selection, dict) else None
        anchor = movement if movement and movement != config.get("base") else None
        if anchor != ticket.movement_anchor:
            return False
        explicit_base_body = any(selection.get(p) == config["base"] for p in ("stats", "appearance"))
        if anchor or explicit_base_body:
            if received is None:
                return False
            names = set(received)
            if anchor and anchor not in names:
                return False
            herobuilder.validate_selection(config, names, selection)
        return _runtime_recipe_hash(_recipe(seed, team, slot, config, selection)) == ticket.recipe_hash
    except (TypeError, ValueError, AttributeError):
        return False


def _verify(directory, manifest):
    package = directory / "package"
    script = package / ASSET
    if json.loads((directory / "recipe.json").read_bytes()) != manifest:
        raise ValueError("Existing hero trial manifest differs from the current build.")
    expected = {package / "action", package / "action/script", script}
    if "regulation_sha256" in manifest:
        regulation = package / REGULATION
        expected.add(regulation)
        if _digest(regulation.read_bytes()) != manifest["regulation_sha256"]:
            raise ValueError("Existing hero trial regulation has changed.")
    if set(package.rglob("*")) != expected or _digest(script.read_bytes()) != manifest["output_sha256"]:
        raise ValueError("Existing hero trial package has changed. Use a fresh development staging directory.")
    return package


def _publish(directory, manifest, script, regulation=None):
    # Publish a complete, content-addressed directory. Racing builders can only
    # win with exactly the bytes the other builder has independently computed.
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / _digest(_encoded(manifest))
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=directory) as staging:
            pending = Path(staging) / "build"
            asset = pending / "package" / ASSET
            asset.parent.mkdir(parents=True)
            asset.write_bytes(script)
            if regulation is not None:
                (pending / "package" / REGULATION).write_bytes(regulation)
            (pending / "recipe.json").write_bytes(_encoded(manifest))
            try:
                pending.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
    return _verify(target, manifest)


def apply_blocker(config, selected, received, *, data_profile="vanilla"):
    """Explain known runtime constraints before committing an otherwise owned build."""
    movement = herobuilder.movement_trial_blocker(config, selected, received)
    if movement:
        return movement
    base = config["base"]
    actor = selected.get("movement") or base
    # An Empty slot keeps the movement actor's stock ability, so it never needs a passive pairing.
    passive = (selected.get("passive") if "passive" in config["parts"] else None) or "native"
    resident = False
    if passive not in ("native", actor):
        if actor not in hero_resident.LAYERS or (passive is not None and passive not in hero_resident.LAYERS):
            return f"Unsupported passive trial on {actor}: {passive or 'empty'}. Choose a supported passive and movement combination."
        resident = bool(hero_resident.resident_writes(actor, passive))
    body = any((selected.get(part) or base) != actor for part in ("stats", "appearance"))
    if data_profile != "vanilla" and (resident or body or selected.get("loadout")):
        return "These passive, appearance, stat or equipment changes require a locally built vanilla regulation."
    return None


def stage_trial(seed, team, slot, config, received, selection, directory, stock, builder,
                *, make_regulation=None, data_profile="vanilla"):
    """Build using the local developer's stock copy. The AP room supplies data only."""
    received = set(received)
    selected = herobuilder.validate_selection(config, received, selection)
    recipe = _recipe(seed, team, slot, config, selected)
    base = config["base"]
    movement = selected.get("movement")
    anchor = movement if movement and movement != base else None
    if blocker := apply_blocker(config, selected, received, data_profile=data_profile):
        raise ValueError(blocker)
    actor = anchor or base
    action_parts = tuple(p for p in ACTION_PARTS if p in config["parts"])
    if not any(selected.get(p) for p in action_parts):
        action_parts = ()  # every action slot is Empty: the stock script already provides them
    # Empty body/growth means the seeded base, even when movement uses another native actor.
    appearance, stats = selected.get("appearance") or base, selected.get("stats") or base
    body_parts = tuple(p for p, donor in (("appearance", appearance), ("stats", stats)) if donor != actor)
    covered = action_parts + (("appearance", "movement", "stats") if anchor else body_parts)
    if not covered:
        raise ValueError("The selected setup needs no static trial. Use ordinary /launch for base movement, "
                         "appearance and stats and the selected starting equipment.")
    if _digest(stock) != STOCK_HASH:
        raise ValueError("The extracted player script does not match the supported stock hash.")
    # A disabled category and an Empty slot both keep the actor's native dispatch. Skill and art use
    # remain subject to the companion's ability holds; Empty no longer removes a stock action.
    actions = {p: (selected[p] or "native") if p in action_parts else "native" for p in ACTION_PARTS}
    regulation = None
    passive = actions["passive"]
    resident = (actor in hero_resident.LAYERS and passive not in ("native", actor)
                and bool(hero_resident.resident_writes(actor, passive)))
    dlc = tuple(config["eligible"]) == herobuilder.FULL_ROSTER
    if resident or body_parts:
        if make_regulation is None or data_profile != "vanilla":
            raise ValueError("These passive, appearance or stat changes require a locally built vanilla regulation.")
        regulation = make_regulation(actor, passive, appearance, stats,
                                     dlc=dlc, resident=resident, body=bool(body_parts))
    output = builder(stock, actor, actions["skill"], actions["ultimate"], actions["passive"],
                     dlc=dlc, resident_armor=bool(regulation and resident))
    manifest = {"recipe": recipe, "stock_sha256": STOCK_HASH, "output_sha256": _digest(output)}
    if regulation is not None:
        manifest["regulation_sha256"] = _digest(regulation)
    package = _publish(Path(directory), manifest, output, regulation)
    return TrialTicket(secrets.token_hex(32), _runtime_recipe_hash(recipe), covered, package, anchor)


def prepare_trial(session, seed, team, slot, config, received, directory, *, data_profile="vanilla",
                  proposed=None):
    if session is None or not config:
        raise ValueError("Connect to a development seed with Hero Builder enabled first.")
    with session.lock:
        if session.closed or session.config != config or session.recipient != (seed, team, slot):
            raise ValueError("The connected Hero Builder session has changed. Reconnect and select the recipe again.")
        selection = session.selection() if proposed is None else dict(proposed)
        if proposed is None and session.saved != selection:
            raise ValueError("A saved donor is awaiting its AP receipt. Review the selection before launching.")
    if proposed is not None:
        selected = herobuilder.validate_selection(config, received, selection)
        if blocker := apply_blocker(config, selected, received, data_profile=data_profile):
            raise ValueError(blocker)
        base = config["base"]
        if (not any(selected.get(part) for part in ACTION_PARTS if part in config["parts"])
                and all(selected.get(part) in (None, base) for part in ("stats", "appearance", "movement"))):
            return None  # ordinary launch handles this equipment-only build
    # A bundled apworld has no generator or vanilla data. The developer supplies
    # their local checkout explicitly; nothing is fetched or copied out of the game.
    override = os.environ.get(DEV_ROOT_ENV)
    root = Path(override) if override else Path(__file__).resolve().parents[2]
    tool = root / "tools/hero_runtime_hks.py"
    stock = root / "gamedata/astra-offline/hero-actions" / ASSET
    if not root.is_absolute() or not tool.is_file() or not stock.is_file():
        raise ValueError(f"Set {DEV_ROOT_ENV} to the absolute path of the trusted development checkout "
                         "containing tools/hero_runtime_hks.py and the supported extracted action script.")
    builder = runpy.run_path(str(tool)).get("build_trial")
    if not callable(builder):
        raise ValueError("The local developer tool does not provide build_trial.")

    def make_regulation(base, passive, appearance, stats, *, dlc, resident, body):
        pack = runpy.run_path(str(root / "tools/hero_regulation.py"))["make_regulation"]
        from .hero_body import build_body_trial
        return pack(root, base, passive, appearance, stats, dlc=dlc,
                    build_armor=hero_resident.build_resident_trial if resident else None,
                    build_body=build_body_trial if body else None)

    return stage_trial(seed, team, slot, config, received, selection, directory, stock.read_bytes(), builder,
                       make_regulation=make_regulation, data_profile=data_profile)


def check_package_conflicts(trial, packages):
    for package in packages:
        for asset in (ASSET, REGULATION):
            if (trial.package / asset).is_file() and (package / asset).is_file():
                name = "the player action script" if asset == ASSET else str(asset)
                raise ValueError(f"{package} also supplies {name}.")
