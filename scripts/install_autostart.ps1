# For running from the repo (the installer has its own checkbox): starts the tray app at Windows login,
# using the same "Start with Windows" entry as the tray menu. -Remove turns it off.
param([switch]$Remove)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path (Split-Path -Parent $root) ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "pythonw not found at $pythonw" }
# the older version of this script made a Startup folder shortcut: remove it so the app doesn't start twice
$old = Join-Path ([Environment]::GetFolderPath("Startup")) "Push 2 Spotify mode.lnk"
if (Test-Path $old) { Remove-Item $old; "Removed the old Startup shortcut" }
$on = if ($Remove) { "False" } else { "True" }
Push-Location $root
try { & $pythonw -c "from push2spotify import winutil; winutil.set_autostart($on)" } finally { Pop-Location }
if ($Remove) { "Start with Windows is off" } else { "Start with Windows is on (tray app)" }
