# Nightreign Archipelago

An [Archipelago](https://archipelago.gg) randomizer for **Elden Ring Nightreign** on Windows. Your expeditions, Nightfarers and gear become items in a multiworld. Bosses, churches, map events and milestones become checks that send themselves while you play.

> **Alpha · 0.0.132.** Solo play is the tested path. Shared-slot co-op is experimental.

**[⬇ Download the 0.0.132 player ZIP](https://github.com/SenorCozy/nightreign-archipelago/raw/refs/heads/alpha-download-0.0.132/downloads/NightreignAP-0.0.132.zip)** · [SHA-256](https://github.com/SenorCozy/nightreign-archipelago/blob/alpha-download-0.0.132/downloads/SHA256SUMS.txt) · [Setup guide](player/PLAY.md) · [Options guide](ALPHA-OPTIONS.md) · [Features](player/FEATURES.md)

## What it does

- **The game enforces your unlocks.** The Expeditions menu lists only the expeditions you've received, and Character Selection lists only the Nightfarers you've received.
- **Checks send themselves:**
  - Nightlord and Everdark defeats
  - Remembrance steps
  - field, night and Evergaol bosses
  - churches and map events
  - count milestones such as "Field Bosses Defeated: 5"
- **Each seed gets its own save**, started from a fresh character. Your normal Steam save is never touched, and launching from Steam still gives you vanilla play.
- **Runs offline.** The companion launches the game through me3 in offline mode with EAC off. The Archipelago room handles items and checks.
- **Extras:**
  - Armory: gear you unlock, with optional themed kits
  - a live expedition map showing which spots hold checks
  - optional item badges on merchant listings
  - Roundtable Hold shortcuts on a fresh save
  - Deep of Night depth tracking
  - an F9 pause key
  - an optional PopTracker pack

## Quick start

### You need

| | |
|---|---|
| **ELDEN RING NIGHTREIGN** | Windows Steam edition. Start it once normally and reach the title screen. The Forsaken Hollows DLC is optional. |
| **[Archipelago 0.6.8](https://github.com/ArchipelagoMW/Archipelago/releases/tag/0.6.8)** | On every player's PC and on the PC that generates the room. |
| **[me3 (ModEngine 3)](https://github.com/garyttierney/me3/releases)** | The mod loader. Run `me3_installer.exe` **before** our installer. Our installer turns off me3's online crash reporting; see the setup guide. |

### Install

1. Close Nightreign. Extract the whole player ZIP to a normal folder and double-click **Install.bat**.
2. Restart Archipelago Launcher. **Elden Ring Nightreign** now appears in Options Creator, and **Nightreign Client** appears in the Launcher.

### Play

- **Joining someone's room:** export your YAML from **Options Creator → Elden Ring Nightreign** and send it to the host. They'll give you an address, port and slot name. Then skip to step 3.
- **Hosting your own room:**
  1. Put your YAML in Archipelago's **Players** folder and select **Generate**.
  2. Select **Host** and choose the generated `AP_….zip`.
  3. Open **Nightreign Client** and connect to the room.
  4. Type **`/launch`**. At the title screen, choose **Continue** when the companion tells you to.

`/buildmods` is optional. With the game closed, it adds the in-game Archipelago menu at the Small Jar Bazaar, compass icons and your seed's reward changes. Some parts need a helper tool that isn't bundled; the [setup guide](player/PLAY.md#optional-helpers-for-the-bazaar-menu-and-seeded-layouts) lists them.

The **[full setup guide](player/PLAY.md)** covers:
- what each person installs
- hosting on another PC
- custom Archipelago folders
- your first save and reconnecting
- troubleshooting and uninstalling

## Choosing options

For a first seed, start with the **Short** preset in Options Creator (about 80 checks) or the bundled `Nightreign-AP-template.yaml`. The **[options guide](ALPHA-OPTIONS.md)** walks through the big decisions in order: campaign mode and goal, campaign size, your start, which activities give checks, the Armory, and how much the map reveals.

## Alpha status

| | |
|---|---|
| **Tested offline on .131 gameplay** | Armory delivery and weapon selections survive menu reopening, reconnecting and landing. The Great Hollow overlay shows the grouped night arenas with their possible encounters. Goal and reward receipts survive a reconnect after Gladius. |
| **Changed in .132** | How options are presented, and the player documentation. |
| **Still open** | A clean playthrough on a second PC, automatic Great Hollow floor filtering, and the native Deep of Night results screen. Shared-slot co-op is experimental. |

### Reporting a problem

Open a [GitHub issue](https://github.com/SenorCozy/nightreign-archipelago/issues) and include:
- the package version (for example 0.0.132)
- your YAML or the options that matter
- what you did, what you expected and what happened
- the Nightreign Client log from Archipelago's `logs` folder, if you can

## For developers

| Folder | Contents |
|---|---|
| `apworld/nightreign/` | Source for the shipped world, including the Python companion. Use `python tools/build_world.py` to package it, or add `--check` to compare the packaged world with the source. Needs Python 3.12. |
| `client/` | Rust source for the in-game client. See the [build notes](client/BUILD.md). |
| `player/` | The ready-to-install distribution: installer, F9 pause, PopTracker pack, credits and licenses. |
| `tools/` | Build and test scripts. |

| Shipped file | SHA-256 |
|---|---|
| `player/nightreign.apworld` | `f4843b26487bd7ca01c8fbbcfab41c748573f76a994f35ddfb6b5401f38ec3cd` |
| In-game client DLL | `b987a0c9fdbbcbfa8a026dc11195d4ece5cbd75e17a6dac9064aa44dffd3cb84` |

**Installer smoke test:** with the game closed, run `python tools/test_player_installer.py`. It installs into temporary folders.

**Second-PC acceptance test:**
1. Install from this tree.
2. Generate and host through the Launcher.
3. Confirm a clean first connection.
4. Play and reconnect on the same slot.
5. Record which checks fired, whether each item arrived once, and whether F9 worked.

## Sharing

Please link to this page so players get the current build and setup guide. If you plan to mirror the ZIP, include it in a modpack or publish a modified build, a heads-up in a GitHub issue would be appreciated.

Project code is [0BSD](LICENSE). Bundled components keep their own licenses; see the [credits](player/CREDITS.md).
