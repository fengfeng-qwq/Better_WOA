#define AppName "Better_WOA"
#define AppNumericVersion Copy(AppVersion, 1, Pos("-", AppVersion + "-") - 1)
#define PrivateExcludes ".git\*,.venv\*,woa_samples\*,release_assets\*,*.log,*.bmp,__pycache__\*,*.pyc"

[Setup]
; 永久身份与每用户安装范围：升级时不得改变。
AppId={{F5900A2C-AE74-4C5F-9A27-DA709F35E9FE}
AppName=Better_WOA
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Better_WOA Contributors
OutputBaseFileName=Better_WOA-{#AppVersion}-win-x64-setup
VersionInfoVersion={#AppNumericVersion}
VersionInfoProductVersion={#AppNumericVersion}
VersionInfoProductTextVersion={#AppVersion}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DefaultDirName={localappdata}\Programs\Better_WOA
UsePreviousAppDir=yes
DisableDirPage=no
DisableProgramGroupPage=yes
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\woa_better.exe
LicenseFile=..\LICENSE
InfoBeforeFile=使用说明.txt
InfoAfterFile=使用说明.txt
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
SetupLogging=yes
CloseApplications=no
RestartApplications=no

[Code]
function FindWindow(lpClassName: String; lpWindowName: String): HWND;
  external 'FindWindowW@user32.dll stdcall';

function InitializeSetup(): Boolean;
begin
  if FindWindow('FLUTTER_RUNNER_WIN32_WINDOW', 'woa_better') <> 0 then
  begin
    MsgBox('检测到 Better_WOA 正在运行。请先点击程序标题栏的关闭按钮，等待程序完全退出后再运行安装器。',
      mbError, MB_OK);
    Result := False;
  end
  else
    Result := True;
end;

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\woa_better.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\flutter_windows.dll"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\data\*"; DestDir: "{app}\data"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: {#PrivateExcludes}
Source: "{#SourceDir}\runtime\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: {#PrivateExcludes}
Source: "{#SourceDir}\bridge\*"; DestDir: "{app}\bridge"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: {#PrivateExcludes}
Source: "{#SourceDir}\engine\*"; DestDir: "{app}\engine"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "\adb_tools\*,{#PrivateExcludes}"
Source: "{#SourceDir}\models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: {#PrivateExcludes}
Source: "{#SourceDir}\tools\*"; DestDir: "{app}\tools"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: {#PrivateExcludes}
Source: "{#SourceDir}\使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Better_WOA\Better_WOA.lnk"; Filename: "{app}\woa_better.exe"
Name: "{autoprograms}\Better_WOA\卸载 Better_WOA.lnk"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Better_WOA.lnk"; Filename: "{app}\woa_better.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\woa_better.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall unchecked shellexec

[UninstallDelete]
Type: dirifempty; Name: "{autoprograms}\Better_WOA"
