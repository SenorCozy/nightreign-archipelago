# Nightreign Archipelago

Play **Elden Ring Nightreign** as part of an [Archipelago](https://archipelago.gg) randomizer. Expeditions, Nightfarers and gear become items you have to find. Beating bosses, visiting churches and finishing map events can send an item to you or another player in your room.

**[Download the latest version](https://github.com/SenorCozy/nightreign-archipelago/releases)** | [Setup guide](player/PLAY.md) | [Ways to play and recommended options](ALPHA-OPTIONS.md#ways-to-play) | [Feature list](player/FEATURES.md)

This is an alpha for Windows. Solo play is the main mode. Co-op and Hero Builder are experimental.

## How it works

With the default settings, you start with one Nightfarer and one expedition. You unlock more as the room finds items.

As you play, the mod sends checks for things like:

- defeating Nightlords, field bosses, night bosses and Evergaol bosses
- taking a church's flask charge
- clearing map events
- finishing Remembrance steps
- reaching totals, such as 5 field bosses

You pick which of these count when you set up a seed. A short seed has about 80 checks. The default has 363.

Solo runs are offline. Each seed has its own save, and your normal save isn't touched.

## What you need

- **Elden Ring Nightreign** on Steam for Windows. The Forsaken Hollows DLC is optional.
- **[Archipelago 0.6.8](https://github.com/ArchipelagoMW/Archipelago/releases/tag/0.6.8)**
- **[me3](https://github.com/garyttierney/me3/releases)**, the mod loader. Install it before this mod.
- **Only for Hero Builder mixed templates:** the Windows x64 .NET 10 runtime and .NET Framework 4.x. Install.bat includes the other libraries it needs.

## Install

1. Open Nightreign normally once, reach the title screen, then quit.
2. Download the player ZIP from [Releases](https://github.com/SenorCozy/nightreign-archipelago/releases) and extract all of it.
3. Run **Install.bat**.
4. Restart Archipelago Launcher. You should see **Nightreign Client** in the list.

To update, run the new version's Install.bat the same way. Your seed saves are kept.

## Start a seed

1. For a short solo campaign, download **Short-First-Seed.yaml** from the release, change `name: YourName` and place it in **Players**. To create your own settings instead, open **Options Creator** in Archipelago Launcher and choose **Elden Ring Nightreign**. Enter a name, pick your options and export the file. The [options guide](ALPHA-OPTIONS.md) has settings for a good first seed.
2. **Hosting:** put everyone's exported files in Archipelago's **Players** folder. Choose **Generate**, then **Host**, and pick the new room ZIP.
   **Joining:** send your file to the host. They'll give you an address to connect to.
3. Open **Nightreign Client** and connect using the name you entered.
4. Type `/launch`, then choose **Continue** at the title screen.

The [setup guide](player/PLAY.md) covers troubleshooting, the optional in-game menu and uninstalling.

## Known issues

- After an offline Deep of Night run, the results page may say "An error has occurred. Closing results." On tested wins, Archipelago credited the goal and depth checks before this message appeared.
- Some borrowed Hero Builder abilities don't show all of their usual effects on screen. The [setup guide](player/PLAY.md#hero-builder) has details.
- A Nightreign update can stop the mod from loading until the mod is updated too.

Found something else? [Open an issue](https://github.com/SenorCozy/nightreign-archipelago/issues) with the version, what happened, and your exported options file. The newest `NightreignClient` file from Archipelago's `logs` folder helps too.

## For developers

| Folder | What's there |
|---|---|
| `apworld/nightreign/` | The Archipelago world and the Nightreign Client (Python) |
| `client/` | The in-game part of the mod (Rust). See the [build notes](client/BUILD.md) |
| `player/` | Everything that goes in the player ZIP |
| `tools/` | Build and test scripts |

`python tools/build_world.py` packages the world. Add `--check` to compare the packaged copy with the source. On Windows with the game closed, `python tools/check_player_candidate.py <Archipelago source folder> --with-game` runs the release checks from an Archipelago Python environment.

## Sharing and license

Please link here rather than re-uploading, so people get the current version. If you want to mirror it or include it in a modpack, opening an issue first would be appreciated.

The project's code is [0BSD](LICENSE). Bundled components have their own licenses, listed in the [credits](player/CREDITS.md). Hero Builder includes Andre.SoulsFormats from Smithbox, which is GPL-3.0; its license and a link to its source are in `player/hero-runtime/`.
