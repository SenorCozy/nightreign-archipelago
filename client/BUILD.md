# Build the native client

Use Windows x64, MSVC Build Tools and Rust with the MSVC target. Run the commands below from the `client` directory so Cargo picks up its static CRT configuration. Use Python 3.12 or newer for the dependency preparation step.

The overlay uses hudhook 0.8.3 with one replacement source file for the game's DX12 command queue. Supply a local copy of the [published crate](https://crates.io/api/v1/crates/hudhook/0.8.3/download). An existing Cargo registry cache may already contain `hudhook-0.8.3.crate`.

```powershell
python prepare_hudhook.py C:\path\to\hudhook-0.8.3.crate
$env:CARGO_TARGET_DIR = Join-Path $env:TEMP 'nr-ap-build'
cargo build --release --locked
```

The output is `release/nr_ap_client.dll` under the target directory. The installer uses the copy under `player/nr_ap_client/`.


Use Cargo path remapping for release builds. Inspect native library diagnostic strings for absolute build paths before packaging.
