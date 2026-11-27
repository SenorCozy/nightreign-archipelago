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

The player DLL was built with `RUSTFLAGS="-C target-feature=+crt-static --remap-path-prefix=<home>=C:uild"`. Nine wide ImGui source-path prefixes in diagnostic strings were then rewritten to a same-length neutral user name.
