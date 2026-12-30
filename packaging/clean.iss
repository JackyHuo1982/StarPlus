#define VersionFile FileOpen("bundle\VERSION")
#define ReleaseVersion FileRead(VersionFile)
#expr FileClose(VersionFile)
[Setup]
AppId=StarPlusClean110
AppName=星奕辅导
AppVersion={#ReleaseVersion}
AppPublisher=StarPlus
DefaultDirName={localappdata}\Programs\StarPlus
DisableDirPage=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=StarPlus-Clean-{#ReleaseVersion}-x64
SetupIconFile=bundle\assets\starplus.ico
UninstallDisplayIcon={app}\assets\starplus.ico
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
[Files]
Source: "bundle\*"; Excludes: "__pycache__,*.pyc,*.bak,*.log"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userdesktop}\星奕辅导"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\launcher\starplus_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\starplus-grid-57ddc504.ico"
Name: "{userprograms}\星奕辅导"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\launcher\starplus_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\starplus-grid-57ddc504.ico"
[Run]
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\launcher\starplus_launcher.py"""; WorkingDir: "{app}"; Description: "立即启动星奕辅导"; Flags: nowait postinstall skipifsilent
[Code]
function PriorLink(const Name: String): Boolean;
var
  Shell, Shortcut: Variant;
  Target: String;
begin
  Result := FileExists(Name);
  if not Result then Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Shortcut := Shell.CreateShortcut(Name);
    Target := Shortcut.TargetPath;
    // Never overwrite another app or a working shortcut in a different location.
    if (CompareText(Target, ExpandConstant('{app}\runtime\python\pythonw.exe')) = 0)
       and not FileExists(Target) then Result := False;
  except
    Result := True;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if (CompareText(ExpandConstant('{app}'), ExpandConstant('{localappdata}\Programs\StarPlus'))<>0) or
     DirExists(ExpandConstant('{localappdata}\StarPlus')) or DirExists(ExpandConstant('{app}')) or
     PriorLink(ExpandConstant('{userprograms}\星奕辅导.lnk')) or
     PriorLink(ExpandConstant('{userdesktop}\星奕辅导.lnk')) or PriorLink(ExpandConstant('{commondesktop}\星奕辅导.lnk')) then
    Result := '检测到已有星奕安装或数据。为避免覆盖，请在没有安装过星奕的 Windows 用户环境中使用空库安装包。';
end;
