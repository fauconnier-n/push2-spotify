# Builds the Windows app (PyInstaller folder build) and, if Inno Setup is installed, the installer.
#   powershell -ExecutionPolicy Bypass -File scripts\build.ps1 [-Python path\to\python.exe] [-NoInstaller]
# Output: dist\Push2Spotify\Push2Spotify.exe and dist\Push2Spotify-Setup-<version>.exe
# Needs: pip install -r requirements.txt -r requirements-build.txt
param([string]$Python = "python", [switch]$NoInstaller)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$version = & $Python -c "import re;print(re.search(r'__version__ = \x22(.+?)\x22', open('push2spotify/__init__.py').read()).group(1))"
"Building Push 2 Spotify mode $version"

New-Item -ItemType Directory -Force build | Out-Null
& $Python -c "from push2spotify.icon import save_ico; save_ico('build/Push2Spotify.ico')"
if ($LASTEXITCODE) { throw "icon failed" }

& $Python -m PyInstaller --noconfirm --clean --windowed --name Push2Spotify `
    --icon "$root\build\Push2Spotify.ico" `
    --add-data "$root\push2spotify\setup.html;push2spotify" `
    --collect-all libusb_package `
    --hidden-import pystray._win32 `
    --hidden-import mido.backends.rtmidi `
    --distpath dist --workpath build\pyinstaller --specpath build `
    "$root\Push2Spotify.pyw"
if ($LASTEXITCODE) { throw "PyInstaller failed" }

# The packaged app checks itself: MIDI, the libusb DLL, the tray backend, the setup page, drawing.
$report = Join-Path $root "build\selftest.txt"
$p = Start-Process -FilePath dist\Push2Spotify\Push2Spotify.exe -ArgumentList "--selftest", "`"$report`"" -Wait -PassThru
Get-Content $report
if ($p.ExitCode -ne 0) { throw "Self-test of the built app failed" }

if ($NoInstaller) { return }
$iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1 }
if (-not $iscc) { "Inno Setup not found: skipped the installer (winget install JRSoftware.InnoSetup)"; return }
& $iscc /Q "/DAppVersion=$version" installer\Push2Spotify.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }
"Built dist\Push2Spotify-Setup-$version.exe"
