# Extracts selected files from Nightreign's data*.bhd/.bdt archives (read-only on the game folder).
# Usage: .\Extract-NrFiles.ps1 -Pattern '^/(msg/engus|event)/' -OutDir ..\gamedata\unpacked
param(
    [string]$GameDir = "C:\Program Files (x86)\Steam\steamapps\common\ELDEN RING NIGHTREIGN\Game",
    [string]$SmithboxDir = "$env:LOCALAPPDATA\Programs\Smithbox",
    [string]$Pattern = '^/(msg/engus|event)/.+\.',
    [string[]]$ExtraPaths = @(),
    [string]$OutDir = (Join-Path $PSScriptRoot "..\gamedata\unpacked")
)
$ErrorActionPreference = 'Stop'

if (-not ('BhdTool' -as [type])) {
    Add-Type -TypeDefinition (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'bhd_extract.cs') -Raw) -ReferencedAssemblies 'System.Numerics'
}

# Public archive keys: the game exe stores its own as plain ASCII PEM; Smithbox's
# Andre.Formats.dll has older/other-game ones as a fallback.
$pemRx = '-----BEGIN RSA PUBLIC KEY-----[\s\S]{300,500}?-----END RSA PUBLIC KEY-----'
$exeText = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes((Join-Path $GameDir 'nightreign.exe')))
# Smithbox is optional (a fallback key source and the file-name dictionary for -Pattern; -ExtraPaths needs neither)
$sbDll = Join-Path $SmithboxDir 'Andre.Formats.dll'
$sbText = if (Test-Path -LiteralPath $sbDll) { [Text.Encoding]::Unicode.GetString([IO.File]::ReadAllBytes($sbDll)) } else { '' }
$keys = @([regex]::Matches($exeText, $pemRx)) + @([regex]::Matches($sbText, $pemRx)) |
    ForEach-Object { [BhdTool]::ParsePem($_.Value) }
Write-Output "keys loaded: $($keys.Count)"

# Open every archive index once (they're small); look each wanted file up in all of them.
$archives = @()
foreach ($bhdFile in Get-ChildItem $GameDir -Filter *.bhd) {
    $enc = [IO.File]::ReadAllBytes($bhdFile.FullName)
    $key = $null
    foreach ($k in $keys) {
        $probe = [BhdTool]::RsaDecrypt($enc, $k, 1)
        if ([Text.Encoding]::ASCII.GetString($probe, 0, 4) -eq 'BHD5') { $key = $k; break }
    }
    if (-not $key) { Write-Output "$($bhdFile.BaseName): no key matched"; continue }
    $bhd = [BhdTool]::RsaDecrypt($enc, $key, 0)
    $info = $null
    $entries = [BhdTool]::ParseBhd($bhd, [ref]$info)
    Write-Output "$($bhdFile.BaseName): $info"
    $archives += [pscustomobject]@{ Name = $bhdFile.BaseName; Bhd = $bhd; Entries = $entries
                                    Bdt = [IO.Path]::ChangeExtension($bhdFile.FullName, '.bdt') }
}

$dictFile = Join-Path $SmithboxDir 'Assets\File Dictionaries\NR-File-Dictionary.json'
$dict = if (Test-Path -LiteralPath $dictFile) { (Get-Content -LiteralPath $dictFile -Raw | ConvertFrom-Json).Entries } else { @() }
$wanted = @($dict | Where-Object { $_.Path -match $Pattern } | ForEach-Object { $_.Path }) + $ExtraPaths | Sort-Object -Unique
Write-Output "wanted files: $($wanted.Count)"

New-Item -ItemType Directory -Force $OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path
$ok = 0; $missing = @()
$streams = @{}
try {
    foreach ($path in $wanted) {
        $h = [BhdTool]::Hash($path)
        $a = $archives | Where-Object { $_.Entries.ContainsKey($h) } | Select-Object -First 1
        if (-not $a) { $missing += $path; continue }
        if (-not $streams.ContainsKey($a.Name)) { $streams[$a.Name] = [IO.File]::Open($a.Bdt, 'Open', 'Read', 'ReadWrite') }
        $bytes = [BhdTool]::ReadFile($streams[$a.Name], $a.Bhd, $a.Entries[$h])
        $dest = Join-Path $OutDir ($path.TrimStart('/') -replace '/', '\')
        New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
        [IO.File]::WriteAllBytes($dest, $bytes)
        $ok++
    }
} finally { foreach ($s in $streams.Values) { $s.Close() } }
Write-Output "extracted: $ok"
if ($missing) { Write-Output "not found in any archive: $($missing.Count)"; $missing | Select-Object -First 20 }
