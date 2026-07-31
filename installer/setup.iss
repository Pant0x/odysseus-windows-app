; Odysseus Windows Desktop Installer
; Requires Inno Setup 6+ (https://jrsoftware.org/isdl.php)

#define MyAppName "Odysseus"
#define MyAppVersion "1.0.5"
#define MyAppPublisher "Odysseus"
#define MyAppURL "https://github.com/odysseus-dev/odysseus"
#define MyAppExeName "Odysseus.exe"

[Setup]
AppId={{B8F4A3D2-1C5E-4A7B-9D6F-8E2C1A3B5D7F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
VersionInfoVersion={#MyAppVersion}.0
DefaultDirName={localappdata}\Odysseus
DefaultGroupName=Odysseus
DisableProgramGroupPage=yes
DisableWelcomePage=yes
DisableReadyPage=yes
OutputDir=..\dist
OutputBaseFilename=OdysseusSetup-{#MyAppVersion}
Compression=lzma2/ultra64
SolidCompression=yes
InternalCompressLevel=ultra64
WizardStyle=modern
PrivilegesRequired=lowest
CloseApplications=force
SetupIconFile=..\static\icons\desktop_icon.ico
UninstallDisplayIcon={app}\_internal\static\icons\desktop_icon.ico
UninstallDisplayName=Odysseus

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: checkedonce
Name: "autostart"; Description: "Launch on &Windows startup"; GroupDescription: "Startup options:"; Flags: checkedonce

[Files]
Source: "..\dist\Odysseus\Odysseus.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\Odysseus\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Odysseus"; Filename: "{app}\Odysseus.exe"; WorkingDir: "{app}"; IconFilename: "{app}\_internal\static\icons\desktop_icon.ico"
Name: "{autodesktop}\Odysseus"; Filename: "{app}\Odysseus.exe"; WorkingDir: "{app}"; Tasks: desktopicon; IconFilename: "{app}\_internal\static\icons\desktop_icon.ico"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Odysseus"; ValueData: "{app}\Odysseus.exe"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\Odysseus.exe"; Description: "Launch Odysseus"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /F /IM Odysseus.exe 2>nul"; Flags: runhidden; RunOnceId: "KillOdysseus"

[Code]
function InitializeUninstall: Boolean;
begin
  Result := True;
end;
