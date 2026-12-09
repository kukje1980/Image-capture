; Inno Setup script: one file to download and run (FundusViewer-Setup.exe) instead of a zip to unpack.
;
;   pyinstaller fundus_viewer.spec --noconfirm
;   iscc /DAppVersion=0.13.40 installer\FundusViewer.iss      -> FundusViewer-Setup.exe
;
; Installs for the user who runs it (no administrator password): %LOCALAPPDATA%\Programs\FundusViewer,
; with Start menu and desktop shortcuts. A newer Setup run over an older install replaces the program;
; settings (%APPDATA%\FundusViewer), photos and the database (Documents) are not in the program's
; folder and stay as they are.
; (ASCII only: without a byte order mark Inno Setup reads the file in the system code page.)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F0B3C0E-6C55-4E8B-9D1C-5B7A6E0F3D21}
AppName=FundusViewer
AppVersion={#AppVersion}
AppVerName=FundusViewer {#AppVersion}
AppPublisher=FundusViewer
; the version in the Setup file's own properties too (0.13.45): right click -> Properties -> Details
VersionInfoVersion={#AppVersion}
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription=FundusViewer {#AppVersion} Setup
VersionInfoProductName=FundusViewer
DefaultDirName={localappdata}\Programs\FundusViewer
DefaultGroupName=FundusViewer
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..
OutputBaseFilename=FundusViewer-Setup
SetupIconFile=..\build\FundusViewer.ico
UninstallDisplayIcon={app}\FundusViewer.exe
UninstallDisplayName=FundusViewer
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
#if FileExists(CompilerPath + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; the libraries of the version before (a file a newer build no longer has must not stay behind)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\FundusViewer\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\FundusViewer"; Filename: "{app}\FundusViewer.exe"
Name: "{autodesktop}\FundusViewer"; Filename: "{app}\FundusViewer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\FundusViewer.exe"; Description: "{cm:LaunchProgram,FundusViewer}"; Flags: nowait postinstall skipifsilent
