# Nightreign Archipelago

A Windows Archipelago world and in-game client for Elden Ring Nightreign. Earn checks during expeditions, receive unlocks in game and play on a separate modded save. The current player baseline is **0.0.129, solo and experimental shared-slot co-op**. A fresh-PC install and a complete campaign on that installation are still awaiting player verification.

This branch contains the **0.0.130 solo alpha candidate** for local testing. It includes the Armory and expedition overlay from 0.0.129, adds corner badges to eligible ordinary merchant items after a local icon build, and enables the Dresser and Collector Signboard on a fresh AP save. Offline solo Deep of Night records rating changes and rank protection in the local journal. The native offline score dialog still needs separate UI work.

## Play

1. Extract the repository ZIP, or clone this repository. Install Archipelago 0.6.8 and me3 as described in the [player guide](player/PLAY.md).
2. Close Nightreign, run **player/Install.bat** and restart Archipelago Launcher.
3. In Launcher, open **Options Creator**, select **Elden Ring Nightreign**, choose your options and save a player YAML in **Players**. A [generic example](player/Nightreign-AP-template.yaml) is included.
4. Select **Generate**, then **Host** and choose the new `AP_…zip` from Archipelago's output directory. Open **Nightreign Client** and connect using the host address, port and YAML slot name.
5. When your options need per-seed game changes, run `/buildmods` in the connected client before launching. Wait for the result, then run `/launch`. Play solo, offline from the official game servers. The bundled pause mod uses **F9**.

The [feature guide](player/FEATURES.md) describes optional tools and per-seed features. The [player guide](player/PLAY.md) covers updates, troubleshooting, save isolation and uninstalling.

## Develop

- `apworld/nightreign/` is the source of the shipped world, including the Python companion. Python 3.12 can verify the packaged world with `python tools/build_world.py --check`. Run `python tools/build_world.py` to package changes.
- `client/` contains the current Rust native-client development source. The player DLL includes expedition pouch binding and the offline Everdark schedule fix. See the [native build notes](client/BUILD.md).
- `player/` contains the ready-to-install distribution, F9 pause, the optional PopTracker pack, credits and licenses. The packaged world SHA-256 is `ab1c75025772e00860e26bf92bd1ecb255b132f0254a1670fd79c6050f85a35a`. The distributed client DLL SHA-256 is `9eb0f92a38b1baae2af83f6effefab417059686c61d9377a1a18905ea32dbc51`. Its Rust dependency diagnostic paths use a generic build directory.

With the game closed, run `python tools/test_player_installer.py` on Windows for an installer smoke test in temporary directories. The spare-PC acceptance test is to install from this tree, generate and host through Launcher, confirm a clean first connection, then play and reconnect on the same slot. Record which checks fired, whether receipts were applied once and whether F9 worked. Report the package version, options and steps needed to reproduce an issue.

Project code is [0BSD](LICENSE). Bundled components retain their own licenses. See [credits](player/CREDITS.md).
