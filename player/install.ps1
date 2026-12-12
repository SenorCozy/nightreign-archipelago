# Nightreign Archipelago: player installer.
# Copies the in-game client and the pause mod to %LOCALAPPDATA%\NightreignAP and the apworld to Archipelago's
# custom_worlds folder. It never touches the game folder or your vanilla save, and downloads nothing.
# Usage: double-click Install.bat (or: powershell -ExecutionPolicy Bypass -File install.ps1 [-ArchipelagoDir <dir>]
#        [-KeepMe3CrashReporting])
param([string]$ArchipelagoDir = "", [switch]$KeepMe3CrashReporting)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$dst = Join-Path $env:LOCALAPPDATA "NightreignAP"

Write-Host "Nightreign Archipelago installer" -ForegroundColor Cyan
if (Get-Process nightreign -ErrorAction SilentlyContinue) {
    Write-Host "Nightreign is running. Close the game, then run the installer again." -ForegroundColor Yellow
    exit 1
}

if ($ArchipelagoDir) {
    if (-not (Test-Path -LiteralPath (Join-Path $ArchipelagoDir "ArchipelagoLauncher.exe") -PathType Leaf)) {
        Write-Host "ArchipelagoLauncher.exe was not found in the specified folder: $ArchipelagoDir" -ForegroundColor Yellow
        exit 1
    }
} else {
    $ArchipelagoDir = @((Join-Path $env:ProgramData "Archipelago"), (Join-Path $env:LOCALAPPDATA "Programs\Archipelago")) |
        Where-Object { Test-Path -LiteralPath (Join-Path $_ "ArchipelagoLauncher.exe") -PathType Leaf } |
        Select-Object -First 1
}

# 1. In-game client (me3 native) + settings. Keep a backup of an existing ini.
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item -LiteralPath (Join-Path $here "nr_ap_client\nr_ap_client.dll") -Destination $dst -Force
$runtime = Join-Path $dst "hero-runtime"
New-Item -ItemType Directory -Force $runtime | Out-Null
foreach ($file in Get-ChildItem -LiteralPath (Join-Path $here "hero-runtime") -File) {
    Copy-Item -LiteralPath $file.FullName -Destination $runtime -Force
}
$ini = Join-Path $dst "nr_ap_client.ini"
$shippedIni = Join-Path $here "nr_ap_client\nr_ap_client.ini"
if ((Test-Path -LiteralPath $ini) -and
    ((Get-FileHash -LiteralPath $ini).Hash -ne (Get-FileHash -LiteralPath $shippedIni).Hash)) {
    Copy-Item -LiteralPath $ini -Destination "$ini.bak" -Force
}
Copy-Item -LiteralPath $shippedIni -Destination $ini -Force
Write-Host "  In-game client  -> $dst"

# 2. Pause mod (nrpause by Tom Clark, MIT). Keep the player's nrpause.ini if they already tuned it.
$np = Join-Path $dst "nrpause"
New-Item -ItemType Directory -Force $np | Out-Null
Copy-Item -LiteralPath (Join-Path $here "nrpause\nrpause.dll") -Destination $np -Force
Copy-Item -LiteralPath (Join-Path $here "nrpause\LICENSE.txt") -Destination $np -Force
if (-not (Test-Path -LiteralPath (Join-Path $np "nrpause.ini"))) {
    Copy-Item -LiteralPath (Join-Path $here "nrpause\nrpause.ini") -Destination $np -Force
}
Write-Host "  Pause mod (F9)  -> $np"

# 2b. The shipped Archipelago base template (one fresh "Nightfarer", no personal data; 0.0.123). It is copied as is;
#     on the first /launch without a template the companion binds it to your Steam account and installs it as
#     template\NR_AP_template.sl2 (an existing template is never replaced). If this step fails, the companion falls
#     back to the New Game step.
$tb = Join-Path $dst "template-base"
$shippedTemplate = Join-Path $here "template-base\base_template.sl2"
if (Test-Path -LiteralPath $shippedTemplate -PathType Leaf) {
    New-Item -ItemType Directory -Force $tb | Out-Null
    $installedTemplate = Join-Path $tb "base_template.sl2"
    Copy-Item -LiteralPath $shippedTemplate -Destination $installedTemplate -Force
    if ((Get-FileHash -LiteralPath $installedTemplate).Hash -ne (Get-FileHash -LiteralPath $shippedTemplate).Hash) {
        Remove-Item -LiteralPath $installedTemplate -Force
        Write-Host "  Base template could not be verified; new seeds will ask for New Game once." -ForegroundColor Yellow
    } else {
        Write-Host "  Base template   -> $tb"
    }
}

# 3. apworld into Archipelago's custom_worlds.
if ($ArchipelagoDir) {
    $cw = Join-Path $ArchipelagoDir "custom_worlds"
    New-Item -ItemType Directory -Force $cw | Out-Null
    Copy-Item -LiteralPath (Join-Path $here "nightreign.apworld") -Destination $cw -Force
    Write-Host "  apworld         -> $cw"
} else {
    Write-Host "  Archipelago not found. Install nightreign.apworld yourself: Archipelago Launcher -> 'Install APWorld'," -ForegroundColor Yellow
    Write-Host "  or rerun with -ArchipelagoDir <your Archipelago folder>." -ForegroundColor Yellow
    exit 1
}

# 4. me3 (ModEngine 3) is required but not bundled.
#    Same order as the companion: NIGHTREIGN_AP_ME3, the official me3 installer's folder, a manual unpack, PATH
#    (this window's PATH, then the user PATH from the registry, which the me3 installer updates for new windows only).
$me3 = @(@($env:NIGHTREIGN_AP_ME3,
           (Join-Path $env:LOCALAPPDATA "Programs\garyttierney\me3\bin\me3.exe"),
           (Join-Path $env:LOCALAPPDATA "Programs\me3\bin\me3.exe")) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) })
if (-not $me3) { $me3 = (Get-Command me3 -ErrorAction SilentlyContinue).Source }
if (-not $me3) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($userPath) {
        $me3 = @([Environment]::ExpandEnvironmentVariables($userPath) -split ';' | Where-Object { $_.Trim() } |
                 ForEach-Object { Join-Path $_.Trim() "me3.exe" -ErrorAction SilentlyContinue } |
                 Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf -ErrorAction SilentlyContinue) })
    }
}
if ($me3) {
    Write-Host "  me3 found       -> $(@($me3)[0])"
} else {
    Write-Host "  me3 (ModEngine 3) not found. Install it with me3_installer.exe from its official GitHub releases" -ForegroundColor Yellow
    Write-Host "  (garyttierney/me3). It installs to $(Join-Path $env:LOCALAPPDATA 'Programs\garyttierney\me3'). If me3 is" -ForegroundColor Yellow
    Write-Host "  somewhere else, set NIGHTREIGN_AP_ME3 to the full path of me3.exe." -ForegroundColor Yellow
}

# 5. me3's installer turns on its crash reporting (crash_reporting = true in me3.toml), which sends crash reports to
#    an online error-reporting service. Turn it off (JP, 2026-11-29). Only an existing "crash_reporting = true" line
#    changes; nothing else in the file, and no file is created. A backup is kept. -KeepMe3CrashReporting skips this.
if (-not $KeepMe3CrashReporting) {
    $tomls = @((Join-Path $env:LOCALAPPDATA "Programs\garyttierney\me3\config\me3.toml"),
               (Join-Path $env:LOCALAPPDATA "garyttierney\me3\config\me3.toml")) |
             Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -Unique
    foreach ($toml in $tomls) {
        try {
            $text = [IO.File]::ReadAllText($toml)
            $rx = '(?m)^([ \t]*crash_reporting[ \t]*=[ \t]*)true([ \t]*(#[^\r\n]*)?)(?=\r?$)'
            if ($text -match $rx) {
                $bak = "$toml.before-nightreignap"
                if (-not (Test-Path -LiteralPath $bak)) { Copy-Item -LiteralPath $toml -Destination $bak }
                $new = [regex]::Replace($text, $rx, '${1}false${2}')
                [IO.File]::WriteAllText($toml, $new, (New-Object System.Text.UTF8Encoding($false)))
                Write-Host "  me3 crash reporting turned off -> $toml (backup: $bak)"
            }
        } catch {
            Write-Host "  Couldn't turn off me3's crash reporting in $toml ($($_.Exception.Message))." -ForegroundColor Yellow
            Write-Host "  Set crash_reporting = false in that file yourself if you want it off." -ForegroundColor Yellow
        }
    }
}

Write-Host ""
Write-Host "Done. Restart Archipelago Launcher, open 'Nightreign Client' and connect to your hosted slot." -ForegroundColor Green
Write-Host "Optional: /buildmods (game closed, client connected) adds the Bazaar menu, compass art and seed reward changes."
Write-Host "The Bazaar menu also needs esdtool, which is not included. See 'Optional helpers' in PLAY.md."
if ($me3) { Write-Host "Type /launch to play. See PLAY.md for optional dependencies and shop cleanup." }
else { Write-Host "Install me3 before using /launch. See PLAY.md for the install path." -ForegroundColor Yellow }
Write-Host "Your normal Steam game and your vanilla save are untouched; launch from Steam to play vanilla/online."
