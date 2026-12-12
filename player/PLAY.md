# Playing Nightreign Archipelago (alpha)

The game enforces your unlocks. The Expeditions menu only lists expeditions you've received, and Character
Selection only lists Nightfarers you've received. Checks send themselves: Nightlord/Everdark defeats,
Remembrance steps, field/night/Evergaol bosses, churches, map events, and count milestones.

For Everdark targets, connect the Nightreign Client to your room, use `/launch` and open the expedition table in the Hold. The companion prepares the target list automatically using your seed's unlock rules. If the table was already open when a permit arrived, close and reopen it.

For a list of campaign modes, checks and character options, see [Features](FEATURES.md).

## Install on Windows

Use the Windows Steam edition of **ELDEN RING NIGHTREIGN**. Open the game normally once with the Steam account you plan to play, reach the title screen, then quit. Keep Steam running for the modded launch. The base campaign works without The Forsaken Hollows. Enable its options only if you own the DLC.

1. Install **Archipelago 0.6.8** for Windows on the generator/host PC and on each Nightreign player's PC. [Official Archipelago 0.6.8 release](https://github.com/ArchipelagoMW/Archipelago/releases/tag/0.6.8)
2. **me3 (ModEngine 3)**, the mod loader. Download `me3_installer.exe` from me3's official GitHub releases
   (https://github.com/garyttierney/me3/releases) and run it. It installs me3 to
   `%LOCALAPPDATA%\Programs\garyttierney\me3\`, where Install.bat and the client find it. Install me3 before you
   open the Archipelago Launcher, or restart the Launcher afterwards. A me3 zip unpacked to
   `%LOCALAPPDATA%\Programs\me3\` also works. For any other folder, set the `NIGHTREIGN_AP_ME3` environment variable
   to the full path of `me3.exe`.
   - me3's installer turns on me3's crash reporting (`crash_reporting = true` in
     `%LOCALAPPDATA%\Programs\garyttierney\me3\config\me3.toml`), which sends reports to an online
     error-reporting service (Sentry). **Our installer turns it off** if that line is there, and keeps the old file as
     `me3.toml.before-nightreignap`. Install me3 before running our installer, or set the line to
     `crash_reporting = false` yourself. To keep crash reporting on, run the installer with `-KeepMe3CrashReporting`
     or set the line back to `true`.
3. Extract the entire **NightreignAP player ZIP** for your chosen release to a writable folder. If you downloaded the repository instead, use its **player** folder. Close Nightreign and double-click **Install.bat** in the extracted folder. It copies:
   - the in-game client + settings to `%LOCALAPPDATA%\NightreignAP\`
   - the pause mod to `%LOCALAPPDATA%\NightreignAP\nrpause\`
   - the Archipelago base template (a fresh character save, see "Your first seed" below) to
     `%LOCALAPPDATA%\NightreignAP\template-base\`
   - `nightreign.apworld` to Archipelago's `custom_worlds`
4. Restart Archipelago Launcher. **Elden Ring Nightreign** should appear in Options Creator and **Nightreign Client** should appear in the launcher. A separate generator PC needs the same version of `nightreign.apworld` in its Archipelago `custom_worlds` folder. A generator-only PC can copy that file directly.

For an Archipelago install in a custom folder, open PowerShell in the extracted release and run
`powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -ArchipelagoDir "D:\My Archipelago"`.
Choose the folder containing `ArchipelagoLauncher.exe`. If the installer reports it could not find Archipelago,
the DLL and pause files may already be in place. Rerunning after selecting the correct Launcher folder completes setup.
If it reports missing me3, install me3 (step 2) and restart the Archipelago Launcher before entering `/launch`.

Uninstall: **Uninstall.bat** (your seed saves are kept and listed; add `-All` to also remove templates/state).

Modded play uses a separate save per seed and slot. Launching from the companion uses me3 in offline mode with EAC off. Launching normally through Steam uses your vanilla setup. Keep seed saves and backups private. The included template supplies a fresh character. If the template is unavailable, follow the companion's New Game instructions below.

## Optional helpers for the Bazaar menu and seeded layouts
Two optional features use tools by thefifthmatt. They have their own licences, so this release doesn't include
them. Get them from their authors only if you want the feature. The client says when a feature is skipped because
its helper is missing.

| Helper | What it adds | Without it | Where to get it, where it goes |
|---|---|---|---|
| **esdtool** (ESDLang) | `/buildmods` builds the in-game Archipelago menu at the Small Jar Bazaar (Armory pages, the Bazaar AP shop, Change Nightfarer), the Level Unlocks grace prompt, and the Crater anvil reward change (seeds that replace it need esdtool for their reward-change build) | `/buildmods` skips those parts. Use `/armory` (web page) for Armory picks. Bazaar AP listings (`bazaar_ap_items`) can't be bought, so leave that option at 0 | https://github.com/thefifthmatt/ESDLang (Releases). Unzip to `%LOCALAPPDATA%\Programs\esdtool\`. It also needs `oo2core_6_win64.dll` next to it, which `/buildmods` copies from an Elden Ring install if it finds one |
| **NightreignRandomizerHelper.dll** (from "Nightreign Randomizer and Derandomizer") | `pinned_layouts: seeded`: each expedition always rolls the same map layout | Layouts are random every run (`pinned_layouts: unseeded`, the default) | Nexus Mods, Elden Ring Nightreign mod 277. Put `NightreignRandomizerHelper.dll` in `%LOCALAPPDATA%\NightreignAP\nrhelper\` |

`/buildmods` itself is optional. Without esdtool it still builds the AP compass icons and this seed's
reward-change and shop-cleanup events (those need only your game files, except the Crater anvil change). Run it with the game closed and the client
connected to your slot.

## Generate and host a room

If someone else is hosting, give them your player YAML before generation. If they already generated the room, ask for the server address, port, slot name and any password, then skip to connecting.

**Choosing options.** Start with the first five groups in Options Creator: Game and content, Campaign mode and
victory, Campaign length, Your start and Features. You can leave the rest alone. The
[options guide](https://github.com/SenorCozy/nightreign-archipelago/blob/main/ALPHA-OPTIONS.md) has settings for a
good first seed. For desktop, download Short-First-Seed.yaml from the release, change its name field and put it in Players. To customize the same settings manually, follow the options guide.

**Using an older YAML?** It still works, with two differences when you generate a new seed:
- With Hero Builder on, a YAML that doesn't set `hero_builder_access` now gets **With the Nightfarer** (unlocking a
  Nightfarer gives you all their parts). Set `hero_builder_access: legacy` for the old behavior.
- Random or weighted options can roll differently than before with the same seed.

1. In **Archipelago Launcher â†’ Options Creator**, choose **Elden Ring Nightreign**. Enter a unique slot name, such as `WylderAP`. For a first solo game, leave Co-op Mode off. Export the YAML to the **Players** folder of the Archipelago installation that will generate the room. Alternatively, copy **Nightreign-AP-template.yaml** there, rename the file and change the top-level `name: YourName`. The name inside the file is the login name.
2. For a campaign with themed Armory bundles, enable **Armory** and **Themed Armory Bundles**, choose **Fill to Murk target** for **Armory Reward Pool**, and set **Armory Check Expansion (%)** to **0**. In the example YAML, edit the existing values of `armory`, `armory_bundles`, `armory_pool_mode` and `armory_check_expansion`. Free equips are already the default. Choose this before generating.
3. Put one YAML for each intended slot in **Players**. Move unrelated examples out of that folder. In Launcher choose **Generate**. On success, look in the output directory reported by Generate for the room archive named **AP_â€¦zip**. The player download and the generated room archive serve different purposes.
4. Choose **Host** and select the generated room archive. Leave the server running. On the same PC, connect to **127.0.0.1:38281** if the server is using the default port. Otherwise use the port shown in the server window. Players connecting to a host elsewhere use the address and port provided by that host. The Archipelago room handles checks and items while Nightreign itself runs offline.

## Connect, launch and resume

1. Open **Nightreign Client** from Archipelago Launcher. Connect to the room address, enter the YAML slot name when prompted and supply the room password if requested. Verify that the client reports the expected slot joining.
2. With Nightreign closed and the client connected, enter **/buildmods** if your seed requests replacement rewards or shop cleanup, or if you want merchant badges or the in-game Small Jar Bazaar menu. The menu requires esdtool as described above. Wait for the build summary. With the Armory enabled you can also enter **/armory** to choose gear in the browser.
3. Enter **/launch** in that same client. Wait for **connected to the in-game client**, then choose **Continue** at the title screen if prompted to use the shipped template. In the Roundtable Hold, check the starting Nightfarer and expedition before departing. **F8** toggles the Archipelago log. **F5** opens overlay settings.
4. Leave the companion connected during play. To resume later, host the same generated room with its saved server progress, connect using the same slot, enter **/launch** and choose **Continue**. Reusing the room and slot preserves the reward ledger and seed save.

### If setup stops

| Symptom | What to check |
|---|---|
| Nightreign is missing from Launcher or Options Creator | Restart Launcher and confirm `custom_worlds/nightreign.apworld` is in the installation containing the Launcher you started. Use the custom-folder installer command above if needed. |
| Client reaches the server but the slot is refused | Compare the YAML's top-level name with the name in the generated room. Check the host's port and password. Editing a YAML after generation only affects future rooms. |
| Room connects but the game does not open | Check the installer's me3 result, keep Steam open, fully close any existing Nightreign process through the game's Quit menu, and enter `/launch` from the connected companion. |
| Armory browser works but the native Bazaar menu is missing | Check that Armory is enabled for this seed. Install esdtool if you want the native menu. Close the game, reconnect to the slot, rerun `/buildmods`, check its Bazaar result and relaunch. |

### Your first seed: just Continue
The release includes a base template: a save with one brand-new character named **Nightfarer**, already
past the tutorial and standing in the Roundtable Hold. On your first `/launch` without a template, the client writes your Steam account ID into a copy of it (the
`%APPDATA%\Nightreign\<your SteamID64>` folder name; the game won't load a save made for another account) and
installs it as `%LOCALAPPDATA%\NightreignAP\template\NR_AP_template.sl2`. It logs "installed the Archipelago template
for Steam account ...". An existing template (yours, from an earlier version) is never replaced.

At the title screen choose **Continue**: it loads straight into the Roundtable Hold, as the seed's starting
Nightfarer ("this seed's save starts as Recluse"). The title screen's Load Game entry uses the template character name **Nightfarer**. Confirm your playable Nightfarer in the Hold.

If the template can't be installed (several Steam accounts on the PC and Steam not running, or a check fails), the
client says why and the seed takes the New Game step below. To skip the shipped template, put
`shipped_template = 0` in `%LOCALAPPDATA%\NightreignAP\companion.ini`; `seed_save_hero = 0` keeps the template's
Nightfarer in new seed saves.

### No template: choose New Game (once)
Without an Archipelago template, the game builds the new seed save with a copy of your normal
character in its first slot, and **Continue** would load that copy. The client then says "This is your vanilla
character (copied by the game into the new save). Return to the title and choose New Game." and sends nothing.

1. After `/launch`, the client and the overlay say "New seed: at the title screen choose New Game (not Continue)".
   Choose **New Game**. It creates this seed's Archipelago character in the next empty slot (your normal character
   is not changed) and the client logs "New AP character accepted".
2. New Game always starts the game's short tutorial. With `skip_tutorial` on (the default) the client marks the
   tutorial cleared and asks you to quit to the title from the in-game menu and choose **Continue**, which now loads
   your new character in the Roundtable Hold. The skip is experimental: if Continue puts you back in the tutorial,
   play it through. With `skip_tutorial` off, play the tutorial.
3. Once the character is in the Roundtable Hold, stay a few seconds before your first expedition. The client copies
   the save to `%LOCALAPPDATA%\NightreignAP\template\` and says "Saved this character as your Archipelago template:
   future seeds start from it (just press Continue)." It never replaces an existing template. If you leave on an
   expedition first, it skips the copy (that save would carry the run into later seeds) and the next new seed asks
   for New Game again.

### Every later seed: just Continue
Every later seed starts from the template: at the title choose **Continue**. A template made with New Game holds
a copy of your normal character; with the game closed, the client removes the copy of your normal character from the template (when the game closes after the template was saved) and
from each new seed save it makes from the template (at `/launch`, before the game starts), so Load Game lists only
your Archipelago character. It logs "Removed the copy of your normal character from this seed's save". Each edited
file is checked by reading it back (it decrypts, its checksums are valid, the Archipelago character and your Steam
account ID are unchanged); the untouched file is kept next to it as `<name>.pre-clean` (the last three). If any
check fails, the file is put back exactly as it was and the client says so: Continue still loads your Archipelago
character, and Load Game also lists the copy of your normal character (don't pick it; nothing is sent for it).
The client never edits a save while Nightreign is running, and never opens `NR0000.sl2`.

To turn this off (for example if a save ever fails to load), type `/cleansaves off` in the client, or put
`clean_seed_saves = 0` in `%LOCALAPPDATA%\NightreignAP\companion.ini`. `/cleansaves on` turns it back on. To undo
one edit, close the game and rename `<name>.pre-clean` back to `<name>`.

Seeds with pinned layouts (`pinned_layouts: seeded`) don't use the template, so each of those needs New Game. Use
`/maketemplate` (game closed) only to replace the template on purpose.

Client commands:

| Command | What it does |
|---|---|
| `/launch` | Start this seed with its selected Hero Builder template or stock characters. |
| `/launch stock` | Start once with stock characters and keep your Hero Builder selection. |
| `/buildmods` | build local Bazaar dialogue, compass art and the connected slot's reward or shop cleanup events before launch |
| `/maketemplate` | game closed: replace your Archipelago template with this seed's save (the first one is installed or made automatically, see "Your first seed") |
| `/cleansaves on\|off` | remove the copy of your normal character from new seed saves made from the template (default on; saved in `companion.ini`) |
| `/map` | open the map page http://127.0.0.1:38302/ |
| `/layout` | print this run's layout and its check spots |
| `/mapinfo off\|presence\|category\|check\|full` | how much the map page reveals (this session) |
| `/checks` | checks done/remaining by type, plus milestone counters |
| `/receipts` | inspect uncertain Murk and Sigil deliveries after a game restart; the solo guide explains recovery |
| `/relics` | open the relic builder (relic_builder mode) |
| `/armory` | open the Armory: starting loadouts (armory option) |
| `/overlay all\|mine\|on\|off` | in-game overlay: whose messages it shows, show/hide |
| `/game` | in-game client status |

## Map page
When an expedition starts, the client works out which of the game's 520 map layouts you rolled. The page then
shows that run's points of interest at their real positions:
- gold = a spot that still holds a check (with the item and who it's for at `full`)
- green = done this run
- a "You" marker, and the Day 1 / Day 2 night bosses

The `map_info_level` option (or `/mapinfo`) goes from "something here" up to "exactly what and for whom".

## Expedition checks (option `expedition_checks`, Nightlord-locked)
Each expedition can own a set of checks ("Sentient Pest Expedition: Check 03").
- When you start a run of that expedition, the client places some of them (`expedition_checks_per_run`) on that
  run's map: a field boss, an Evergaol, a church or a night boss (`expedition_check_spots`).
- They show in gold on the map page and in the overlay. Clear the spot that run to send the check.
- Die or finish, and the next run of that Nightlord places the rest on its own map.
- Because any run of the expedition can reach them, they can hold anything, including other players' important
  items. Planning your run around them is the point.

## Relic builder (option `relic_mode: relic_builder`, experimental)
`/relics` (or the "Relic builder" link on the map page) opens http://127.0.0.1:38302/relics:
- Pick a relic color and up to 3 effects from your **unlocked effect groups**. You start with a few, and the rest
  arrive as "Relic Effects: <group>" items.
- Each craft uses one **Relic Build**: found as an item, or bought with Murk on the page if the seed allows it
  (`relic_build_murk_cost`).
- The new relic appears in your relic list. Effects that can't share a relic are refused, as in the game.
- Craft in the Roundtable (outside an expedition) to be safe.
- Choose a relic, then search each slot's effects by any word fragments ("fp rest"),
  with a live preview before Craft. In `relic_builder_rules` each slot only offers effects that still leave a legal
  relic, including curses.
- Deep of Night curses follow the effect, as in the game: 49 strong Deep effects (marked â˜  on the page) carry a
  curse, every other effect never does. Pick one Deep relic per colour; a curse picker appears next to each â˜  effect,
  and the builder chooses the game's Deep shell (1-3 effects, 0-3 curses) for you. Rules mode: a â˜  effect needs a
  curse (two curses on one relic must differ). `relic_builder`: curses on â˜  effects are optional. Super Free: any
  curse on any effect.
- `relic_mode: relic_builder_super_free` (experimental): every effect is open from
  the start, duplicates and optional curses are allowed; each craft still uses one Relic Build.

## Armory (option `armory`, experimental)
Other players can send you **Armory unlocks**: weapons (the Blasphemous Blade, a bow...), talismans, and items
(Wending Grace, Pickled Turtle Neck, pots, throwing knives, Small Pouch, Stonesword Key...). Nothing drops on you
mid-run. Instead, `/armory` (or the "Armory" link on the map page) opens http://127.0.0.1:38302/armory, where you
build each Nightfarer's **starting loadout** from what you've unlocked:
- extra right/left-hand weapons, talismans, and up to 10 item stacks (a full stack per slot: 2 pots, 1 Wending
  Grace...)
- limits, `armory_slot_mode: per_category` (default): e.g. 1 weapon, 1 talisman and 1 item per loadout
  (`armory_weapon_slots` / `armory_talisman_slots` / `armory_item_slots`); each "Armory Slot" item raises one of
  them, in turn weapon, talisman, item. `total`: one shared budget (`armory_starting_slots` + "Armory Slot" items)
- in the Bazaar's Archipelago Armory, taking an entry when that kind is full **swaps** it for the one you had;
  taking an equipped entry again puts it back
- with `armory_main_hand: true` an Armory weapon can replace the signature weapon
- `armory_loadout_reset` (default on): every loadout clears when you come back from an expedition, so you pick
  again for each run

Weapons and talismans apply on departure. Once the expedition loads, the companion places the selected Armory consumable stack in an empty pouch slot and reports the slot and quantity. Returning to the title and continuing keeps the loadout. Returning to the Hold clears it when `armory_loadout_reset` is enabled.

Save, and your next expedition starts with that loadout. Each Nightfarer keeps their own. Clear it to go back to
vanilla.

## Tracker (PopTracker)
`NightreignAP-PopTracker-<version>.zip` is a pack for PopTracker (0.25+). Put the zip in PopTracker's `packs`
folder, open "Elden Ring Nightreign AP", and connect with the AP button (server and slot). It shows your
expeditions, Nightfarers, Shifting Earth and other unlocks, plus a board with the checks left per Nightlord,
Remembrance, and check type. Only the checks your seed has are counted. The pack covers every check type,
including Deep of Night, level, Enemies Felled, scarab and Shifting Earth objective checks (Other Checks pin).

## In-game overlay
A small window in the top-left of the game shows the connection status, your check progress, and recent items
you received (green) and checks you sent (gold), plus hints. **F8** shows/hides it. In the client,
`/overlay all` shows every player's messages, and `/overlay mine` goes back to just yours. To turn it off
completely (no hook installed), set `overlay = 0` in `%LOCALAPPDATA%\NightreignAP\nr_ap_client.ini`.
**Options window: F5** (or right-click the log or the map) opens an in-game panel with every overlay setting: log opacity, lines, fade, progress line, text size, map on/off, map opacity, map detail and zoom, the legend, plus a "Reset window positions" button. Changes are saved automatically. Use the mouse while a game menu is open (Esc).

A **mini-map** (during expeditions) shows this run's spots at your exact position (pearl ring = you). Each spot type has its own filled icon: castle with battlements, shield fort, broken-column ruins, wayside cross church (red slash = a church whose flask is replaced by an AP item), great church, horned field boss, red-crowned formidable boss, barred Evergaol, tent camp, Sorcerer's Rise, township, night boss star, horde, event / set piece, DLC spot, merchant. Colours: gold (with a halo) = still holds a check, green = cleared this run or every check there already earned, blue = boss, grey = other. **F7** toggles it, **F6** zooms (whole map, then 2x / 4x / 8x following you). Map detail goes 0 (only you) to 4 (every spot + legend); the legend only lists icons that are on the map, and your seed's `map_info_level` decides what can be shown at all (at `presence` spots carry no type). Drag and resize both windows; positions are remembered (`overlay_layout.txt`). The same settings exist as client commands (`/overlay alpha 0.3`, `lines 10`, `fade 20`, `progress on|off`, `mapdetail 0-4`, `mapalpha 0.3`, `mapsize 300`) and ini keys. The header says **AP client offline** when the Archipelago client isn't connected.

**Hotkeys** are set in `nr_ap_client.ini`: `overlay_key = F8`, `overlay_minimap_key = F7`, `overlay_minimap_zoom_key = F6`, `overlay_options_key = F5`. Use a key name (F1-F24, A-Z, 0-9, Insert, Delete, Home, End, PageUp, PageDown, Pause, NumPad0-9) or a code. Updating the in-game client keeps your ini settings and only adds new ones.

## Pausing
**F9** pauses and unpauses (nrpause by Tom Clark, MIT). Menus don't pause by default. To make the
map/equipment/status/system menus pause too, set those lines to `true` in
`%LOCALAPPDATA%\NightreignAP\nrpause\nrpause.ini`. Solo only.

## Optional campaign rules
- `check_budget` (design may change): a target number of checks. Nightlord-locked expedition checks are spread
  evenly over the Nightlords your goal needs (`budget_nightlord_checks`), and random "any expedition" checks are
  trimmed until the total fits. Remembrances only count if `budget_include_remembrances` is on.
- `merchant_checks: castle_and_shelter | all`: buying a limited item (Wending Grace, Small Pouch, pots...) from the castle merchant or the Spirit Shelter merchant before the final boss is a check (`all` adds the field merchants, filler only).
- **Churches.** `church_checks` + `church_check_percent` (share of the 13 church sites with a check, picked per seed) and `church_flask_reward`: `keep` (AP item + the flask), `replace` (only the AP item: the client takes the charge back), or `mixed` (the seed picks which churches are replaced: `church_replaced_percent`). `replaced_church_stays_empty`: a replaced church never gives its flask again, even after its check ("dead weight" for the whole multiworld). Replaced churches show a red-slashed cross on the mini-map.
- **Difficulty and routing.** `expedition_check_difficulty: any | prefer_hard | hard_only` puts this run's expedition checks on formidable (red) and castle bosses; `progression_on_hard_bosses` puts the checks holding progression there; `basement_counts_as_hard`. `formidable_reveal: game_reveal` (default) keeps a check on a red field boss secret until the game reveals that boss (up close, or for all at the start of Day 2), `marked_from_start`, or `unmarked`.
- **Castle and events.** `castle_basement_checks` / `castle_rooftop_checks` (N bosses defeated in total), `event_check_list` (which random events count), `libra_checks: either | defeat_only | separate`, `condemned_count_checks` (Night's Condemned defeated).
- **Great Hollow map.** With Forsaken Hollows map content enabled, Great Hollow has separate checks for the first Resonating Crystal, shattering the Great Crystal, and taking its favor. When the game reveals a selected crystal, its map marker shows the checks available there. On the browser map, choose an elevation band to inspect overlapping routes. In the companion, use `/mapheight` to show all elevations or `/mapheight <metres>` with a band listed by the map.
- **Shifting Earth objectives.** Use Edit beside Shifting Earth Objective Checks to select individual bosses and pickups. A positive Signboard Sigil cost lets the generator place required items there when Allow Required Items at Shifting Earth Objectives is on. `check_and_power` gives the AP check and native reward. `replaced` substitutes the AP check. `mixed` rolls per objective. Fights keep their native rewards. A replaced Crater anvil becomes ordinary smithing after its check. Replaced Mountaintop, Woods and Great Hollow favors can arrive as AP unlocks. The Noklateo chest behind Astel normally grants one revive for the current expedition. Taking the favor is the pickup check. Using the revive consumes it, and an unused native favor expires at the end. For a check-only chest followed by normal rewards on later expeditions, enable Restore Cleared Expedition Rewards and return to the Hold after AP confirms the check.
- **Night-boss flask rewards.** Night 1 refills flasks. Night 2 refills them and adds capacity. `normal` adds no special check. `check_and_flask` adds one check per night while keeping the rewards. `replaced` adds the checks and keeps refills while suppressing the Night 2 capacity increase. `mixed` rolls per night. An older AP location label calls the Night 1 check "Flask Charge". These checks are separate from church pickups and cumulative boss milestones.
- **Remembrance fights.** `remembrance_fight_checks`: beating each of the 9 Remembrance bosses that appear in Limveld during their chapter (Tunnel Crystalian, Mimic Troll, Cracked Golem, Night Huntsman, Guardians of the Dew, Fallen Mercenaries, Golden Hippopotamus, Stray Bloodhound Knight, Erdtree Avatar) is its own check.
- **Remembrances.** `remembrance_unlocks: vanilla | global | per_nightfarer | per_chapter`: Remembrances become items ("Remembrance Unlock", "<Nightfarer> Remembrance Unlock", or one per chapter); the journal has no Begin button until you have it. A chapter you already started is never blocked.
- **Relic vessels.** `chalice_unlocks: ap_items`: every Urn / Goblet / Chalice / Grail except each Nightfarer's starting Urn is an item ("Chalice: Raider's Goblet"); buying it or its Remembrance no longer unlocks it.
- **Relic builder rules.** The builder makes standard relics (any colour, chalice slots 1-3) and Deep of Night relics (slots 4-6) with 1-3 effects; a curse goes with each curse-bearing (â˜ ) Deep effect. `relic_mode: relic_builder` = no rules: any unlocked effects in any slot, curses optional on â˜  effects. `relic_builder_rules` = only relics the game itself could roll: standard relics fill all three slots from each slot's own effect list, Deep relics take 1-3 Deep effects with a curse on each â˜  effect, no two effects that exclude each other; effects are put in the game's roll order automatically. Curses never need unlocking. Chalice-wide rules (stacking across relics, slot colours) are the game's own when you equip. The page marks effects that don't stack with themselves with âŠ˜ (a second relic with the same effect adds nothing).
- `orb_ap_scale_merchant`: the Scale-Bearing Merchant's talisman orb (also Libra's) offers the AP card too.
- `scarab_check` (experimental, default off): one extra check, "Scarab: Talisman Pickup". The first scarab
  talisman you pick up sends it, once per seed; the talisman stays in your inventory as normal. Killing a scarab or
  letting it escape sends nothing, and afterwards scarab drops are back to normal. Scarabs aren't on every route,
  so this check only holds filler.
- `orb_ap_items: 0-10`: Archipelago cards in dormant power orbs. The next field-boss orb you open offers a card named "<item> for <player>" in place of one normal choice. Choosing it sends the check; it works like a passive (no slot to pick, nothing in your inventory). Skip it and it comes back on a later orb; once every AP card is taken, orbs are normal again. `orb_ap_progression` (default on) lets them hold progression.
- `merchant_ap_items: 0-3` / `bazaar_ap_items: 0-3` (experimental): Archipelago items for sale. The castle and Spirit Shelter merchants (for runes) and the Small Jar Bazaar in the Roundtable Hold (for Murk) each sell that many, listed as "<item> for <player>". Buying one sends the check. Prices: `merchant_ap_price`, `bazaar_ap_price`. `wandering_merchant_ap_items: 0-3` (price `wandering_merchant_ap_price`) does the same at the Wandering Merchant, the field merchant who only shows up on some maps (huts on a raft on the map), so his slots only hold filler/useful items. Nothing in the game files changes: the client borrows a hidden shop entry while the game runs.
- **In-game Archipelago menu (optional, build it once with `/buildmods`; see FEATURES.md for what it needs):** talk to the Small Jar Bazaar in the Roundtable Hold. With the Armory on (or Bazaar AP items in the seed) it offers "Archipelago Armory" (pages for Weapons / Talismans / Items: take an unlocked entry to add it to your current Nightfarer's starting loadout, take it again to remove it), "Archipelago Shop" (the Bazaar AP items, for Murk) and "Change Nightfarer" (the game's Character Selection). Without the Armory or Bazaar AP items it's the normal Bazaar. If you load into the Roundtable as a Nightfarer you haven't unlocked, the client switches you to an unlocked one; if the model still shows the old one, use "Change Nightfarer".
- `pinned_layouts: seeded` (the default `unseeded` keeps fresh random layouts every run): each expedition always rolls the same layout, so you can learn a route. Your slot gets its
  own random expedition seed (different for every player and multiworld), which also fixes scarabs, merchant stock
  and the first circle. It needs **thefifthmatt's NightreignRandomizerHelper.dll**, from his "Nightreign Randomizer
  and Derandomizer" (Nexus Mods 277; download it yourself). Put `NightreignRandomizerHelper.dll` in
  `%LOCALAPPDATA%\NightreignAP\nrhelper\`. The client loads it on `/launch` and keeps your seed save as
  `NR_AP_<seed>_<slot>.nrap`, copied from your existing save the first time.
- `starting_expedition`: start on another expedition; Tricephalos becomes an item.
- `starting_weapon: same_type | any`: each Nightfarer starts expeditions with a different weapon for this seed
  (common/uncommon; `same_type` keeps the weapon class).
- `ability_locks: global`: your Character Skill and Ultimate Art stay on cooldown until you receive the
  "Character Skill" / "Ultimate Art" items. If a locked one still works, try `/abilitymode skill max` (or
  `zero`), and the same for `ult`.
- `ability_locks: per_nightfarer`: each Nightfarer has their own "<Nightfarer>'s Character Skill" / "<Nightfarer>'s Ultimate Art" items, and the lock follows whoever you're playing. `skill_lock_exempt: ["Recluse"]` keeps a Nightfarer's skill always usable.
- `skip_tutorial`: after New Game on your first seed, marks the tutorial cleared (then quit to the title and
  Continue). Experimental; seeds that start from your template have no tutorial.
- **Pain: Level Unlocks.** `level_unlocks`: you can only level up as far as your "Progressive Level
  Unlock" items allow. Every run starts at level 1, and each unlock raises the highest level you may buy by one
  (2 to 15). The Level Up menu stops at your cap even if you hold confirm. `level_unlock_mercy` (0-14, default 5)
  unlocks are guaranteed early: placed in your first-expedition checks (`level_unlock_mercy_placement: early`) or
  given at the start (`start`). `level_checks`: "Highest Level Reached: 2" to 15, only credited up to your cap.
  Optional: run `/buildmods` (game closed) so the Site of Grace shows "Already at highest level" at your cap;
  without it the grace opens the Level Up menu, which won't go past the cap.
- **Enemies Felled milestones.** `enemies_felled_checks` (0-50) and `enemies_felled_step` (kills per
  milestone, default 100): "Enemies Felled Milestone: N" needs N x step kills in total, counted from the same
  "Enemies felled" number the results screen shows. Kills in Deep of Night count too.
- **Deep of Night offline (experimental).** The in-game client lets you depart on The Deep of Night
  offline (solo) and sets its depth. `deep_of_night: off | mixed | only` (off = the "Deep of Night" item only
  unlocks the menu row, as before; mixed = Deep of Night has its own checks and the item unlocks them; only =
  you start with it and the normal expeditions stay locked). `deep_of_night_depth_model`:
  `progressive_items` ("Progressive Depth" items raise the depth by one each, from `deep_of_night_start_depth`
  up to `deep_of_night_depth_limit`), `ap_rating` (a vanilla-style rating: +200 per win, losses by depth and the
  day you fell, `deep_of_night_loss_penalty`, `deep_of_night_depth_floor`), or `fixed`. Checks
  (`deep_of_night_check_types`): "Deep of Night Depth Won: N", "Deep of Night Depth Reached: N" (rating model)
  and "Deep of Night Wins: N" (`deep_of_night_win_checks`). The game rolls the target Nightlord itself, including
  DLC Nightlords and maps if you own the DLC. Known gaps: after a Deep of Night run the results show "An error has
  occurred. Closing results." on the Deep of Night Progress page (your rewards are already given), and the
  Journal's Result History is unavailable offline.
- **Deep of Night info card.** The offline card shows the Archipelago depth, wins and rating in its description.
  The native emblem and score bar can still show the game's defaults. Use the companion's numbers to track your run.
- **Result history and depth choice.** The companion keeps its own result history for every seed:
  type `/results` (or `/results 30`) or see "Result history" on the map page (win or loss, day, enemies felled,
  Deep of Night depth, target Nightlord and map when the in-game client reports them). A run you
  quit (to the title, or to the desktop) is listed too, as "Q1 ... quit out (Day 2, 37 felled / 2 great)": the game
  itself never counts it. It is recorded when the companion next sees you in the Roundtable Hold (after a quit to
  the desktop: at your next launch). With the Deep of Night `ap_rating` model a quit-out lowers the rating like a
  loss on that day. With Deep of Night
  options, `/depth` shows the unlocked depths, `/depth N` plays depth N from your next departure and
  `/depth max` follows the highest unlocked depth (the default); the map page has the same picker. The Deep
  of Night menu row shows the next depth and your wins.
- **`deep_of_night: only` (experimental).** No expedition items; every normal
  expedition row stays locked. `deep_of_night_goal`: `wins` (`deep_of_night_goal_wins` wins), `depth` (win
  once at `deep_of_night_goal_depth` or deeper) or `nightlords` (every checklist entry).
  `deep_of_night_checklist: off | nightlords | nightlords_and_everdark` adds one "Deep of Night: Defeat
  <Nightlord>" check per Nightlord Deep of Night can roll.

## Two PCs sharing one Archipelago slot

Install this player ZIP on both PCs. Each player needs their own Steam account with the same game version
and the compatible Nightreign Seamless Co-op mod by Yui. Place its `nrsc.dll`, `nrsc_settings.ini` and `locale`
folder together under `%LOCALAPPDATA%\NightreignAP-coop\seamless\SeamlessCoop\` on each PC.
Use matching private lobby settings. Solo play uses the default Co-op Mode of Off.

1. On the host PC use one player YAML, choose Shared Slot for Co-op Mode and turn Death Link off. Generate
   in Archipelago Launcher and host the generated room ZIP.
2. Open Nightreign Client from Launcher on both PCs. Use the host address and port (the host can use localhost).
   Both clients enter the same YAML slot name. Give each a distinct `/coop name <name>`, then use
   `/coop host` on the PC that will choose expeditions. Check `/coop report` on both.
3. Type `/launch` on both PCs, choose Continue, and join the host's private party through Seamless.
   Each PC has its own copy of the seed save, named `NR0000.ap<seed tag>`. F9 pause is disabled in co-op.

## Hero Builder

Enable **Hero Builder** when generating the room. The host chooses which parts you can change and how donors unlock. **Appearance** chooses the model. **Movement and dodge** chooses the Nightfarer you must select in the Hold. Starting gear takes effect when you land in an expedition.

**Setup for mixed builds.** Run Install.bat to install the bundled Hero Builder libraries. Mixed builds use the Windows x64 .NET 10 runtime and .NET Framework 4.x. The companion builds each mix from your installed game files and caches it. For a custom Steam installation, set NIGHTREIGN_AP_GAME to the game's Game folder if automatic discovery fails.

1. Open **F5 â†’ Hero Builder** and check the slot name. Choose your parts. You can draft changes during an expedition and use **Discard changes** to get your previous selection back.
2. In the Roundtable Hold, choose **Apply Build**. In token rooms the first build is free. Each additional new build costs one token. To recall a saved build for free, select it and choose **Activate template**.
3. Check **Next launch**, quit Nightreign to desktop, and type `/launch` in the connected companion. Choose **Continue**, then select the movement Nightfarer shown in the editor. For one stock session use `/launch stock`. To keep using stock characters, choose **Return to defaults** in the Hold before quitting.

For example, select Wylder with Duchess's **Restage** and Ironeye's **Single Shot** once those parts unlock. The shot works even if the bow is invisible. Guardian and Executor can borrow Duchess's **Finale** and recover their own ultimate after returning to defaults. Ironeye can use Undertaker's **Confluence** for one free Single Shot and keep his previous charge. His gauge can stay at its previous level without turning pink. Some appearance swaps also have stiff facial animation or misplaced quivers.

The editor shows which combinations your room supports. Ability locks still apply after you select a template.

## Known limitations

If the expedition overlay says it is locating you, move into open terrain until the player marker returns before taking a church flask. If a pickup already triggered the unknown-position message, its named check stays available on a later expedition. For AP shop placeholders, run `/buildmods` with the game closed and then `/launch` to load the cleanup events.

- Shared-slot co-op is experimental.
- Scholar/Undertaker Remembrance steps are checks (DLC), and award filler items. Some
  of their steps only happen on DLC Nightlord expeditions.
- Scale-Bearing deal and Collector Signboard shop checks are planned, not in yet.
- After a Nightreign patch the in-game client may fail to attach until it's updated.
