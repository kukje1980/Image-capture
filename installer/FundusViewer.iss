; 안저 사진 뷰어 — the Windows installer (Inno Setup 6). One file to download, with its version in its
; name: dist\FundusViewer-<version>-Setup.exe, from the folder PyInstaller made (dist\FundusViewer).
;   ISCC.exe /DAppVersion=0.13.39 installer\FundusViewer.iss
; Installs for the user who runs it (no administrator needed; "for all users" can be chosen), over an
; older version in place. Settings, photos and the database are elsewhere (%APPDATA%\FundusViewer,
; Documents\FundusViewerLibrary) and are never touched — not by an update, not by uninstalling.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8B1F6E52-3C0B-4E7A-9D43-5F0A7C2E91B4}
AppName=안저 사진 뷰어 (Fundus Viewer)
AppVersion={#AppVersion}
AppVerName=안저 사진 뷰어 {#AppVersion}
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\FundusViewer
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
OutputDir=..\dist
OutputBaseFilename=FundusViewer-{#AppVersion}-Setup
SetupIconFile=..\build\FundusViewer.ico
UninstallDisplayIcon={app}\FundusViewer.exe
UninstallDisplayName=안저 사진 뷰어 {#AppVersion}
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
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; the files of the version before (a file this version no longer has must not stay beside the new ones)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\FundusViewer\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\안저 사진 뷰어"; Filename: "{app}\FundusViewer.exe"
Name: "{autodesktop}\안저 사진 뷰어"; Filename: "{app}\FundusViewer.exe"; Tasks: desktopicon

[Registry]
; fundusviewer://open?id=… (EMR 연동 ②) opens the installed program — as [주소 등록] of 설정 → EMR 연동 does
Root: HKA; Subkey: "Software\Classes\fundusviewer"; ValueType: string; ValueData: "URL:Fundus Viewer"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\fundusviewer"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\fundusviewer\shell\open\command"; ValueType: string; ValueData: """{app}\FundusViewer.exe"" ""%1"""

[Run]
Filename: "{app}\FundusViewer.exe"; Description: "{cm:LaunchProgram,안저 사진 뷰어}"; Flags: nowait postinstall skipifsilent
