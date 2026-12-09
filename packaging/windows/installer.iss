; Inno Setup script: turns the PyInstaller folder into one Setup .exe.
; Installs for the current user only, so no administrator rights are needed.
; Build: iscc /DAppVersion=0.1.0 packaging\windows\installer.iss

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6C1E3B0A-5F4E-4C8B-9E58-3B2C8F1D7A41}
AppName=Footes Cashflow Forecast & IHT
AppVersion={#AppVersion}
AppPublisher=Footes Financial Planning
DefaultDirName={localappdata}\Programs\Footes Cashflow Forecast and IHT
DefaultGroupName=Footes Cashflow Forecast & IHT
DisableProgramGroupPage=yes
UsePreviousAppDir=no
UsePreviousGroup=no
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Footes-Cashflow-Forecast-IHT-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\Footes Cashflow Forecast and IHT.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\..\dist\Footes Cashflow Forecast and IHT\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Footes Cashflow Forecast & IHT"; Filename: "{app}\Footes Cashflow Forecast and IHT.exe"
Name: "{userdesktop}\Footes Cashflow Forecast & IHT"; Filename: "{app}\Footes Cashflow Forecast and IHT.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Footes Cashflow Forecast and IHT.exe"; Description: "Open Footes Cashflow Forecast && IHT now"; Flags: nowait postinstall skipifsilent

; Client records live in %USERPROFILE%\CashflowPlanner and are never removed
; by uninstalling, so an upgrade or reinstall keeps every client.

[InstallDelete]
; Shortcuts from the earlier "Cashflow Planner" name, so upgrading leaves one of each.
Type: files; Name: "{userdesktop}\Cashflow Planner.lnk"
Type: files; Name: "{userprograms}\Cashflow Planner\Cashflow Planner.lnk"
Type: dirifempty; Name: "{userprograms}\Cashflow Planner"
Type: filesandordirs; Name: "{localappdata}\Programs\Cashflow Planner"
