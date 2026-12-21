; Inno Setup script for Push 2 Spotify mode. Built by scripts\build.ps1 (needs the PyInstaller output in dist\).
; Per-user install: no admin prompt. Settings and the Spotify login live in %APPDATA%\Push2Spotify and are kept
; on uninstall, so reinstalling or upgrading doesn't ask to log in again.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Push 2 Spotify mode"
#define AppExe "Push2Spotify.exe"

[Setup]
AppId={{7E1B5F0A-5C1D-4C1E-9A43-2B7F3C8D9E21}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=fauconnier-n
AppPublisherURL=https://github.com/fauconnier-n/push2-spotify
AppSupportURL=https://github.com/fauconnier-n/push2-spotify/issues
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Push2Spotify-Setup-{#AppVersion}
SetupIconFile=..\build\Push2Spotify.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "autostart"; Description: "Start with Windows (recommended: Spotify mode is ready whenever Spotify opens)"
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; the PyInstaller folder changes between versions: start clean
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Push2Spotify\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; same value the tray menu's "Start with Windows" toggles
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Push2Spotify"; ValueData: """{app}\{#AppExe}"""; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName} and open the setup page"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppExe} /F"; Flags: runhidden; RunOnceId: "StopApp"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Push2Spotify');
end;
