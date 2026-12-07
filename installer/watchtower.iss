; Watchtower - instalador (Inno Setup 6.3 o superior)

; The release tool passes the version: ISCC /DAppVersion=1.0.1 watchtower.iss
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{8F3B6C1E-5D2A-4B7E-9A41-2C6E0D7F1A93}
AppName=Watchtower
AppVersion={#AppVersion}
AppPublisher=Watchtower
DefaultDirName={autopf}\Watchtower
DefaultGroupName=Watchtower
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
SetupIconFile=watchtower.ico
OutputDir=output
OutputBaseFilename=Watchtower-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\Watchtower.exe

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
spanish.StartupTask=Abrir Watchtower al iniciar sesión en Windows
english.StartupTask=Start Watchtower when I sign in to Windows
spanish.OptionsGroup=Opciones:
english.OptionsGroup=Options:
spanish.UninstallName=Desinstalar Watchtower
english.UninstallName=Uninstall Watchtower
spanish.LaunchApp=Abrir Watchtower
english.LaunchApp=Launch Watchtower

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "{cm:StartupTask}"; GroupDescription: "{cm:OptionsGroup}"; Flags: unchecked

[Files]
Source: "..\client\dist\Watchtower\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Watchtower"; Filename: "{app}\Watchtower.exe"
Name: "{group}\{cm:UninstallName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Watchtower"; Filename: "{app}\Watchtower.exe"; Tasks: desktopicon
Name: "{userstartup}\Watchtower"; Filename: "{app}\Watchtower.exe"; Tasks: startup

[Run]
; Normal (wizard) install: offer to launch at the end.
Filename: "{app}\Watchtower.exe"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent
; Silent install (auto-update): relaunch automatically, minimized to the tray.
Filename: "{app}\Watchtower.exe"; Parameters: "--minimized"; Flags: nowait; Check: WizardSilent