; Inno Setup script: turns the PyInstaller folder into one Setup .exe.
; Installs for the current user only, so no administrator rights are needed.
; Build: iscc /DAppVersion=0.1.0 packaging\windows\installer.iss

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6C1E3B0A-5F4E-4C8B-9E58-3B2C8F1D7A41}
AppName=Cashflow Planner
AppVersion={#AppVersion}
AppPublisher=Footes Financial Planning
DefaultDirName={localappdata}\Programs\Cashflow Planner
DefaultGroupName=Cashflow Planner
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Cashflow-Planner-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Cashflow Planner.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\..\dist\Cashflow Planner\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Cashflow Planner"; Filename: "{app}\Cashflow Planner.exe"
Name: "{userdesktop}\Cashflow Planner"; Filename: "{app}\Cashflow Planner.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Cashflow Planner.exe"; Description: "Open Cashflow Planner now"; Flags: nowait postinstall skipifsilent

; Client records live in %USERPROFILE%\CashflowPlanner and are never removed
; by uninstalling, so an upgrade or reinstall keeps every client.
