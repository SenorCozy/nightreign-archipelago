# Build the native client

Use Windows x64, MSVC Build Tools and Rust with the MSVC target. Run the commands below from the `client` directory so Cargo picks up its static CRT configuration. Use Python 3.12 or newer for the dependency preparation step.

The overlay uses hudhook 0.8.3 with one replacement source file for the game's DX12 command queue. Supply a local copy of the [published crate](https://crates.io/api/v1/crates/hudhook/0.8.3/download). An existing Cargo registry cache may already contain `hudhook-0.8.3.crate`.

```powershell
python prepare_hudhook.py C:\path\to\hudhook-0.8.3.crate
$env:CARGO_TARGET_DIR = Join-Path $env:TEMP 'nr-ap-build'
cargo build --release --locked
```

The output is `release/nr_ap_client.dll` under the target directory. Keep development builds separate from the player DLL until tested. The installer uses the copy under `player/nr_ap_client/`.

## Development branch `dev/opus-native-labs` (not a player build)

This branch carries lab-only native features that are still being tested. Promote them to a player branch only after live acceptance.

- `/level`: read-only in-run level and runes.
- `/levelcap`: the game's max level, PlayerCommonParam row 0 +0x6E, used for the level-unlock option.
- `/deepnight`: in-memory patch of the expedition menu's offline Deep of Night refusal, plus the offline depth. This is the first code patch: original bytes are verified first, the patch can be reverted, and it switches itself off if a pattern is missing.
- `/everdark`: the lab variant, with `&force=1`.

Overlay performance changes:
- `prepare_hudhook.py` also copies `patches/hudhook-0.8.3/renderer/backend/dx12.rs`, `renderer/pipeline.rs` and `util.rs`. The DX12 renderer keeps three frames in flight instead of waiting on the GPU every Present, and skips submission when there is nothing to draw.
- The mini-map caches its layout and samples the player position at 10 Hz.
- The boot message-table scan skips uncached and write-combined (GPU) pages.
