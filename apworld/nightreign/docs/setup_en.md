# Elden Ring Nightreign Archipelago: setup

## Requirements

- Elden Ring Nightreign (Steam). The Forsaken Hollows DLC is optional (`forsaken_hollows` option).
- Archipelago 0.6.8 or newer.
- ModEngine 3 (me3), from its official GitHub releases, unpacked to `%LOCALAPPDATA%\Programs\me3\` (or set the
  `NIGHTREIGN_AP_ME3` environment variable to the path of `me3.exe`).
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
