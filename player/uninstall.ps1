# Nightreign Archipelago: uninstaller. Removes what install.ps1 added. Your game folder, vanilla save and me3
# are never touched. By default your per-seed saves, template save and seed state are KEPT.
# Usage: double-click Uninstall.bat, or: powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-All] [-ArchipelagoDir <dir>]
#   -All  also deletes %LOCALAPPDATA%\NightreignAP\template and \state (seed progress counters). Saves stay.
param([switch]$All, [string]$ArchipelagoDir = "")
$ErrorActionPreference = "Stop"
$dst = Join-Path $env:LOCALAPPDATA "NightreignAP"

if (Get-Process nightreign -ErrorAction SilentlyContinue) {
    Write-Host "Nightreign is running. Close the game first." -ForegroundColor Yellow
    exit 1
}
if ($ArchipelagoDir -and -not (Test-Path -LiteralPath $ArchipelagoDir -PathType Container)) {
    Write-Host "Specified Archipelago folder does not exist: $ArchipelagoDir" -ForegroundColor Yellow
    exit 1
}
foreach ($p in "nr_ap_client.dll", "nr_ap_client.ini", "nr_ap_client.ini.bak", "nr_ap_client.log", "nrpause", "profiles", "template-base", "hero-runtime") {
    $t = Join-Path $dst $p
    if (Test-Path -LiteralPath $t) { Remove-Item -LiteralPath $t -Recurse -Force; Write-Host "  removed $t" }
}
if ($All) {
    foreach ($p in "template", "state") {
        $t = Join-Path $dst $p
        if (Test-Path -LiteralPath $t) { Remove-Item -LiteralPath $t -Recurse -Force; Write-Host "  removed $t" }
    }
}
$candidates = if ($ArchipelagoDir) { @($ArchipelagoDir) } else {
    @((Join-Path $env:ProgramData "Archipelago"), (Join-Path $env:LOCALAPPDATA "Programs\Archipelago"))
}
foreach ($c in $candidates) {
    $world = Join-Path $c "custom_worlds\nightreign.apworld"
    if (Test-Path -LiteralPath $world -PathType Leaf) {
        Remove-Item -LiteralPath $world -Force
        Write-Host "  removed apworld from $c"
    }
}

# Per-seed saves are listed, never deleted (NR0000.sl2 is your vanilla save and is never touched).
$saves = Get-ChildItem (Join-Path $env:APPDATA "Nightreign") -Recurse -Filter "NR_AP_*.sl2*" -ErrorAction SilentlyContinue
if ($saves) {
    Write-Host ""
    Write-Host "Archipelago seed saves kept (delete them yourself if you want):"
    $saves | ForEach-Object { Write-Host "  $($_.FullName)" }
}
Write-Host ""
Write-Host "Uninstalled. Launch from Steam to play vanilla." -ForegroundColor Green
