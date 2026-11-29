"""Hero Builder donor eligibility and the AP items that grant it."""

from .game_data import NIGHTFARERS


PARTS = ("passive", "skill", "ultimate", "loadout")
EXTRA_PARTS = ("appearance", "movement", "stats")
ALL_PARTS = PARTS + EXTRA_PARTS
PART_NAMES = {"passive": "Passive", "skill": "Character Skill", "ultimate": "Ultimate Art",
              "loadout": "Starting Loadout", "appearance": "Appearance", "movement": "Movement",
              "stats": "Stat Growth"}

# English CL_MenuText, joined on HeroParam passiveAbilityTitleId,
# characterSkillTitleId and ultimateArtTitleId. Includes the DLC text bank.
ABILITY_TITLES = {
    "Wylder": ("Sixth Sense", "Claw Shot", "Onslaught Stake"),
    "Guardian": ("Steel Guard", "Whirlwind", "Wings of Salvation"),
    "Ironeye": ("Eagle Eye", "Marking", "Single Shot"),
    "Duchess": ("Magnificent Poise", "Restage", "Finale"),
    "Raider": ("Fighter's Resolve", "Retaliate", "Totem Stela"),
    "Revenant": ("Necromancy", "Summon Spirit", "Immortal March"),
    "Recluse": ("Elemental Defense", "Magic Cocktail", "Soulblood Song"),
    "Executor": ("Tenacity", "Cursed Sword", "Aspects of the Crucible: Beast"),
    "Scholar": ("Bagcraft", "Analyse", "Communion"),
    "Undertaker": ("Confluence", "Trance", "Loathsome Hex"),
}
BASE_ROSTER = tuple(nf.name for nf in NIGHTFARERS if not nf.dlc)
FULL_ROSTER = tuple(nf.name for nf in NIGHTFARERS)
ABILITY_PARTS = ("skill", "ultimate", "passive")
GLOBAL_ABILITIES = {"skill": "Character Skill", "ultimate": "Ultimate Art", "passive": "Passive Ability"}
ACCESS_MODES = ("legacy", "individual_parts", "nightfarer_unlocks", "all_unlocked")
GATE_MODES = ("off", "global", "per_nightfarer")


def ability_label(part: str, donor: str) -> str:
    if part == "loadout":
        return f"{donor} starting equipment"
    if part in EXTRA_PARTS:
        label = {"appearance": "appearance", "movement": "movement and dodge", "stats": "stat growth"}[part]
        return f"{donor} {label}"
    return ABILITY_TITLES[donor][PARTS.index(part)]


def component_item(part: str, donor: str) -> str:
    if part in ("skill", "ultimate"):
        return f"{donor}'s {PART_NAMES[part]}"
    return f"Hero Builder: {donor} {PART_NAMES[part]}"


def component_items(eligible, parts=PARTS) -> list:
    return [component_item(part, donor) for donor in eligible for part in ALL_PARTS if part in parts]


def blank_selection(version=1) -> dict:
    # Empty bonus slots preserve the base hero's ordinary equipment, body, movement and stats.
    if version not in (1, 2, 3):
        raise ValueError("Unsupported Hero Builder selection version.")
    return dict.fromkeys(ALL_PARTS if version >= 2 else PARTS)


def slot_config(base, eligible, parts=PARTS, *, access=None, ability_gates=None,
                allow_locked_hero_abilities=False, skill_exempt=()) -> dict:
    parts = set(parts)
    if not parts <= set(ALL_PARTS):
        raise ValueError("Unknown Hero Builder category.")
    version = 3 if access is not None else (2 if parts.intersection(EXTRA_PARTS) else 1)
    config = {"version": version, "base": base, "eligible": list(eligible),
              "parts": [part for part in ALL_PARTS if part in parts], "initial": blank_selection(version),
              "experimental": True}
    if version == 3:
        gates = dict.fromkeys(ABILITY_PARTS, "off") if ability_gates is None else dict(ability_gates)
        config.update(access=access, ability_gates=gates, skill_exempt=sorted(skill_exempt),
                      allow_locked_hero_abilities=allow_locked_hero_abilities)
    validate_config(config)
    return config


def validate_config(config):
    if not isinstance(config, dict) or type(config.get("version")) is not int or config["version"] not in (1, 2, 3):
        raise ValueError("Unsupported Hero Builder slot configuration.")
    eligible = config.get("eligible")
    if not isinstance(eligible, list) or tuple(eligible) not in (BASE_ROSTER, FULL_ROSTER):
        raise ValueError("Invalid Hero Builder donor roster.")
    initial = blank_selection(config["version"])
    if config.get("base") not in eligible or config.get("initial") != initial:
        raise ValueError("Invalid Hero Builder starting setup.")
    parts = config.get("parts")
    if not isinstance(parts, list) or not parts or parts != [p for p in initial if p in parts]:
        raise ValueError("Invalid Hero Builder active categories.")
    if config["version"] == 3:
        gates = config.get("ability_gates")
        exempt = config.get("skill_exempt")
        if (config.get("access") not in ACCESS_MODES or type(config.get("allow_locked_hero_abilities")) is not bool
                or config.get("rebuild_cost", "unlimited") not in ("unlimited", "token")
                or not isinstance(gates, dict) or set(gates) != set(ABILITY_PARTS)
                or any(g not in GATE_MODES for g in gates.values()) or not isinstance(exempt, list)
                or any(hero not in eligible for hero in exempt)):
            raise ValueError("Invalid Hero Builder unlock rules.")


def ability_item(part, mode, donor):
    if mode == "per_nightfarer":
        return component_item(part, donor)
    if mode == "global":
        return GLOBAL_ABILITIES[part]
    return None


def ability_allowed(part, donor, gates, received_names, skill_exempt=()):
    if part == "skill" and donor in skill_exempt:
        return True
    item = ability_item(part, gates[part], donor)
    return item is None or item in received_names


OWN_PARTS = ("passive", "skill", "ultimate", "loadout")


def native_ability_item(config, part, hero, slot_gates, skill_exempt=()):
    """The AP item that gates a Nightfarer's OWN skill or art in a Builder-controlled slot, or None.

    Only the seed's ability locks (ability_locks / skill_unlocks / ultimate_unlocks) can lock it. The Hero Builder
    itself never holds an ability: an Empty slot means the Nightfarer's own one (0.0.122, JP decision)."""
    if (slot_gates or {}).get(part, "off") == "off":
        return None
    if part == "skill" and (hero in skill_exempt or hero in config.get("skill_exempt", ())):
        return None
    gates = config.get("ability_gates") if config.get("version") == 3 else None
    if gates and gates.get(part, "off") != "off":
        return ability_item(part, gates[part], hero)
    # Legacy Builder seeds ceded the seed's ability locks to the per-Nightfarer component receipts.
    return component_item(part, hero)


def _required_items(config, part, donor):
    """Playable donor and AP items needed for one choice. Also used to construct the seed's pool."""
    access = config.get("access", "legacy")
    items = []
    if access in ("legacy", "individual_parts"):
        items.append(component_item(part, donor))
    needs_hero = access in ("nightfarer_unlocks", "individual_parts")
    if part in ABILITY_PARTS and config["version"] == 3:
        mode = config["ability_gates"][part]
        exempt = part == "skill" and donor in config["skill_exempt"]
        gate = ability_item(part, mode, donor)
        if gate and not exempt and gate not in items:
            items.append(gate)
        if mode in ("global", "per_nightfarer"):
            needs_hero = True
        if mode != "global" and config["allow_locked_hero_abilities"] and component_item(part, donor) in items:
            needs_hero = False
    if needs_hero:
        items.append(donor)
    return items


def pool_items(config):
    """Playable unlocks are already supplied by the ordinary Nightfarer pool."""
    return list(dict.fromkeys(item for hero in config["eligible"] for part in config["parts"]
                              for item in _required_items(config, part, hero) if item not in config["eligible"]))


def relevant_items(config):
    items = {item for donor in config["eligible"] for part in config["parts"]
             for item in _required_items(config, part, donor)}
    if "movement" in config["parts"]:
        items.update(config["eligible"])
    if config.get("rebuild_cost") == "token":
        items.add("Hero Rebuild Token")
    return items


def available(config, received_names) -> dict:
    """Map each category to ordered donor names received by the current recipient."""
    validate_config(config)
    have = set(received_names)
    return {part: [name for name in config["eligible"] if part in config["parts"]
                   and all(item in have for item in _required_items(config, part, name))]
            for part in blank_selection(config["version"])}


def movement_trial_blocker(config, selection, received):
    """Explain the first missing prerequisite for launching the selected movement on its native actor."""
    donor = selection.get("movement")
    if not donor or donor == config["base"]:
        return None
    if set(config["parts"]) != set(ALL_PARTS):
        return "Using another Nightfarer as a movement donor requires a seed with all seven Hero Builder categories."
    if donor not in received:
        return f"The movement trial requires the playable Nightfarer unlock for {donor}."
    if not selection.get("loadout"):
        return "The movement trial requires a selected, owned starting loadout. Choose one under Starting loadout."
    return None


def validate_selection(config, received_names, selection) -> dict:
    """Validate an entire selection before replacing the current draft. None means unequipped."""
    allowed = available(config, received_names)
    if not isinstance(selection, dict) or set(selection) != set(allowed):
        raise ValueError("Expected the selection fields for this Hero Builder version.")
    for part, donor in selection.items():
        if donor is not None and donor not in allowed[part]:
            raise ValueError(f"{PART_NAMES[part]} donor is locked or excluded: {donor}")
    return {part: selection[part] for part in allowed}
