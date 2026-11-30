# Test section 5 of install.ps1 against fake LOCALAPPDATA folders.
$tmp = Join-Path ([IO.Path]::GetTempPath()) "nrap-crashtest"
$src = Get-Content -Raw (Join-Path $PSScriptRoot "..\player\install.ps1")
$start = $src.IndexOf("# 5. me3's installer")
$end = $src.IndexOf('Write-Host ""', $start)
$block = $src.Substring($start, $end - $start)
$cases = @(
  @{n="lf_true";   body="[general]`ncrash_reporting = true`nother = 1`n";       expect="[general]`ncrash_reporting = false`nother = 1`n"; bak=$true},
  @{n="crlf_true"; body="a = 1`r`ncrash_reporting=true # on`r`nb = 2`r`n";      expect="a = 1`r`ncrash_reporting=false # on`r`nb = 2`r`n"; bak=$true},
  @{n="false";     body="crash_reporting = false`n";                             expect="crash_reporting = false`n"; bak=$false},
  @{n="nokey";     body="profile_dir = 'x'`n";                                   expect="profile_dir = 'x'`n"; bak=$false},
  @{n="truthy";    body="crash_reporting = trueish`n";                           expect="crash_reporting = trueish`n"; bak=$false}
)
$fail = 0
foreach ($c in $cases) {
  $root = "$tmp\$($c.n)"
  Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
  $cfg = Join-Path $root "Programs\garyttierney\me3\config"
  New-Item -ItemType Directory -Force $cfg | Out-Null
  [IO.File]::WriteAllText("$cfg\me3.toml", $c.body, (New-Object System.Text.UTF8Encoding($false)))
  $env:LOCALAPPDATA = $root; $KeepMe3CrashReporting = $false
  Invoke-Expression $block | Out-Null
  $got = [IO.File]::ReadAllText("$cfg\me3.toml")
  $hasBak = Test-Path "$cfg\me3.toml.before-nightreignap"
  $ok = ($got -ceq $c.expect) -and ($hasBak -eq $c.bak)
  if ($hasBak) { $ok = $ok -and ([IO.File]::ReadAllText("$cfg\me3.toml.before-nightreignap") -ceq $c.body) }
  if (-not $ok) { $fail++ }
  "{0}: {1}" -f $c.n, $(if ($ok) { "PASS" } else { "FAIL got=[$got] bak=$hasBak" })
}
# no file: nothing created
$root = "$tmp\nofile"; Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue; New-Item -ItemType Directory -Force $root | Out-Null
$env:LOCALAPPDATA = $root; Invoke-Expression $block | Out-Null
$n = (Get-ChildItem -Recurse $root | Measure-Object).Count
"nofile: " + $(if ($n -eq 0) { "PASS" } else { $fail++; "FAIL ($n items)" })
# opt-out
$root = "$tmp\keep"; Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
$cfg = Join-Path $root "Programs\garyttierney\me3\config"; New-Item -ItemType Directory -Force $cfg | Out-Null
[IO.File]::WriteAllText("$cfg\me3.toml", "crash_reporting = true`n")
$env:LOCALAPPDATA = $root; $KeepMe3CrashReporting = $true; Invoke-Expression $block | Out-Null
"keep: " + $(if ([IO.File]::ReadAllText("$cfg\me3.toml") -ceq "crash_reporting = true`n") { "PASS" } else { $fail++; "FAIL" })
"failures: $fail"
if ($fail) { exit 1 }
