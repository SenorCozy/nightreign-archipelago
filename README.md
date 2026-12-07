# Nightreign Archipelago

**0.0.132 alpha candidate for Windows.** Play Elden Ring Nightreign expeditions as an Archipelago player, with in-game checks, item unlocks and a separate save for each seed. Solo runs use the offline game. The candidate includes the Armory, expedition map, optional merchant item badges, fresh-save Hold shortcuts, and offline Deep of Night rating tracking.

## Install and play

**[Download the 0.0.132 Windows player ZIP](https://github.com/SenorCozy/nightreign-archipelago/raw/refs/heads/alpha-download-0.0.132/downloads/NightreignAP-0.0.132.zip)** · [SHA-256 checksum](https://github.com/SenorCozy/nightreign-archipelago/blob/alpha-download-0.0.132/downloads/SHA256SUMS.txt)

1. Install the Windows Steam game, Archipelago 0.6.8 and me3. Extract the player ZIP and run **Install.bat**. If you downloaded this repository instead, run **player/Install.bat**.
2. Restart Archipelago Launcher. For a new room, use **Options Creator → Elden Ring Nightreign** or edit the player YAML. Select **Generate**, then **Host** the generated room ZIP. If you already have a room, use the host's address, port and assigned slot name.
3. Open **Nightreign Client** and connect. Use **/buildmods** when your seed or desired native menu requires it, then **/launch**. The companion tells you when to choose **Continue**.

The [complete Windows setup guide](player/PLAY.md) walks through prerequisites, what each person installs, hosting or joining, the first save, reconnecting, optional helpers, troubleshooting and uninstall. The [options guide](ALPHA-OPTIONS.md) explains campaign sizes, Armory bundles and the settings that change the feel of a run. The [feature guide](player/FEATURES.md) covers individual systems.

## Alpha testing

Offline tests on the .131 gameplay build verified Armory pot delivery and two weapon selections through menu reopening, reconnect and landing. The Great Hollow overlay showed two grouped night arenas with named possible encounters. The Gladius test preserved goal and reward receipts on reconnect. Version .132 updates the options presentation and player documentation. A clean spare-PC playthrough remains open, as do automatic Great Hollow floor filtering and the native Deep of Night results display. Shared-slot co-op is experimental.

## Develop

- `apworld/nightreign/` is the source of the shipped world, including the Python companion. Python 3.12 can verify the packaged world with `python tools/build_world.py --check`. Run `python tools/build_world.py` to package changes.
- `client/` contains the current Rust native-client development source. The player DLL includes expedition pouch binding and the offline Everdark schedule fix. See the [native build notes](client/BUILD.md).
- `player/` contains the ready-to-install distribution, F9 pause, the optional PopTracker pack, credits and licenses. The packaged world SHA-256 is `f4843b26487bd7ca01c8fbbcfab41c748573f76a994f35ddfb6b5401f38ec3cd`. The distributed client DLL SHA-256 is `b987a0c9fdbbcbfa8a026dc11195d4ece5cbd75e17a6dac9064aa44dffd3cb84`. Its Rust dependency diagnostic paths use a generic build directory.

With the game closed, run `python tools/test_player_installer.py` on Windows for an installer smoke test in temporary directories. The spare-PC acceptance test is to install from this tree, generate and host through Launcher, confirm a clean first connection, then play and reconnect on the same slot. Record which checks fired, whether receipts were applied once and whether F9 worked. Report the package version, options and steps needed to reproduce an issue.

## Sharing the alpha

Please share the official release link so players can find the current build and setup guide. If you plan to mirror the ZIP, include it in a modpack, or publish a modified build, a heads-up in a GitHub issue would be appreciated.

Project code is [0BSD](LICENSE). Bundled components retain their own licenses. See [credits](player/CREDITS.md).
