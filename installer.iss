[Setup]
AppName=Zeeguu Bot
AppVersion=1.0
DefaultDirName={localappdata}\Programs\ZeeguuBot
DefaultGroupName=Zeeguu Bot
PrivilegesRequired=lowest
OutputDir=installer_out
OutputBaseFilename=ZeeguuBot-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\ZeeguuBot.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Snelkoppeling op het bureaublad"

[Files]
Source: "dist\ZeeguuBot\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Zeeguu Bot"; Filename: "{app}\ZeeguuBot.exe"
Name: "{autodesktop}\Zeeguu Bot"; Filename: "{app}\ZeeguuBot.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ZeeguuBot.exe"; Parameters: "--setup"; StatusMsg: "Chrome downloaden (eenmalig, even geduld)..."; Flags: runhidden waituntilterminated
Filename: "{app}\ZeeguuBot.exe"; Description: "Zeeguu Bot starten"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\ZeeguuBot\chrome-win64"
Type: filesandordirs; Name: "{localappdata}\ZeeguuBot\chromedriver-win64"
