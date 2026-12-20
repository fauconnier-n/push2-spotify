# Adds (or with -Remove, removes) a shortcut in the Windows Startup folder that runs the
# Spotify mode helper in the background (pythonw, no console window) at login.
param([switch]$Remove)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path (Split-Path -Parent $root) ".venv\Scripts\pythonw.exe"
$lnk = Join-Path ([Environment]::GetFolderPath("Startup")) "Push 2 Spotify mode.lnk"
if ($Remove) {
    if (Test-Path $lnk) { Remove-Item $lnk; "Removed $lnk" } else { "Nothing to remove" }
    return
}
if (-not (Test-Path $pythonw)) { throw "pythonw not found at $pythonw" }
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = $pythonw
$s.Arguments = "-m push2spotify run --quiet"
$s.WorkingDirectory = $root
$s.Description = "Push 2 Spotify mode helper"
$s.Save()
"Created $lnk"
