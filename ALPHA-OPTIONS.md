# Choosing a Nightreign campaign

Start with the mode, goal and the kind of rewards you want. Each player can customize their YAML before generation. The campaign sizes below were measured with the .131 player rules.

### Using Options Creator in 0.0.132

In Archipelago Launcher, open **Options Creator** and select **Elden Ring Nightreign**. The first four Nightreign sections cover the decisions most players should make before their first export.

1. **Campaign and victory** sets what counts as a win, which modes you can enter, and whether you own the DLC.
2. **Campaign size** sets the check budget and which checks that budget includes.
3. **Starting character, expeditions and map** sets your first departure and how much the map reveals.
4. **Armory rewards** sets whether gear can drop, whether one reward can unlock a themed kit, whether the world can add checks for gear, and whether equips cost Murk.

Continue to the check families or character build sections to choose activities. Open the catalog, slot, milestone and price sections when you want to tune a system you enabled. Experimental Hero Builder and co-op settings come near the end. The final **Advanced YAML settings** section lists four dictionary options. Desktop Creator 0.6.8 directs you to edit their values in the exported YAML.

Export one YAML per player and give it to the host before generation. The ZIP also includes a starter YAML you can copy and edit. A fresh Creator form uses the world's defaults. The shipped starter and the four named web presets are separate starting points. Existing rooms retain the settings chosen at generation.

### Major decisions, in review order

| Order | Question for the seed designer | Choices and consequences |
|---|---|---|
| 1 | What campaign can the player enter? | Choose ordinary expeditions, ordinary plus Deep of Night, or Deep only. Decide DLC availability separately for expeditions, Nightfarers and map content. The starter YAML is offline solo, base game, ordinary expeditions. Shared-slot co-op is a separate experimental configuration outside the solo alpha test. |
| 2 | What ends the campaign? | Ordinary goals include Heolstor, the seven base Nightlords, all seven plus Heolstor, the Everdarks plus Heolstor, or a chosen number of distinct bosses. Deep-only campaigns use wins, a win at a target depth, or a Nightlord checklist. The starter YAML asks for the seven base Nightlords plus Heolstor. |
| 3 | How much play should a seed ask for? | Choose the goal and check families before setting a check budget. A larger pool gives players more discoveries. The goal determines when they can finish. Decide whether expedition checks belong to each Nightlord or share a global pool, and whether repeat victories on different Nightfarers count. The packaged Short preset targets 80 checks and Classic targets 200. The starter YAML has its budget off. Armory expansion can add expedition checks after budget trimming. |
| 4 | What is available on the first departure, and what opens later? | Choose the starting Nightfarer and expedition, whether other Nightfarers are items, how Everdarks open, and how players access Shifting Earths. For Deep, choose fixed depth, depth unlock items, or a rating earned through play. Those produce different campaigns even with the same win goal. |
| 5 | What actions deserve a check? | Choose the main activities: Nightlord wins, named field/night/Evergaol bosses, churches, map events, Shifting Earth objectives, Remembrances, expedition assignments, pickups, shops and orb cards. A named check pays for one particular encounter. A milestone pays at a specified lifetime total. An expedition assignment pays for an eligible action on a run. The same kill can satisfy more than one. |
| 6 | What should finding an item feel like? | Decide the role of gear, Murk and progression in the pool. For the Armory choose individual finds, themed kits, or the mixture produced by fill mode with bundles enabled. Independently choose whether equipping unlocked gear is free or costs Murk for one expedition. Equipping unlocked gear is free by default. |
| 7 | How much of the character build should AP control? | Vanilla starting gear, Armory additions, collectible skills or arts, relic crafting, vessels and Hero Builder offer different degrees of control. Decide whether level caps, skills or ultimates can gate basic combat. The starter YAML uses vanilla starting weapons and relics and leaves ability locks and Hero Builder off. Mixed abilities still need targeted live testing. |
| 8 | How much should the game reveal, and how hard can required progression be? | Choose what the map reveals, from no markers through category, exact check, or item and recipient. Decide whether progression can require hard bosses and whether a church or set piece keeps its native reward alongside the AP check. The template shows full map information and keeps church flasks. A required difficult fight or a lost flask changes the experience more than a price adjustment. |

### Medium decisions once the campaign is set

| Area | What to settle |
|---|---|
| Armory catalog and carrying capacity | Choose weapons, goods and talismans, then family or rarity filters. Choose category-specific or shared slots, how many gear unlocks players start with, whether signature weapons can be replaced and whether free loadouts persist after an expedition. The player YAML keeps free selections across runs. Paid rentals reset after a run. |
| Armory reward distribution | `armory_pool_mode: fill` aims for a Murk percentage. `counts` samples configured quantities per gear category. `all` includes the whole eligible selection and needs enough room. `armory_bundles` groups gear after catalog selection. `armory_check_expansion` controls how many expedition checks generation may add. |
| Expedition routing | Choose fresh or repeatable layouts, which spots are eligible for assignments, how many assignments a run offers and whether unlocks get priority. Decide how castle basement and rooftop encounters fit the route. |
| Merchants and orbs | Treat ordinary stock purchase checks, dedicated AP shop listings and boss-orb reward cards as three choices. Decide which merchants participate and whether orb cards can carry progression. Dedicated AP listings can be configured separately from ordinary purchase checks. |
| Map objectives and milestones | Select which Shifting Earth objectives, Libra events and Remembrance fights count. Decide which objectives add, replace or later restore native rewards. Choose milestone tracks and whether a night boss also advances the field-boss count. |
| Deep of Night | Choose start and maximum depth, which depth/win milestones give checks, and whether the checklist includes Everdarks. For rating-based seeds, set loss penalties and depth-floor protection. |
| Hold progression and crafting | Choose how Remembrance chapters, garbs and vessels open. For relic crafting, choose allowed effects and how extra builds are earned. For Hero Builder, choose available parts and whether an individual ability can arrive before its Nightfarer. |

### Minor tuning after a test seed feels right

- **Payouts and prices.** Murk per cache, AP listing prices, rental prices by rarity, relic-build cost, and Sigils per reward. Revisit affordability after changing the proportion of Murk Caches.
- **Frequency and stock.** Orb offer chance and card count, merchant listings per shop, pickup milestone counts, and which fraction of churches carry or replace rewards.
- **Thresholds.** Exact field-boss, night-boss, flask, rise and Evergaol totals; enemy kills per milestone; early level-unlock allowance for seeds using level caps.
- **Convenience and hints.** Skip tutorial, hint Bazaar items on inspection, and fine-tune what formidable encounters reveal. DeathLink is a separate opt-in for a multiworld.

### Armory bundles at the same check count

One check is one AP location. It can send one bundle containing several permanent gear unlocks. In fill mode the generator splits pieces out of larger kits when it needs more individual rewards to reach the Murk target. Themed kits and individual finds can therefore coexist in the same seed.

Packaged .131 single-player YAML, generator seed 20261206, same campaign goal and base checks, 15% Murk target in fill mode. The gear columns count placed reward items. Starting gear and other AP items are outside those columns. A repeat on the packaged .132 world confirmed 363 checks for both the starter and bundled fill with expansion at zero, with 344 and 54 Murk Caches respectively. Both rooms generated and passed the beatability check.

| Armory setup | Checks | Kit rewards | Individual gear rewards | Murk Caches |
|---|---:|---:|---:|---:|
| Off (current player template) | 363 | 0 | 0 | 344 |
| Fill, individuals, expansion 0 | 363 | 0 | 286 | 54 |
| Fill, bundles, expansion 0 | 363 | 91 | 195 | 54 |
| All, bundles, expansion 0 | 363 | 91 | 0 | 249 |
| Fill, bundles, expansion 100 | 454 | 91 | 272 | 68 |
| Fill, individuals, expansion 100 | 661 | 0 | 539 | 99 |

In the 363-check bundled fill run, the 91 kits contained 344 gear unlocks. The other 195 arrived individually. One Nox Armory reward unlocked Ant's Skull Plate, Nox Flowing Hammer and Nox Flowing Sword together. In the bundled all run, all 539 placed gear unlocks arrived through 91 kits, so gear drops were less frequent and Murk drops more frequent. All six generations passed the generator's beatability check. These are generator results for one seed. The live ArmoryPages test covered selecting individual unlocked weapons, reconnecting and expedition delivery.

**Proposed starter Armory settings.** Enable the Armory, keep free equips, use fill with themed bundles, and set Armory check expansion to zero. This gives the starter campaign both memorable kit rewards and frequent gear discoveries. Players can opt into this setup when generating a seed.

### Generated campaign sizes

Packaged .131, solo, generator seed 20261206. Counts below are AP locations. They measure available checks, independently of how many the player needs to finish the goal. All listed configurations generated and passed the generator's beatability check.

| Configuration | Checks |
|---|---:|
| Deep only, fixed Depth 1, one-win goal and one win check, optional tracks off | 1 |
| Ordinary expeditions, base game, one-boss goal, optional checks off | 8 |
| Compact ordinary seed with an eight-check expedition pool and a budget of 30 | 30 |
| Short web preset | 80 |
| Current starter YAML | 363 |
| Classic web preset (200 budgeted + 174 Remembrance checks outside its budget) | 374 |
| Everything web preset | 494 |
| Everything plus DLC, Remembrance fights, purchase checks for garbs and merchants, three of each pickup check, and Armory fill with themed bundles and expansion 100 | 688 |
| Same large configuration with all eligible Armory entries placed individually and expansion 100 | 1,227 |

Outside Deep-only mode the eight base boss locations are always present. Deep-only also generated an archive with zero checks and an accessibility warning when its last win check was disabled. This is a degenerate setup. The budget slider spans 0–1,000. Zero disables trimming, some checks are retained regardless of budget, and Armory expansion can add checks afterward. The 1,227-check seed is a verified example rather than an exhaustive maximum; it uses the Everything preset's ordinary milestone settings.
