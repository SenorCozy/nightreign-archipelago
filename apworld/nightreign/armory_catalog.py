"""Seed-selectable Armory filters and themed reward bundles."""
from .armory import ARMORY_GOODS, ARMORY_TALISMANS, ARMORY_WEAPONS, ENTRIES


# Game family IDs in ARMORY_WEAPONS. Use the family from the regulation, including
# unusual members (e.g. Watchdog's Staff is a colossal weapon).
FAMILIES = {
    1: "daggers", 3: "straight_swords", 5: "greatswords", 7: "colossal_swords",
    9: "curved_swords", 11: "curved_greatswords", 13: "katanas", 14: "twinblades",
    15: "thrusting_swords", 16: "heavy_thrusting_swords", 17: "axes", 19: "greataxes",
    21: "hammers", 23: "great_hammers", 24: "flails", 25: "spears", 28: "great_spears",
    29: "halberds", 31: "reapers", 35: "fists", 37: "claws", 39: "whips",
    41: "colossal_weapons", 51: "bows", 53: "greatbows", 55: "crossbows", 56: "ballistae",
    57: "staves", 61: "sacred_seals", 65: "small_shields", 67: "medium_shields",
    69: "greatshields", 87: "torches",
}
WEAPON_FAMILIES = frozenset(FAMILIES.values())
WEAPON_GROUPS = {
    "ranged": {"bows", "greatbows", "crossbows", "ballistae"},
    "catalysts": {"staves", "sacred_seals"},
    "shields": {"small_shields", "medium_shields", "greatshields"},
}
WEAPON_GROUPS["melee"] = WEAPON_FAMILIES.difference(*WEAPON_GROUPS.values())
RARITIES = ("common", "uncommon", "rare", "legendary")
CATEGORY_RARITIES = ("normal", "rare", "epic", "legendary")
COLOR_TIERS = {"white": 0, "blue": 1, "purple": 2, "gold": 3, "yellow": 3, "orange": 3}
CATEGORY_TIERS = {**dict(zip(CATEGORY_RARITIES, range(4))), **COLOR_TIERS, "common": 0, "uncommon": 1}
GLOBAL_TIERS = {**CATEGORY_TIERS, **dict(zip(RARITIES, range(4)))}
RARITY_CATEGORIES = WEAPON_FAMILIES | WEAPON_GROUPS.keys() | {"goods", "talisman", "weapon"}


def eligible_rarities(names, settings):
    """Apply every specified category containing an entry; omitted categories impose no limit."""
    if not settings:
        return names
    allowed = {key: {CATEGORY_TIERS[t] for t in tiers} for key, tiers in settings.items()}
    result = []
    for name in names:
        kind, gid = ENTRIES[name]
        keys = [kind]
        if kind == "weapon":
            _, family_id, rarity = ARMORY_WEAPONS[gid]
            family = FAMILIES[family_id]
            keys.append(family)
            keys.extend(group for group, families in WEAPON_GROUPS.items() if family in families)
        else:
            rarity = (ARMORY_GOODS if kind == "goods" else ARMORY_TALISMANS)[gid][-1]
        if all(rarity in allowed[key] for key in keys if key in allowed):
            result.append(name)
    return result


def filtered_weapons(max_rarity=3, families=(), groups=(), rarities=()):
    """Intersect broad category, named family, rarity ceiling, and allowed rarities."""
    allowed = set(WEAPON_FAMILIES)
    if groups:
        allowed.intersection_update(set().union(*(WEAPON_GROUPS[g] for g in groups)))
    if families:
        allowed.intersection_update(families)
    tiers = set(rarities)
    result = []
    for name, (kind, gid) in ENTRIES.items():
        if kind == "weapon":
            _, family, rarity = ARMORY_WEAPONS[gid]
            if FAMILIES[family] in allowed and rarity <= max_rarity and (not tiers or rarity in tiers):
                result.append(name)
    return result


# Explicit membership takes priority over weapon family. The first number in
# each row is its permanent AP item suffix. Add new rows with unused numbers.
# Every consumable and talisman has a home here. Weapons without an explicit
# theme fall back to their family rack (a separate, stable item per family).
KITS = [
    (1, "Perfumer's Kit", "Perfumer's Shield|Perfumer's Talisman|Uplifting Aromatic|Spark Aromatic|Ironjar Aromatic|Bloodboil Aromatic|Acid Spraymist|Poison Spraymist"),
    (2, "Crucible Armory", "Ordovis's Greatsword|Siluria's Tree|Crucible Hornshield|Crucible Feather Talisman"),
    (3, "Greatbow Rack", "Lion Greatbow|Golem Greatbow|Erdtree Greatbow|Greatbow|Arrow's Reach Talisman"),
    (4, "Banished Knight's Arms", "Banished Knight's Greatsword|Banished Knight's Halberd|Banished Knight's Shield"),
    (5, "Envoy's Ensemble", "Envoy's Horn|Envoy's Long Horn|Envoy's Greathorn"),
    (6, "Godskin Arsenal", "Godskin Peeler|Godskin Stitcher|Godslayer's Greatsword|Godslayer's Seal|Godskin Swaddling Cloth"),
    (7, "Carian Knight's Armory", "Carian Knight's Sword|Carian Knight's Shield|Carian Glintblade Staff|Carian Glintstone Staff|Carian Filigreed Crest"),
    (8, "Crystal Armory", "Crystal Knife|Crystal Spear|Crystal Sword|Crystal Staff|Crystal Dart"),
    (9, "Rotten Crystal Armory", "Rotten Crystal Sword|Rotten Crystal Spear|Rotten Crystal Staff"),
    (10, "Golden Order Armory", "Golden Order Greatsword|Golden Order Seal|Golden Epitaph|Coded Sword|Cipher Pata"),
    (11, "Sanguine Arsenal", "Rivers of Blood|Bloody Helice|Reduvia|Eleonora's Poleblade|Mohgwyn's Sacred Spear|Lord of Blood's Exultation|Blood Grease|Swarm Pot"),
    (12, "St. Trina's Kit", "Sword of St. Trina|St. Trina's Torch|Soporific Grease|Sleep Pot"),
    (13, "Gravity Arsenal", "Starscourge Greatsword|Meteorite Staff|Meteoric Ore Blade|Fallingstar Beast Jaw|Gravity Stone Fan|Gravity Stone Chunk"),
    (14, "Magma Arsenal", "Magma Blade|Magma Wyrm's Scalesword|Magma Whip Candlestick|Gelmir Glintstone Staff|Volcano Pot"),
    (15, "Dragon Cult Armory", "Bolt of Gransax|Dragon King's Cragblade|Dragonclaw Shield|Gravel Stone Seal|Lightning Scorpion Charm|Lightning Pot|Lightning Grease"),
    (16, "Frostbound Armory", "Frozen Needle|Icerind Hatchet|Zamor Curved Sword|Ice Crest Shield|Freezing Pot|Freezing Grease"),
    (17, "Poisoner's Kit", "Venomous Fang|Serpentbone Blade|Coil Shield|Poisonbone Dart|Poison Pot|Poison Grease"),
    (18, "Scarlet Rot Kit", "Scorpion's Stinger|Antspur Rapier|Rotten Greataxe|Kindred of Rot's Exultation|Rot Grease|Rot Pot"),
    (19, "Celebrant's Arms", "Celebrant's Sickle|Celebrant's Cleaver|Celebrant's Rib-Rake|Celebrant's Skull"),
    (20, "Gargoyle Armory", "Gargoyle's Greatsword|Gargoyle's Twinblade|Gargoyle's Great Axe|Gargoyle's Halberd"),
    (21, "Black Blade Kindred Armory", "Gargoyle's Blackblade|Gargoyle's Black Blades|Gargoyle's Black Axe|Gargoyle's Black Halberd"),
    (22, "Nox Armory", "Nox Flowing Sword|Nox Flowing Hammer|Ant's Skull Plate"),
    (23, "Bloodhound Kit", "Bloodhound's Fang|Bloodhound Claws"),
    (24, "Cleanrot Knight's Arms", "Cleanrot Knight's Sword|Cleanrot Spear|Halo Scythe"),
    (25, "Death Rite Kit", "Death Ritual Spear|Death's Poker|Ghostflame Torch|Prince of Death's Staff|Rancor Pot"),
    (26, "Bestial Arsenal", "Cinquedea|Clawmark Seal|Beastclaw Greathammer|Beastman's Cleaver|Beastman's Curved Sword|Beastman's Jar-Shield"),
    (27, "Night Cavalry Arms", "Nightrider Flail|Nightrider Glaive"),
    (28, "Cuckoo Knight's Kit", "Cuckoo Greatshield|Cuckoo Glintstone|Glintstone Scrap|Large Glintstone Scrap"),
    (29, "Assassin's Kit", "Black Knife|Crepus's Black-Key Crossbow|Assassin's Crimson Dagger|Assassin's Cerulean Dagger"),
    (30, "Siege Engineer's Rack", "Hand Ballista|Jar Cannon|One-Eyed Shield|Visage Shield"),
    (31, "Duelist's Kit", "Duelist Greataxe|Battle Hammer|Rotten Battle Hammer"),
    (32, "Erdtree Arsenal", "Erdtree Seal|Erdtree Greatshield|Erdtree Bow|Staff of the Avatar|Erdtree's Favor"),
    (33, "Fire Monk's Kit", "Monk's Flamemace|Monk's Flameblade|Giant's Seal|Fire Scorpion Charm|Fire Grease|Fire Pot"),
    (34, "Archer's Kit", "Longbow|Shortbow|Pulley Bow|Black Bow|Arrow's Sting Talisman"),
    (35, "Albinauric Arsenal", "Albinauric Bow|Albinauric Shield|Albinauric Staff|Ripple Blade|Ripple Crescent Halberd"),
    (36, "Pot Thrower's Kit", "Holy Water Pot|Fetid Pot|Magic Pot|Alluring Pot|Beastlure Pot|Companion Jar"),
    (37, "Field Medic's Pouch", "Neutralizing Boluses|Stanching Boluses|Thawfrost Boluses|Stimulating Boluses|Preserving Boluses|Rejuvenating Boluses|Clarifying Boluses"),
    (38, "Hunter's Rations", "Boiled Crab|Boiled Prawn|Pickled Turtle Neck|Exalted Flesh|Green Turtle Talisman"),
    (39, "Fortune Seeker's Kit", "Silver-Pickled Fowl Foot|Gold-Pickled Fowl Foot|Silver Scarab|Gold Scarab|Sacrificial Twig"),
    (40, "Throwing Knife Roll", "Throwing Dagger|Kukri|Fan Daggers"),
    (41, "Wandering Spirit Kit", "Ancestral Infant's Head|Omen Bairn|Regal Omen Bairn|Wraith Calling Bell|Ancestral Spirit's Horn"),
    (42, "Expedition Supplies", "Wending Grace|Starlight Shards|Warming Stone|Bewitching Branch|Stonesword Key|Small Pouch"),
    (43, "Smith's Kit", "Hammer|Smithing Stone [1]|Smithing Stone [2]|Smithing Stone [3]"),
    (44, "Armament Coatings", "Magic Grease|Holy Grease|Dragonwound Grease|Shield Grease"),
    (45, "Amber Medallions", "Crimson Amber Medallion|Cerulean Amber Medallion|Viridian Amber Medallion"),
    (46, "Resistance Charms", "Stalwart Horn Charm|Immunizing Horn Charm|Clarifying Horn Charm|Prince of Death's Pustule|Mottled Necklace"),
    (47, "Drake Talismans", "Dragoncrest Shield Talisman|Spelldrake Talisman|Flamedrake Talisman|Boltdrake Talisman|Haligdrake Talisman|Pearldrake Talisman"),
    (48, "Battle Stance Charms", "Bull-Goat's Talisman|Ritual Sword Talisman|Ritual Shield Talisman|Greatshield Talisman|Red-Feathered Branchsword|Blue-Feathered Branchsword"),
    (49, "Weapon Master's Charms", "Spear Talisman|Hammer Talisman|Dagger Talisman|Twinblade Talisman|Axe Talisman|Claw Talisman|Curved Sword Talisman"),
    (50, "Warrior's Insignia", "Warrior Jar Shard|Millicent's Prosthesis|Winged Sword Insignia|Roar Medallion|Godfrey Icon"),
    (51, "Caster's Charms", "Magic Scorpion Charm|Sacred Scorpion Charm|Graven-School Talisman|Faithful's Canvas Talisman|Old Lord's Talisman|Radagon Icon|Primal Glintstone Blade"),
    (52, "Restoration Talismans", "Crimson Seed Talisman|Blessed Dew Talisman|Taker's Cameo"),
    (53, "Elemental Crystal Tears", "Flame-Shrouding Cracked Tear|Magic-Shrouding Cracked Tear|Lightning-Shrouding Cracked Tear|Holy-Shrouding Cracked Tear"),
    (54, "Crystal Tear Wards", "Speckled Hardtear|Opaline Hardtear|Opaline Bubbletear|Leaden Hardtear|Twiggy Cracked Tear|Purifying Crystal Tear"),
    (55, "Crystal Tear Restoration", "Crimson Crystal Tear|Crimsonspill Crystal Tear|Crimsonburst Crystal Tear|Crimson Bubbletear|Crimsonwhorl Bubbletear|Cerulean Crystal Tear|Cerulean Hidden Tear"),
    (56, "Crystal Tear Assault", "Greenspill Crystal Tear|Greenburst Crystal Tear|Thorny Cracked Tear|Spiked Cracked Tear|Windy Crystal Tear|Ruptured Crystal Tear|Stonebarb Cracked Tear"),
    (57, "Roundtable Vanguard", "Wylder's Greatsword|Wylder's Small Shield|Guardian's Halberd|Guardian's Greatshield|Raider's Greataxe"),
    (58, "Roundtable Skirmishers", "Duchess' Dagger|Ironeye's Bow|Executor's Blade"),
    (59, "Roundtable Mystics", "Revenant's Cursed Claws|Recluse's Staff"),
    (60, "Forsaken Hollows Arms", "Scholar's Thrusting Sword|Undertaker's Hammer"),
]

BUNDLE_PREFIX = "Armory Bundle: "
BUNDLE_OFFSET = 0x130000
_THEME = {}
BUNDLE_IDS = {}
for _id, _label, _members in KITS:
    _bundle = BUNDLE_PREFIX + _label
    BUNDLE_IDS[_bundle] = BUNDLE_OFFSET + _id
    for _member in _members.split("|"):
        if _member in _THEME:
            raise ValueError(f"Armory entry appears in two kits: {_member}")
        _THEME[_member] = _bundle


def _family_rack(family):
    return BUNDLE_PREFIX + FAMILIES[family].replace("_", " ").title()


for _family in FAMILIES:
    BUNDLE_IDS[_family_rack(_family)] = BUNDLE_OFFSET + 0x100 + _family


def theme_bundles(entries):
    """Partition this seed's selected entries. Receivers get exactly these members."""
    catalogs = {"weapon": ARMORY_WEAPONS, "goods": ARMORY_GOODS, "talisman": ARMORY_TALISMANS}
    bundles = {}
    for name in sorted(set(entries)):
        kind, gid = ENTRIES[name]
        row = catalogs[kind][gid]
        bundle = _THEME.get(row[0])
        if bundle is None:
            if kind != "weapon":
                raise ValueError(f"Armory entry needs a themed bundle: {name}")
            bundle = _family_rack(row[1])
        bundles.setdefault(bundle, []).append(name)
    return bundles
