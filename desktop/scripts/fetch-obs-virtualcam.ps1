<#
.SYNOPSIS
  Lay driver OBS Virtual Camera (chi 2 DLL + anh cho, KHONG phai phan mem OBS) tu mot ban OBS Studio da cai
  tren may build, roi dat vao desktop\src-tauri\resources\obs-virtualcam\ de Tauri dong goi.

.DESCRIPTION
  May khach 8 GB khong cai OBS: Studio tu phat video ra camera ao (agent-core obs/camera.py). Driver nay
  bao cho TikTok LIVE Studio dung kich thuoc Studio gui (720x1280 doc), Unity Capture thi khong co khung doc.
  Studio dang ky driver khi khach bam "Cai driver camera ao" (mot lan UAC); trinh go cua bo cai go dang ky do.

  - Mac dinh tim OBS qua dang ky "OBS Virtual Camera" trong Windows, hoac -ObsDir <thu muc cai OBS>.
  - Chi chep: obs-virtualcam-module64.dll, obs-virtualcam-module32.dll, placeholder.png va giay phep GPLv2
    (OBS la GPLv2: phai gui kem giay phep va chi noi lay ma nguon, ghi trong VERSION.txt).
  - Hai DLL chi dung DLL he thong Windows (kernel32, ole32, advapi32, shell32, gdiplus): chay khong can OBS.
#>
[CmdletBinding()]
param(
  [string]$ObsDir = "",
  [switch]$Force
)
$ErrorActionPreference = "Stop"

$Clsid = "{A3FCE0F5-3493-419F-958A-ABA1250EC20B}"
$Desktop = Split-Path -Parent $PSScriptRoot
$OutDir = Join-Path $Desktop "src-tauri\resources\obs-virtualcam"
$Stamp = Join-Path $OutDir "VERSION.txt"
$Files = @("obs-virtualcam-module64.dll", "obs-virtualcam-module32.dll", "placeholder.png")

function Get-Sha256([string]$Path) {
  (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}

if (-not $Force -and (Test-Path -LiteralPath $Stamp)) {
  $lines = Get-Content -LiteralPath $Stamp -Encoding UTF8
  $ok = $true
  foreach ($file in $Files + @("LICENSE.txt")) {
    $path = Join-Path $OutDir $file
    if (-not (Test-Path -LiteralPath $path) -or -not ($lines -contains "$file=$(Get-Sha256 $path)")) { $ok = $false }
  }
  if ($ok) {
    Write-Host "[obs-virtualcam] Da co driver (checksum khop): $OutDir"
    exit 0
  }
}

if (-not $ObsDir) {
  $registered = (Get-ItemProperty -LiteralPath "Registry::HKEY_LOCAL_MACHINE\SOFTWARE\Classes\CLSID\$Clsid\InprocServer32" -ErrorAction SilentlyContinue).'(default)'
  if (-not $registered) {
    throw "Khong thay OBS Studio tren may build. Cai OBS Studio hoac chay voi -ObsDir <thu muc cai OBS>."
  }
  # <obs>\data\obs-plugins\win-dshow\ (ban cai) hoac <obs>\core\win-dshow\data\ (ban moi): leo len toi thu muc co bin\64bit\obs64.exe
  $dir = Split-Path -Parent $registered
  while ($dir -and -not (Test-Path -LiteralPath (Join-Path $dir "bin\64bit\obs64.exe"))) { $dir = Split-Path -Parent $dir }
  if (-not $dir) { throw "Khong tim duoc thu muc cai OBS tu $registered" }
  $ObsDir = $dir
}
$ObsDir = (Resolve-Path -LiteralPath $ObsDir).Path
$Exe = Join-Path $ObsDir "bin\64bit\obs64.exe"
if (-not (Test-Path -LiteralPath $Exe)) { throw "Khong phai thu muc cai OBS: $ObsDir" }
$Version = (Get-Item -LiteralPath $Exe).VersionInfo.ProductVersion

$sourceDir = @("core\win-dshow\data", "data\obs-plugins\win-dshow") | ForEach-Object { Join-Path $ObsDir $_ } |
  Where-Object { Test-Path -LiteralPath (Join-Path $_ "obs-virtualcam-module64.dll") } | Select-Object -First 1
if (-not $sourceDir) { throw "OBS $Version khong co obs-virtualcam-module64.dll" }
$License = Join-Path $ObsDir "data\obs-studio\license\gplv2.txt"
if (-not (Test-Path -LiteralPath $License)) { throw "Thieu giay phep GPLv2 cua OBS: $License" }

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stampLines = @("obs_version=$Version", "source=OBS Studio $Version ($ObsDir)",
                "license=GPLv2 (LICENSE.txt)", "source_code=https://github.com/obsproject/obs-studio/tree/$Version")
foreach ($file in $Files) {
  $from = Join-Path $sourceDir $file
  if (-not (Test-Path -LiteralPath $from)) { throw "Thieu $from" }
  Copy-Item -LiteralPath $from -Destination (Join-Path $OutDir $file) -Force
  $stampLines += "$file=$(Get-Sha256 (Join-Path $OutDir $file))"
}
Copy-Item -LiteralPath $License -Destination (Join-Path $OutDir "LICENSE.txt") -Force
$stampLines += "LICENSE.txt=$(Get-Sha256 (Join-Path $OutDir 'LICENSE.txt'))"
Set-Content -LiteralPath $Stamp -Value $stampLines -Encoding UTF8
Write-Host "[obs-virtualcam] OK: OBS $Version -> $OutDir"
