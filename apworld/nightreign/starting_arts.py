"""Individual builder recipes backed by native compatible-start relic effects."""

ASH_GROUP = "Starting Armaments (Skill)"
SPELL_GROUP = "Starting Armaments (Spell)"

# Keys are the native AttachEffect IDs used by the existing relic builder.
STARTING_ART_ITEMS = {
    7122700: "Ash of War: Glintblade Phalanx",
    7122800: "Ash of War: Gravitas",
    7122900: "Ash of War: Flaming Strike",
    7123000: "Ash of War: Eruption",
    7123100: "Ash of War: Thunderbolt",
    7123200: "Ash of War: Lightning Slash",
    7123300: "Ash of War: Sacred Blade",
    7123400: "Ash of War: Prayerful Strike",
    7123500: "Ash of War: Poisonous Mist",
    7123600: "Ash of War: Poison Moth Flight",
    7123700: "Ash of War: Blood Blade",
    7123800: "Ash of War: Seppuku",
    7123900: "Ash of War: Chilling Mist",
    7124000: "Ash of War: Hoarfrost Stomp",
    7124100: "Ash of War: White Shadow's Lure",
    7124300: "Ash of War: Endure",
    7124400: "Ash of War: Quickstep",
    7124500: "Ash of War: Storm Stomp",
    7124600: "Ash of War: Determination",
    7124700: "Ash of War: Rain of Arrows",
    7360600: "Starting Sorcery: Magic Glintblade",
    7360900: "Starting Sorcery: Carian Greatsword",
    7361200: "Starting Sorcery: Night Shard",
    7361300: "Starting Sorcery: Magma Shot",
    7362100: "Starting Sorcery: Briars of Punishment",
    7370300: "Starting Incantation: Wrath of Gold",
    7370400: "Starting Incantation: Lightning Spear",
    7370600: "Starting Incantation: O, Flame!",
    7370900: "Starting Incantation: Beast Claw",
    7371500: "Starting Incantation: Dragonfire",
}


def individual_groups(mode):
    if mode == "both":
        return (ASH_GROUP, SPELL_GROUP)
    if mode == "ashes":
        return (ASH_GROUP,)
    if mode == "spells":
        return (SPELL_GROUP,)
    return ()
