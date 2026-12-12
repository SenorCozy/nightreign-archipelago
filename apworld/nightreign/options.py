from dataclasses import dataclass

from Options import Choice, DeathLink, DefaultOnToggle, OptionDict, OptionGroup, OptionSet, PerGameCommonOptions, Range, Toggle
from .armory_data import ARMORY_GOODS, ARMORY_TALISMANS, ARMORY_WEAPONS
from .hero_budget_options import HeroRebuildBazaarStock, HeroRebuildCost, HeroRebuildTokenCount, HeroRebuildTokenSource


class _Named:
    """Readable choice names for the Options Creator, the options page and the spoiler log. YAML files keep
    using the option_ keys (heolstor, relic_builder, ...), so existing YAMLs are unaffected."""
    choice_names: dict = {}

    @classmethod
    def get_option_name(cls, value):
        key = cls.name_lookup.get(value) if isinstance(value, int) else None
        if key in cls.choice_names:
            return cls.choice_names[key]
        return super().get_option_name(value)


class Goal(_Named, Choice):
    """What finishes the seed. Not used when Campaign Mode is Deep of Night only; that mode uses Deep of Night Goal.
    Heolstor only: defeat Heolstor (Night Aspect).
    All base Nightlords: defeat the seven base-game Nightlords.
    All base Nightlords, then Heolstor: the seven, then Heolstor.
    All Everdark Sovereigns, then Heolstor: every Everdark Sovereign in the seed, then Heolstor. Turns on Everdark Checks.
    Defeat a number of bosses: any mix of different Nightlords and Everdark Sovereigns. Set the number in Goal Boss Count."""
    display_name = "Goal"
    choice_names = {
        "heolstor": "Heolstor only",
        "all_base_nightlords": "All base Nightlords",
        "all_base_and_heolstor": "All base Nightlords, then Heolstor",
        "all_everdark_and_heolstor": "All Everdark Sovereigns, then Heolstor",
        "boss_count": "Defeat a number of bosses",
    }
    option_heolstor = 0
    option_all_base_nightlords = 1
    option_all_base_and_heolstor = 2
    option_all_everdark_and_heolstor = 3
    option_boss_count = 4
    default = 2


class GoalBossCount(Range):
    """Only used when Goal is Defeat a number of bosses. How many different Nightlords or Everdark Sovereigns you have
    to defeat. If your other settings include fewer bosses than this, it's lowered to match."""
    display_name = "Goal Boss Count"
    range_start = 1
    range_end = 18
    default = 8


class EverdarkUnlocks(_Named, Choice):
    """How Everdark Sovereign expeditions open.
    Open with the base expedition: opens once you have the base expedition, then works as in the game (beat the base
    Nightlord first).
    Separate items: each Everdark expedition is its own item and can arrive before the base one."""
    display_name = "Everdark Unlocks"
    choice_names = {"follow_base": "Open with the base expedition", "separate_items": "Separate items"}
    option_follow_base = 0
    option_separate_items = 1
    default = 0


class ForsakenHollows(Toggle):
    """Turn on if you own the Forsaken Hollows DLC. Adds the Balancers, the Dreglord, Scholar and Undertaker.
    DLC Nightlords, DLC Nightfarers and DLC Map Content let you leave parts of it out."""
    display_name = "Forsaken Hollows DLC"


class DLCNightlords(DefaultOnToggle):
    """Only used with Forsaken Hollows DLC on. Includes the Balancers and Dreglord expeditions and the Everdark Sovereign
    that goes with them. Turn off to skip them even though you own the DLC."""
    display_name = "DLC Nightlords"


class DLCNightfarers(DefaultOnToggle):
    """Only used with Forsaken Hollows DLC on. Includes Scholar and Undertaker and their Remembrances."""
    display_name = "DLC Nightfarers"


class DLCMapContent(DefaultOnToggle):
    """Only used with Forsaken Hollows DLC on. Includes checks that only exist on DLC layouts, such as the DLC night bosses
    (Knight Artorias and others) and sites that only appear on DLC maps. Off: only content from base-game layouts."""
    display_name = "DLC Map Content"


class NightfarerItems(DefaultOnToggle):
    """On: every Nightfarer except your starting one is an item you have to find. Off: all Nightfarers are playable from
    the start and none of them are in the item pool."""
    display_name = "Nightfarers Are Items"


class StartingNightfarer(_Named, Choice):
    """Who you start as.
    Random base starter: one of Wylder, Guardian, Ironeye, Raider, Recluse or Executor.
    Random (any Nightfarer): anyone you can play, including Duchess and Revenant, plus Scholar and Undertaker with the DLC.
    Picking Scholar or Undertaker without Forsaken Hollows DLC gives you a random base starter instead."""
    display_name = "Starting Nightfarer"
    choice_names = {"random_base": "Random base starter", "random_any": "Random (any Nightfarer)"}
    option_wylder = 0
    option_guardian = 1
    option_ironeye = 2
    option_raider = 3
    option_recluse = 4
    option_executor = 5
    option_duchess = 6
    option_revenant = 7
    option_scholar = 8
    option_undertaker = 9
    option_random_base = 10
    option_random_any = 11
    default = 10


class StartingExpedition(_Named, Choice):
    """Which expedition is open at the start. The default is always Tricephalos, as in the game, even with a random
    Starting Nightfarer.
    Tricephalos (vanilla): the normal start.
    Random base expedition: one of the base expeditions, not Night Aspect.
    Random (any expedition): also the DLC expeditions, if they're included.
    You can also name one; Balancers and Dreglord need the DLC options. If you don't start at Tricephalos, Tricephalos
    becomes an item and stays hidden until you receive it."""
    display_name = "Starting Expedition (experimental)"
    choice_names = {
        "tricephalos": "Tricephalos (vanilla)",
        "random_base": "Random base expedition",
        "random_any": "Random (any expedition)",
        "fissure_in_the_fog": "Fissure in the Fog",
    }
    option_tricephalos = 0
    option_random_base = 1
    option_random_any = 2
    option_gaping_jaw = 3
    option_sentient_pest = 4
    option_augur = 5
    option_equilibrious_beast = 6
    option_darkdrift_knight = 7
    option_fissure_in_the_fog = 8
    option_balancers = 9
    option_dreglord = 10
    default = 0


class SkipTutorial(DefaultOnToggle):
    """After New Game on a seed that doesn't use your Archipelago template, the client marks the tutorial as cleared.
    Quit to the title and Continue afterwards. Seeds that start from the template have no tutorial anyway."""
    display_name = "Skip Tutorial (experimental)"


class EverdarkChecks(DefaultOnToggle):
    """A check for each Everdark Sovereign you defeat. With a base-game goal these are optional but can still hold
    required items. Goals that need Everdark Sovereigns turn this on automatically."""
    display_name = "Everdark Checks"


class GarbUnlocks(_Named, Choice):
    """Alternate outfits for the Nightfarers in this seed.
    Vanilla: bought from the normal shops.
    Garb purchases are checks: buying each outfit at its normal price is an extra check.
    Free garb vouchers as AP rewards: each outfit is an item. Redeem its voucher in the normal garb shop for free.
    Starting and Remembrance outfits work as normal."""
    display_name = "Alternate Garbs"
    choice_names = {"vanilla": "Vanilla", "purchase_checks": "Garb purchases are checks",
                    "vouchers": "Free garb vouchers as AP rewards"}
    option_vanilla = 0
    option_purchase_checks = 1
    option_vouchers = 2
    default = 0


class ChaliceUnlocks(_Named, Choice):
    """Turns relic vessels into items: each Nightfarer's Urns, Goblets and Chalice, plus the shared Grails.
    Vanilla: as in the game (Bazaar, Collector Signboard or Remembrances).
    Archipelago items: every vessel except each Nightfarer's starting Urn is an item, for example "Chalice: Wylder's
    Goblet". Buying it or finishing its Remembrance no longer unlocks it. Not tested in game yet."""
    display_name = "Chalice Unlocks (experimental)"
    choice_names = {"vanilla": "Vanilla", "ap_items": "Archipelago items"}
    option_vanilla = 0
    option_ap_items = 1
    default = 0


class RemembranceUnlocks(_Named, Choice):
    """Only used with Remembrance Checks on. How Remembrances (the chapters in the Roundtable journal) open.
    Vanilla: as in the game.
    One item for all: a single "Remembrance Unlock" opens every Nightfarer's Remembrance; after that they progress
    normally.
    One item per Nightfarer: "Wylder Remembrance Unlock" and so on, then normal progression.
    One item per chapter: every chapter is its own item, for example "Wylder Remembrance Chapter 2" (29 in total).
    A locked chapter has no Begin or Resume button. A chapter you already started is never blocked."""
    display_name = "Remembrance Unlocks (experimental)"
    choice_names = {
        "vanilla": "Vanilla",
        "global": "One item for all",
        "per_nightfarer": "One item per Nightfarer",
        "per_chapter": "One item per chapter",
    }
    option_vanilla = 0
    option_global = 1
    option_per_nightfarer = 2
    option_per_chapter = 3
    default = 0


class RemembranceChapterItems(Toggle):
    """Only used with Remembrance Checks on. The older name for Remembrance Unlocks set to One item per chapter,
    kept so older YAMLs still work. Each of the 29 chapters becomes an item, and the journal won't let you begin or resume
    a chapter until you have it and the ones before it. A chapter you already started is never blocked."""
    display_name = "Remembrance Chapter Items"


class RemembranceChecks(DefaultOnToggle):
    """Every Remembrance step (objectives and journal unlocks) is a check. Adds 174 checks."""
    display_name = "Remembrance Checks"


class RemembranceFightChecks(Toggle):
    """Only used with Remembrance Checks on. Beating each Remembrance boss that shows up in Limveld during its
    chapter is its own check. There are 9: Tunnel Crystalian, Mimic Troll, Cracked Golem, Night Huntsman, Guardians of the
    Dew, Fallen Mercenaries, Night-Swallowed Golden Hippopotamus, Stray Bloodhound Knight and Erdtree Avatar. Each needs
    the same unlocks as its Remembrance step. Not tested in game yet."""
    display_name = "Remembrance Fight Checks (experimental)"


class FieldBossChecks(DefaultOnToggle):
    """One check per field boss type, for example "Defeat a Tree Sentinel", on any expedition and layout. Some bosses
    only spawn on certain layouts, so these only hold filler."""
    display_name = "Field Boss Checks"


class NightBossChecks(DefaultOnToggle):
    """One check per night boss (about 27 Day 1 and Day 2 bosses), for example "Night Boss: Demi-Human Queen &
    Swordmaster". A duo is one check, done once both are dead. Night bosses are rolled per expedition, so these only hold
    filler."""
    display_name = "Night Boss Checks"


class EvergaolBossChecks(DefaultOnToggle):
    """One check per Evergaol boss (16), for example "Evergaol: Dragonkin Soldier". Which boss an Evergaol holds
    depends on the layout, so these only hold filler. Evergaol Count Checks is a separate option."""
    display_name = "Evergaol Boss Checks"


class EventChecks(DefaultOnToggle):
    """One check per random map event you clear: Meteor Strike, Night Horde, Flame of Frenzy, Wandering Mausoleum, Double
    Night Boss, Fell Omen Invasion, Plague of Locusts, Giant Bubbles, Curse of the Demon (fight or pay), and Fire Wolves
    (Sundered Tricephalos) with the DLC. Events are random, so these only hold filler. Event Check List picks which events
    count."""
    display_name = "Event Checks"


POI_MILESTONES = ("ruins", "great_church", "camp", "fort", "chest", "poi_boss")
MILESTONE_CATEGORIES = ("field", "night", "evergaol", "flask", "rise", "condemned",
                        "castle_basement", "castle_rooftop", *POI_MILESTONES)
MAX_MILESTONE_THRESHOLD = 255  # existing stable location IDs reserve one byte for the total


class SecondTierMilestones(DefaultOnToggle):
    """Adds a second milestone check at twice the first-tier number for field boss, night boss, Evergaol, flask,
    Sorcerer's Rise and Night's Condemned totals. A count of 0 turns that track off. Custom Milestone Thresholds overrides
    this for any category it lists."""
    display_name = "Second Tier Milestones"


class MilestoneThresholds(OptionDict):
    """YAML only. Your own lifetime totals for any milestone category; each number is one check. Example:
    {flask: [5, 10, 20], field: [10, 20, 40, 80]}. Totals go from 1 to 255.
    Categories: field, night, evergaol, flask, rise, condemned, castle_basement, castle_rooftop.
    Extra categories you can add: ruins, great_church, camp (main encampment bosses), fort, chest (buried treasure chests
    with an identifiable lid) and poi_boss (bosses at confirmed sites).
    A listed category replaces its normal count setting, and an empty list turns it off. Check Budget can trim late
    milestones."""
    display_name = "Custom Milestone Thresholds"
    valid_keys = frozenset(MILESTONE_CATEGORIES)

    def __init__(self, value):
        from Options import OptionError
        for category, totals in value.items():
            if category not in MILESTONE_CATEGORIES:
                raise OptionError(f"Unknown milestone category {category!r}. Choose from {', '.join(MILESTONE_CATEGORIES)}.")
            if not isinstance(totals, list) or any(type(n) is not int or not 1 <= n <= MAX_MILESTONE_THRESHOLD
                                                  for n in totals):
                raise OptionError(f"Milestones for {category} must be a list of whole numbers from 1 through 255.")
            if len(set(totals)) != len(totals):
                raise OptionError(f"Milestones for {category} contain duplicate totals.")
        super().__init__({category: sorted(totals) for category, totals in value.items()})


class RiseCountChecks(Range):
    """A check each time your total Sorcerer's Rises opened, across all expeditions, reaches 1, 2, 3 and so on, up to
    this number."""
    display_name = "Sorcerer's Rise Count Checks"
    range_start = 0
    range_end = 20
    default = 3


class NightBossesCountAsField(Toggle):
    """Night boss kills also count toward Field Bosses Defeated. They always count toward Night Bosses
    Defeated."""
    display_name = "Night Bosses Count As Field Bosses"


class FieldBossCountChecks(Range):
    """A check each time your total field boss kills, across all expeditions, reach 1, 2, 3 and so on, up to this
    number."""
    display_name = "Field Boss Count Checks"
    range_start = 0
    range_end = 50
    default = 10


class NightBossCountChecks(Range):
    """A check each time your total Day 1 and Day 2 night boss kills reach 1, 2, 3 and so on, up to this
    number."""
    display_name = "Night Boss Count Checks"
    range_start = 0
    range_end = 30
    default = 6


class EvergaolCountChecks(Range):
    """A check each time your total Evergaols cleared reach 1, 2, 3 and so on, up to this number."""
    display_name = "Evergaol Count Checks"
    range_start = 0
    range_end = 15
    default = 3


class ChurchChecks(DefaultOnToggle):
    """One check per small-church site (13 sites, for example "Church Flask: Inner South"). Taking that church's flask
    charge completes it. Each layout only has churches at 3 or 4 of the sites, so these only hold filler. The map page
    shows which sites have a church on the current run."""
    display_name = "Church Checks"


class FlaskCountChecks(Range):
    """A check each time your total church flask charges taken, across all expeditions, reach 1, 2, 3 and so on, up to
    this number. These work on any layout, so they can hold progression."""
    display_name = "Flask Charge Count Checks"
    range_start = 0
    range_end = 30
    default = 5


class MapInfoLevel(_Named, Choice):
    """How much the map page and /layout tell you about this run's checks. You can change it during play with /mapinfo.
    Off: no markers.
    Presence only: check spots are marked, nothing else.
    Kind of spot: shows whether a boss, night boss, Evergaol or church holds the check.
    Exact check: names the check, for example "Defeat a Fire Monk", and shows the night bosses.
    Check, item and recipient: also shows the item and who it's for, for example "Master Ball for Bob"."""
    display_name = "Map Info Level"
    choice_names = {
        "off": "Off",
        "presence": "Presence only",
        "category": "Kind of spot",
        "check": "Exact check",
        "full": "Check, item and recipient",
    }
    option_off = 0
    option_presence = 1
    option_category = 2
    option_check = 3
    option_full = 4
    default = 4


class NightfarersPerNightlord(Range):
    """Assigns this many different playable Nightfarers to each base-game Nightlord, Heolstor included. Each
    assigned Nightfarer gets one extra check for beating that Nightlord in a normal expedition. Limited by how many
    Nightfarers you can play. 0 turns these checks off. Not used in Deep of Night only."""
    display_name = "Nightfarers per Nightlord"
    range_start = 0
    range_end = 10
    default = 0


class ExpeditionChecks(Range):
    """Only used when Check Budget is 0 (with a budget, Budget Nightlord Checks sets this instead). Extra checks for
    each expedition, earned over several runs. Example: 6 checks with 3 per run gives each Nightlord 6 rewards, with up to
    3 of them on the map in one run. Shared scope keeps the same total in one pool. With this and Check Budget both at 0,
    there are no expedition checks."""
    display_name = "Expedition Checks"
    range_start = 0
    range_end = 20
    default = 0


class ExpeditionChecksPerRun(Range):
    """How many of an expedition's remaining checks are placed on the map in one run. The rest wait for
    later runs."""
    display_name = "Expedition Checks Per Run"
    range_start = 1
    range_end = 10
    default = 3


class ExpeditionPermitsFirst(DefaultOnToggle):
    """When a run's expedition checks are placed, the ones holding an expedition unlock go first. Other rewards
    fill the rest of that run's spots (see Expedition Checks Per Run)."""
    display_name = "Prioritize Expedition Unlocks"


class ExpeditionCheckSpots(_Named, Choice):
    """Where expedition checks can be placed on the map.
    All spots: bosses, churches and the Day 1 and Day 2 night bosses.
    Boss encounters: roaming field bosses, eligible landmark bosses and Evergaols.
    Bosses and churches: boss encounters plus flask churches."""
    display_name = "Expedition Check Spots"
    choice_names = {
        "all": "All spots",
        "bosses": "Boss encounters",
        "bosses_and_churches": "Bosses and churches",
    }
    option_all = 0
    option_bosses = 1
    option_bosses_and_churches = 2
    default = 0


class PinnedLayouts(_Named, Choice):
    """Whether each expedition uses the same map layout every time.
    Random every run (vanilla): a fresh layout each time. Needs nothing extra.
    Same layout per expedition: each expedition always rolls the same layout in this seed, so you can learn a route. Your
    slot gets its own expedition seed, which also fixes scarab spots, merchant stock and the first circle. Experimental.
    Needs NightreignRandomizerHelper.dll by thefifthmatt, which isn't included: get it from his "Nightreign Randomizer and
    Derandomizer" (Nexus Mods, Elden Ring Nightreign mod 277) and put it in %LOCALAPPDATA%/NightreignAP/nrhelper/.
    Without it, /launch tells you and layouts stay random."""
    display_name = "Pinned Map Layouts"
    choice_names = {"unseeded": "Random every run (vanilla)", "seeded": "Same layout per expedition (needs helper DLL)"}
    option_unseeded = 0
    option_seeded = 1
    alias_false = 0
    alias_true = 1
    default = 0


class StartingWeapon(_Named, Choice):
    """Each Nightfarer's starting weapon for this seed, picked once.
    Vanilla: their own weapon.
    Random, same weapon type: a random common or uncommon weapon of the same type (Guardian keeps a halberd, Recluse a
    staff).
    Random, any weapon type: a random common or uncommon weapon of any type, no shields."""
    display_name = "Starting Weapon (experimental)"
    choice_names = {"vanilla": "Vanilla", "same_type": "Random, same weapon type", "any": "Random, any weapon type"}
    option_vanilla = 0
    option_same_type = 1
    option_any = 2
    default = 0


class AbilityLocks(_Named, Choice):
    """Locks Character Skills and Ultimate Arts behind items. While locked, they stay on cooldown.
    Off: they work as normal.
    Shared items: one "Character Skill" item and one "Ultimate Art" item unlock them for every Nightfarer.
    Per Nightfarer: each Nightfarer has their own items, such as "Wylder's Character Skill". The lock follows whoever
    you're playing.
    Character Skill Unlocks and Ultimate Art Unlocks can override this for their category."""
    display_name = "Ability Locks (experimental)"
    choice_names = {"off": "Off", "global": "Shared items", "per_nightfarer": "Per Nightfarer"}
    option_off = 0
    option_global = 1
    option_per_nightfarer = 2
    default = 0


class SkillLockExempt(OptionSet):
    """Only used when skills are locked. Nightfarers whose Character Skill is never locked, for example Recluse, whose
    skill isn't a simple cooldown. With Per Nightfarer locks, their skill item is left out of the pool."""
    display_name = "Skill Lock Exemptions"
    valid_keys = {"Wylder", "Guardian", "Ironeye", "Duchess", "Raider", "Revenant", "Recluse", "Executor", "Scholar",
                  "Undertaker"}
    default = frozenset()


class SkillUnlocks(_Named, Choice):
    """How Character Skills unlock.
    Follow Ability Locks: use that setting, including the older independent-component behaviour on Hero Builder seeds that
    use it.
    Off, Shared item and Per Nightfarer set this category directly.
    A borrowed Hero Builder skill needs its donor's unlock."""
    display_name = "Character Skill Unlocks"
    choice_names = {
        "inherit": "Follow Ability Locks",
        "off": "Off",
        "global": "Shared item",
        "per_nightfarer": "Per Nightfarer",
    }
    option_inherit = 0
    option_off = 1
    option_global = 2
    option_per_nightfarer = 3
    default = 0


class UltimateUnlocks(SkillUnlocks):
    """How Ultimate Arts unlock. Follow Ability Locks uses that setting. Shared item: one art unlock for every
    Nightfarer. Per Nightfarer: a borrowed art needs its donor's own unlock."""
    display_name = "Ultimate Art Unlocks"


class PassiveUnlocks(_Named, Choice):
    """How Hero Builder passives unlock. Only works with Hero Builder on and passive in Hero Builder Categories.
    Off: passives aren't locked.
    Shared item: one Passive Ability item.
    Per Nightfarer: a borrowed passive needs its donor's item."""
    display_name = "Passive Ability Unlocks"
    choice_names = {"off": "Off", "global": "Shared item", "per_nightfarer": "Per Nightfarer"}
    option_off = 0
    option_global = 1
    option_per_nightfarer = 2
    default = 0


class RelicMode(_Named, Choice):
    """How relics work. Relics the game gives you are unchanged in every mode.
    Vanilla relics: as normal.
    Free builder: build your own relics on the companion page (http://127.0.0.1:38302/relics, or /relics in the client).
    "Relic Effects: <group>" items unlock effect groups such as Attack Power, Restoration or your Nightfarer. Each "Relic
    Build" item, or a Murk purchase (see Relic Build Murk Cost), crafts one relic with 1 to 3 effects. Any unlocked effect
    fits any slot. Curses are optional on Deep effects that normally carry one.
    Builder with game rules: the same, but every relic has to be one the game could roll. Standard relics fill all three
    slots, Deep relics take 1 to 3 effects with a curse on each effect that needs one, and effects that exclude each other
    can't be combined. The page only offers effects that keep the relic legal. Effect groups the game never rolls aren't
    placed as items.
    Super Free builder: every effect is open from the start (no Relic Effects items), including story and Deep effects on
    ordinary relics. Duplicates and optional curses are allowed. Each craft still uses a Relic Build. Not tested in game
    yet."""
    display_name = "Relic Mode (experimental)"
    choice_names = {
        "vanilla": "Vanilla relics",
        "relic_builder": "Free builder",
        "relic_builder_rules": "Builder with game rules",
        "relic_builder_super_free": "Super Free builder (experimental)",
    }
    option_vanilla = 0
    option_relic_builder = 1
    option_relic_builder_rules = 2
    option_relic_builder_super_free = 3
    default = 0


class StartingArtUnlocks(_Named, Choice):
    """Only used with the Free builder or Builder with game rules. Replaces the starting-armament effect groups with
    one recipe per art. Craft a relic from a recipe, equip it, and the art applies to a compatible starting weapon. The
    Free builder has 20 Ashes of War, 5 sorceries and 5 incantations. The rules builder only has effects that can roll on
    its relics, so the starting spells aren't in it."""
    display_name = "Individual Starting Art Recipes"
    option_off = 0
    option_ashes = 1
    option_spells = 2
    option_both = 3
    choice_names = {"off": "Use effect groups", "ashes": "Ashes of War", "spells": "Starting spells",
                    "both": "Ashes of War and starting spells"}
    default = 0


class RelicBuilds(Range):
    """Only used with a Relic Builder mode. How many "Relic Build" items (one craft each) are in the pool."""
    display_name = "Relic Builds"
    range_start = 0
    range_end = 30
    default = 6


class RelicBuildMurkCost(Range):
    """Only used with a Relic Builder mode. Murk price of an extra Relic Build on the builder page. 0 means you can't
    buy them."""
    display_name = "Relic Build Murk Cost"
    range_start = 0
    range_end = 200000
    default = 15000


class RelicBuildPurchaseLimit(Range):
    """Only used with a Relic Builder mode. The most Relic Builds you can buy with Murk over the whole seed.
    Found Relic Build items don't count. 0 turns buying off."""
    display_name = "Relic Build Purchase Limit"
    range_start = 0
    range_end = 50
    default = 3


class RelicStartingGroups(Range):
    """Only used with a Relic Builder mode. How many random effect groups start unlocked. The rest are items."""
    display_name = "Relic Starting Effect Groups"
    range_start = 0
    range_end = 27
    default = 2


class Armory(Toggle):
    """Adds permanent weapon, talisman and item unlocks to the reward pool. In the Hold, pick gear for each Nightfarer's
    next expedition at the Small Jar Bazaar or on the companion's /armory page. This also adds checks (see Armory Check
    Expansion); set that to 0 to keep your check count."""
    display_name = "Armory"


class ArmoryPoolMode(_Named, Choice):
    """Only used with Armory on. How Armory rewards are picked from your catalog.
    Fill to Murk target: after other unlocks, fills checks with different Armory rewards until about Armory Murk Target of
    the checks are left paying Murk.
    Set counts: uses Armory Weapons, Armory Items and Armory Talismans.
    Everything selected: places every entry in your catalog. Needs enough checks."""
    display_name = "Armory Reward Pool"
    choice_names = {'counts': 'Set counts', 'fill': 'Fill to Murk target', 'all': 'Everything selected'}
    option_counts = 0
    option_fill = 1
    option_all = 2
    default = 1


class ArmoryMurkPercent(Range):
    """Only used with Armory Reward Pool set to Fill to Murk target. The share of all checks you want paying Murk. A
    small catalog or excluded checks can leave more."""
    display_name = "Armory Murk Target (%)"
    range_start = 0
    range_end = 100
    default = 15


class ArmoryKinds(OptionSet):
    """Only used with Armory on. Which kinds of gear can be unlocked: weapon, talisman, goods. All three are on by default;
    remove one to leave it out. In the Options Creator, type at least three letters, pick a suggestion and press +."""
    display_name = "Armory Equipment Categories"
    valid_keys = {"weapon", "talisman", "goods"}
    default = frozenset(valid_keys)


class ArmoryFamilies(OptionSet):
    """Only used with Armory on. Leave empty for every weapon family the other filters allow. To narrow it, type at least
    three letters in the Options Creator, pick a family such as staves and press +."""
    from .armory_catalog import WEAPON_FAMILIES as valid_keys
    display_name = "Armory Weapon Families"
    default = frozenset()


class ArmoryGroups(OptionSet):
    """Only used with Armory on. Leave empty for all weapon groups, or add melee, ranged, shields or catalysts. Family
    filters still apply. In the Options Creator, type at least three letters, pick the group and press +."""
    from .armory_catalog import WEAPON_GROUPS
    valid_keys = frozenset(WEAPON_GROUPS)
    display_name = "Armory Weapon Groups"
    default = frozenset()


class ArmoryRarities(OptionSet):
    """Only used with Armory on. Leave empty for every rarity up to Armory Weapon Rarity. To narrow it, add common
    (white), uncommon (blue), rare (purple) or legendary (gold). In the Options Creator, type at least three letters, pick
    the suggestion and press +."""
    valid_keys = {"common", "uncommon", "rare", "legendary"}
    display_name = "Armory Weapon Rarities"
    default = frozenset()

    def __init__(self, value, random_str=None):
        from .armory_catalog import GLOBAL_TIERS, RARITIES
        super().__init__([RARITIES[GLOBAL_TIERS[t]] if t in GLOBAL_TIERS else t for t in value], random_str)


class ArmoryBundles(Toggle):
    """Only used with Armory on. A check can give a themed kit of several gear unlocks instead of one. Fill to Murk target
    mixes kits with single unlocks; Everything selected keeps the chosen kits together. Starting unlocks are picked one at
    a time before bundling. This doesn't change how many checks there are; Armory Check Expansion does."""
    display_name = "Themed Armory Bundles"


class ArmoryCategoryRarities(OptionDict):
    """YAML only. Exact rarity lists for weapon, goods, talisman, melee, ranged, shields, catalysts or any weapon
    family. Rarity names: normal/white, rare/blue, epic/purple, legendary/gold/yellow/orange. Example: {melee: [normal,
    rare], staves: [purple]}. Leave a category out to allow every rarity; [] turns it off. Where filters overlap, all of
    them have to match."""
    from .armory_catalog import RARITY_CATEGORIES as valid_keys
    display_name = "Armory Rarities by Category"

    def __init__(self, value):
        from Options import OptionError
        from .armory_catalog import CATEGORY_TIERS
        for key, tiers in value.items():
            if key not in self.valid_keys:
                raise OptionError(f"Unknown Armory rarity category {key!r}. Options: {', '.join(sorted(self.valid_keys))}.")
            if not isinstance(tiers, list) or any(not isinstance(t, str) or t not in CATEGORY_TIERS for t in tiers):
                raise OptionError(f"Armory rarities for {key} must be a list drawn from {', '.join(CATEGORY_TIERS)}.")
        super().__init__(value)


class ArmoryCheckExpansion(Range):
    """Only used with Armory on. Extra expedition checks per 100 Armory rewards, counted after starting unlocks and
    bundling. 100 adds one check per reward, 50 adds one per two rewards, 0 adds none. Fill to Murk target stops adding
    once the catalog reaches the Murk target. These checks follow Expedition Check Scope and come on top of Check Budget."""
    display_name = "Armory Check Expansion (%)"
    range_start = 0
    range_end = 100
    default = 100


class ArmoryWeapons(Range):
    """Only used with Armory Reward Pool set to Set counts. How many weapons to pick, shields included."""
    display_name = "Armory Weapons"
    range_start = 0
    range_end = len(ARMORY_WEAPONS)
    default = 12


class ArmoryWeaponRarity(_Named, Choice):
    """Only used with Armory on. The highest weapon rarity that can be unlocked. Gold allows weapons like the
    Blasphemous Blade."""
    display_name = "Armory Weapon Rarity"
    choice_names = {"common": "White", "uncommon": "Blue", "rare": "Purple", "legendary": "Gold"}
    option_common = 0
    option_uncommon = 1
    option_rare = 2
    option_legendary = 3
    alias_white = alias_normal = 0
    alias_blue = 1
    alias_purple = alias_epic = 2
    alias_gold = alias_yellow = alias_orange = 3
    default = 3


class ArmoryItems(Range):
    """Only used with Armory Reward Pool set to Set counts. How many goods to pick, such as pots, Wending Grace and Small
    Pouch. Each equipped item fills one loadout slot with its stack."""
    display_name = "Armory Items"
    range_start = 0
    range_end = len(ARMORY_GOODS)
    default = 10


class ArmoryTalismans(Range):
    """Only used with Armory Reward Pool set to Set counts. How many talismans to pick."""
    display_name = "Armory Talismans"
    range_start = 0
    range_end = len(ARMORY_TALISMANS)
    default = 6


class ArmoryStartingUnlocks(Range):
    """Only used with Armory on. How many Armory unlocks you start with, picked at random from the pool."""
    display_name = "Armory Starting Unlocks"
    range_start = 0
    range_end = 20
    default = 2


class ArmoryStartingSlots(Range):
    """Only used with Armory Slot Mode set to One shared total. Loadout slots you start with. Each weapon, talisman
    or item stack uses one."""
    display_name = "Armory Starting Slots"
    range_start = 0
    range_end = 18
    default = 2


class ArmorySlotItems(Range):
    """Only used with Armory on. How many "Armory Slot" items are in the pool. Each one adds a loadout slot."""
    display_name = "Armory Slot Items"
    range_start = 0
    range_end = 16
    default = 4


class ArmorySlotMode(_Named, Choice):
    """Only used with Armory on. How loadout limits work.
    Per category: separate limits for weapons, talismans and items (Armory Weapon Slots, Armory Talisman Slots, Armory Item
    Slots). Each "Armory Slot" item raises one of them, in turn: weapon, talisman, item. Taking an entry when that kind is
    full swaps out the old one.
    One shared total: one limit for any mix (Armory Starting Slots plus Armory Slot items)."""
    display_name = "Armory Slot Mode"
    choice_names = {"per_category": "Per category", "total": "One shared total"}
    option_per_category = 0
    option_total = 1
    default = 0


class ArmoryWeaponSlots(Range):
    """Only used with Armory Slot Mode set to Per category. How many Armory weapons each loadout can hold before Armory
    Slot items."""
    display_name = "Armory Weapon Slots"
    range_start = 0
    range_end = 6
    default = 1


class ArmoryTalismanSlots(Range):
    """Only used with Armory Slot Mode set to Per category. How many Armory talismans each loadout can hold before
    Armory Slot items."""
    display_name = "Armory Talisman Slots"
    range_start = 0
    range_end = 2
    default = 1


class ArmoryItemSlots(Range):
    """Only used with Armory Slot Mode set to Per category. How many Armory item stacks each loadout can hold before
    Armory Slot items."""
    display_name = "Armory Item Slots"
    range_start = 0
    range_end = 10
    default = 1


class ArmoryMainHand(Toggle):
    """Only used with Armory on. Lets an Armory weapon replace the Nightfarer's own weapon in right hand 1. Off: Armory
    weapons only go in the other hand slots."""
    display_name = "Armory Main Hand"


class ArmoryLoadoutReset(DefaultOnToggle):
    """Only used with Armory on. Clears every Nightfarer's Armory loadout when you return to the Roundtable Hold from
    an expedition, so you pick again each run. Quitting to the title and continuing doesn't clear it. Off: loadouts stay
    until you change them."""
    display_name = "Armory Loadout Reset"


class ArmoryEquipMurk(Toggle):
    """Only used with Armory on. Weapons cost Murk to take on an expedition, at the prices in Armory Equip Prices.
    Talismans and consumables stay free. The purchase and the loadout clear after the run; unlocked gear stays in your
    catalog."""
    display_name = "Pay Murk for Armory Loadouts"


class ArmoryEquipPrices(OptionDict):
    """YAML only. Weapon prices in Murk when Pay Murk for Armory Loadouts is on. Defaults: normal 100, rare 250, epic
    500, legendary 1000. Tiers you leave out keep their default. In the Options Creator, use Armory Equip Price Percent to
    scale all four."""
    display_name = "Armory Equip Prices"
    default = {"normal": 100, "rare": 250, "epic": 500, "legendary": 1000}
    valid_keys = frozenset(default)

    def __init__(self, value):
        from Options import OptionError
        for key, price in value.items():
            if key not in self.valid_keys or type(price) is not int or not 0 <= price <= 100000:
                raise OptionError("Armory equip prices use normal, rare, epic, legendary and whole Murk costs 0–100000.")
        super().__init__({**self.default, **value})


class ArmoryEquipPricePercent(Range):
    """Only used with Pay Murk for Armory Loadouts on. Scales all four weapon prices: 100 keeps them, 50 halves
    them, 200 doubles them."""
    display_name = "Armory Equip Price Percent"
    range_start = 0
    range_end = 1000
    default = 100


class CheckBudget(Range):
    """A target for how many checks the seed has. 0 keeps every check your other options turn on. Above 0, optional
    checks are trimmed toward the target and Budget Nightlord Checks sets the number of expedition checks.
    It's a target, not a cap: required and protected checks, Remembrances left out of the budget and Armory Check
    Expansion can take the total above it. Your Goal decides when you've won."""
    display_name = "Check Budget"
    range_start = 0
    range_end = 1000
    default = 0


class BudgetNightlordChecks(Range):
    """Only used when Check Budget is above 0. Total expedition checks for the seed. Per Nightlord scope splits it
    evenly: 40 checks over 8 goal expeditions is 5 each, with at most 20 per expedition. Shared scope puts the whole total
    in one pool that any eligible expedition draws from."""
    display_name = "Budget Nightlord Checks"
    range_start = 0
    range_end = 200
    default = 40


class BudgetNonGoalNightlordChecks(Range):
    """Only used when Check Budget is above 0. Expedition checks for each Nightlord your goal doesn't need.
    0 means none. Like any expedition check, they can hold anything."""
    display_name = "Budget Non-Goal Nightlord Checks"
    range_start = 0
    range_end = 20
    default = 0


class BudgetIncludeRemembrances(Toggle):
    """Only used when Check Budget is above 0. On: Remembrance steps count toward the budget and can be
    trimmed. Off: they're all kept and don't count toward it."""
    display_name = "Budget Include Remembrances"


class SovereignSigilItems(Range):
    """How many "Sovereign Sigil" items are in the pool. 0 means none. Sigils pay for conjuring a Shifting Earth at
    the Collector Signboard: 1 each, 2 for the Great Hollow. With Shifting Earth Sigils at its default, the signboard is
    also open on your AP save."""
    display_name = "Sovereign Sigil Items"
    range_start = 0
    range_end = 50
    default = 0


class ShiftingEarthSigils(Range):
    """Sovereign Sigils you get with each "Shifting Earth: <name>" item. 0 means none. Conjuring costs 1 Sigil, 2
    for the Great Hollow, so at the default of 1 the Great Hollow still needs one more. Above 0, the signboard is open on
    your AP save."""
    display_name = "Shifting Earth Sigils"
    range_start = 0
    range_end = 5
    default = 1


class SovereignSigilsPerItem(Range):
    """How many Sigils each Sovereign Sigil item gives. Items give at most Sovereign Sigil Items times this."""
    display_name = "Sovereign Sigils Per Item"
    range_start = 1
    range_end = 10
    default = 1


class MerchantChecks(_Named, Choice):
    """The first purchase of each qualifying item at a merchant is a check.
    Off: no purchase checks.
    Castle and Spirit Shelter merchants: those two only.
    All merchants: also field merchants on maps where they appear. Field merchant checks only hold filler.
    Stock can vary between runs."""
    display_name = "Merchant Checks"
    choice_names = {"off": "Off", "castle_and_shelter": "Castle and Spirit Shelter merchants", "all": "All merchants"}
    option_off = 0
    option_castle_and_shelter = 1
    option_all = 2
    default = 0


class MerchantListingMode(_Named, Choice):
    """Expedition merchants use fixed AP listings: each merchant has their own permanent AP items. The Small Jar
    Bazaar is set separately."""
    display_name = "Expedition Merchant Listings"
    choice_names = {'fixed': 'Fixed listings'}
    option_fixed = 0
    default = 0


class MerchantPoolSize(Range):
    """Not used yet. For shared rotating merchant listings, which this version doesn't offer."""
    display_name = "Shared Merchant Checks"
    range_start = 0
    range_end = 10
    default = 10


class MerchantOffers(_Named, Choice):
    """Not used yet. For shared rotating merchant listings, which this version doesn't offer."""
    display_name = "Shared Offers per Merchant"
    choice_names = {'one': '1', 'two': '2', 'three': '3', 'two_or_three': '2 or 3'}
    option_one = 1
    option_two = 2
    option_three = 3
    option_two_or_three = 4
    default = 4


class MerchantApItems(Range):
    """How many Archipelago items the Castle Merchant and the Spirit Shelter Merchant each sell. Each listing shows the
    item and who it's for, for example "Master Ball for Bob". Buying one is the check. The client borrows hidden shop rows
    while the game runs; no game files are changed."""
    display_name = "Merchant AP Items"
    range_start = 0
    range_end = 3
    default = 2


class MerchantApPrice(Range):
    """Rune price of each Archipelago item at the Castle and Spirit Shelter merchants."""
    display_name = "Merchant AP Item Price"
    range_start = 0
    range_end = 50000
    default = 3000


class WanderingMerchantApItems(Range):
    """How many Archipelago items the Wandering Merchant sells. He's the field merchant who only appears on
    some maps (map icon: huts on a raft). Works like Merchant AP Items. He isn't on every map, so these never hold
    progression."""
    display_name = "Wandering Merchant AP Items"
    range_start = 0
    range_end = 3
    default = 2


class WanderingMerchantApPrice(Range):
    """Rune price of each Archipelago item at the Wandering Merchant."""
    display_name = "Wandering Merchant AP Item Price"
    range_start = 0
    range_end = 50000
    default = 3000


class BazaarApItems(Range):
    """How many Archipelago items the Small Jar Bazaar in the Roundtable Hold sells for Murk. Works like Merchant AP
    Items. The Bazaar is always reachable, so these can hold progression. Buying them needs the in-game Archipelago menu:
    run /buildmods once with the game closed. That needs esdtool, which isn't included (see "Optional helpers" in
    PLAY.md). Leave this at 0 if you won't set that up."""
    display_name = "Small Jar Bazaar AP Items (experimental)"
    range_start = 0
    range_end = 3
    default = 0


class BazaarApPrice(Range):
    """Murk price of each Archipelago item at the Small Jar Bazaar. Hero Rebuild Tokens sold there cost the same."""
    display_name = "Small Jar Bazaar AP Item Price"
    range_start = 0
    range_end = 20000
    default = 1000


class BazaarStockListings(Range):
    """Only used with Small Jar Bazaar AP Items above 0. How many of those listings start hidden (up to that number).
    Each "Small Jar Bazaar Stock" item you receive opens the next hidden listing, which then sells like any other Bazaar AP
    item. Extra Stock items do nothing. 0 means every listing is for sale from the start."""
    display_name = "Small Jar Bazaar Hidden Listings (experimental)"
    range_start = 0
    range_end = 3
    default = 0


class ChurchFlaskReward(_Named, Choice):
    """Only used with Church Checks on. What a church gives when its flask charge holds a check.
    AP item and flask charge: you get both.
    AP item only: the client takes the flask charge back.
    Mixed (per church): the seed picks which churches are replaced (Church Replaced Percent). The map and mini-map show
    which ones, so you can plan a route.
    Churches without a check (see Church Check Percent) always give a normal flask."""
    display_name = "Church Flask Reward"
    choice_names = {"keep": "AP item and flask charge", "replace": "AP item only", "mixed": "Mixed (per church)"}
    option_keep = 0
    option_replace = 1
    option_mixed = 2
    default = 0


class ChurchCheckPercent(Range):
    """Only used with Church Checks on. Share of church sites that hold a check, picked per seed. Below 100, the
    picked churches are protected from Check Budget trimming. With DLC map content and a route there, the Great Hollow adds
    two fixed churches and four possible sites, two of which have a church in each layout. Sites without a check give a
    normal flask."""
    display_name = "Church Check Percent"
    range_start = 0
    range_end = 100
    default = 100


class ChurchReplacedPercent(Range):
    """Only used with Church Flask Reward set to Mixed. Share of church checks where the AP item replaces the
    flask."""
    display_name = "Church Replaced Percent"
    range_start = 0
    range_end = 100
    default = 50


class ReplacedChurchStaysEmpty(Toggle):
    """A replaced church keeps giving no flask after you've earned its check, on every later expedition. Off:
    once the check is earned, it gives a normal flask again."""
    display_name = "Replaced Church Stays Empty"


class OrbApItems(Range):
    """How many Archipelago cards there are across the seed. An eligible field boss Dormant Power orb can offer an AP card
    in place of one normal choice. The card shows the item and who it's for. Take it to send the check, or take a normal
    reward and the card waits for a later orb. Once every card is claimed, orbs go back to normal."""
    display_name = "Dormant Power AP Cards"
    range_start = 0
    range_end = 10
    default = 10


class OrbApOfferChance(Range):
    """Only used with Dormant Power AP Cards above 0. Chance that an eligible orb offers the next unclaimed card. Each
    orb rolls separately."""
    display_name = "Dormant Power AP Card Offer Chance"
    range_start = 1
    range_end = 100
    default = 33


class OrbApScaleMerchant(Toggle):
    """Only used with Dormant Power AP Cards above 0. The Scale-Bearing Merchant's talisman orb, which Libra's Curse
    of the Demon invasion also drops, offers the current AP card in place of its second talisman. Not tested in game yet."""
    display_name = "AP Cards in the Scale-Bearing Merchant's Orb (experimental)"


class OrbApProgression(DefaultOnToggle):
    """Only used with Dormant Power AP Cards above 0. Lets AP cards hold progression items. Every expedition has field
    bosses, so the cards are always reachable. Off: filler and useful items only."""
    display_name = "AP Cards Can Hold Progression"


class ScarabCheck(Toggle):
    """Picking up your first scarab talisman sends one filler check for the seed. You still get the talisman. Scarabs
    appear on every expedition."""
    display_name = "Scarab Talisman Check"


class ScarabPickups(Range):
    """How many scarab talisman pickups in a row send checks. The first one is the same check as Scarab Talisman Check.
    You keep each talisman."""
    display_name = "Scarab Talisman Pickups"
    range_start = 0
    range_end = 3
    default = 0


class ExpeditionChestPickups(Range):
    """How many pickups in a row from eligible small expedition chests send checks. Wait for the next pickup to
    arm before opening another chest of the same kind."""
    display_name = "Small Expedition Chest Pickups"
    range_start = 0
    range_end = 3
    default = 0


class BuriedTreasurePickups(Range):
    """How many buried treasure weapon pickups in a row send checks. Opening the lid can also count toward a
    Buried Treasure Chests Opened milestone."""
    display_name = "Buried Treasure Pickups"
    range_start = 0
    range_end = 3
    default = 0


class ShopHints(DefaultOnToggle):
    """Opening the Archipelago Shop page at the Small Jar Bazaar (the in-game menu built with /buildmods) hints the AP items
    for sale there, so their owners can see where their items are. Off: shops don't hint."""
    display_name = "Shop Hints"


class MurkCacheAmount(Range):
    """How much Murk each "Murk Cache" filler item gives. 0 makes them give nothing."""
    display_name = "Murk Cache Amount"
    range_start = 0
    range_end = 100000
    default = 3000


class ExpeditionCheckScope(_Named, Choice):
    """Per Nightlord: each expedition has its own checks.
    Shared by all expeditions: one pool that any expedition draws from. Without a Check Budget it holds the same total
    (Expedition Checks for each included Nightlord). With a budget, Budget Nightlord Checks sets its size.
    Whether layouts repeat is a separate setting: Pinned Map Layouts."""
    display_name = "Expedition Check Scope"
    choice_names = {"per_nightlord": "Per Nightlord", "global": "Shared by all expeditions"}
    option_per_nightlord = 0
    option_global = 1
    default = 0


# ---------------------------------------------------------------- difficulty / routing layer (0.0.74)
class ExpeditionCheckDifficulty(_Named, Choice):
    """Only used when the seed has expedition checks. Which spots a run's expedition checks go on.
    Any spot: random eligible spots.
    Prefer hard bosses: formidable (red-outlined) field bosses and castle bosses first, then the rest.
    Hard bosses only: only formidable and castle bosses. A map has about 5 formidable spots plus the castle rooftop, so
    fewer checks may fit in one run; the rest wait for the next.
    Boss tiers come from the game's map data. A boss spot with no known tier counts as ordinary."""
    display_name = "Expedition Check Difficulty"
    choice_names = {"any": "Any spot", "prefer_hard": "Prefer hard bosses", "hard_only": "Hard bosses only"}
    option_any = 0
    option_prefer_hard = 1
    option_hard_only = 2
    default = 0


class ProgressionOnHardBosses(Toggle):
    """Expedition checks holding a progression item, for anyone in the multiworld, go on formidable or castle
    bosses whenever the map has one free. Works with any Expedition Check Difficulty: important items behind the red
    bosses, filler anywhere."""
    display_name = "Progression On Hard Bosses"


class BasementCountsAsHard(DefaultOnToggle):
    """Castle basement bosses count as hard for Expedition Check Difficulty and Progression On Hard Bosses. Off:
    only formidable bosses and the castle rooftop count."""
    display_name = "Castle Basement Counts As Hard"


class FormidableReveal(_Named, Choice):
    """How the map page and mini-map show formidable (red) field bosses.
    When the game reveals them: on Day 1 a check on a formidable boss only says "a formidable boss", with no position.
    When the game reveals the red bosses at the start of Day 2, their spots get a red rim and the check is pinned.
    From the start: red rims and pinned checks as soon as the layout is known.
    Never marked: formidable bosses look like any other field boss.
    The castle rooftop boss is always shown."""
    display_name = "Formidable Boss Reveal"
    choice_names = {
        "game_reveal": "When the game reveals them",
        "marked_from_start": "From the start",
        "unmarked": "Never marked",
    }
    option_game_reveal = 0
    option_marked_from_start = 1
    option_unmarked = 2
    default = 0


class CastleBasementChecks(Range):
    """A check each time your total castle basement boss kills reach 1, 2, 3 and so on, up to this number.
    Noklateo and the Great Hollow have no castle. These can hold progression."""
    display_name = "Castle Basement Boss Checks"
    range_start = 0
    range_end = 15
    default = 0


class CastleRooftopChecks(Range):
    """A check each time your total castle rooftop boss kills reach 1, 2, 3 and so on, up to this number. The
    client has to identify the layout to credit the rooftop. Noklateo and the Great Hollow have no castle. These can hold
    progression."""
    display_name = "Castle Rooftop Boss Checks"
    range_start = 0
    range_end = 15
    default = 0


SET_PIECES = ("Crater Legendary Anvil", "Crater Magma Wyrm", "Mountaintop Frost Ward", "Mountaintop Ice Dragon",
              "Noklateo Revive", "Noklateo Astel", "Rotted Woods Favor", "Rotted Woods Ancestral Followers",
              "Great Hollow Crystal Favor", "Great Hollow Resonating Crystal", "Great Hollow Great Crystal Shattered")


class SetPieceChecks(OptionSet):
    """Which Shifting Earth bosses and rewards send a check, for example defeating Noklateo Astel, taking the revive
    favor from the chest behind him, or using the Crater legendary anvil. The boss and its reward are separate choices.
    With DLC map content you can also pick the first Resonating Crystal you activate in the Great Hollow, the great
    crystal shattering, and taking its favor. Empty adds no checks. In the Options Creator, type at least three letters
    (Nok, Cra), pick a suggestion and press +. Shifting Earth Objective Rewards decides what happens to the normal reward."""
    display_name = "Shifting Earth Objective Checks"
    valid_keys = SET_PIECES
    default = frozenset()


class SetPieceRoles(_Named, Choice):
    """Only used with Shifting Earth Objective Checks. What happens when you collect a selected reward.
    Check and native reward: you get the check and the normal reward.
    Check only (replaced): just the check. A replaced Mountaintop, Rotted Woods or Great Hollow favor puts its unlock in the
    pool. A replaced Crater anvil works as an ordinary smithing table after its check. A replaced Noklateo chest gives no
    revive.
    Mixed (per objective): each reward rolls Shifting Earth Reward Replacement Percent.
    Guardian fights keep their normal rewards. Replacing anything needs /buildmods before /launch, and a replaced Crater
    anvil also needs esdtool (see "Optional helpers" in PLAY.md). Replacement is experimental."""
    display_name = "Shifting Earth Objective Rewards"
    choice_names = {
        "check_and_power": "Check and native reward",
        "replaced": "Check only (replaced)",
        "mixed": "Mixed (per objective)",
    }
    option_check_and_power = 0
    option_replaced = 1
    option_mixed = 2
    default = 0


class RestoreClearedRewards(Toggle):
    """On later expeditions, brings back the normal Crater anvil, Noklateo chest favor and night boss flask reward
    once AP has confirmed their replacement check and you've gone back to the Hold. A restored Noklateo favor lasts for
    that expedition until used. Churches have their own setting, Replaced Church Stays Empty. Needs the per-seed
    /buildmods package. Experimental."""
    display_name = "Restore Cleared Expedition Rewards (experimental)"


class NightBossFlaskRole(_Named, Choice):
    """In the game, the Night 1 boss refills your flasks and the Night 2 boss refills them and adds flask capacity.
    Normal (no checks): unchanged.
    Check and native reward: a one-time check for each night, rewards unchanged.
    Check, no Night 2 capacity: the same checks. Refills stay, but Night 2 no longer adds capacity.
    Mixed (per night): each night rolls separately.
    Replacing needs /buildmods before /launch. Experimental."""
    display_name = "Night Boss Flask Role (experimental)"
    choice_names = {
        "normal": "Normal (no checks)",
        "check_and_flask": "Check and native reward",
        "replaced": "Check, no Night 2 capacity",
        "mixed": "Mixed (per night)",
    }
    option_normal = 0
    option_check_and_flask = 1
    option_replaced = 2
    option_mixed = 3
    default = 0


class SetPieceReplacedPercent(Range):
    """Only used with Shifting Earth Objective Rewards set to Mixed. Chance that each selected reward gives only
    its check."""
    display_name = "Shifting Earth Reward Replacement Percent"
    range_start = 0
    range_end = 100
    default = 50


class SetPieceProgression(Toggle):
    """Lets required items go on selected Shifting Earth objectives. Needs Shifting Earth Sigils above 0, so you can
    conjure the terrain at the Collector Signboard. With no objectives selected, or no way to conjure them, this does
    nothing."""
    display_name = "Allow Required Items at Shifting Earth Objectives"


EVENT_NAMES = ("Double Night Boss", "Meteor Strike", "Wandering Mausoleum", "Weakened Prison", "Night Horde",
               "Difficult Sorcerer's Rise", "Flame of Frenzy", "Fell Omen Invasion", "Plague of Locusts",
               "Giant Bubbles", "Curse of the Demon", "Fire Wolves (Sundered Tricephalos)")


class EventCheckList(OptionSet):
    """Only used with Event Checks on. Which random map events count as checks. All of them by default; drop the ones
    you don't want to do."""
    display_name = "Event Check List"
    valid_keys = EVENT_NAMES
    default = frozenset(EVENT_NAMES)


class LibraChecks(_Named, Choice):
    """Only used with Event Checks on. How Curse of the Demon (Libra's invasion) counts.
    Defeat or pay off (one check): either one completes it.
    Defeat only: only beating Libra counts.
    Defeat and pay off (two checks): one for each, so you need two encounters."""
    display_name = "Libra Event Checks"
    choice_names = {
        "either": "Defeat or pay off (one check)",
        "defeat_only": "Defeat only",
        "separate": "Defeat and pay off (two checks)",
    }
    option_either = 0
    option_defeat_only = 1
    option_separate = 2
    default = 0


class CondemnedCountChecks(Range):
    """Night's Condemned (red invaders) defeated across all expeditions. With Second Tier Milestones on, you get
    checks at this number and at twice this number (2 and 4 by default). With it off, every defeat up to this number is a
    check. 0 turns this off. These are random encounters, so they only hold filler."""
    display_name = "Night's Condemned Count Checks"
    range_start = 0
    range_end = 20
    default = 2


class HeroBuilder(Toggle):
    """Mix parts from other Nightfarers into your character in the Roundtable Hold. Your hero is your Starting Nightfarer.
    Every slot starts on your Nightfarer's own passive, skill, ultimate and loadout, and an Empty slot means the same.
    Hero Builder never turns an ability off; only Ability Locks and the Skill and Ultimate Unlocks options do that. Hero
    Builder Donor Access decides how you earn other Nightfarers' parts. Scholar and Undertaker need both DLC options. On
    the Windows player client, apply a build in the Hold, then relaunch the game to load it."""
    display_name = "Hero Builder (experimental)"


class HeroBuilderAccess(_Named, Choice):
    """Only used with Hero Builder on. How you earn other Nightfarers' parts.
    Independent component unlocks: each part is its own unlock, separate from its Nightfarer. This was the default
    in earlier versions; set it to keep an older YAML's behaviour.
    Individual parts: you need the Nightfarer playable and each part's unlock.
    With the Nightfarer: unlocking a Nightfarer gives you all their parts. The default.
    All unlocked: every eligible part is available from the start.
    Ability locks still apply. The Nightfarer you borrow movement from has to be playable in your seed."""
    display_name = "Hero Builder Donor Access"
    choice_names = {'legacy': 'Independent component unlocks', 'individual_parts': 'Individual parts', 'nightfarer_unlocks': 'With the Nightfarer', 'all_unlocked': 'All unlocked'}
    option_legacy = 0
    option_individual_parts = 1
    option_nightfarer_unlocks = 2
    option_all_unlocked = 3
    default = 2


class AllowLockedHeroAbilities(Toggle):
    """Only used with Hero Builder on. Lets you borrow a named skill, art or passive as soon as you have its
    item, even if its Nightfarer isn't playable yet. Shared ability items still need a playable donor. Other categories
    keep their usual rules."""
    display_name = "Borrow Named Abilities Before Nightfarer Unlock"


class HeroBuilderParts(OptionSet):
    """Only used with Hero Builder on. Which parts Hero Builder controls. Parts you leave out work as normal, including
    any ability locks. An empty loadout slot uses your normal starting gear. Appearance, movement (including dodge) and
    stat growth can be added too; leaving those slots empty keeps your own body, movement and stats. Pick at least one."""
    display_name = "Hero Builder Categories"
    default = frozenset(("passive", "skill", "ultimate", "loadout"))
    valid_keys = set(default) | {"appearance", "movement", "stats"}


class LevelUnlocks(Toggle):
    """Pain: you can only level up at a Site of Grace as far as your Progressive Level Unlock items allow. Every run
    starts at level 1, and each unlock raises your highest buyable level by one, from 2 to 15. The Level Up menu stops at
    your cap. Runes you can't spend still work in shops. Optional: after /buildmods (needs esdtool), the grace says
    "Already at highest level" at the cap."""
    display_name = "Pain: Level Unlocks"



class CoopMode(Choice):
    """Shared slot: a party plays one slot together. Everyone connects their own Nightreign Client to this slot. Checks are
    shared, kills are pooled and everyone gets every reward in their own game. Every PC needs the same co-op package plus
    Seamless Co-op, which each player downloads from Nexus Mods into %LOCALAPPDATA%/NightreignAP-coop/seamless/SeamlessCoop
    (see the setup guide). Death Link must be off."""
    display_name = "Co-op Mode"
    option_off = 0
    option_shared_slot = 1
    default = 0


class CoopMaxPlayers(Range):
    """Only used with Co-op Mode on. How many people can play the slot at once. Anyone else who connects waits with a
    "party full" message until a seat opens. Swapping players is fine; it counts who's online now."""
    display_name = "Co-op Max Players"
    range_start = 1
    range_end = 6
    default = 3


class CoopKillsRule(Choice):
    """Only used with Co-op Mode on. How the party's Enemies Felled count is combined.
    Max: take the highest. With Seamless Co-op each game counts the whole party's kills, so this is the default.
    Sum: add everyone's counts. Only right if each game counted just its own player."""
    display_name = "Co-op Kills Rule"
    option_sum = 0
    option_max = 1
    default = 1


class CoopSplitChoices(Choice):
    """Only used with Co-op Mode on. Splits AP shop listings (merchants and the Bazaar) and orb AP cards between
    players, so nobody is offered the same one.
    By online: split among whoever is online right now. Alone you see everything; with two online, half each.
    By seat: a fixed share per seat for the whole seed (seats 1 up to Co-op Max Players). An empty seat's share waits
    until someone takes that seat (/coop seat N).
    Off: everyone sees everything, and the first buyer wins."""
    display_name = "Co-op Split Choices"
    option_off = 0
    option_by_online = 1
    option_by_seat = 2
    default = 1


class PartyProfiles(OptionDict):
    """YAML only, co-op only. Per-seat difficulty. Keys: default, seat1 to seat6, or a lowercase profile name a player
    picks in their client. The only setting so far is level_unlocks (true or false), which applies Pain: Level Unlocks to
    that seat only. Each player can still change their own seat in the Nightreign Client. Example: {"default":
    {"level_unlocks": false}, "seat1": {"level_unlocks": true}}"""
    display_name = "Co-op Party Profiles"
    default = {}


class LevelUnlockMercy(Range):
    """Only used with Pain: Level Unlocks. How many Progressive Level Unlocks you're guaranteed early. 5 means you can
    reach level 6 on your first expedition."""
    display_name = "Pain: Level Unlock Mercy"
    range_start = 0
    range_end = 14
    default = 5


class LevelUnlockMercyPlacement(_Named, Choice):
    """Only used with Pain: Level Unlocks.
    In your first checks: the mercy unlocks go in your own checks on the starting expedition.
    Start with them: you have them from the beginning."""
    display_name = "Pain: Mercy Placement"
    choice_names = {"early": "In your first checks", "start": "Start with them"}
    option_early = 0
    option_start = 1
    default = 0


class LevelChecks(Toggle):
    """A check for each new highest level you reach: "Highest Level Reached: 2" through 15. With Pain: Level Unlocks,
    reaching level N needs N-1 unlocks."""
    display_name = "Level Checks"


class EnemiesFelledChecks(Range):
    """Milestone checks for total enemies felled across all expeditions, using the game's results-screen counter.
    Milestone 1 needs Enemies Felled Step kills, milestone 2 twice that, and so on. 0 turns them off."""
    display_name = "Enemies Felled Milestones"
    range_start = 0
    range_end = 50
    default = 0


class EnemiesFelledStep(Range):
    """Only used with Enemies Felled Milestones above 0. Kills per milestone. A full expedition is probably a few
    hundred kills; this hasn't been measured yet."""
    display_name = "Enemies Felled Step"
    range_start = 10
    range_end = 1000
    default = 100


class DeepOfNight(_Named, Choice):
    """Which kinds of runs the campaign uses.
    Expeditions only: normal expeditions. Deep of Night adds no checks; its unlock item is still in the pool.
    Expeditions and Deep of Night: normal expeditions, and Deep of Night runs give their own checks once you receive the
    Deep of Night item.
    Deep of Night only: every run is a Deep of Night run and normal expeditions stay locked. Uses Deep of Night Goal
    instead of Goal."""
    display_name = "Campaign Mode"
    choice_names = {'off': 'Expeditions only', 'mixed': 'Expeditions and Deep of Night', 'only': 'Deep of Night only (experimental)'}
    option_off = 0
    option_mixed = 1
    option_only = 2
    default = 0


class DeepOfNightDepthModel(_Named, Choice):
    """Only used when the campaign includes Deep of Night. How the depth (1 to 5) of your Deep of Night runs is
    set. The companion sets it before each run.
    Progressive Depth items: start at Starting Depth. Each Progressive Depth item raises it by one, up to Deepest Depth.
    AP rating: a rating like the game's, kept by the companion. +200 per win; a loss costs what Deep of Night Loss Penalty
    says. Depths 2 to 5 start at 1000, 2000, 4000 and 6000. Capped at Deepest Depth.
    Fixed depth: always the Starting Depth."""
    display_name = "How Depth Changes"
    choice_names = {"progressive_items": "Progressive Depth items", "ap_rating": "AP rating", "fixed": "Fixed depth"}
    option_progressive_items = 0
    option_ap_rating = 1
    option_fixed = 2
    default = 0


class DeepOfNightStartDepth(Range):
    """Only used when the campaign includes Deep of Night. The depth of your first Deep of Night run. Random picks
    one when the seed is generated. Never deeper than Deepest Depth."""
    display_name = "Starting Depth"
    range_start = 1
    range_end = 5
    default = 1


class DeepOfNightDepthLimit(Range):
    """Only used when the campaign includes Deep of Night. The deepest depth this seed puts you in. Logic never needs
    a deeper run. With Deep of Night Goal set to Win at a depth, it's raised to the Target Depth if lower (except with
    Fixed depth)."""
    display_name = "Deepest Depth"
    range_start = 1
    range_end = 5
    default = 3


class DeepOfNightDepthFloor(DefaultOnToggle):
    """Only used with How Depth Changes set to AP rating. As in the game, once you reach Depth 2 you can't drop
    below it."""
    display_name = "Depth 2 Floor"


class DeepOfNightCheckTypes(OptionSet):
    """Only used when the campaign includes Deep of Night. Which Deep of Night checks exist.
    depth_wins: "Deep of Night Depth Won: N" for each depth from Starting Depth to Deepest Depth. A win at a deeper depth
    also counts for the shallower ones.
    reach_depth: "Deep of Night Depth Reached: N". Only with AP rating; with Progressive Depth items, reaching a depth is
    an item instead.
    wins: "Deep of Night Wins: N", up to Deep of Night Win Rewards."""
    display_name = "Deep of Night Rewards"
    valid_keys = {"depth_wins", "reach_depth", "wins"}
    default = frozenset({"depth_wins", "wins"})


class DeepOfNightWinChecks(Range):
    """Only used with wins in Deep of Night Rewards. How many "Deep of Night Wins: N" checks there are. These are
    rewards only; Deep of Night Wins Needed is the victory setting."""
    display_name = "Deep of Night Win Rewards"
    range_start = 0
    range_end = 20
    default = 3


class DeepOfNightLossPenalty(_Named, Choice):
    """Only used with How Depth Changes set to AP rating. Rating lost when you lose a run.
    Vanilla: nothing at Depth 1, then 200, 400, 600 and 800 at Depths 2 to 5 for a Day 1 loss, 100 less on Day 2 and 200
    less on Day 3.
    Half: half that.
    None: losses cost nothing."""
    display_name = "Deep of Night Loss Penalty"
    choice_names = {"vanilla": "Vanilla", "gentle": "Half", "none": "None"}
    option_vanilla = 0
    option_gentle = 1
    option_none = 2
    default = 0


class DeepOfNightGoal(_Named, Choice):
    """Only used when Campaign Mode is Deep of Night only, where it replaces Goal. Deep of Night picks the Nightlord at
    random, so you can't aim for a particular one. Only Number of wins has been tested in game so far.
    Number of wins: win Deep of Night Wins Needed runs.
    Win at a depth: win one run at Deep of Night Target Depth or deeper.
    Complete the Nightlord checklist: beat every Nightlord on the Deep of Night Nightlord Checklist (turns the checklist on
    if it's off). Bosses are random and repeat, so the last few entries can take many runs."""
    display_name = "Deep of Night Goal (experimental)"
    choice_names = {
        "wins": "Number of wins",
        "depth": "Win at a depth",
        "nightlords": "Complete the Nightlord checklist",
    }
    option_wins = 0
    option_depth = 1
    option_nightlords = 2
    default = 0


class DeepOfNightGoalWins(Range):
    """Only used when Deep of Night Goal is Number of wins. How many Deep of Night wins finish the seed."""
    display_name = "Deep of Night Wins Needed"
    range_start = 1
    range_end = 30
    default = 5


class DeepOfNightGoalDepth(Range):
    """Only used when Deep of Night Goal is Win at a depth. Win one run at this depth or deeper. With Progressive
    Depth items or AP rating, Deepest Depth is raised to this if it's lower. With Fixed depth every run is your
    Starting Depth, so a deeper target stops generation with a message saying what to change."""
    display_name = "Deep of Night Target Depth"
    range_start = 1
    range_end = 5
    default = 3


class DeepOfNightChecklist(_Named, Choice):
    """Only used when Campaign Mode is Deep of Night only. Adds a "Deep of Night: Defeat <Nightlord>" check for each
    Nightlord Deep of Night can roll: the seven base Nightlords, plus Harmonia and Straghess with Forsaken Hollows DLC.
    Nightlords and Everdark Sovereigns also adds one for each Everdark Sovereign. Any run can roll any entry, so every
    entry can hold progression. Not tested in game yet."""
    display_name = "Deep of Night Nightlord Checklist (experimental)"
    choice_names = {
        "off": "Off",
        "nightlords": "Nightlords",
        "nightlords_and_everdark": "Nightlords and Everdark Sovereigns",
    }
    option_off = 0
    option_nightlords = 1
    option_nightlords_and_everdark = 2
    default = 0


@dataclass
class NightreignOptions(PerGameCommonOptions):
    forsaken_hollows: ForsakenHollows
    dlc_nightlords: DLCNightlords
    dlc_nightfarers: DLCNightfarers
    dlc_map_content: DLCMapContent
    deep_of_night: DeepOfNight
    goal: Goal
    goal_boss_count: GoalBossCount
    deep_of_night_goal: DeepOfNightGoal
    deep_of_night_goal_wins: DeepOfNightGoalWins
    deep_of_night_goal_depth: DeepOfNightGoalDepth
    deep_of_night_checklist: DeepOfNightChecklist
    check_budget: CheckBudget
    budget_nightlord_checks: BudgetNightlordChecks
    budget_non_goal_nightlord_checks: BudgetNonGoalNightlordChecks
    budget_include_remembrances: BudgetIncludeRemembrances
    expedition_checks: ExpeditionChecks
    expedition_checks_per_run: ExpeditionChecksPerRun
    expedition_permits_first: ExpeditionPermitsFirst
    expedition_check_scope: ExpeditionCheckScope
    expedition_check_spots: ExpeditionCheckSpots
    nightfarers_per_nightlord: NightfarersPerNightlord
    starting_nightfarer: StartingNightfarer
    nightfarer_items: NightfarerItems
    starting_expedition: StartingExpedition
    everdark_unlocks: EverdarkUnlocks
    starting_weapon: StartingWeapon
    skip_tutorial: SkipTutorial
    armory: Armory
    armory_bundles: ArmoryBundles
    armory_check_expansion: ArmoryCheckExpansion
    relic_mode: RelicMode
    hero_builder: HeroBuilder
    everdark_checks: EverdarkChecks
    remembrance_checks: RemembranceChecks
    remembrance_fight_checks: RemembranceFightChecks
    field_boss_checks: FieldBossChecks
    night_boss_checks: NightBossChecks
    evergaol_boss_checks: EvergaolBossChecks
    event_checks: EventChecks
    church_checks: ChurchChecks
    set_piece_checks: SetPieceChecks
    scarab_check: ScarabCheck
    level_checks: LevelChecks
    map_info_level: MapInfoLevel
    pinned_layouts: PinnedLayouts
    expedition_check_difficulty: ExpeditionCheckDifficulty
    progression_on_hard_bosses: ProgressionOnHardBosses
    basement_counts_as_hard: BasementCountsAsHard
    formidable_reveal: FormidableReveal
    castle_basement_checks: CastleBasementChecks
    castle_rooftop_checks: CastleRooftopChecks
    level_unlocks: LevelUnlocks
    level_unlock_mercy: LevelUnlockMercy
    level_unlock_mercy_placement: LevelUnlockMercyPlacement
    ability_locks: AbilityLocks
    skill_unlocks: SkillUnlocks
    ultimate_unlocks: UltimateUnlocks
    passive_unlocks: PassiveUnlocks
    skill_lock_exempt: SkillLockExempt
    remembrance_unlocks: RemembranceUnlocks
    remembrance_chapter_items: RemembranceChapterItems
    chalice_unlocks: ChaliceUnlocks
    garb_unlocks: GarbUnlocks
    second_tier_milestones: SecondTierMilestones
    night_bosses_count_as_field: NightBossesCountAsField
    field_boss_count_checks: FieldBossCountChecks
    night_boss_count_checks: NightBossCountChecks
    evergaol_count_checks: EvergaolCountChecks
    flask_count_checks: FlaskCountChecks
    rise_count_checks: RiseCountChecks
    condemned_count_checks: CondemnedCountChecks
    enemies_felled_checks: EnemiesFelledChecks
    enemies_felled_step: EnemiesFelledStep
    scarab_pickups: ScarabPickups
    expedition_chest_pickups: ExpeditionChestPickups
    buried_treasure_pickups: BuriedTreasurePickups
    merchant_checks: MerchantChecks
    merchant_ap_items: MerchantApItems
    merchant_ap_price: MerchantApPrice
    wandering_merchant_ap_items: WanderingMerchantApItems
    wandering_merchant_ap_price: WanderingMerchantApPrice
    bazaar_ap_items: BazaarApItems
    bazaar_ap_price: BazaarApPrice
    bazaar_stock_listings: BazaarStockListings
    shop_hints: ShopHints
    orb_ap_items: OrbApItems
    orb_ap_offer_chance: OrbApOfferChance
    orb_ap_progression: OrbApProgression
    orb_ap_scale_merchant: OrbApScaleMerchant
    murk_cache_amount: MurkCacheAmount
    merchant_listing_mode: MerchantListingMode
    merchant_pool_size: MerchantPoolSize
    merchant_offers: MerchantOffers
    church_flask_reward: ChurchFlaskReward
    church_check_percent: ChurchCheckPercent
    church_replaced_percent: ChurchReplacedPercent
    replaced_church_stays_empty: ReplacedChurchStaysEmpty
    set_piece_roles: SetPieceRoles
    set_piece_replaced_percent: SetPieceReplacedPercent
    set_piece_progression: SetPieceProgression
    shifting_earth_sigils: ShiftingEarthSigils
    sovereign_sigil_items: SovereignSigilItems
    sovereign_sigils_per_item: SovereignSigilsPerItem
    night_boss_flask_role: NightBossFlaskRole
    restore_cleared_rewards: RestoreClearedRewards
    event_check_list: EventCheckList
    libra_checks: LibraChecks
    armory_pool_mode: ArmoryPoolMode
    armory_murk_percent: ArmoryMurkPercent
    armory_starting_unlocks: ArmoryStartingUnlocks
    armory_main_hand: ArmoryMainHand
    armory_loadout_reset: ArmoryLoadoutReset
    armory_equip_murk: ArmoryEquipMurk
    armory_equip_price_percent: ArmoryEquipPricePercent
    armory_kinds: ArmoryKinds
    armory_families: ArmoryFamilies
    armory_groups: ArmoryGroups
    armory_rarities: ArmoryRarities
    armory_weapon_rarity: ArmoryWeaponRarity
    armory_weapons: ArmoryWeapons
    armory_items: ArmoryItems
    armory_talismans: ArmoryTalismans
    armory_slot_mode: ArmorySlotMode
    armory_starting_slots: ArmoryStartingSlots
    armory_slot_items: ArmorySlotItems
    armory_weapon_slots: ArmoryWeaponSlots
    armory_talisman_slots: ArmoryTalismanSlots
    armory_item_slots: ArmoryItemSlots
    relic_builds: RelicBuilds
    relic_build_murk_cost: RelicBuildMurkCost
    relic_build_purchase_limit: RelicBuildPurchaseLimit
    relic_starting_groups: RelicStartingGroups
    starting_art_unlocks: StartingArtUnlocks
    deep_of_night_depth_model: DeepOfNightDepthModel
    deep_of_night_start_depth: DeepOfNightStartDepth
    deep_of_night_depth_limit: DeepOfNightDepthLimit
    deep_of_night_depth_floor: DeepOfNightDepthFloor
    deep_of_night_loss_penalty: DeepOfNightLossPenalty
    deep_of_night_check_types: DeepOfNightCheckTypes
    deep_of_night_win_checks: DeepOfNightWinChecks
    hero_builder_access: HeroBuilderAccess
    allow_locked_hero_abilities: AllowLockedHeroAbilities
    hero_builder_parts: HeroBuilderParts
    hero_rebuild_cost: HeroRebuildCost
    hero_rebuild_token_source: HeroRebuildTokenSource
    hero_rebuild_token_count: HeroRebuildTokenCount
    hero_rebuild_bazaar_stock: HeroRebuildBazaarStock
    death_link: DeathLink
    coop_mode: CoopMode
    coop_max_players: CoopMaxPlayers
    coop_kills_rule: CoopKillsRule
    coop_split_choices: CoopSplitChoices
    milestone_thresholds: MilestoneThresholds
    armory_category_rarities: ArmoryCategoryRarities
    armory_equip_prices: ArmoryEquipPrices
    party_profiles: PartyProfiles


# Desktop Options Creator uses this section order and the dataclass order within each
# section. Keep fields in declaration order here so WebHost and generated YAML match.
# Generate.py also rolls weighted options in dataclass order, so keep that order stable.
OPTION_GROUPS = [
    OptionGroup("Game and content", [
        ForsakenHollows, DLCNightlords, DLCNightfarers, DLCMapContent
    ]),
    OptionGroup("Campaign mode and victory", [
        DeepOfNight, Goal, GoalBossCount, DeepOfNightGoal, DeepOfNightGoalWins, DeepOfNightGoalDepth,
        DeepOfNightChecklist
    ]),
    OptionGroup("Campaign length", [
        CheckBudget, BudgetNightlordChecks, BudgetNonGoalNightlordChecks, BudgetIncludeRemembrances,
        ExpeditionChecks, ExpeditionChecksPerRun, ExpeditionPermitsFirst, ExpeditionCheckScope,
        ExpeditionCheckSpots, NightfarersPerNightlord
    ]),
    OptionGroup("Your start", [
        StartingNightfarer, NightfarerItems, StartingExpedition, EverdarkUnlocks, StartingWeapon, SkipTutorial
    ]),
    OptionGroup("Features", [
        Armory, ArmoryBundles, ArmoryCheckExpansion, RelicMode, HeroBuilder
    ]),
    OptionGroup("What counts as a check", [
        EverdarkChecks, RemembranceChecks, RemembranceFightChecks, FieldBossChecks, NightBossChecks,
        EvergaolBossChecks, EventChecks, ChurchChecks, SetPieceChecks, ScarabCheck, LevelChecks
    ], start_collapsed=True),
    OptionGroup("Difficulty and routing", [
        MapInfoLevel, PinnedLayouts, ExpeditionCheckDifficulty, ProgressionOnHardBosses, BasementCountsAsHard,
        FormidableReveal, CastleBasementChecks, CastleRooftopChecks, LevelUnlocks, LevelUnlockMercy,
        LevelUnlockMercyPlacement
    ], start_collapsed=True),
    OptionGroup("Character progression", [
        AbilityLocks, SkillUnlocks, UltimateUnlocks, PassiveUnlocks, SkillLockExempt, RemembranceUnlocks,
        RemembranceChapterItems, ChaliceUnlocks, GarbUnlocks
    ], start_collapsed=True),
    OptionGroup("Milestones and pickups", [
        SecondTierMilestones, NightBossesCountAsField, FieldBossCountChecks, NightBossCountChecks,
        EvergaolCountChecks, FlaskCountChecks, RiseCountChecks, CondemnedCountChecks, EnemiesFelledChecks,
        EnemiesFelledStep, ScarabPickups, ExpeditionChestPickups, BuriedTreasurePickups
    ], start_collapsed=True),
    OptionGroup("Merchants, Bazaar and orb cards", [
        MerchantChecks, MerchantApItems, MerchantApPrice, WanderingMerchantApItems, WanderingMerchantApPrice,
        BazaarApItems, BazaarApPrice, BazaarStockListings, ShopHints, OrbApItems, OrbApOfferChance,
        OrbApProgression, OrbApScaleMerchant, MurkCacheAmount, MerchantListingMode, MerchantPoolSize,
        MerchantOffers
    ], start_collapsed=True),
    OptionGroup("Churches, Shifting Earths and events", [
        ChurchFlaskReward, ChurchCheckPercent, ChurchReplacedPercent, ReplacedChurchStaysEmpty, SetPieceRoles,
        SetPieceReplacedPercent, SetPieceProgression, ShiftingEarthSigils, SovereignSigilItems,
        SovereignSigilsPerItem, NightBossFlaskRole, RestoreClearedRewards, EventCheckList, LibraChecks
    ], start_collapsed=True),
    OptionGroup("Armory rules and rentals", [
        ArmoryPoolMode, ArmoryMurkPercent, ArmoryStartingUnlocks, ArmoryMainHand, ArmoryLoadoutReset,
        ArmoryEquipMurk, ArmoryEquipPricePercent
    ], start_collapsed=True),
    OptionGroup("Armory catalog and slots", [
        ArmoryKinds, ArmoryFamilies, ArmoryGroups, ArmoryRarities, ArmoryWeaponRarity, ArmoryWeapons, ArmoryItems,
        ArmoryTalismans, ArmorySlotMode, ArmoryStartingSlots, ArmorySlotItems, ArmoryWeaponSlots,
        ArmoryTalismanSlots, ArmoryItemSlots
    ], start_collapsed=True),
    OptionGroup("Relic Builder", [
        RelicBuilds, RelicBuildMurkCost, RelicBuildPurchaseLimit, RelicStartingGroups, StartingArtUnlocks
    ], start_collapsed=True),
    OptionGroup("Deep of Night depth and rewards", [
        DeepOfNightDepthModel, DeepOfNightStartDepth, DeepOfNightDepthLimit, DeepOfNightDepthFloor,
        DeepOfNightLossPenalty, DeepOfNightCheckTypes, DeepOfNightWinChecks
    ], start_collapsed=True),
    OptionGroup("Hero Builder (experimental)", [
        HeroBuilderAccess, AllowLockedHeroAbilities, HeroBuilderParts, HeroRebuildCost, HeroRebuildTokenSource,
        HeroRebuildTokenCount, HeroRebuildBazaarStock
    ], start_collapsed=True),
    OptionGroup("Co-op and DeathLink (experimental)", [
        DeathLink, CoopMode, CoopMaxPlayers, CoopKillsRule, CoopSplitChoices
    ], start_collapsed=True),
    OptionGroup("Advanced YAML settings", [
        MilestoneThresholds, ArmoryCategoryRarities, ArmoryEquipPrices, PartyProfiles
    ], start_collapsed=True),
]

# Ready-made setups (WebWorld.options_presets). Anything not listed keeps its default.
OPTION_PRESETS = {
    "Short first seed (Heolstor, about 80 checks)": {
        "goal": "heolstor", "check_budget": 80, "budget_nightlord_checks": 20, "remembrance_checks": False,
        "everdark_checks": False, "field_boss_count_checks": 5, "night_boss_count_checks": 3,
    },
    "Classic (7 Nightlords + Heolstor)": {
        "goal": "all_base_and_heolstor", "check_budget": 200, "budget_nightlord_checks": 64,
    },
    "Everything": {
        "goal": "all_everdark_and_heolstor", "expedition_checks": 10, "field_boss_count_checks": 30,
        "night_boss_count_checks": 15, "evergaol_count_checks": 10, "flask_count_checks": 15, "rise_count_checks": 8,
    },
    "Build-crafting (Armory + relic builder)": {
        "armory": True, "armory_pool_mode": "fill", "armory_murk_percent": 15,
        "armory_slot_items": 6, "relic_mode": "relic_builder", "starting_weapon": "same_type",
        "starting_art_unlocks": "both", "chalice_unlocks": "ap_items",
    },
}
