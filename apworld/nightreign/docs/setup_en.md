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
     you just press Continue. Pinned layouts use the same template workflow with a separate account-bound `.nrap` file.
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

## Co-op (experimental)

A party of 2-3 players (the default cap; `coop_max_players` in the YAML) can play **one** slot together. Generate
it with `coop_mode: shared_slot` (Death Link must be off). Everyone needs the **same co-op package**: the same
APWorld, in-game client and Seamless Co-op version. The client checks this and pauses (it never starts a pause
mid-expedition) with the exact difference if not. `/coop report` prints it for the host.

1. **Seamless Co-op is a separate mod. Download it yourself** from its Nexus Mods page (Nightreign Seamless Co-op
   by Yui). Unzip it so that `nrsc.dll`, `nrsc_settings.ini` and the `locale` folder sit together in
   `%LOCALAPPDATA%\NightreignAP-coop\seamless\SeamlessCoop\`, or set `NIGHTREIGN_AP_SEAMLESS` to that `nrsc.dll`.
   Don't run its own launcher: `/launch` starts it.
2. Every player connects their own Nightreign Client to the **same slot** and types `/launch`. The co-op save is
   this seed's own file, named `NR0000.ap<seed tag>`. Continue loads your character.
3. One player types `/coop host`: the host is the one who picks the expedition at the table. Everyone types
   `/coop name <name>`.

Co-op commands: `/coop` (party, host, pooled counts, build check), `/coop report`, `/coop name`, `/coop seat`,
`/coop level on|off|default` (your own Level Unlocks for this seed), `/coop sync` (catch up now),
`/coop resume <old name>` (you copied your save from another PC: type it before `/launch` so no reward is paid
twice), `/coop fresh` (see below), and for the host `/coop kick <name>` and `/coop allow <name>`. The overlay shows `Party 2/3` and who's away.

If this seed's save is already on the PC the first time the client connects (you copied it, or reinstalled the
companion), Murk, Shifting Earth and Sovereign Sigil payouts wait. Type `/coop resume <the name you played as>` if
you played that save before, here or on another PC, or `/coop fresh` if you never did. Checks and items work
meanwhile.

In co-op, checks, kills and milestones are shared; every reward reaches every player's own game, and you spend
only your own Murk. F9 pause, Death Link and fixed layouts are off. With `coop_split_choices` (on by default) each
player sees their **own** share of the AP shop listings and orb AP cards, so nobody buys or picks the same one:
work together. Level Unlocks can differ per player (`party_profiles`, `/coop level`).

## Tracker

A PopTracker pack ships alongside the release (`NightreignAP-PopTracker-<version>.zip`). Put it in PopTracker's
`packs` folder and connect with its AP button.

## Troubleshooting

- "waiting for the in-game client": the game wasn't started with `/launch`, or it's still loading.
- If the overlay causes problems, set `overlay = 0` in `%LOCALAPPDATA%\NightreignAP\nr_ap_client.ini`.
- Logs:
  - in-game client: `%LOCALAPPDATA%\NightreignAP\nr_ap_client.log`
  - Archipelago client: Launcher → Open Logs → `NightreignClient_*.txt`
