# Choosing your options

In Archipelago Launcher, open **Options Creator** and choose **Elden Ring Nightreign**. Choose your settings before the host generates the room. In a multiworld, each player can send the host their own options file.

## Ways to play

**For a first campaign**, try [Short-First-Seed.yaml](https://github.com/SenorCozy/nightreign-archipelago/releases/download/v0.0.143/Short-First-Seed.yaml). Heolstor is your goal, with about 80 places to find items along the way. To design your own campaign, start with what you want to spend your expeditions doing.

| If you want to… | Try these settings |
|---|---|
| Hunt a few bosses of your choice | Set **Goal** to **Defeat a number of bosses** and pick a **Goal Boss Count**. Each different Nightlord or Everdark Sovereign counts once. Lower **Check Budget** for a smaller item hunt between fights. |
| Play the full campaign | Keep the default goal of all seven base Nightlords followed by Heolstor. Leave **Check Budget** at 0 to keep all enabled checks. For an Everdark campaign, choose **All Everdark Sovereigns, then Heolstor**. |
| Explore between boss fights | Enable checks for activities you enjoy, such as church flasks, map events or Remembrances. Add field boss milestones to earn items for your running total. Use the map settings under **Difficulty and routing** to choose how much guidance you get. |
| Build a loadout over several runs | Enable **Armory** and pick unlocked gear with `/armory` before an expedition. **Themed Armory Bundles** lets one check unlock a kit. Leave **Armory Check Expansion** at 0 to add gear without adding locations. |
| Play a custom Nightfarer | Enable **Hero Builder** and choose which parts can be mixed. For example, give Wylder Duchess's Restage while keeping his own movement and starting weapon. Save the template in the Hold, quit to desktop, then use `/launch` in the client. For custom relic effects, enable **Relic Mode**. Both builders are experimental. |
| Climb Deep of Night | Choose **Expeditions and Deep of Night** to unlock it during a regular campaign. For a dedicated climb, choose **Deep of Night only**, then set a win count or target depth. The dedicated mode is experimental. |

**Playing with friends:** In an Archipelago multiworld, you can each play your own game and find items for one another. To play Nightreign expeditions together in a single Archipelago slot, use experimental shared-slot co-op. Each PC needs Seamless Co-op. The [setup guide](player/PLAY.md) covers the requirements.

## A good first seed

This seed ends when you beat Heolstor and has about 80 checks. On a WebHost running this world, select **Short first seed (Heolstor, about 80 checks)**. On desktop, download **Short-First-Seed.yaml** from the release, change the player name and put it in the generator's **Players** folder. To enter the same settings in Options Creator, use these values:

| Group | Option | Set it to |
|---|---|---|
| Campaign mode and victory | Goal | Heolstor only |
| Campaign length | Check Budget | 80 |
| Campaign length | Budget Nightlord Checks | 20 |
| What counts as a check | Everdark Checks | Off |
| What counts as a check | Remembrance Checks | Off |
| Milestones and pickups | Field Boss Count Checks | 5 |
| Milestones and pickups | Night Boss Count Checks | 3 |

If you own Forsaken Hollows and want to use it, also turn on **Forsaken Hollows DLC** in the first group.

If you edit the YAML by hand, the same settings are:

```yaml
goal: heolstor
check_budget: 80
budget_nightlord_checks: 20
everdark_checks: false
remembrance_checks: false
field_boss_count_checks: 5
night_boss_count_checks: 3
```

## The five groups that matter most

### 1. Game and content

Do you own Forsaken Hollows, and which parts of it do you want? If you don't own it, leave it off.

### 2. Campaign mode and victory

**Campaign Mode** sets what kind of runs you play:

| Mode | What you play |
|---|---|
| Expeditions only | Normal expeditions |
| Expeditions and Deep of Night | Both. Deep of Night opens when you find its item. Beating a Nightlord there counts the same as beating them in an expedition |
| Deep of Night only | Every run is Deep of Night. It has its own goals. Experimental |

**Goal** sets how you win. From shortest to longest, roughly:

| Goal | You need to beat |
|---|---|
| Defeat a number of bosses | However many you choose |
| Heolstor only | Heolstor |
| All base Nightlords | The seven base Nightlords |
| All base Nightlords, then Heolstor | Those seven, then Heolstor. This is the default |
| All Everdark Sovereigns, then Heolstor | Every Everdark Sovereign, then Heolstor |

Deep of Night only uses **Deep of Night Goal** instead: win a number of runs, win at a certain depth, or beat every Nightlord on a list. Deep of Night picks its Nightlords at random, so the list can take a long time.

### 3. Campaign length

**Check Budget** is the main control. Set it to the number of checks you want, and the seed trims down to about that many. Leave it at 0 to keep everything you turned on.

More checks means more to find. It doesn't change what you need to beat.

| Setup | Checks |
|---|---:|
| The first seed above | 80 |
| Default settings | 363 |
| Default settings plus Armory with themed bundles and 100% check expansion | 454 |

**Expedition checks** are extra rewards placed around the map during runs. If you use a budget, **Budget Nightlord Checks** sets how many there are. If you don't, use **Expedition Checks**.

### 4. Your start

Choose your first Nightfarer and whether the others are items you have to find. You can also randomize your first expedition and starting weapon. Those two are experimental.

### 5. Features

These are the big optional systems:

| Feature | What it adds |
|---|---|
| Armory | Find weapons, talismans and items, then bring them on expeditions |
| Relic Mode | Build your own relics instead of relying on the ones you're given. Experimental |
| Hero Builder | Mix abilities, movement and looks from different Nightfarers. Mixed builds need [extra tools](player/PLAY.md#hero-builder). Experimental |

**Turning on the Armory?** Turn on **Themed Armory Bundles** too, so some checks give you a whole kit. Set **Armory Check Expansion** to 0 unless you want the Armory to make the seed longer.

## Everything else

| If you want to... | Look in |
|---|---|
| Turn types of checks on or off | What counts as a check |
| Show more or less on the map, or make important items harder to reach | Difficulty and routing |
| Lock skills, ultimates or Remembrances behind items | Character progression |
| Get checks for totals, such as 10 field bosses | Milestones and pickups |
| Buy Archipelago items from shops | Merchants, Bazaar and orb cards |
| Change church flasks and Shifting Earths | Churches, Shifting Earths and events |
| Limit which gear appears, or make it cost Murk | Armory rules and rentals, Armory catalog and slots |
| Change how many relics you can build | Relic Builder |
| Set how Deep of Night depth works | Deep of Night depth and rewards |
| Choose which parts Hero Builder can mix | Hero Builder |
| Play one slot with friends, or share deaths | Co-op and DeathLink |

The last group, **Advanced YAML settings**, can only be changed by editing the exported file.

## Options that need extra setup

Leave these alone unless you've done the setup for them. Each one is covered under **Optional helpers** in the [setup guide](player/PLAY.md#optional-helpers-for-the-bazaar-menu-and-seeded-layouts), except Hero Builder and co-op, which have their own sections.

| Option | Needs |
|---|---|
| Small Jar Bazaar AP Items | esdtool, then `/buildmods` |
| Pinned Map Layouts: Same layout per expedition | NightreignRandomizerHelper.dll |
| Shifting Earth Objective Rewards that replace the normal reward | `/buildmods`, plus esdtool for the Crater anvil |
| Night Boss Flask Role with replaced rewards | `/buildmods` |
| Hero Builder mixed builds | Windows x64 .NET 10 runtime and .NET Framework 4.x. Install.bat supplies the Smithbox libraries. |
| Co-op | Seamless Co-op on every PC |

## Tips

- **Deep of Night, win at a depth:** with Fixed depth, set Starting Depth to at least your target. Otherwise generation stops and tells you what to change.
- **More Armory gear than checks:** set Armory Reward Pool to Fill to Murk target. It picks gear to fit the seed. Everything selected can run out of room.
- **Playing with other games:** field boss, night boss, church and event checks mostly depend on what the map rolls, so they never hold items anyone needs to finish.
