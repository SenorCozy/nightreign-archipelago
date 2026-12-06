# What works out of the box, and what needs extra tools

Nightreign AP ships no game files. Everything below "Works out of the box" runs from the release zip alone
(Archipelago + me3 + this mod). A few extras are built **on your machine, from your own game files**, with free
tools you download yourself; we don't bundle them (they're game data, or their licences don't allow it or aren't settled).

## Player test notes

0.0.127 uses the Starting Nightfarer setting when Hero Builder is enabled. Named starters and both random pools follow the same rules in newly generated rooms.

0.0.126 prepares the starting model and kit for Revenant, Ironeye and Executor on supported fresh Wylder templates.

0.0.125 combines the solo player client and experimental shared-slot co-op. The same installer supports both modes. See PLAY.md for the two-PC setup.

0.0.123: no New Game step: the release includes a base template (one fresh "Nightfarer" in the Roundtable Hold, made on an unused Steam account, no personal data); on the first `/launch` the client binds it to your Steam account and installs it as your Archipelago template (never over an existing one), so every seed is just Continue; new seed saves start as the seed's starting Nightfarer with their default equipment (not yet for Ironeye, Revenant or Executor); `/launch` finds the right save folder when a PC has several Steam accounts (the one Steam is logged into) and says Continue whenever the seed save comes from the template; quitting to the title or desktop mid-run is recorded in `/results` as "quit out (Day N, ...)" and, for Deep of Night with the `ap_rating` model, counts as a loss at that day; the Deep of Night card reads "(limit 3)" with one unlocked depth.
0.0.124: a seed save made from your own template is bound to the Steam account you play on (a PC with two Steam accounts no longer gets "Failed to load save data"); the installer turns off me3's crash reporting (`crash_reporting = false` in me3.toml, backup kept; `-KeepMe3CrashReporting` to leave it on).

0.0.122: an Empty Hero Builder skill or ultimate slot keeps the Nightfarer's own one instead of disabling it (PC 2: Wylder had no skill or ultimate with `ability_locks: off`); the Builder opens pre-filled with the Nightfarer's own parts; only Ability Locks / Skill and Ultimate Unlocks can lock an ability, and the client says when a lock is set or released; with `skip_tutorial` the Archipelago template is now saved once the new character reaches the Roundtable Hold (it was given up during the tutorial); the overlay's progress line stays pinned at the top (DLL); the Starting Expedition help says the default is a fixed Tricephalos; the PopTracker pack is named for this version.

0.0.121: generation no longer fails with "Not enough filler items for excluded locations" when a YAML has more Armory/relic/sigil items than guaranteed checks: the generator lets just enough filler-only checks (field bosses first, then Evergaols, night bosses, churches, ...) hold useful items, never progression, and logs a warning with the count. Your own exclude_locations and the unverified DLC Remembrance steps stay filler-only.

0.0.120: after the first seed on a PC (one New Game, which creates your Archipelago template), every new seed is just Continue: with the game closed the companion removes the game's copy of your normal character from the template and from each new seed save made from it (checked by reading it back, `.pre-clean` backup, left unchanged on any problem; `/cleansaves off` turns it off). Not yet tested in game.

0.0.119: setup fixes from the first fresh-PC test. Install.bat and `/launch` find me3 from its official installer; `/launch` without `/buildmods` prints a plain line instead of an error; the optional helpers (esdtool, NightreignRandomizerHelper.dll) are explained in PLAY.md; the Options Creator shows readable choice names and Pinned Map Layouts sits near the top; the Armory no longer clears a pick on quit to title + Continue, and Armory items (goods) are given by the companion once the expedition has loaded (untested live); the in-game client log no longer fills up while the game window is minimised; the PopTracker pack is rebuilt for the current checks.

0.0.118: an Empty Hero Builder slot keeps the stock ability (so a build with one unlocked ultimate and the other slots Empty can be applied); the in-game client shows the Deep of Night info card offline (not yet tested in game); the EXPERIMENTAL opt-in `scarab_check` (first scarab talisman pickup is a check; passed a lab test); and an Armory note when an item pick has to wait for the next Hold load.

0.0.117 redesigns the relic builder page (per-slot fragment search, legal-completion filtering in rules mode, live preview), adds the EXPERIMENTAL `relic_mode: relic_builder_super_free` (not yet tested in game), and lets the companion accept the current in-game Hero Builder panel (header version 4), which had been read-only.

0.0.116 adds a Deep of Night companion: a result history of your finished expeditions (map page and `/results`), a depth choice for the next runs (`/depth` or the map page), the Deep of Night menu row re-opened right after a save reload, and the next depth and score on that menu row. These passed a lab session on 2026-11-27 (the menu row text was checked offline only). `deep_of_night: only` with its goals and Nightlord checklist is new and EXPERIMENTAL: not yet tested in game.

0.0.115 adds Pain: Level Unlocks, Enemies Felled milestones, offline Deep of Night with depth options, and lighter overlay rendering (no GPU wait on every frame). These passed isolated lab tests on 2026-11-27; they still need a full campaign on this build.

The expedition map uses witnessed church flask pickups to choose which possible layout to draw. Two nearby pickups should each leave a visited church marker. The layout can still be uncertain until later encounters identify it.

On a normal offline AP launch, the companion prepares the Everdark target list in the Hold. Separate Items shows variants whose permits you own. Follow Base requires access to the base target and its defeat. The offline lab verified permit filtering and departure. A victory and reconnect are still awaiting player verification on this build.

## Works out of the box
| Feature | Notes |
| --- | --- |
| Checks: field / night / evergaol bosses, events, churches, counts, Everdark, remembrances | in-game client DLL |
| Item locks: expeditions, Nightfarers, Shifting Earth, Deep of Night, skill/ult locks | in-game client DLL |
| AP items in the castle, Spirit Shelter and Wandering Merchant shops | named "<item> for <player>" |
| AP cards in dormant power orbs (`orb_ap_items`) | named, no slot, no effect |
| Church flasks as checks; `church_flask_reward: replace` | replace takes the church's charge back (max and current flasks - 1); your last charge is never emptied |
| Player position on the expedition map and mini-map | Uses the floating-origin offset when the DLL can establish a world position. The marker clears during uncertain transitions and returns when tracking recovers. In an expedition, prolonged loss of position displays a warning. |
| Named church identification | Uses the pickup position, including a recent position captured at the start of that flask interaction. If the site cannot be identified, the player keeps the native charge and the named check stays open for a later visit. |
| Armory loadouts on the web page (`/armory`), per-category limits, loadout reset | applied at expedition start |
| In-game overlay (log, progress, mini-map), DeathLink, companion map page (`/map`) | the header says "AP client offline" when the client is closed |
| Difficulty / routing (0.0.74): expedition checks on formidable bosses (`expedition_check_difficulty`, `progression_on_hard_bosses`), Day-2 red-boss reveal on the map (`formidable_reveal`), castle basement / rooftop counts, Shifting Earth set-piece checks, event picks + Libra split, Night's Condemned counts | untested live; tiers from the game's map data |
| Per-church roles (`church_flask_reward: mixed`), Remembrance unlock modes, relic vessels as items (`chalice_unlocks`), rules-on relic builder, in-overlay options window (F5), One player / no tutorial popups by default, Collector Signboard enabled | 0.0.80-0.0.84; churches, reveal, castle, One player verified live 2026-11-23 |
| Pause hotkey (nrpause, MIT, included) | |
| Pain: Level Unlocks (`level_unlocks`, mercy, `level_checks`) | 0.0.115; cap held under mashed confirm in the lab 2026-11-27. The grace prompt is optional (`/buildmods`) |
| Enemies Felled milestones (`enemies_felled_checks`, `enemies_felled_step`) | 0.0.115; counter matched the results screen exactly in the lab 2026-11-27 |
| Deep of Night offline + options (`deep_of_night`, depth models, depth/win checks) | 0.0.115 (experimental); solo Deep of Night loaded offline at depths 1 and 3, a win was credited, lab 2026-11-27. The DLL patches the menu's offline refusal in memory only |
| Result history (`/results`, map page), depth choice (`/depth`, map page), fast Deep of Night row re-open | 0.0.116; lab 2026-11-27: `/depth 1` gave a Depth 1 run, the row returned at once after quit-to-title, history matched `/stats` with no duplicates after a reconnect |
| `deep_of_night: only` goals (`deep_of_night_goal`, `_goal_wins`, `_goal_depth`) and `deep_of_night_checklist` | 0.0.116, EXPERIMENTAL: generation tests only, not yet tested in game |

## Optional: the Bazaar menu (`/buildmods`)
The Small Jar Bazaar gets **Archipelago Armory** (pick your loadout in game), **Archipelago Shop** (the
`bazaar_ap_items` slots, for Murk) and **Change Nightfarer**.
- With no native menu build, use the web page for Armory picks. Buying seeded Bazaar AP listings requires the native menu. A slot with Armory off and zero Bazaar AP listings shows the ordinary Bazaar.
- Needs: **esdtool** (ESDLang by thefifthmatt, https://github.com/thefifthmatt/ESDLang; it has its own terms, so
  this release doesn't include it). Unzip it to `%LOCALAPPDATA%\Programs\esdtool`. It needs **oo2core_6_win64.dll** next to it;
  `/buildmods` copies it from your Elden Ring folder if you own Elden Ring, otherwise copy it there yourself.
- Then, with the game closed: `/buildmods` in the Nightreign client (about a minute), then `/launch`.

## Seed-specific reward changes

Connect to the intended room and slot before using `/buildmods`. A seed that replaces Shifting Earth or night-boss rewards needs its own local event package. The same command builds cleanup for AP shop purchases when there are dedicated listings. A cleanup-only warning leaves purchases functional and can leave a placeholder in your inventory. Read each build result before launching. Use `/launch` directly on subsequent sessions with the completed packages.

## Optional: pinned layouts (`pinned_layouts: seeded`)
Fixed map layouts per seed use thefifthmatt's Nightreign Randomizer helper (`NightreignRandomizerHelper.dll`,
Nexus Mods, Elden Ring Nightreign mod 277). This release doesn't include it: download it yourself and put it in
`%LOCALAPPDATA%\NightreignAP\nrhelper\`. Without it, layouts are random as in vanilla (the mod still detects them).

## AP compass icons
Starting with player candidate 0.0.109, `/buildmods` also builds four compass icons from the player's local Nightreign menu archives and the artwork in the APWorld. The game supplies the compression library. The next `/launch` loads the completed icon package. The client logs an error if a build fails. A launch without the icon package can still display the native placeholder.

## Local player candidate 0.0.128

The native Armory supports themed bundles, rarity filters, two weapon pages and optional per-expedition weapon prices. Weapon pricing is off by default. In paid mode, the weapon stays unlocked after its rental expires. Configure prices with armory_equip_prices and armory_equip_price_percent. The 0.0.129 update below covers expedition consumable delivery.

The offline Visual Codex dialog shows recent expedition results. Open Result History in the F5 overlay for the full local list. The native online replay and favorites screen is a separate feature. Garb purchase checks, vouchers, goblet unlocks and starting-art relics are available in the world options. Fixed merchant stock retains the ordinary item art.

## Local player candidate 0.0.129

Wylder can start with an Armory Fire Pot stack in his expedition pouch. One throw consumes one pot. On verified solo vanilla layouts the overlay tracks duplicate landmark clears individually. Repeated bosses can advance physical site milestones while a named encounter check pays once.

With Forsaken Hollows map content enabled, the Great Hollow supports separate checks for the first crystal resonance, the Great Crystal shatter and the favor pickup. The companion uses Great Hollow coordinates and can filter map markers by elevation. The local Signboard builder supports a seed with only Great Hollow unlocked.

Optional pickup checks cover scarab talismans and items collected from expedition or buried chests. Buried chest lids can also award a milestone on opening, before anyone picks up the contents.

## Local solo alpha candidate 0.0.130

Fresh AP saves enable Change Garb and Collector Signboard in the Hold menu. Seed options still control the available outfits, Shifting Earth permissions and currency.

At the Check and Full map information levels, eligible ordinary merchant stock can show a small compass on its original item portrait in both the grid and the detail panel. Run `/buildmods` and relaunch to load the artwork. The companion restores the ordinary portrait after the purchase check clears.

In solo AP-rating Deep of Night, the companion shows the rating change, resulting total and any rank protection. Each observed concealment at Depth 3 or higher adds 100 points on a win or 200 on a loss. The native offline results dialog and its emblem still use the stock game display.

## Local solo alpha candidate 0.0.131

The Great Hollow map shows one marker per night-boss arena. Hover over it at Check or Full detail to see the possible encounters. Purple indicates a possible check and gold indicates a confirmed open check. Hollow landmarks with named boss checks now use the field-boss icon. Generic DLC markers with no associated checks are hidden. A manual elevation selection filters the arena entries before they are grouped.

Switching Armory pages updates only the shop fields that changed. The companion rebuilds the page after a failed write or a new game session.
