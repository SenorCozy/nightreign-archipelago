"""Local hero package, bound to one AP recipe and one offline me3 launch."""

from dataclasses import dataclass
import csv
import hashlib
import io
import json
import os
from pathlib import Path
from functools import partial
import secrets
import subprocess
import tempfile

from . import hero_resident, herobuilder


NONCE_ENV = "NIGHTREIGN_AP_HERO_TRIAL_NONCE"
NECROMANCY_ENV = "NIGHTREIGN_AP_HERO_TRIAL_NECROMANCY"
ASSET = Path("action/script/c0000.hks")
REGULATION = Path("regulation.bin")
STOCK_HASH = "5f9e1fd6b2717bae758c3b8daaf2023216807bb2b9eb1a2219bf5fcf355338da"
ACTION_PARTS = ("passive", "skill", "ultimate")


def needs_native_build(config, selection):
    base = config["base"]
    return any(selection.get(part) not in (None, base) for part in
               ("movement", "appearance", "stats", *ACTION_PARTS) if part in config["parts"])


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
    necromancy: int | None = None  # borrower hero ID for the DLL's ghost-on-kill owner gate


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
    if "single_shot" in manifest:
        from .hero_shot import ASSETS
        hashes = manifest["single_shot"]
        if set(hashes) != set(ASSETS):
            raise ValueError("The saved Single Shot package is incomplete.")
        expected.add(package / "chr")
        for asset in ASSETS:
            path = package / asset
            if not path.is_file() or _digest(path.read_bytes()) != hashes[asset]:
                raise ValueError("The saved Single Shot animation archive has changed.")
            expected.add(path)
    if "regulation_sha256" in manifest:
        regulation = package / REGULATION
        expected.add(regulation)
        if _digest(regulation.read_bytes()) != manifest["regulation_sha256"]:
            raise ValueError("Existing hero trial regulation has changed.")
    if set(package.rglob("*")) != expected or _digest(script.read_bytes()) != manifest["output_sha256"]:
        raise ValueError("Existing hero trial package has changed. Rebuild the local Hero Builder package.")
    return package


def _publish(directory, manifest, script, regulation=None, shot_assets=None):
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
            if shot_assets:
                (pending / "package/chr").mkdir()
                for name, content in shot_assets.items():
                    (pending / "package" / name).write_bytes(content)
            (pending / "recipe.json").write_bytes(_encoded(manifest))
            try:
                pending.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
    return _verify(target, manifest)


def _passive_dispatch(actor, passive, skill):
    # Residue collection and FP return run inside borrowed Magic Cocktail. Clear
    # the displaced passive separately; keep the actual donor in the HUD recipe.
    if actor != "Recluse" and passive == skill == "Recluse":
        return None
    # The DLL supplies the borrowed owner check; the script and armor clear the displaced passive.
    if hero_resident.runtime_owner(actor, passive):
        return None
    return passive


def _necromancy(selected, actor, action_parts):
    passive = selected.get("passive") if "passive" in action_parts else None
    return hero_resident.runtime_owner(actor, passive) if passive == "Revenant" else None


def apply_blocker(config, selected, received, *, data_profile="vanilla"):
    """Explain known runtime constraints before committing an otherwise owned build."""
    movement = herobuilder.movement_trial_blocker(config, selected, received)
    if movement:
        return movement
    base = config["base"]
    actor = selected.get("movement") or base
    # An Empty slot keeps the movement actor's stock ability, so it never needs a passive pairing.
    passive = (selected.get("passive") if "passive" in config["parts"] else None) or "native"
    passive = _passive_dispatch(actor, passive, selected.get("skill"))
    resident = False
    if passive not in ("native", actor):
        if (actor not in hero_resident.CHESTS and actor not in hero_resident.NATIVE_TABLES
                or passive is not None and passive not in hero_resident.LAYERS):
            reason = ("Elemental Defense currently needs Magic Cocktail to collect residues." if passive == "Recluse"
                      else "Recluse movement currently keeps Elemental Defense." if actor == "Recluse"
                      else "Necromancy currently follows Revenant, Wylder or Duchess movement." if passive == "Revenant"
                      else f"Use {passive} movement to trigger this passive, or keep {actor}'s own passive.")
            return f"Unsupported passive trial on {actor}: {passive}. {reason}"
        resident = bool(hero_resident.resident_writes(actor, passive))
    body = any((selected.get(part) or base) != actor for part in ("stats", "appearance"))
    if data_profile != "vanilla" and (resident or body or selected.get("loadout")
                                     or hero_resident.native_table(actor, passive, False)
                                     or hero_resident.changes_confluence(actor, passive, False)):
        return "These passive, appearance, stat or equipment changes require a locally built vanilla regulation."
    return None


def _covered(config, selected, actor, anchor):
    base = config["base"]
    action_parts = tuple(p for p in ACTION_PARTS if p in config["parts"])
    if not any(selected.get(p) for p in action_parts):
        action_parts = ()  # every action slot is Empty: the stock script already provides them
    # Empty body/growth means the seeded base, even when movement uses another native actor.
    appearance, stats = selected.get("appearance") or base, selected.get("stats") or base
    body_parts = tuple(p for p, donor in (("appearance", appearance), ("stats", stats)) if donor != actor)
    covered = action_parts + (("appearance", "movement", "stats") if anchor else body_parts)
    return action_parts, body_parts, covered, appearance, stats


def stage_trial(seed, team, slot, config, received, selection, directory, stock, builder,
                *, make_regulation=None, make_shot=None, data_profile="vanilla"):
    """Build from the player's matching stock files. The AP room supplies data only."""
    received = set(received)
    selected = herobuilder.validate_selection(config, received, selection)
    recipe = _recipe(seed, team, slot, config, selected)
    base = config["base"]
    movement = selected.get("movement")
    anchor = movement if movement and movement != base else None
    if blocker := apply_blocker(config, selected, received, data_profile=data_profile):
        raise ValueError(blocker)
    actor = anchor or base
    action_parts, body_parts, covered, appearance, stats = _covered(config, selected, actor, anchor)
    if not covered:
        raise ValueError("The selected setup needs no static trial. Use ordinary /launch for base movement, "
                         "appearance and stats and the selected starting equipment.")
    if _digest(stock) != STOCK_HASH:
        raise ValueError("The extracted player script does not match the supported stock hash.")
    # A disabled category and an Empty slot both keep the actor's native dispatch. Skill and art use
    # remain subject to the companion's ability holds; Empty no longer removes a stock action.
    actions = {p: (selected[p] or "native") if p in action_parts else "native" for p in ACTION_PARTS}
    regulation = None
    passive = _passive_dispatch(actor, actions["passive"], actions["skill"])
    resident = (passive not in ("native", actor)
                and bool(hero_resident.resident_writes(actor, passive)))
    dlc = tuple(config["eligible"]) == herobuilder.FULL_ROSTER
    donor_hud = (data_profile == "vanilla"
                 and any(d not in ("native", actor) for d in actions.values()))
    native = hero_resident.native_table(actor, passive, False)
    confluence = hero_resident.changes_confluence(actor, passive, False)
    if resident or body_parts or donor_hud or native or confluence:
        if make_regulation is None or data_profile != "vanilla":
            raise ValueError("These passive, appearance or stat changes require a locally built vanilla regulation.")
        regulation = make_regulation(actor, passive, appearance, stats,
                                     dlc=dlc, resident=resident, body=bool(body_parts),
                                     ability_donors=actions if donor_hud else None)
    output = builder(stock, actor, actions["skill"], actions["ultimate"], passive,
                     dlc=dlc, resident_armor=bool(regulation and (resident or native or confluence)))
    manifest = {"recipe": recipe, "stock_sha256": STOCK_HASH, "output_sha256": _digest(output)}
    if regulation is not None:
        manifest["regulation_sha256"] = _digest(regulation)
    from .hero_actions import bonus_single_shot
    shot_assets = None
    if bonus_single_shot(actor, passive, actions["ultimate"]):
        if make_shot is None:
            raise ValueError("Confluence Single Shot requires the player's animation archives.")
        shot_assets = make_shot()
        manifest["single_shot"] = {name:_digest(data) for name,data in shot_assets.items()}
    package = _publish(Path(directory), manifest, output, regulation, shot_assets)
    return TrialTicket(secrets.token_hex(32), _runtime_recipe_hash(recipe), covered, package, anchor,
                       _necromancy(selected, actor, action_parts))


def prepare_trial(session, seed, team, slot, config, received, directory, *, data_profile="vanilla",
                  proposed=None):
    if session is None or not config:
        raise ValueError("Connect to a seed with Hero Builder enabled first.")
    with session.lock:
        if session.closed or session.config != config or session.recipient != (seed, team, slot):
            raise ValueError("The connected Hero Builder session has changed. Reconnect and select the recipe again.")
        selection = session.selection() if proposed is None else dict(proposed)
        if proposed is None and session.saved != selection:
            raise ValueError("A saved donor is awaiting its AP receipt. Review the selection before launching.")
    selected = herobuilder.validate_selection(config, received, selection)
    if blocker := apply_blocker(config, selected, received, data_profile=data_profile):
        raise ValueError(blocker)
    if not needs_native_build(config, selected):
        return None

    from . import hero_actions, hero_inputs, hero_shot
    stock, regulation = hero_inputs.game_inputs(directory)
    directory = Path(directory)
    recipe = _recipe(seed, team, slot, config, selected)
    cache_key = {"compiler": 3, "regulation": hero_inputs.REGULATION_HASH, "stock": STOCK_HASH,
                 "profile": data_profile, "recipe": recipe}
    index = directory / "recipes" / _digest(_encoded(cache_key))
    if index.is_file():
        address = index.read_text(encoding="ascii")
        if len(address) != 64 or any(c not in "0123456789abcdef" for c in address):
            raise ValueError("The saved Hero Builder package reference is damaged.")
        target = directory / address
        if target.is_dir():
            manifest = json.loads((target / "recipe.json").read_bytes())
            if _digest(_encoded(manifest)) != address or manifest["recipe"] != recipe:
                raise ValueError("The saved Hero Builder package belongs to a different recipe.")
            package = _verify(target, manifest)
            movement = selected.get("movement")
            anchor = movement if movement and movement != config["base"] else None
            actor = anchor or config["base"]
            action_parts, _, covered, _, _ = _covered(config, selected, actor, anchor)
            return TrialTicket(secrets.token_hex(32), _runtime_recipe_hash(recipe), covered, package, anchor,
                               _necromancy(selected, actor, action_parts))

    ticket = stage_trial(seed, team, slot, config, received, selected, directory, stock, hero_actions.build_trial,
                         make_regulation=partial(hero_inputs.regulation_for, regulation),
                         make_shot=partial(hero_shot.build, regulation.parent), data_profile=data_profile)
    # Publish a pointer only after the complete, content-addressed output has passed readback.
    index.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=index.parent) as staging:
        pending = Path(staging) / "index"
        pending.write_text(ticket.package.parent.name, encoding="ascii")
        os.replace(pending, index)
    return ticket


def check_package_conflicts(trial, packages):
    from .hero_shot import ASSETS
    for package in packages:
        for asset in (ASSET, REGULATION, *ASSETS):
            if (trial.package / asset).is_file() and (package / asset).is_file():
                name = "the player action script" if asset == ASSET else str(asset)
                raise ValueError(f"{package} also supplies {name}.")
