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
    """What you need to do to finish.
    heolstor: defeat Heolstor (Night Aspect).
    all_base_nightlords: defeat the seven base Nightlords.
    all_base_and_heolstor: the seven base Nightlords, then Heolstor.
    all_everdark_and_heolstor: every Everdark Sovereign, then Heolstor (requires Everdark checks).
    boss_count: defeat goal_boss_count different Nightlords / Everdark Sovereigns (any mix)."""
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
    """For goal: boss_count, how many different Nightlords / Everdark Sovereigns you must defeat.
    Lowered automatically if your options don't include that many."""
    display_name = "Goal Boss Count"
    range_start = 1
    range_end = 18
    default = 8


class EverdarkUnlocks(_Named, Choice):
    """How Everdark Sovereign expeditions open.
    follow_base: open once you own the base expedition (then vanilla: beat the base Nightlord).
    separate_items: each Everdark expedition is its own item and may arrive before the base one."""
    display_name = "Everdark Unlocks"
    choice_names = {"follow_base": "Open with the base expedition", "separate_items": "Separate items"}
    option_follow_base = 0
    option_separate_items = 1
    default = 0


class ForsakenHollows(Toggle):
    """Include Forsaken Hollows DLC content (Balancers, Dreglord, Scholar, Undertaker).
    Leave off if you don't own the DLC."""
    display_name = "Forsaken Hollows DLC"


class DLCNightlords(DefaultOnToggle):
    """With forsaken_hollows: include the DLC expeditions (Balancers, Dreglord) and their Everdark Sovereign.
    Turn off to play without them even if you own the DLC."""
    display_name = "DLC Nightlords"


class DLCNightfarers(DefaultOnToggle):
    """With forsaken_hollows: include the DLC Nightfarers (Scholar, Undertaker) and their Remembrances."""
    display_name = "DLC Nightfarers"


class DLCMapContent(DefaultOnToggle):
    """With forsaken_hollows: include checks that only exist on DLC layouts (the DLC night bosses such as Knight
    Artorias, and POIs that only appear in DLC maps). Off = only content found on base-game layouts."""
    display_name = "DLC Map Content"


class NightfarerItems(DefaultOnToggle):
    """On (default): Nightfarers other than your starting one are items you receive from the multiworld. Off: every
    Nightfarer is unlocked from the start (they aren't in the item pool)."""
    display_name = "Nightfarers Are Items"


class StartingNightfarer(_Named, Choice):
    """Which Nightfarer you start with.
    random_base: one of the six base starters (Wylder, Guardian, Ironeye, Raider, Recluse, Executor).
    random_any: any Nightfarer you can play (includes Duchess, Revenant, and Scholar/Undertaker with the DLC).
    Scholar/Undertaker need forsaken_hollows; otherwise random_base is used."""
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
    """EXPERIMENTAL. Which expedition is open from the start.
    The default is a FIXED Tricephalos (vanilla), even when the Starting Nightfarer is random: a random Nightfarer
    does not randomise the expedition. To randomise it, pick "Random base expedition" or "Random (any expedition)".
    tricephalos: vanilla. random_base: one of the base expeditions (not Night Aspect).
    random_any: also the DLC ones if enabled. Or name one (balancers/dreglord need the DLC options).
    When it isn't Tricephalos, Tricephalos becomes an item (the client hides it until you receive it)."""
    display_name = "Starting Expedition"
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
    """After New Game on a seed without your Archipelago template, the client marks the tutorial as cleared (then
    quit to the title and Continue). Experimental. Seeds that start from the template have no tutorial."""
    display_name = "Skip Tutorial"


class EverdarkChecks(DefaultOnToggle):
    """Add a check for each eligible Everdark Sovereign. With a base-only victory goal these checks are optional
    for victory and can still hold required items. Goals that require Everdarks enable these checks automatically."""
    display_name = "Everdark Checks"


class GarbUnlocks(_Named, Choice):
    """Alternate garbs for the Nightfarers in the seed. Vanilla uses the ordinary shops.
    Purchase checks adds an optional location for buying each distinct purchasable outfit at its normal price.
    Vouchers puts each outfit in the AP item pool. Redeem its voucher for free in the normal garb shop.
    Starting and Remembrance outfits keep their normal behavior."""
    display_name = "Alternate Garbs"
    choice_names = {"vanilla": "Vanilla", "purchase_checks": "Garb purchases are checks",
                    "vouchers": "Free garb vouchers as AP rewards"}
    option_vanilla = 0
    option_purchase_checks = 1
    option_vouchers = 2
    default = 0


class ChaliceUnlocks(_Named, Choice):
    """Relic vessels (each Nightfarer's Urns / Goblets / Chalice and the shared Grails) as AP items.
    vanilla: as in the game (bought at the Bazaar / Collector Signboard, or from Remembrances).
    ap_items: every vessel except each Nightfarer's starting Urn is an item ("Chalice: Wylder's Goblet"); buying it or
    finishing its Remembrance no longer unlocks it, only the item does. EXPERIMENTAL (not live-tested)."""
    display_name = "Chalice Unlocks"
    choice_names = {"vanilla": "Vanilla", "ap_items": "Archipelago items"}
    option_vanilla = 0
    option_ap_items = 1
    default = 0


class RemembranceUnlocks(_Named, Choice):
    """With remembrance_checks: how Remembrances (the Roundtable journal's chapters) are unlocked.
    vanilla: as in the game.
    global: one "Remembrance Unlock" item unlocks every Nightfarer's Remembrance (then they progress normally).
    per_nightfarer: one item per Nightfarer ("Wylder Remembrance Unlock"), then normal progression.
    per_chapter: every chapter is its own item ("Wylder Remembrance Chapter 2"; 29 in total).
    Locked chapters have no Begin / Resume button in the journal; a chapter you had already started is never blocked.
    EXPERIMENTAL."""
    display_name = "Remembrance Unlocks"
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
    """With remembrance_checks: each Remembrance chapter (29, a Nightfarer has 2-4) becomes an AP item
    ("Wylder Remembrance Chapter 2"). The Roundtable journal won't let you Begin / Resume a chapter until you've
    received it, and a chapter's Remembrance checks need it (and the earlier chapters) in logic. A chapter you had
    already started is never blocked. Same as remembrance_unlocks: per_chapter (kept for older YAMLs)."""
    display_name = "Remembrance Chapter Items"


class RemembranceChecks(DefaultOnToggle):
    """Every Remembrance step (objectives and journal unlocks) is a check. Adds 174 checks."""
    display_name = "Remembrance Checks"


class RemembranceFightChecks(Toggle):
    """With remembrance_checks: beating each Remembrance boss that appears in Limveld during its chapter is its own
    check (9: Tunnel Crystalian, Mimic Troll, Cracked Golem, Night Huntsman, Guardians of the Dew, Fallen
    Mercenaries, Night-Swallowed Golden Hippopotamus, Stray Bloodhound Knight, Erdtree Avatar). Logic: the same as
    the Remembrance step the fight belongs to (that Nightfarer + its chapter unlock). EXPERIMENTAL (not live-tested)."""
    display_name = "Remembrance Fight Checks"


class FieldBossChecks(DefaultOnToggle):
    """One check per field/night boss type ("Defeat a Tree Sentinel"), on any expedition and layout.
    Some bosses only spawn in certain layouts, so these checks only ever hold filler (never progression)."""
    display_name = "Field Boss Checks"


class NightBossChecks(DefaultOnToggle):
    """One check per night boss (the Day 1 / Day 2 bosses, ~27), e.g. "Night Boss: Demi-Human Queen & Swordmaster".
    A duo is one check, done once both are defeated. Night bosses are rolled per expedition, so filler only."""
    display_name = "Night Boss Checks"


class EvergaolBossChecks(DefaultOnToggle):
    """One check per Evergaol boss (16), e.g. "Evergaol: Dragonkin Soldier". Which boss an Evergaol holds depends
    on the layout, so filler only. ("Evergaols Cleared: N" counts are a separate option.)"""
    display_name = "Evergaol Boss Checks"


class EventChecks(DefaultOnToggle):
    """One check per random map event you clear: Meteor Strike, Night Horde, Flame of Frenzy, Wandering
    Mausoleum, Double Night Boss, Fell Omen Invasion, Plague of Locusts, Giant Bubbles, Curse of the Demon (fight
    or pay), and with the DLC Fire Wolves (Sundered Tricephalos). Events are random: filler only."""
    display_name = "Event Checks"


POI_MILESTONES = ("ruins", "great_church", "camp", "fort", "chest", "poi_boss")
MILESTONE_CATEGORIES = ("field", "night", "evergaol", "flask", "rise", "condemned",
                        "castle_basement", "castle_rooftop", *POI_MILESTONES)
MAX_MILESTONE_THRESHOLD = 255  # existing stable location IDs reserve one byte for the total


class SecondTierMilestones(DefaultOnToggle):
    """Add a check at twice the selected first-tier cap for field, night, Evergaol, flask, rise
    and Condemned totals. A zero cap disables that track. Explicit milestone_thresholds take precedence."""
    display_name = "Second Tier Milestones"


class MilestoneThresholds(OptionDict):
    """Optional lifetime totals for individual milestone categories. Each listed number awards one check.
    Example: {flask: [5, 10, 20], field: [10, 20, 40, 80]}. Valid totals are 1 through 255.
    Categories: field, night, evergaol, flask, rise, condemned, castle_basement, castle_rooftop.
    Additional opt-in categories: ruins, great_church, camp (main encampment bosses), fort,
    chest (buried treasure chests with an identifiable lid), and poi_boss (bosses at confirmed sites).
    A listed category replaces its count-check setting. An empty list turns that category off.
    Omitted categories use their normal settings. The check budget may trim eligible late milestones."""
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
    """Checks for opening N Sorcerer's Rises in total (across all expeditions): 1, 2, ... up to this number."""
    display_name = "Sorcerer's Rise Count Checks"
    range_start = 0
    range_end = 20
    default = 3


class NightBossesCountAsField(Toggle):
    """Also count night-boss kills toward "Field Bosses Defeated" (they always count toward "Night Bosses
    Defeated")."""
    display_name = "Night Bosses Count As Field Bosses"


class FieldBossCountChecks(Range):
    """Checks for defeating N field bosses in total (across all expeditions): 1, 2, ... up to this number."""
    display_name = "Field Boss Count Checks"
    range_start = 0
    range_end = 50
    default = 10


class NightBossCountChecks(Range):
    """Checks for defeating N Day 1 / Day 2 night bosses in total: 1, 2, ... up to this number."""
    display_name = "Night Boss Count Checks"
    range_start = 0
    range_end = 30
    default = 6


class EvergaolCountChecks(Range):
    """Checks for clearing N Evergaols in total: 1, 2, ... up to this number."""
    display_name = "Evergaol Count Checks"
    range_start = 0
    range_end = 15
    default = 3


class ChurchChecks(DefaultOnToggle):
    """One check per small-church site (13 sites, e.g. "Church Flask: Inner South"), completed by taking that
    church's flask charge. Each layout has churches at only 3-4 of the sites, so these hold filler only.
    The map page shows which sites have a church (and a check) on the current run."""
    display_name = "Church Checks"


class FlaskCountChecks(Range):
    """Checks for taking N church flask charges in total, across all expeditions: 1, 2, ... up to this number.
    Reliable on any layout, so they can hold progression."""
    display_name = "Flask Charge Count Checks"
    range_start = 0
    range_end = 30
    default = 5


class MapInfoLevel(_Named, Choice):
    """How much the map page (and /layout) tells you about this run's checks. Change it mid-game with /mapinfo.
    off: no map page markers.
    presence: "something is here": check spots are marked, nothing else.
    category: what kind of spot (boss, night boss, Evergaol, church) holds a check.
    check: the exact check ("Defeat a Fire Monk", "Church Flask: Inner South") and the night bosses.
    full: the check plus the item it holds and who it's for ("Master Ball for Bob")."""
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
    """Number of distinct playable Nightfarers randomly assigned to each base-game Nightlord, including Heolstor.
    Each assigned character can earn one extra check by defeating that boss in a normal expedition.
    Capped by the playable roster. Zero disables these checks. Deep of Night only skips them."""
    display_name = "Nightfarers per Nightlord"
    range_start = 0
    range_end = 10
    default = 0


class ExpeditionChecks(Range):
    """With Check Budget off, sets the number of extra AP locations per enabled expedition.
    For example, 6 checks and 3 per run gives a Nightlord 6 rewards to earn over multiple runs.
    With shared scope, all expeditions draw from the combined pool. With Check Budget on, the budget
    options set the pool size instead. Set both Check Budget and Expedition Checks to 0 to disable these objectives."""
    display_name = "Expedition Checks"
    range_start = 0
    range_end = 20
    default = 0


class ExpeditionChecksPerRun(Range):
    """How many of an expedition's open checks are placed on the map per run."""
    display_name = "Expedition Checks Per Run"
    range_start = 1
    range_end = 10
    default = 3


class ExpeditionPermitsFirst(DefaultOnToggle):
    """Assign open expedition objectives that award a Nightreign expedition unlock first.
    Other rewards fill the remaining spots up to expedition_checks_per_run."""
    display_name = "Prioritize Expedition Unlocks"


class ExpeditionCheckSpots(_Named, Choice):
    """Boss encounters includes roaming field bosses, eligible landmark bosses and Evergaols.
    Add churches to include flask churches. All spots also includes the Day 1 and Day 2 night bosses."""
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
    """Whether map layouts repeat.
    unseeded (default): vanilla, every expedition rolls a fresh random layout. Needs nothing extra.
    seeded (EXPERIMENTAL): each expedition always rolls the same map layout for this seed, so you can learn and plan a
    route. Your slot gets its own expedition seed (different for every player and multiworld), which also fixes
    scarab locations, merchant stock and the first circle. Needs thefifthmatt's NightreignRandomizerHelper.dll, an
    optional helper that isn't included: get it from his "Nightreign Randomizer and Derandomizer" (Nexus Mods,
    Elden Ring Nightreign mod 277) and put it in %LOCALAPPDATA%/NightreignAP/nrhelper/. Without it the client says
    so at /launch and layouts stay random. Live-verified 2026-11-21 (same layout on repeated runs)."""
    display_name = "Pinned Map Layouts"
    choice_names = {"unseeded": "Random every run (vanilla)", "seeded": "Same layout per expedition (needs helper DLL)"}
    option_unseeded = 0
    option_seeded = 1
    alias_false = 0
    alias_true = 1
    default = 0


class StartingWeapon(_Named, Choice):
    """EXPERIMENTAL. Each Nightfarer's starting weapon for this seed.
    vanilla: their own weapon. same_type: a random common/uncommon weapon of the same type (Guardian keeps a halberd,
    Recluse a staff...). any: a random common/uncommon weapon of any type (no shields). Chosen once per seed."""
    display_name = "Starting Weapon"
    choice_names = {"vanilla": "Vanilla", "same_type": "Random, same weapon type", "any": "Random, any weapon type"}
    option_vanilla = 0
    option_same_type = 1
    option_any = 2
    default = 0


class AbilityLocks(_Named, Choice):
    """EXPERIMENTAL. off: skills and ultimates work as normal.
    global: your Character Skill and Ultimate Art stay on cooldown (unusable) until you receive the "Character Skill"
    / "Ultimate Art" items; each unlocks it for every Nightfarer.
    per_nightfarer: each Nightfarer has their own "<Nightfarer>'s Character Skill" / "<Nightfarer>'s Ultimate Art"
    items; the lock follows whoever you're playing."""
    display_name = "Ability Locks"
    choice_names = {"off": "Off", "global": "Shared items", "per_nightfarer": "Per Nightfarer"}
    option_off = 0
    option_global = 1
    option_per_nightfarer = 2
    default = 0


class SkillLockExempt(OptionSet):
    """ability_locks: Nightfarers whose Character Skill is never locked (e.g. ["Recluse"], whose skill isn't a simple
    cooldown). Their skill item is left out of the pool in per_nightfarer mode."""
    display_name = "Skill Lock Exemptions"
    valid_keys = {"Wylder", "Guardian", "Ironeye", "Duchess", "Raider", "Revenant", "Recluse", "Executor", "Scholar",
                  "Undertaker"}
    default = frozenset()


class SkillUnlocks(_Named, Choice):
    """Character skill access. Inherit preserves ability_locks, including the original independent-component
    behavior on legacy Builder seeds. Off, global and per_nightfarer explicitly control this category.
    For a borrowed skill, its donor determines the required unlock."""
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
    """Ultimate art access. Inherit uses ability_locks. Global uses one shared art unlock.
    Per_nightfarer uses the ultimate donor's own art unlock."""
    display_name = "Ultimate Art Unlocks"


class PassiveUnlocks(_Named, Choice):
    """Passive access for Builder-controlled passives. Global uses one Passive Ability item.
    Per_nightfarer uses that passive donor's item. Currently requires Hero Builder with passive enabled."""
    display_name = "Passive Ability Unlocks"
    choice_names = {"off": "Off", "global": "Shared item", "per_nightfarer": "Per Nightfarer"}
    option_off = 0
    option_global = 1
    option_per_nightfarer = 2
    default = 0


class RelicMode(_Named, Choice):
    """EXPERIMENTAL. How relics work. Vanilla relic rewards stay as they are in every mode.
    vanilla (Vanilla relics): relics work as normal.
    relic_builder (Free builder): build custom relics on the companion page (http://127.0.0.1:38302/relics, or
    /relics in the client). "Relic Effects: <group>" items unlock effect groups (Attack Power, Restoration, your
    Nightfarer, ...), and each "Relic Build" item (or a Murk purchase, see Relic Build Murk Cost) crafts one relic
    with 1-3 effects. Any unlocked effects in any slot; curses are optional on curse-bearing Deep effects.
    relic_builder_rules (Builder with game rules): the same, but every relic must be one the game could roll: all
    three slots filled on standard relics, 1-3 effects on Deep relics with a curse on each curse-bearing Deep effect,
    no two effects that exclude each other. The page only offers effects that keep the relic legal. Effect groups
    the game never rolls aren't placed as items.
    relic_builder_super_free (Super Free builder, not yet tested in game): every catalogued effect is open from the
    start (no "Relic Effects" items), including story and Deep effects on ordinary relics. Duplicates and optional
    curses are allowed. Each craft still uses one Relic Build."""
    display_name = "Relic Mode"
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
    """Free or rules Relic Builder: replace the selected starting-armament effect groups with individual recipes.
    Craft a relic with a received recipe, equip it, and the game applies the art on a compatible starting weapon.
    Free builder has 20 Ashes of War, 5 sorceries and 5 incantations. Rules builder includes only effects
    that can roll on its relics; the starting spells are absent from those tables."""
    display_name = "Individual Starting Art Recipes"
    option_off = 0
    option_ashes = 1
    option_spells = 2
    option_both = 3
    choice_names = {"off": "Use effect groups", "ashes": "Ashes of War", "spells": "Starting spells",
                    "both": "Ashes of War and starting spells"}
    default = 0


class RelicBuilds(Range):
    """relic_builder: how many "Relic Build" items (one craft each) are in the item pool."""
    display_name = "Relic Builds"
    range_start = 0
    range_end = 30
    default = 6


class RelicBuildMurkCost(Range):
    """relic_builder: Murk price to buy an extra Relic Build on the builder page (0 = can't buy)."""
    display_name = "Relic Build Murk Cost"
    range_start = 0
    range_end = 200000
    default = 15000


class RelicBuildPurchaseLimit(Range):
    """relic_builder: the most Relic Builds you can buy with Murk over the whole seed (found Relic Build items don't
    count). 0 = buying is off."""
    display_name = "Relic Build Purchase Limit"
    range_start = 0
    range_end = 50
    default = 3


class RelicStartingGroups(Range):
    """relic_builder: how many random effect groups you start with unlocked (the rest are items)."""
    display_name = "Relic Starting Effect Groups"
    range_start = 0
    range_end = 27
    default = 2


class Armory(Toggle):
    """EXPERIMENTAL. Adds "Armory: <weapon / talisman / item>" unlocks to the item pool. On the Armory page
    (http://127.0.0.1:38302/armory, or /armory in the client) you pick each Nightfarer's starting loadout from what
    you've unlocked: extra weapons, talismans, and item stacks (Wending Grace, pots, Small Pouch...). Expeditions
    start with that loadout. Each filled slot uses one Armory slot (see armory_starting_slots / armory_slot_items)."""
    display_name = "Armory"


class ArmoryPoolMode(_Named, Choice):
    """Fill draws distinct rewards from the selected catalog to approach the Murk target after other unlocks.
    Counts samples the configured numbers. All places every selected entry and requires enough checks."""
    display_name = "Armory Reward Pool"
    option_counts = 0
    option_fill = 1
    option_all = 2
    default = 1


class ArmoryMurkPercent(Range):
    """Desired percentage of all checks paying Murk in fill mode. A small catalog or excluded checks can leave more."""
    display_name = "Armory Murk Target (%)"
    range_start = 0
    range_end = 100
    default = 15


class ArmoryKinds(OptionSet):
    """Choose weapon, talisman and/or goods. All three start enabled. Removing a category excludes it.
    In Options Creator, type at least three letters, choose a suggestion and press + to add it."""
    display_name = "Armory Equipment Categories"
    valid_keys = {"weapon", "talisman", "goods"}
    default = frozenset(valid_keys)


class ArmoryFamilies(OptionSet):
    """Leave empty to include every weapon family allowed by the other filters. To narrow the list in
    Options Creator, type at least three letters, choose a family such as staves and press +."""
    from .armory_catalog import WEAPON_FAMILIES as valid_keys
    display_name = "Armory Weapon Families"
    default = frozenset()


class ArmoryGroups(OptionSet):
    """Leave empty to include all weapon groups, or add melee, ranged, shields or catalysts.
    In Options Creator, type at least three letters, choose the group and press +. Family filters still apply."""
    from .armory_catalog import WEAPON_GROUPS
    valid_keys = frozenset(WEAPON_GROUPS)
    display_name = "Armory Weapon Groups"
    default = frozenset()


class ArmoryRarities(OptionSet):
    """Leave empty to include every weapon rarity up to your maximum. To narrow the list in Options Creator,
    type at least three letters of common (white), uncommon (blue), rare (purple) or legendary (gold),
    choose the suggestion and press +."""
    valid_keys = {"common", "uncommon", "rare", "legendary"}
    display_name = "Armory Weapon Rarities"
    default = frozenset()

    def __init__(self, value, random_str=None):
        from .armory_catalog import GLOBAL_TIERS, RARITIES
        super().__init__([RARITIES[GLOBAL_TIERS[t]] if t in GLOBAL_TIERS else t for t in value], random_str)


class ArmoryBundles(Toggle):
    """One bundle receipt unlocks several related pieces from your filtered catalog. Starting unlocks are
    selected individually first. Fill mode can split bundles into individual rewards to reach the Murk target.
    Equip slots and rental costs still apply when choosing a loadout."""
    display_name = "Themed Armory Bundles"


class ArmoryCategoryRarities(OptionDict):
    """Optional YAML setting (armory_category_rarities). Set exact rarity lists for weapon, goods,
    talisman, melee, ranged, shields, catalysts, or any weapon family.
    Normal/white, rare/blue, epic/purple, legendary/gold/yellow/orange. Example: {melee: [normal, rare], staves: [purple]}.
    Omit a category to allow all its rarities; [] disables it. Overlapping filters must all match."""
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
    """Additional expedition checks per 100 selected Armory rewards, after starting unlocks and bundling.
    With Armory enabled, 100 adds one per reward, 50 adds one per pair, and 0 keeps the prior check count.
    Fill mode stops expanding when the selected catalog reaches the Murk target.
    Added checks follow expedition_check_scope and are in addition to check_budget."""
    display_name = "Armory Check Expansion (%)"
    range_start = 0
    range_end = 100
    default = 100


class ArmoryWeapons(Range):
    """armory: how many random weapon unlocks are in the item pool (shields included)."""
    display_name = "Armory Weapons"
    range_start = 0
    range_end = len(ARMORY_WEAPONS)
    default = 12


class ArmoryWeaponRarity(_Named, Choice):
    """armory: the highest weapon rarity that can be an unlock. legendary allows e.g. the Blasphemous Blade."""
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
    """armory: how many random item unlocks (consumables like Wending Grace, pots, throwing knives, greases, plus
    Small Pouch, Stonesword Key, Smithing Stones) are in the item pool. Each fills a slot with a full stack."""
    display_name = "Armory Items"
    range_start = 0
    range_end = len(ARMORY_GOODS)
    default = 10


class ArmoryTalismans(Range):
    """armory: how many random talisman unlocks are in the item pool."""
    display_name = "Armory Talismans"
    range_start = 0
    range_end = len(ARMORY_TALISMANS)
    default = 6


class ArmoryStartingUnlocks(Range):
    """armory: how many of the Armory unlocks you start with (taken at random from the ones in the pool)."""
    display_name = "Armory Starting Unlocks"
    range_start = 0
    range_end = 20
    default = 2


class ArmoryStartingSlots(Range):
    """armory, armory_slot_mode total: loadout slots you start with. Every filled slot (a weapon, a talisman, an
    item stack) uses one. (per_category uses armory_weapon_slots / armory_talisman_slots / armory_item_slots.)"""
    display_name = "Armory Starting Slots"
    range_start = 0
    range_end = 18
    default = 2


class ArmorySlotItems(Range):
    """armory: how many "Armory Slot" items (one more loadout slot each) are in the item pool."""
    display_name = "Armory Slot Items"
    range_start = 0
    range_end = 16
    default = 4


class ArmorySlotMode(_Named, Choice):
    """armory: how loadout limits work.
    per_category: a separate limit for weapons, talismans and items (armory_weapon_slots / armory_talisman_slots /
    armory_item_slots, e.g. 1 / 1 / 1 per expedition); each "Armory Slot" item raises one of them, in turn weapon,
    talisman, item. Taking an entry when that kind is full swaps it for the one you had.
    total: one shared budget (armory_starting_slots + "Armory Slot" items) for any mix."""
    display_name = "Armory Slot Mode"
    choice_names = {"per_category": "Per category", "total": "One shared total"}
    option_per_category = 0
    option_total = 1
    default = 0


class ArmoryWeaponSlots(Range):
    """armory, per_category: how many Armory weapons each loadout may hold (before "Armory Slot" items)."""
    display_name = "Armory Weapon Slots"
    range_start = 0
    range_end = 6
    default = 1


class ArmoryTalismanSlots(Range):
    """armory, per_category: how many Armory talismans each loadout may hold (before "Armory Slot" items)."""
    display_name = "Armory Talisman Slots"
    range_start = 0
    range_end = 2
    default = 1


class ArmoryItemSlots(Range):
    """armory, per_category: how many Armory item stacks each loadout may hold (before "Armory Slot" items)."""
    display_name = "Armory Item Slots"
    range_start = 0
    range_end = 10
    default = 1


class ArmoryMainHand(Toggle):
    """armory: allow an Armory weapon to replace the Nightfarer's signature weapon (Right hand 1). Off: Armory
    weapons only go in the other hand slots."""
    display_name = "Armory Main Hand"


class ArmoryLoadoutReset(DefaultOnToggle):
    """armory: clear every Nightfarer's Armory loadout when you come back to the Roundtable Hold from an expedition,
    so you pick again for each run. Quitting to the title and Continuing doesn't clear it. Off: loadouts persist
    until changed."""
    display_name = "Armory Loadout Reset"


class ArmoryEquipMurk(Toggle):
    """Buy unlocked gear at the Hold's Armory for one expedition. Purchases and loadouts clear after the run.
    Weapon selection uses the configured price. Consumables and talismans remain free. Unlocked equipment stays in the catalog."""
    display_name = "Pay Murk for Armory Loadouts"


class ArmoryEquipPrices(OptionDict):
    """Optional YAML setting (armory_equip_prices) for weapon rentals when Pay Murk for Armory Loadouts is on.
    Defaults in Murk are normal 100, rare 250, epic 500 and legendary 1000. Omitted tiers keep their defaults.
    In Options Creator, use Armory Equip Price Percent to scale all four prices together."""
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
    """Scale the four equip prices together. 100 uses your listed prices, 50 halves them, 200 doubles them."""
    display_name = "Armory Equip Price Percent"
    range_start = 0
    range_end = 1000
    default = 100


class CheckBudget(Range):
    """EXPERIMENTAL (design may change). Target total number of checks for your slot; 0 = off (every enabled check
    type is in, as before). When on:
    - Nightlord-locked expedition checks are spread evenly over the Nightlords your goal needs
      (budget_nightlord_checks), replacing expedition_checks;
    - the "any expedition" checks (field / night / Evergaol bosses, events, churches, milestones) are trimmed at
      random until the total fits. Nightlord / Everdark defeats and expedition checks always count and are always
      kept. Remembrances count (and can be trimmed) only with budget_include_remembrances. Milestones are trimmed
      from the top (the highest counts go first). If the kept checks alone exceed the budget, nothing more is
      trimmed."""
    display_name = "Check Budget"
    range_start = 0
    range_end = 1000
    default = 0


class BudgetNightlordChecks(Range):
    """Used when Check Budget is above 0. This is a total for the seed. With Per Nightlord scope,
    40 checks split over 8 goal expeditions gives 5 each. Each goal expedition can receive up to 20.
    With shared scope, the full total goes into one pool available across eligible expeditions."""
    display_name = "Budget Nightlord Checks"
    range_start = 0
    range_end = 200
    default = 40


class BudgetNonGoalNightlordChecks(Range):
    """check_budget: expedition checks for each Nightlord your goal doesn't need (0 = none). Like any expedition
    check they can hold anything."""
    display_name = "Budget Non-Goal Nightlord Checks"
    range_start = 0
    range_end = 20
    default = 0


class BudgetIncludeRemembrances(Toggle):
    """check_budget: on = Remembrance steps count toward the budget and can be trimmed to fit it. Off = they sit
    outside the budget: all kept, and check_budget only counts the other checks."""
    display_name = "Budget Include Remembrances"


class SovereignSigilItems(Range):
    """How many "Sovereign Sigil" items are in the item pool (0 = none). Sigils are the Collector Signboard's
    currency: conjuring a Shifting Earth costs 1 (Great Hollow 2). The default Shifting Earth Sigils setting also
    opens the signboard on your AP save."""
    display_name = "Sovereign Sigil Items"
    range_start = 0
    range_end = 50
    default = 0


class ShiftingEarthSigils(Range):
    """Sovereign Sigils given along with each "Shifting Earth: <name>" item you receive (0 = none). Conjuring a
    Shifting Earth at the Collector Signboard costs 1 Sigil (Great Hollow 2). A positive value also opens the
    signboard on your AP save. At the default of 1, Great Hollow still requires a second Sigil."""
    display_name = "Shifting Earth Sigils"
    range_start = 0
    range_end = 5
    default = 1


class SovereignSigilsPerItem(Range):
    """How many Sovereign Sigils each "Sovereign Sigil" item gives. The most you can receive from items is
    sovereign_sigil_items x this."""
    display_name = "Sovereign Sigils Per Item"
    range_start = 1
    range_end = 10
    default = 1


class MerchantChecks(_Named, Choice):
    """The first purchase of each qualifying item at each merchant awards its own check.
    Castle and Shelter includes the Castle Merchant and Spirit Shelter Merchant. All also includes field merchants
    on maps where they appear. Field-merchant purchase checks only award filler. Purchases have been verified
    in game at all three, including Throwing Dagger at the field merchant. Individual stock can vary."""
    display_name = "Merchant Checks"
    choice_names = {"off": "Off", "castle_and_shelter": "Castle and Spirit Shelter merchants", "all": "All merchants"}
    option_off = 0
    option_castle_and_shelter = 1
    option_all = 2
    default = 0


class MerchantListingMode(_Named, Choice):
    """Expedition merchants use their fixed AP listings.
    Fixed listings gives each merchant their own permanent AP items. The Small Jar Bazaar is configured separately."""
    display_name = "Expedition Merchant Listing Mode"
    option_fixed = 0
    default = 0


class MerchantPoolSize(Range):
    """Number of once-per-seed AP purchases shared by expedition merchants in shared rotating mode."""
    display_name = "Shared Merchant Checks"
    range_start = 0
    range_end = 10
    default = 10


class MerchantOffers(_Named, Choice):
    """AP listings dealt per enabled merchant per expedition, limited to the remaining distinct rewards.
    Buying a shared listing removes that reward from every merchant."""
    display_name = "Shared Offers per Merchant"
    option_one = 1
    option_two = 2
    option_three = 3
    option_two_or_three = 4
    default = 4


class MerchantApItems(Range):
    """Archipelago items sold by the castle merchant and the Spirit Shelter merchant: this many each
    (0-3), shown in the shop under the item's name and who it's for (e.g. "Master Ball for Bob"). Buying one is the
    check. In shared rotating mode, zero disables these merchants and merchant_offers sets the deal size.
    The client borrows hidden shop rows while the game runs; no game files are changed."""
    display_name = "Merchant AP Items"
    range_start = 0
    range_end = 3
    default = 2


class MerchantApPrice(Range):
    """Rune price of each Archipelago item at the castle / Spirit Shelter merchant."""
    display_name = "Merchant AP Item Price"
    range_start = 0
    range_end = 50000
    default = 3000


class WanderingMerchantApItems(Range):
    """Archipelago items sold by the Wandering Merchant (0-3), the field merchant who only appears on
    some maps (map icon: huts on a raft). Shown and checked like merchant_ap_items. He isn't on every map, so these
    fixed slots never hold progression. In shared rotating mode, zero excludes this merchant from the deal."""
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
    """EXPERIMENTAL. Archipelago items sold for Murk at the Small Jar Bazaar in the Roundtable Hold (0-3). Shown and
    checked like merchant_ap_items. The Bazaar is always reachable, so these can hold progression.
    Buying them needs the in-game Archipelago menu: run /buildmods once with the game closed. That needs esdtool, an
    optional tool that isn't included (see "Optional helpers" in PLAY.md). Leave this at 0 if you won't build it."""
    display_name = "Small Jar Bazaar AP Items"
    range_start = 0
    range_end = 3
    default = 0


class BazaarApPrice(Range):
    """Murk price of each Archipelago item at the Small Jar Bazaar."""
    display_name = "Small Jar Bazaar AP Item Price"
    range_start = 0
    range_end = 20000
    default = 1000


class BazaarStockListings(Range):
    """EXPERIMENTAL (prototype). How many of the bazaar_ap_items listings start hidden (0-3, at most
    bazaar_ap_items). Each hidden listing opens when you receive one "Small Jar Bazaar Stock" item (from anywhere in
    the multiworld): the first copy opens the first hidden listing, the second copy the next. An open listing sells
    like any Bazaar AP item (bazaar_ap_price Murk, "<item> for <player>"); buying it sends its check, and the item
    reaches whoever it belongs to once. Extra Stock copies do nothing. 0 = all listings are for sale from the start."""
    display_name = "Small Jar Bazaar Hidden Listings"
    range_start = 0
    range_end = 3
    default = 0


class ChurchFlaskReward(_Named, Choice):
    """church_checks: what a church gives when its flask charge holds a check.
    keep: the AP item AND the flask charge (vanilla reward kept).
    replace: every church check is "replaced": only the AP item; the client takes the charge back.
    mixed: the seed picks which churches are replaced (church_replaced_percent of the church checks); the others give
    the AP item and keep their flask. The map and mini-map show which churches are replaced, so you can route.
    Churches without a check (church_check_percent) always give a normal flask."""
    display_name = "Church Flask Reward"
    choice_names = {"keep": "AP item and flask charge", "replace": "AP item only", "mixed": "Mixed (per church)"}
    option_keep = 0
    option_replace = 1
    option_mixed = 2
    default = 0


class ChurchCheckPercent(Range):
    """church_checks: share of the available church sites that hold a check, picked per seed. Great Hollow adds
    two fixed churches and four possible church sites when DLC map content and a route there are enabled.
    Two of the four possible sites contain churches in each Great Hollow layout. The other sites give a normal flask
    when they contain churches.
    Below 100, the picked churches are protected from check_budget trimming."""
    display_name = "Church Check Percent"
    range_start = 0
    range_end = 100
    default = 100


class ChurchReplacedPercent(Range):
    """church_flask_reward: mixed: share of the church checks whose flask is replaced by the AP item."""
    display_name = "Church Replaced Percent"
    range_start = 0
    range_end = 100
    default = 50


class ReplacedChurchStaysEmpty(Toggle):
    """A replaced church keeps giving no flask after you've earned its check, on every later expedition ("dead
    weight" for the whole multiworld). Off: once its check is earned, it gives a normal flask again."""
    display_name = "Replaced Church Stays Empty"


class OrbApItems(Range):
    """Number of Archipelago cards available across the seed (0-10). An eligible field-boss Dormant Power orb
    offers one AP card in place of a normal choice. The card shows the item and its recipient. Pick it to send
    the check, or pick a normal reward to leave the AP card available for a later orb. Once all AP cards have
    been claimed, orbs offer their normal choices."""
    display_name = "Dormant Power AP Cards"
    range_start = 0
    range_end = 10
    default = 10


class OrbApOfferChance(Range):
    """Percent chance for an eligible orb to offer the next unclaimed AP card. Each orb rolls independently.
    Choosing a normal reward leaves the check available. Set orb_ap_items to 0 to disable the checks."""
    display_name = "Dormant Power AP Card Offer Chance"
    range_start = 1
    range_end = 100
    default = 33


class OrbApScaleMerchant(Toggle):
    """With orb_ap_items: the Scale-Bearing Merchant's talisman orb (which Libra's Curse of the Demon invasion also
    drops) offers the live AP card too, in place of its second talisman. EXPERIMENTAL (not live-tested)."""
    display_name = "AP Cards in the Scale-Bearing Merchant's Orb"


class OrbApProgression(DefaultOnToggle):
    """Orb AP cards may hold progression items. Every expedition has field bosses, so they're always reachable.
    Off: filler/useful only."""
    display_name = "AP Cards Can Hold Progression"


class ScarabCheck(Toggle):
    """Scarabs appear in every expedition. Picking up your first scarab talisman sends one filler check
    for the seed and gives you the normal talisman. Only the pickup triggers the check."""
    display_name = "Scarab Talisman Check"


class ScarabPickups(Range):
    """Number of sequential scarab talisman pickups that send checks. The first shares its location
    with Scarab Talisman Check. Each pickup keeps its native talisman."""
    display_name = "Scarab Talisman Pickups"
    range_start = 0
    range_end = 3
    default = 0


class ExpeditionChestPickups(Range):
    """Number of sequential pickups from eligible small expedition chests that send checks.
    Wait for the next pickup to arm before opening another chest of the same kind."""
    display_name = "Small Expedition Chest Pickups"
    range_start = 0
    range_end = 3
    default = 0


class BuriedTreasurePickups(Range):
    """Number of sequential buried treasure weapon pickups that send checks. Opening the lid can
    separately pay a Buried Treasure Chests Opened milestone."""
    display_name = "Buried Treasure Pickups"
    range_start = 0
    range_end = 3
    default = 0


class ShopHints(DefaultOnToggle):
    """When you look at the Archipelago Shop page at the Small Jar Bazaar (in-game menu, built with /buildmods), the
    AP items for sale there become hints (the players they're for see where their item is). Off: no hints from
    shops."""
    display_name = "Shop Hints"


class MurkCacheAmount(Range):
    """How much Murk each "Murk Cache" (the filler item) gives when you receive it.
    0 makes Murk Caches pure filler that give nothing."""
    display_name = "Murk Cache Amount"
    range_start = 0
    range_end = 100000
    default = 3000


class ExpeditionCheckScope(_Named, Choice):
    """Per Nightlord gives each expedition its own checks. Global lets any expedition draw from one bag.
    Without a check budget, global keeps the same total (expedition_checks per included Nightlord).
    With a budget, budget_nightlord_checks sets the size of the global bag. Pinned Layouts independently controls
    whether the same Nightlord uses a repeatable layout."""
    display_name = "Expedition Check Scope"
    choice_names = {"per_nightlord": "Per Nightlord", "global": "Shared by all expeditions"}
    option_per_nightlord = 0
    option_global = 1
    default = 0


# ---------------------------------------------------------------- difficulty / routing layer (0.0.74)
class ExpeditionCheckDifficulty(_Named, Choice):
    """Which spots this run's expedition checks are placed on (needs expedition_checks).
    any: random eligible spots (as before).
    prefer_hard: formidable (red-outlined) field bosses and castle bosses first, then the rest.
    hard_only: only formidable / castle bosses. A map has about 5 formidable spots plus the castle rooftop, so fewer
    checks may be placed per run (the rest wait for the next run).
    Tiers come from the game's own map data (Astra 2026-11-23); boss spots with no known tier count as ordinary."""
    display_name = "Expedition Check Difficulty"
    choice_names = {"any": "Any spot", "prefer_hard": "Prefer hard bosses", "hard_only": "Hard bosses only"}
    option_any = 0
    option_prefer_hard = 1
    option_hard_only = 2
    default = 0


class ProgressionOnHardBosses(Toggle):
    """Expedition checks that hold a progression item (for anyone in the multiworld) are placed on formidable /
    castle bosses whenever the map has a free one. Works with any expedition_check_difficulty: the important
    items sit behind the red bosses, filler goes anywhere."""
    display_name = "Progression On Hard Bosses"


class BasementCountsAsHard(DefaultOnToggle):
    """Castle basement bosses count as "hard" for expedition_check_difficulty and progression_on_hard_bosses
    (they're tougher than ordinary field bosses). Off: only formidable bosses and the castle rooftop."""
    display_name = "Castle Basement Counts As Hard"


class FormidableReveal(_Named, Choice):
    """How the map page and in-game mini-map show formidable (red) field bosses.
    game_reveal: like the game. On Day 1 a check on a formidable field boss is only announced as "a formidable
    boss" (no position); when the game reveals the red bosses at the start of Day 2, their spots appear with a red
    rim and the check is pinned.
    marked_from_start: red-rimmed spots and pinned checks from the moment the layout is known.
    unmarked: formidable bosses look like any other field boss (no red rim, checks shown normally).
    The castle rooftop boss is always shown (the castle is on the map from the start)."""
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
    """Count castle basement boss defeats across expeditions with a castle, up to this many checks.
    Noklateo and the Great Hollow have no castle. These checks can hold progression."""
    display_name = "Castle Basement Boss Checks"
    range_start = 0
    range_end = 15
    default = 0


class CastleRooftopChecks(Range):
    """Count castle rooftop boss defeats across expeditions with a castle, up to this many checks.
    The client must identify the layout to credit the rooftop. Noklateo and the Great Hollow have no castle.
    These checks can hold progression."""
    display_name = "Castle Rooftop Boss Checks"
    range_start = 0
    range_end = 15
    default = 0


SET_PIECES = ("Crater Legendary Anvil", "Crater Magma Wyrm", "Mountaintop Frost Ward", "Mountaintop Ice Dragon",
              "Noklateo Revive", "Noklateo Astel", "Rotted Woods Favor", "Rotted Woods Ancestral Followers",
              "Great Hollow Crystal Favor", "Great Hollow Resonating Crystal", "Great Hollow Great Crystal Shattered")


class SetPieceChecks(OptionSet):
    """Choose which Shifting Earth bosses and rewards send an AP check. Examples include defeating Noklateo Astel,
    opening the chest behind him for the revive favor, and using the Crater legendary anvil. The chest check fires
    when you take the favor. You can select the boss and chest separately. With Great Hollow DLC map content,
    you can separately check the first Resonating Crystal you activate, the great crystal shattering, and taking its favor.
    An empty list adds no checks. In Options Creator type at least three letters, such as Nok or Cra, choose a
    suggestion and press +. Shifting Earth Objective Rewards controls what happens to the native reward."""
    display_name = "Shifting Earth Objective Checks"
    valid_keys = SET_PIECES
    default = frozenset()


class SetPieceRoles(_Named, Choice):
    """Choose what happens when you collect a selected Shifting Earth reward. Check and Power sends the AP check and
    gives the native reward. Replaced sends the check alone. Replacing the Mountaintop, Rotted Woods or Great Hollow
    favor puts its unlock in the pool. A replaced Crater anvil becomes an ordinary smithing table after its check.
    A replaced Noklateo chest gives no revive. Mixed rolls each reward using the replacement percentage.
    Guardian fights keep their normal rewards. For replacements, connect and run /buildmods before /launch
    (a replaced Crater anvil also needs esdtool, see "Optional helpers" in PLAY.md).
    Replacement behavior is experimental."""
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
    """On later expeditions, restore the native Crater anvil, Noklateo chest favor and night-boss flask reward
    after AP confirms the respective replacement check and you return to the Hold. A native Noklateo favor lasts
    through the current expedition until used or the expedition ends. Churches have their own repeat setting.
    Requires the per-seed /buildmods package. Experimental."""
    display_name = "Restore Cleared Expedition Rewards"


class NightBossFlaskRole(_Named, Choice):
    """Night 1 refills your flasks. Night 2 refills them and adds flask capacity. Normal keeps these rewards
    and adds no special checks. Check and Flask adds a one-time check for each night and keeps the native rewards.
    Replaced adds the same checks, preserves refills and suppresses the extra capacity on Night 2. Mixed rolls
    replacement separately for each night. Replacements need /buildmods before /launch. Experimental."""
    display_name = "Night Boss Flask Role"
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
    """Chance that each selected Shifting Earth reward gives only its AP check when Objective Rewards is Mixed."""
    display_name = "Shifting Earth Reward Replacement Percent"
    range_start = 0
    range_end = 100
    default = 50


class SetPieceProgression(Toggle):
    """Allow AP to place items needed to finish the seed at selected Shifting Earth objectives. Requires a
    positive Shifting Earth Sigil cost so the player can summon the required terrain at the Collector Signboard.
    With no selected objectives or no way to conjure them, this setting adds no progression placements."""
    display_name = "Allow Required Items at Shifting Earth Objectives"


EVENT_NAMES = ("Double Night Boss", "Meteor Strike", "Wandering Mausoleum", "Weakened Prison", "Night Horde",
               "Difficult Sorcerer's Rise", "Flame of Frenzy", "Fell Omen Invasion", "Plague of Locusts",
               "Giant Bubbles", "Curse of the Demon", "Fire Wolves (Sundered Tricephalos)")


class EventCheckList(OptionSet):
    """With event_checks on: which random map events are checks (pick them by how hard you want them to be).
    Default: all of them."""
    display_name = "Event Check List"
    valid_keys = EVENT_NAMES
    default = frozenset(EVENT_NAMES)


class LibraChecks(_Named, Choice):
    """Curse of the Demon (Libra's invasion), with event_checks.
    either: one check, for defeating Libra OR paying him off (as before).
    defeat_only: only defeating Libra counts.
    separate: two checks, one for defeating him and one for paying him off (needs two encounters)."""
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
    """Total Night's Condemned (red invaders) defeated across expeditions. With second-tier milestones on,
    earn checks at this number and twice this number (default 2 and 4). With the second tier off, each defeat
    up to the selected total earns a check. Zero disables this track. These random encounters award filler."""
    display_name = "Night's Condemned Count Checks"
    range_start = 0
    range_end = 20
    default = 2


class HeroBuilder(Toggle):
    """Customize your Nightfarer's selected categories in the Roundtable Hold.
    Every slot starts on the Nightfarer's own passive, skill, ultimate and loadout ("Own: ..."; an Empty slot means
    the same). The Hero Builder never disables an ability: only Ability Locks / Skill and Ultimate Unlocks can.
    Hero Builder Donor Access determines how other Nightfarers' parts are earned.
    Scholar and Undertaker require both DLC options. Starting Nightfarer determines your hero, including the random starter pool.
    Mixed action and movement trials require the compatible development client."""
    display_name = "Hero Builder"


class HeroBuilderAccess(_Named, Choice):
    """Donor access while Hero Builder is enabled. Legacy preserves the original independent component receipts.
    Individual_parts requires both the playable Nightfarer and each component. Nightfarer_unlocks grants that
    Nightfarer's components together. All_unlocked grants every eligible component immediately. Configured ability
    locks also apply. The development movement trial still requires its movement Nightfarer to be playable."""
    display_name = "Hero Builder Donor Access"
    choice_names = {
        "legacy": "Legacy",
        "individual_parts": "Individual parts",
        "nightfarer_unlocks": "With the Nightfarer",
        "all_unlocked": "All unlocked",
    }
    option_legacy = 0
    option_individual_parts = 1
    option_nightfarer_unlocks = 2
    option_all_unlocked = 3
    default = 0


class AllowLockedHeroAbilities(Toggle):
    """A named skill, art or passive item can be borrowed before its donor is playable.
    Global ability items continue to require a playable donor. Other component categories keep their access rules."""
    display_name = "Borrow Named Abilities Before Nightfarer Unlock"


class HeroBuilderParts(OptionSet):
    """Categories controlled by Hero Builder. Omitted categories keep their ordinary behavior, including
    any configured ability locks. An empty loadout uses your normal starting equipment. Appearance, movement
    (including dodge) and stat growth are separate optional donor categories. Leaving those slots empty
    keeps the base Nightfarer's body, movement and stats. Select at least one category with Hero Builder on."""
    display_name = "Hero Builder Categories"
    default = frozenset(("passive", "skill", "ultimate", "loadout"))
    valid_keys = set(default) | {"appearance", "movement", "stats"}


class LevelUnlocks(Toggle):
    """Pain: you can only level up at a Site of Grace as far as your Progressive Level Unlock items allow.
    Every run starts at level 1; each unlock raises the highest level you may buy by one (2 to 15). The Level Up
    menu stops at your cap. Optional: after /buildmods (needs esdtool) the grace shows "Already at highest level"
    at the cap. Runes you can't spend keep for shops."""
    display_name = "Pain: Level Unlocks"



class CoopMode(Choice):
    """Co-op (experimental). shared_slot: a party plays ONE slot together. Every player
    connects their own Nightreign Client to this slot; checks are shared, kills pool, every player gets every reward
    in their own game. Needs the same co-op package on every PC, plus Seamless Co-op, which each player downloads
    themselves (Nexus Mods) into the folder NightreignAP-coop / seamless / SeamlessCoop under %LOCALAPPDATA%
    (see the setup guide). Death Link must be off."""
    display_name = "Co-op Mode"
    option_off = 0
    option_shared_slot = 1
    default = 0


class CoopMaxPlayers(Range):
    """Co-op only: how many players may play the slot at the same time. Anyone else who connects waits (their
    companion pauses with a "party full" message) until a seat frees up. Subs are fine: it counts players online
    now, not everyone who ever joined."""
    display_name = "Co-op Max Players"
    range_start = 1
    range_end = 6
    default = 3


class CoopKillsRule(Choice):
    """Co-op only: how the party's Enemies Felled count is pooled. max (default): take the highest, because under
    Seamless Co-op every game counts the whole party's kills (live test 2026-11-29: the idle player's game also
    reported all 17 kills, so sum showed 34). sum: add every player's kills (only right if each game counted just its
    own player's kills)."""
    display_name = "Co-op Kills Rule"
    option_sum = 0
    option_max = 1
    default = 1


class CoopSplitChoices(Choice):
    """Co-op only: split the AP choices between players so nobody sees the same one: AP shop listings (merchants and
    the Bazaar) and orb AP cards (field-boss orbs and the Scale-Bearing Merchant's orb). Each player gets their own
    share, so the party works together instead of competing for the same listing.
    by_online: shared among the players online right now (alone you see everything; with 2 online, half each).
    by_seat: fixed per seat for the whole seed (seat 1 / 2 / 3 of Co-op Max Players); a seat nobody is playing keeps
    its share untouched until someone plays it (/coop seat N). off: everyone sees everything (first buyer wins)."""
    display_name = "Co-op Split Choices"
    option_off = 0
    option_by_online = 1
    option_by_seat = 2
    default = 1


class PartyProfiles(OptionDict):
    """Co-op only: per-seat difficulty. Keys: default, seat1 ... seat6; values: settings for that seat. Supported
    setting: level_unlocks (true/false), which applies Pain: Level Unlocks only to that seat. Each player can still
    override their own seat in the Nightreign Client. Example: {"default": {"level_unlocks": false},
    "seat1": {"level_unlocks": true}}"""
    display_name = "Co-op Party Profiles"
    default = {}


class LevelUnlockMercy(Range):
    """With Level Unlocks: how many Progressive Level Unlocks are guaranteed early (see Level Unlock Mercy Placement).
    5 means level 6 is reachable on your first expedition."""
    display_name = "Pain: Level Unlock Mercy"
    range_start = 0
    range_end = 14
    default = 5


class LevelUnlockMercyPlacement(_Named, Choice):
    """early: the mercy unlocks are placed in your own first-sphere checks (the starting expedition).
    start: you simply start with them."""
    display_name = "Pain: Mercy Placement"
    choice_names = {"early": "In your first checks", "start": "Start with them"}
    option_early = 0
    option_start = 1
    default = 0


class LevelChecks(Toggle):
    """Checks for the highest level you have ever reached: "Highest Level Reached: 2" to 15 (one per level).
    With Level Unlocks on, level N needs N-1 unlocks."""
    display_name = "Level Checks"


class EnemiesFelledChecks(Range):
    """Milestone checks for enemies felled in total, across all expeditions (the game's own results-screen
    "Enemies felled" counter): milestone 1 needs Enemies Felled Step kills, milestone 2 twice that, and so on.
    0 = off."""
    display_name = "Enemies Felled Milestones"
    range_start = 0
    range_end = 50
    default = 0


class EnemiesFelledStep(Range):
    """Kills per Enemies Felled milestone. A full expedition is roughly a few hundred kills (to be measured)."""
    display_name = "Enemies Felled Step"
    range_start = 10
    range_end = 1000
    default = 100


class DeepOfNight(_Named, Choice):
    """Deep of Night mode. The in-game client opens Deep of Night for offline solo play.
    off: Deep of Night is only an unlock item, with no checks of its own.
    mixed: Deep of Night checks exist alongside normal expedition checks; the "Deep of Night" item unlocks the mode.
    only: EXPERIMENTAL (not yet tested in game). You start with Deep of Night and play it for everything. The normal
    expedition rows stay locked and no expedition items are generated; Nightlord-specific checks become the Deep of
    Night Nightlord checklist and the goal is Deep of Night Goal."""
    display_name = "Deep of Night Mode"
    choice_names = {
        "off": "Off (unlock item only)",
        "mixed": "Alongside expeditions",
        "only": "Deep of Night only (experimental)",
    }
    option_off = 0
    option_mixed = 1
    option_only = 2
    default = 0


class DeepOfNightDepthModel(_Named, Choice):
    """How the depth (1-5) of your Deep of Night runs is decided. The companion writes it before each departure.
    progressive_items: start at Deep of Night Start Depth; each "Progressive Depth" item raises it by one, up to the
    depth limit.
    ap_rating: a vanilla-style rating kept by the companion (+200 per win, losses per Deep of Night Loss Penalty;
    1000 / 2000 / 4000 / 6000 for Depths 2-5), capped at the depth limit.
    fixed: always the start depth."""
    display_name = "Deep of Night Depth Model"
    choice_names = {"progressive_items": "Progressive Depth items", "ap_rating": "AP rating", "fixed": "Fixed depth"}
    option_progressive_items = 0
    option_ap_rating = 1
    option_fixed = 2
    default = 0


class DeepOfNightStartDepth(Range):
    """The depth your first Deep of Night run uses. "random" picks one when the seed is generated. Never above
    the depth limit."""
    display_name = "Deep of Night Start Depth"
    range_start = 1
    range_end = 5
    default = 1


class DeepOfNightDepthLimit(Range):
    """The highest depth this seed will put you in. The logic never needs a deeper run."""
    display_name = "Deep of Night Depth Limit"
    range_start = 1
    range_end = 5
    default = 3


class DeepOfNightDepthFloor(DefaultOnToggle):
    """ap_rating only: as in vanilla, once you reach Depth 2 you can't fall below it."""
    display_name = "Deep of Night Depth Floor"


class DeepOfNightCheckTypes(OptionSet):
    """Which Deep of Night checks exist.
    depth_wins: "Deep of Night Depth Won: N" for each depth from the start depth to the limit (a win at a deeper
    depth also counts for the shallower ones).
    reach_depth: "Deep of Night Depth Reached: N" (ap_rating only: progressive items make reaching a depth an item).
    wins: "Deep of Night Wins: 1" up to Deep of Night Win Checks."""
    display_name = "Deep of Night Check Types"
    valid_keys = {"depth_wins", "reach_depth", "wins"}
    default = frozenset({"depth_wins", "wins"})


class DeepOfNightWinChecks(Range):
    """Number of "Deep of Night Wins: N" checks (with the wins check type)."""
    display_name = "Deep of Night Win Checks"
    range_start = 0
    range_end = 20
    default = 3


class DeepOfNightLossPenalty(_Named, Choice):
    """ap_rating only: rating lost on a defeat. vanilla: 0 at Depth 1, then 200 / 400 / 600 / 800 at Depths 2-5 for
    a Day 1 defeat, 100 less on Day 2 and 200 less on Day 3. gentle: half that. none: losses cost nothing."""
    display_name = "Deep of Night Loss Penalty"
    choice_names = {"vanilla": "Vanilla", "gentle": "Half", "none": "None"}
    option_vanilla = 0
    option_gentle = 1
    option_none = 2
    default = 0


class DeepOfNightGoal(_Named, Choice):
    """EXPERIMENTAL (not yet tested in game). only mode: what finishes the seed. Deep of Night rolls its own
    Nightlord, so the normal Goal option is ignored in only mode.
    wins: win Deep of Night Goal Wins Deep of Night runs.
    depth: win one run at Deep of Night Goal Depth or deeper (capped at the depth limit; with the fixed depth model,
    at the start depth).
    nightlords: tick every entry of the Deep of Night Nightlord checklist (turns the checklist on if it is off)."""
    display_name = "Deep of Night Goal"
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
    """EXPERIMENTAL (not yet tested in game). only mode, goal wins: Deep of Night wins needed."""
    display_name = "Deep of Night Goal Wins"
    range_start = 1
    range_end = 30
    default = 5


class DeepOfNightGoalDepth(Range):
    """EXPERIMENTAL (not yet tested in game). only mode, goal depth: win a run at this depth or deeper."""
    display_name = "Deep of Night Goal Depth"
    range_start = 1
    range_end = 5
    default = 3


class DeepOfNightChecklist(_Named, Choice):
    """EXPERIMENTAL (not yet tested in game). only mode: "Deep of Night: Defeat <Nightlord>" checks, one per
    Nightlord Deep of Night can roll (the seven base Nightlords; Harmonia and Straghess too with forsaken_hollows). nightlords_and_everdark adds one per Everdark
    Sovereign. Deep of Night picks the Nightlord at random, so the last entries can take many runs. Filler-safe:
    every entry can hold progression, since any run may roll it (the logic treats them as always reachable)."""
    display_name = "Deep of Night Nightlord Checklist"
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
    goal: Goal
    goal_boss_count: GoalBossCount
    forsaken_hollows: ForsakenHollows
    dlc_nightlords: DLCNightlords
    dlc_nightfarers: DLCNightfarers
    dlc_map_content: DLCMapContent
    starting_nightfarer: StartingNightfarer
    nightfarer_items: NightfarerItems
    starting_expedition: StartingExpedition
    everdark_checks: EverdarkChecks
    everdark_unlocks: EverdarkUnlocks
    remembrance_checks: RemembranceChecks
    remembrance_fight_checks: RemembranceFightChecks
    remembrance_chapter_items: RemembranceChapterItems
    remembrance_unlocks: RemembranceUnlocks
    chalice_unlocks: ChaliceUnlocks
    garb_unlocks: GarbUnlocks
    field_boss_checks: FieldBossChecks
    night_boss_checks: NightBossChecks
    night_bosses_count_as_field: NightBossesCountAsField
    evergaol_boss_checks: EvergaolBossChecks
    event_checks: EventChecks
    milestone_thresholds: MilestoneThresholds
    second_tier_milestones: SecondTierMilestones
    rise_count_checks: RiseCountChecks
    field_boss_count_checks: FieldBossCountChecks
    night_boss_count_checks: NightBossCountChecks
    evergaol_count_checks: EvergaolCountChecks
    church_checks: ChurchChecks
    flask_count_checks: FlaskCountChecks
    map_info_level: MapInfoLevel
    nightfarers_per_nightlord: NightfarersPerNightlord
    expedition_checks: ExpeditionChecks
    expedition_checks_per_run: ExpeditionChecksPerRun
    expedition_permits_first: ExpeditionPermitsFirst
    expedition_check_spots: ExpeditionCheckSpots
    pinned_layouts: PinnedLayouts
    starting_weapon: StartingWeapon
    ability_locks: AbilityLocks
    skill_unlocks: SkillUnlocks
    ultimate_unlocks: UltimateUnlocks
    passive_unlocks: PassiveUnlocks
    skill_lock_exempt: SkillLockExempt
    relic_mode: RelicMode
    relic_builds: RelicBuilds
    relic_build_murk_cost: RelicBuildMurkCost
    relic_build_purchase_limit: RelicBuildPurchaseLimit
    relic_starting_groups: RelicStartingGroups
    starting_art_unlocks: StartingArtUnlocks
    armory: Armory
    armory_pool_mode: ArmoryPoolMode
    armory_murk_percent: ArmoryMurkPercent
    armory_kinds: ArmoryKinds
    armory_families: ArmoryFamilies
    armory_groups: ArmoryGroups
    armory_rarities: ArmoryRarities
    armory_category_rarities: ArmoryCategoryRarities
    armory_check_expansion: ArmoryCheckExpansion
    armory_bundles: ArmoryBundles
    armory_weapons: ArmoryWeapons
    armory_weapon_rarity: ArmoryWeaponRarity
    armory_items: ArmoryItems
    armory_talismans: ArmoryTalismans
    armory_starting_unlocks: ArmoryStartingUnlocks
    armory_starting_slots: ArmoryStartingSlots
    armory_slot_items: ArmorySlotItems
    armory_main_hand: ArmoryMainHand
    armory_slot_mode: ArmorySlotMode
    armory_weapon_slots: ArmoryWeaponSlots
    armory_talisman_slots: ArmoryTalismanSlots
    armory_item_slots: ArmoryItemSlots
    armory_loadout_reset: ArmoryLoadoutReset
    armory_equip_murk: ArmoryEquipMurk
    armory_equip_prices: ArmoryEquipPrices
    armory_equip_price_percent: ArmoryEquipPricePercent
    check_budget: CheckBudget
    budget_nightlord_checks: BudgetNightlordChecks
    budget_non_goal_nightlord_checks: BudgetNonGoalNightlordChecks
    budget_include_remembrances: BudgetIncludeRemembrances
    sovereign_sigil_items: SovereignSigilItems
    shifting_earth_sigils: ShiftingEarthSigils
    sovereign_sigils_per_item: SovereignSigilsPerItem
    merchant_checks: MerchantChecks
    merchant_listing_mode: MerchantListingMode
    merchant_pool_size: MerchantPoolSize
    merchant_offers: MerchantOffers
    merchant_ap_items: MerchantApItems
    merchant_ap_price: MerchantApPrice
    bazaar_ap_items: BazaarApItems
    bazaar_ap_price: BazaarApPrice
    bazaar_stock_listings: BazaarStockListings
    wandering_merchant_ap_items: WanderingMerchantApItems
    wandering_merchant_ap_price: WanderingMerchantApPrice
    shop_hints: ShopHints
    orb_ap_items: OrbApItems
    orb_ap_offer_chance: OrbApOfferChance
    church_flask_reward: ChurchFlaskReward
    church_check_percent: ChurchCheckPercent
    church_replaced_percent: ChurchReplacedPercent
    replaced_church_stays_empty: ReplacedChurchStaysEmpty
    orb_ap_progression: OrbApProgression
    orb_ap_scale_merchant: OrbApScaleMerchant
    scarab_check: ScarabCheck
    scarab_pickups: ScarabPickups
    expedition_chest_pickups: ExpeditionChestPickups
    buried_treasure_pickups: BuriedTreasurePickups
    murk_cache_amount: MurkCacheAmount
    skip_tutorial: SkipTutorial
    death_link: DeathLink
    coop_mode: CoopMode
    coop_max_players: CoopMaxPlayers
    coop_kills_rule: CoopKillsRule
    coop_split_choices: CoopSplitChoices
    party_profiles: PartyProfiles
    level_unlocks: LevelUnlocks
    level_unlock_mercy: LevelUnlockMercy
    level_unlock_mercy_placement: LevelUnlockMercyPlacement
    level_checks: LevelChecks
    expedition_check_scope: ExpeditionCheckScope
    expedition_check_difficulty: ExpeditionCheckDifficulty
    progression_on_hard_bosses: ProgressionOnHardBosses
    basement_counts_as_hard: BasementCountsAsHard
    formidable_reveal: FormidableReveal
    castle_basement_checks: CastleBasementChecks
    castle_rooftop_checks: CastleRooftopChecks
    set_piece_checks: SetPieceChecks
    set_piece_progression: SetPieceProgression
    set_piece_roles: SetPieceRoles
    night_boss_flask_role: NightBossFlaskRole
    restore_cleared_rewards: RestoreClearedRewards
    set_piece_replaced_percent: SetPieceReplacedPercent
    event_check_list: EventCheckList
    libra_checks: LibraChecks
    condemned_count_checks: CondemnedCountChecks
    enemies_felled_checks: EnemiesFelledChecks
    enemies_felled_step: EnemiesFelledStep
    deep_of_night: DeepOfNight
    deep_of_night_depth_model: DeepOfNightDepthModel
    deep_of_night_start_depth: DeepOfNightStartDepth
    deep_of_night_depth_limit: DeepOfNightDepthLimit
    deep_of_night_depth_floor: DeepOfNightDepthFloor
    deep_of_night_check_types: DeepOfNightCheckTypes
    deep_of_night_win_checks: DeepOfNightWinChecks
    deep_of_night_loss_penalty: DeepOfNightLossPenalty
    deep_of_night_goal: DeepOfNightGoal
    deep_of_night_goal_wins: DeepOfNightGoalWins
    deep_of_night_goal_depth: DeepOfNightGoalDepth
    deep_of_night_checklist: DeepOfNightChecklist
    hero_builder: HeroBuilder
    hero_builder_access: HeroBuilderAccess
    allow_locked_hero_abilities: AllowLockedHeroAbilities
    hero_builder_parts: HeroBuilderParts
    hero_rebuild_cost: HeroRebuildCost
    hero_rebuild_token_source: HeroRebuildTokenSource
    hero_rebuild_token_count: HeroRebuildTokenCount
    hero_rebuild_bazaar_stock: HeroRebuildBazaarStock


# Sections of the options page / generated YAML (WebWorld.option_groups).
OPTION_GROUPS = [
    OptionGroup("Goal and DLC", [Goal, GoalBossCount, ForsakenHollows, DLCNightlords, DLCNightfarers, DLCMapContent]),
    OptionGroup("Start and maps", [StartingNightfarer, NightfarerItems, StartingExpedition, PinnedLayouts,
                                   MapInfoLevel, SkipTutorial]),
    OptionGroup("Nightlord checks", [EverdarkChecks, EverdarkUnlocks, NightfarersPerNightlord, RemembranceChecks, RemembranceFightChecks,
                                     RemembranceUnlocks, RemembranceChapterItems]),
    OptionGroup("Map checks", [FieldBossChecks, NightBossChecks, NightBossesCountAsField, EvergaolBossChecks,
                               EventChecks, EventCheckList, LibraChecks, ChurchChecks, ChurchFlaskReward,
                               ChurchCheckPercent, ChurchReplacedPercent, ReplacedChurchStaysEmpty, ScarabCheck,
                               ScarabPickups, ExpeditionChestPickups, BuriedTreasurePickups]),
    OptionGroup("Shops and orb cards", [MerchantChecks, MerchantListingMode, MerchantPoolSize, MerchantOffers, MerchantApItems, MerchantApPrice, WanderingMerchantApItems,
                                        WanderingMerchantApPrice, BazaarApItems, BazaarApPrice, BazaarStockListings,
                                        ShopHints, OrbApItems, OrbApOfferChance, OrbApProgression, OrbApScaleMerchant]),
    OptionGroup("Milestones", [MilestoneThresholds, SecondTierMilestones, FieldBossCountChecks, NightBossCountChecks, EvergaolCountChecks, FlaskCountChecks,
                               RiseCountChecks, CondemnedCountChecks, EnemiesFelledChecks, EnemiesFelledStep]),
    OptionGroup("Expedition checks and budget", [ExpeditionChecks, ExpeditionChecksPerRun, ExpeditionPermitsFirst, ExpeditionCheckSpots,
                                                 ExpeditionCheckScope, CheckBudget, BudgetNightlordChecks,
                                                 BudgetNonGoalNightlordChecks, BudgetIncludeRemembrances]),
    OptionGroup("Difficulty and routing", [ExpeditionCheckDifficulty, ProgressionOnHardBosses, BasementCountsAsHard,
                                           FormidableReveal, CastleBasementChecks, CastleRooftopChecks]),
    OptionGroup("Shifting Earth and night rewards (experimental)", [SetPieceChecks, SetPieceProgression,
                                                                    SetPieceRoles, SetPieceReplacedPercent,
                                                                    NightBossFlaskRole, RestoreClearedRewards],
                start_collapsed=True),
    OptionGroup("Rewards", [MurkCacheAmount, SovereignSigilItems, SovereignSigilsPerItem, ShiftingEarthSigils]),
    OptionGroup("Relics, vessels and garbs", [RelicMode, RelicBuilds, RelicBuildMurkCost, RelicBuildPurchaseLimit,
                                          RelicStartingGroups, StartingArtUnlocks, ChaliceUnlocks, GarbUnlocks], start_collapsed=True),
    OptionGroup("Loadout (experimental)", [StartingWeapon, AbilityLocks, SkillUnlocks, UltimateUnlocks, PassiveUnlocks,
                                           SkillLockExempt, Armory, ArmoryPoolMode, ArmoryMurkPercent, ArmoryKinds,
                                           ArmoryFamilies, ArmoryGroups, ArmoryRarities, ArmoryCategoryRarities,
                                           ArmoryCheckExpansion, ArmoryBundles, ArmoryWeapons, ArmoryWeaponRarity,
                                           ArmoryItems, ArmoryTalismans, ArmoryStartingUnlocks, ArmoryStartingSlots,
                                           ArmorySlotItems, ArmorySlotMode, ArmoryWeaponSlots, ArmoryTalismanSlots,
                                           ArmoryItemSlots, ArmoryMainHand, ArmoryLoadoutReset, ArmoryEquipMurk,
                                           ArmoryEquipPrices, ArmoryEquipPricePercent], start_collapsed=True),
    OptionGroup("Hero Builder (experimental)", [HeroBuilder, HeroBuilderAccess, HeroBuilderParts,
                                                AllowLockedHeroAbilities, HeroRebuildCost, HeroRebuildTokenSource,
                                                HeroRebuildTokenCount, HeroRebuildBazaarStock], start_collapsed=True),
    OptionGroup("Deep of Night (experimental)", [DeepOfNight, DeepOfNightDepthModel, DeepOfNightStartDepth,
                                                 DeepOfNightDepthLimit, DeepOfNightDepthFloor, DeepOfNightCheckTypes,
                                                 DeepOfNightWinChecks, DeepOfNightLossPenalty, DeepOfNightGoal,
                                                 DeepOfNightGoalWins, DeepOfNightGoalDepth, DeepOfNightChecklist],
                start_collapsed=True),
    OptionGroup("Pain (difficulty)", [LevelUnlocks, LevelUnlockMercy, LevelUnlockMercyPlacement, LevelChecks],
                start_collapsed=True),
    OptionGroup("Co-op (experimental)", [CoopMode, CoopMaxPlayers, CoopKillsRule, CoopSplitChoices, PartyProfiles], start_collapsed=True),
]

# Ready-made setups (WebWorld.options_presets). Anything not listed keeps its default.
OPTION_PRESETS = {
    "Short (Heolstor only)": {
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
