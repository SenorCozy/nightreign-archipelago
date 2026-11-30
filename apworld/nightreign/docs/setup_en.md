# Elden Ring Nightreign Archipelago: setup

## Requirements

- Elden Ring Nightreign (Steam). The Forsaken Hollows DLC is optional (`forsaken_hollows` option).
- Archipelago 0.6.8 or newer.
- ModEngine 3 (me3): run `me3_installer.exe` from me3's official GitHub releases
  (https://github.com/garyttierney/me3/releases). It installs to `%LOCALAPPDATA%\Programs\garyttierney\me3\`, where
  the installer and client find it. Install it before opening the Archipelago Launcher, or restart the Launcher
  afterwards. A zip unpacked to `%LOCALAPPDATA%\Programs\me3\` also works; for another folder set the
  `NIGHTREIGN_AP_ME3` environment variable to the full path of `me3.exe`.
  me3's installer turns on its crash reporting (`crash_reporting = true` in
  `%LOCALAPPDATA%\Programs\garyttierney\me3\config\me3.toml`), which sends reports to an online error-reporting
  service. The Nightreign AP installer turns it off (it changes only that line and keeps a backup,
  `me3.toml.before-nightreignap`); run it with `-KeepMe3CrashReporting` to leave it on.
- Optional, not included: esdtool (for the `/buildmods` Bazaar menu) and thefifthmatt's
  NightreignRandomizerHelper.dll (for `pinned_layouts: seeded`). See "Optional helpers" in PLAY.md.
- The Nightreign AP release zip (in-game client, pause mod, apworld, installer).

## Install

1. Close Nightreign.
2. Unzip the release anywhere and double-click `Install.bat`. It copies:
   - the in-game client and its settings to `%LOCALAPPDATA%\NightreignAP\`
   - the pause mod to `%LOCALAPPDATA%\NightreignAP\nrpause\`
   - `nightreign.apworld` to Archipelago's `custom_worlds` folder
3. Restart the Archipelago Launcher.

`Uninstall.bat` removes it again. Your per-seed saves are kept unless you ask for them to be removed.

## Generate a game

1. Fill in `Nightreign-AP-template.yaml` (every option is explained in it), or use the options page and one of
   its presets.
2. Put the YAML in Archipelago's `Players` folder with everyone else's, then **Generate** in the Launcher.
   Nightreign is a custom world, so generate locally. You can host the result locally or upload it to
   archipelago.gg.

## Play

1. Launcher → **Nightreign Client** → enter the server address, then your slot name.
2. Type `/launch`. Nightreign starts through me3 with a save just for this seed.
   - **Just Continue (0.0.123).** On the first `/launch` the client installs the shipped base template (one fresh
     "Nightfarer" in the Roundtable Hold, no personal data), bound to your Steam account, and every new seed save
     starts from it as the seed's starting Nightfarer. Change the name in game under System > Network > Player Name.
   - **No template (it couldn't be installed): choose New Game, not Continue.** The game copies your normal character
     into the first slot of every new seed save (nothing writes to your own `NR0000.sl2`), and Continue would load that copy; the client
     then pauses and asks you to return to the title. New Game makes this seed's character and starts the tutorial.
     With `skip_tutorial` on, the client marks it cleared: quit to the title and choose Continue. When the character
     reaches the Roundtable Hold the client saves it as your Archipelago template, so later seeds start from it and
     you just press Continue. (Seeds with pinned layouts don't use the template and need New Game each time.)
   - **Every later seed: just Continue.** With the game closed, the client removes the copy of your normal character
     from the template and from each new seed save made from it (verified, with a `.pre-clean` backup; on any
     problem the save is left as it was). `/cleansaves off` (or `clean_seed_saves = 0` in
     `%LOCALAPPDATA%\NightreignAP\companion.ini`) turns this off.
3. Keep the client open while you play. It applies unlocks and sends checks every couple of seconds. Kills made
   while it's closed are caught up when it reconnects.

Useful client commands: `/map` (map page), `/checks` (progress), `/armory`, `/relics`, `/overlay`, `/layout`,
`/mapinfo`.

In game:

- **F9** pauses.
- **F8** shows or hides the Archipelago overlay.

## Tracker

A PopTracker pack ships alongside the release (`NightreignAP-PopTracker-<version>.zip`). Put it in PopTracker's
`packs` folder and connect with its AP button.

## Troubleshooting

- "waiting for the in-game client": the game wasn't started with `/launch`, or it's still loading.
- If the overlay causes problems, set `overlay = 0` in `%LOCALAPPDATA%\NightreignAP\nr_ap_client.ini`.
- Logs:
  - in-game client: `%LOCALAPPDATA%\NightreignAP\nr_ap_client.log`
  - Archipelago client: Launcher → Open Logs → `NightreignClient_*.txt`
