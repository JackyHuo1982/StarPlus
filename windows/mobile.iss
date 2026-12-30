#define VersionFile FileOpen("bundle\VERSION")
#define ReleaseVersion FileRead(VersionFile)
#expr FileClose(VersionFile)
#define P GetEnv("SP_BUILD_PASSWORD")
#if Len(P) < 24
#error Missing installation password
#endif
#if !FileExists("bundle\seed\manifest.json") || !FileExists("bundle\seed\starplus_seed.dump") || !FileExists("profile13\.env") || !FileExists("profile13\admin_code.local.txt") || !FileExists("profile13\family-key-import.pending") || !FileExists("bundle\launcher\family_keys.py")
#error Incomplete family package. Run windows/prepare.py before compiling.
#endif
[Setup]
AppId=StarPlusFamily202612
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
OutputBaseFilename=StarPlus-Family-{#ReleaseVersion}-x64
SetupIconFile=bundle\assets\starplus.ico
UninstallDisplayIcon={app}\assets\starplus.ico
Compression=lzma2/fast
SolidCompression=yes
Encryption=yes
Password={#P}
WizardStyle=modern
CloseApplications=no
[Messages]
WizardPassword=请输入安装密码
PasswordLabel1=本安装包包含家庭学习记录、管理员口令及模型密钥，已加密保护。
PasswordLabel3=请输入单独保存的安装密码，区分大小写。
PasswordEditLabel=安装密码(&P)
IncorrectPassword=安装密码错误，请检查大小写。
ButtonNext=下一步(&N) >
ButtonBack=< 上一步(&B)
ButtonInstall=安装(&I)
ButtonCancel=取消
ButtonFinish=完成(&F)
WizardReady=准备安装星奕辅导
ReadyLabel1=将为当前 Windows 用户安装星奕辅导。
ReadyLabel2a=点击“安装”继续。安装后首次启动会恢复本地题库和学习记录，请耐心等待。
WizardInstalling=正在安装星奕辅导
InstallingLabel=正在安装，请稍候。
WizardFinished=安装完成
FinishedHeadingLabel=星奕辅导已安装
FinishedLabel=首次启动会恢复题库、模型配置及个人记录。请勿重复启动。
[Files]
Source: "bundle\*"; Excludes: "__pycache__,*.pyc,*.bak,*.log"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "profile13\*"; DestDir: "{localappdata}\StarPlus"; Flags: onlyifdoesntexist recursesubdirs createallsubdirs uninsneveruninstall
[Icons]
Name: "{userdesktop}\星奕辅导"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\launcher\starplus_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\starplus-grid-57ddc504.ico"
Name: "{userprograms}\星奕辅导"; Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\launcher\starplus_launcher.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\starplus-grid-57ddc504.ico"
[Run]
Filename: "{app}\runtime\python\pythonw.exe"; Parameters: """{app}\launcher\starplus_launcher.py"""; WorkingDir: "{app}"; Description: "立即启动星奕辅导"; Flags: nowait postinstall skipifsilent
[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if (CompareText(ExpandConstant('{app}'), ExpandConstant('{localappdata}\Programs\StarPlus'))<>0) or
     DirExists(ExpandConstant('{localappdata}\StarPlus')) or DirExists(ExpandConstant('{app}')) or
     FileExists(ExpandConstant('{userdesktop}\星奕辅导.lnk')) or FileExists(ExpandConstant('{commondesktop}\星奕辅导.lnk')) then
    Result := '检测到已有星奕安装或数据。为避免覆盖，请在没有安装过星奕的 Windows 用户环境中使用本迁移包。';
end;
