"""Static game facts for the Nightreign apworld (IDs verified against game data / live client).

See FLAGS.md in the project root for sources.
"""
from typing import NamedTuple, Optional


class Nightlord(NamedTuple):
    expedition: str          # menu name
    boss: str                # Nightlord name
    defeat_flag: int         # set when defeated
    menu_row: int            # NightBossMenuParam row (client locks it via unlockEventFlag @ +0x0C)
    dlc: bool
    everdark_flag: Optional[int]   # Everdark Sovereign defeat flag, if it has one
    everdark_row: Optional[int]


NIGHTLORDS = [
    Nightlord("Tricephalos", "Gladius", 150, 0, False, 170, 10),
    Nightlord("Gaping Jaw", "Adel", 151, 1, False, 171, 11),
    Nightlord("Sentient Pest", "Gnoster", 152, 2, False, 172, 12),
    Nightlord("Augur", "Maris", 153, 3, False, 173, 13),
    Nightlord("Equilibrious Beast", "Libra", 154, 4, False, 174, 14),
    Nightlord("Darkdrift Knight", "Fulghor", 155, 5, False, 175, 15),
    Nightlord("Fissure in the Fog", "Caligo", 156, 6, False, 176, 16),
    Nightlord("Night Aspect", "Heolstor", 160, 7, False, None, None),
    Nightlord("Balancers", "Harmonia", 161, 8, True, 181, 18),
    Nightlord("Dreglord", "Straghess", 162, 9, True, None, None),
]
FREE_EXPEDITION = "Tricephalos"   # always open, like vanilla

# Random map events ("sudden events"), checked by their clear flag or the event boss's encounter flag.
# Sources: named_flags 8020-8027 "Clear the sudden event NN_...", 8075-8079 "Night boss interference_...",
# 8106 "Baphomet_All curses removed"; event bosses from tools/field_bosses.py. name -> (flags (any), DLC-only)
EVENT_CHECKS = {
    "Double Night Boss": ([8020], False),            # "Night bosses appear consecutively"
    "Meteor Strike": ([8021], False),                # Fallingstar Beast in a crater
    "Wandering Mausoleum": ([8022], False),
    "Weakened Prison": ([8023], False),
    "Night Horde": ([8024], False),                  # "Mass enemy spawn"
    "Difficult Sorcerer's Rise": ([8026], False),    # "Difficult magician tower"
    "Flame of Frenzy": ([8027], False),              # "Mad zone"
    "Fell Omen Invasion": ([46780800], False),       # 8075 interference_Margit
    "Plague of Locusts": ([45530800], False),        # 8078 interference_Intellectual bug (Sentient Pest)
    "Giant Bubbles": ([45520800], False),            # 8076 interference_abstract enemy (lesser Augur)
    "Curse of the Demon": ([45550800, 8106], False), # 8079 interference_Baphomet: fight it, or pay (8106)
    "Fire Wolves (Sundered Tricephalos)": ([8215, 8216, 8217], True),  # DLC event, 3 marked areas
}
# field_bosses.py names for the event bosses: not separate "Defeat a ..." checks (they're event checks)
EVENT_ENCOUNTER_NAMES = {"Fell Omen Incursion", "Sentient Pest Incursion", "Abstract Enemy Incursion",
                         "Equilibrious Beast Incursion", "Sundered Tricephalos"}
RISE_BITS = (8140, 8141, 8142, 8143)  # "Magician Tower Opening Count" (Sorcerer's Rises opened), 4-bit counter


class Nightfarer(NamedTuple):
    name: str
    hero_row: int            # HeroParam row (client locks it via characterUnlockFlag @ +0x14)
    dlc: bool


NIGHTFARERS = [
    Nightfarer("Wylder", 1, False), Nightfarer("Guardian", 2, False), Nightfarer("Ironeye", 3, False),
    Nightfarer("Duchess", 4, False), Nightfarer("Raider", 5, False), Nightfarer("Revenant", 6, False),
    Nightfarer("Recluse", 7, False), Nightfarer("Executor", 8, False),
    Nightfarer("Scholar", 9, True), Nightfarer("Undertaker", 10, True),
]
BASE_STARTERS = ["Wylder", "Guardian", "Ironeye", "Raider", "Recluse", "Executor"]

SHIFTING_EARTH = [("The Crater", 6070), ("Mountaintop", 6071), ("Rotted Woods", 6072), ("Noklateo", 6073)]
# DLC Shifting Earth (Forges, Swamps, temples...): unlock flag 144 (the 5th checked by the Roundtable script after
# 140-143), active flag 6074 (RareMapInfoMenuParam row 14). Its layouts are the base Nightlords' set 1000+tb*10 /
# 1004 (weight 0: only chosen when active). Kept separate so item IDs stay append-only.
GREAT_HOLLOW = ("Great Hollow", 6074, 144)
DEEP_OF_NIGHT_FLAG = 130

# Flags the client writes into lock fields.
FLAG_ALWAYS_OFF = 6000
FLAG_ALWAYS_ON = 6001
