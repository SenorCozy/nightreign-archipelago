# Build the native client

Use Windows x64, MSVC Build Tools and Rust with the MSVC target. Run the commands below from the `client` directory so Cargo picks up its static CRT configuration. Use Python 3.12 or newer for the dependency preparation step.

The overlay uses hudhook 0.8.3 with one replacement source file for the game's DX12 command queue. Supply a local copy of the [published crate](https://crates.io/api/v1/crates/hudhook/0.8.3/download). An existing Cargo registry cache may already contain `hudhook-0.8.3.crate`.

```powershell
python prepare_hudhook.py C:\path\to\hudhook-0.8.3.crate
$env:CARGO_TARGET_DIR = Join-Path $env:TEMP 'nr-ap-build'
cargo build --release --locked
```

The output is `release/nr_ap_client.dll` under the target directory. Keep development builds separate from the player DLL until tested. The installer uses the copy under `player/nr_ap_client/`.

## 0.0.115 native additions

Lab-accepted on 2026-11-27 and promoted to the player DLL:
- `/level` and `/levelcap`: read the in-run level; cap the game's max level (PlayerCommonParam row 0 +0x6E) for Pain: Level Unlocks. The cap never goes below the live level.
- `/deepnight`: in-memory patch of the expedition menu's offline Deep of Night refusal, plus the offline depth. Original bytes are verified first, the patch can be reverted (`bypass=0`), and it switches itself off if a pattern is missing. The global online check is untouched.
- `/stats`: read-only Enemies felled, win and Deep of Night markers, and the run's depth.
- Overlay performance: `prepare_hudhook.py` also copies `patches/hudhook-0.8.3/renderer/backend/dx12.rs`, `renderer/pipeline.rs` and `util.rs`. The DX12 renderer keeps three frames in flight instead of waiting on the GPU every Present, and skips submission when there is nothing to draw. The mini-map caches its layout and samples the player position at 10 Hz. The boot message-table scan skips uncached and write-combined pages.

The player DLL was built with `RUSTFLAGS="-C target-feature=+crt-static --remap-path-prefix=<home>=C:\build"`. Nine wide ImGui source-path prefixes in diagnostic strings were then rewritten to a same-length neutral user name.

## 0.0.116 native additions

- `/stats` also reports the run's target Nightlord (`target`, `target_row`, `target_name`, from GameDataMan+0xDF/+0xE0), `gdm_mode`, `session_target` (S+0x3e), `session_rating` (S+0x54 >> 8) and `map` (the Shifting Earth terrain flag 7601-7606 that is on). Read-only. Seen live in the Deep of Night lab on 2026-11-27.
- Not included: the lab's Deep of Night results-page patch (`/deepnight?results=`), which is untested in game.

Built the same way as 0.0.115 (`RUSTFLAGS="-C target-feature=+crt-static --remap-path-prefix=<home>=C:\build"`, then the nine wide `C:\Users\<name>\` ImGui prefixes rewritten to `C:\Users\xx\`). Rebuilding the 0.0.115 source this way reproduces the 0.0.115 DLL except for the link timestamp and PDB GUID (28 bytes).

## 0.0.118 native additions

- `/deepnight` info card: offline, the Expeditions dialog deliberately hides the row card while The Deep of Night (row 100) is highlighted (`call IsOnline; test al,al; jne show` at rva 0x9e889c, staging notes `don-panel`). Pattern `DoN_OfflineCardHide` is unique in the game's code, and its call must resolve to the same IsOnline function the refusal sites call; otherwise only the card is disabled (logged) and the rest of `/deepnight` works. `bypass=1` also writes `75` -> `EB` at +7 (always show, the online behaviour), `bypass=0` restores `75`, and `?card=1|0` sets the card alone for an A/B test. The response reports `card` = `shown`, `stock`, `disabled` or `other`. A card-site failure is reported as `card_warning` and never fails the bypass. Untested in game.

Built the same way as 0.0.116 (target directory `C:\t\nrap118`).

## 0.0.119 native changes

- hudhook log throttle (our code, `overlay.rs` `LogSubscriber`; vendored hudhook unchanged): a repeated hudhook line is written once, then at most once every 30 s with a count of the copies held back. A minimised (0x0) game window made hudhook log "Insufficient display size: 0x0" plus "Render error" on every frame, about 4,500 lines in 2 minutes on the fresh PC (2026-11-28). Unit test `log_throttle_tests`.
- `/give_goods?id=N&qty=Q&op=OPID` (allow_write=1): adds Q of goods N with the native kit reader's add function (`RelicAddInv` 0x1F0160 on PlayerGameData+0x1D8, handle `0xB0000000 | id`), only while the DLL's expedition tracker says the player is in a run and the current map is not m10/m11. The goods row must exist in EquipParamGoods and Q must be 1..maxNum (s16 at +0x3A). The same op returns the first answer and never adds twice (last 256 ops kept); refusals are HTTP 200 with `ok:false` and `terminal`. The answer reports the pouch count before and after; if one add delivers part of Q, the rest is added once.
- `/goods?id=N` (read-only): quantity of goods N in the inventory list at PlayerGameData+0x3A0.
- `/expedition` (read-only): `seq` counts Hold to expedition transitions seen by this game process, with `place` and `run_ms`. The companion keys "once per expedition" on the game session and `seq`.
- `/kit/pouch_cap` (read-only probe): the kit reader's pouch capacity 0x1F2370 (`PouchCapacity` pattern, unique in the exe copy 9545e873...).

Built the same way as 0.0.116 (target directory `C:\t\nrap119`).

## 0.0.122 native changes

- Overlay: the progress line ("Checks N/M ...") is pinned at the top of the Archipelago window; only the messages below it scroll (a child region, `##nrap_lines`). Right-click for the options still works over the message area.
- Hero Builder panel: the Empty entry for passive/skill/ultimate reads "Empty (keeps own)". The companion now lists the Nightfarer's own entry ("Own: ...") and selects it when a slot is Empty, so the panel opens pre-filled; the snapshot format is unchanged.
