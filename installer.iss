; Inno Setup script: builds PhotoKeeper-Setup.exe from the PyInstaller folder.
[Setup]
AppId={{8F3C2B6E-5A41-4C0E-9D57-2B1E7A6F4C10}
AppName=Photo Keeper
AppVersion=1.0
AppPublisher=Photo Keeper
DefaultDirName={autopf}\Photo Keeper
DefaultGroupName=Photo Keeper
PrivilegesRequired=lowest
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\PhotoKeeper.exe
OutputDir=installer_out
OutputBaseFilename=PhotoKeeper-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\PhotoKeeper\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autodesktop}\Photo Keeper"; Filename: "{app}\PhotoKeeper.exe"; Tasks: desktopicon
Name: "{group}\Photo Keeper"; Filename: "{app}\PhotoKeeper.exe"
Name: "{group}\Uninstall Photo Keeper"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\PhotoKeeper.exe"; Description: "Start Photo Keeper"; Flags: nowait postinstall skipifsilent
Filename: "{app}\PhotoKeeper.exe"; Flags: nowait; Check: IsUpdate

[Code]
procedure StopRunningApp;
var rc: Integer;
begin
  { Photo Keeper cannot be replaced while it runs, so close every copy (also hidden ones) before copying files. }
  Exec(ExpandConstant('{sys}\\taskkill.exe'), '/F /T /IM PhotoKeeper.exe', '', SW_HIDE, ewWaitUntilTerminated, rc);
  Sleep(1500);
end;

function InitializeSetup: Boolean;
begin
  StopRunningApp;
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningApp;
  Result := '';
end;

function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATED|0}') = '1';
end;
