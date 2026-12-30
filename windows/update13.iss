#define VersionFile FileOpen("bundle\VERSION")
#define ReleaseVersion FileRead(VersionFile)
#expr FileClose(VersionFile)
[Setup]
AppId=StarPlusFamilyUpdate110
AppName=星奕辅导家庭版升级
AppVersion={#ReleaseVersion}
DefaultDirName={localappdata}\Programs\StarPlus
DisableDirPage=yes
DisableProgramGroupPage=yes
UsePreviousAppDir=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=StarPlus-Family-Update-{#ReleaseVersion}-x64
SetupIconFile=bundle\assets\starplus.ico
Uninstallable=no
CreateUninstallRegKey=no
CreateAppDir=yes
WizardStyle=modern
CloseApplications=no
[Messages]
ReadyLabel1=升级已安装的星奕辅导家庭版，保留本机设置和学习记录。
ReadyLabel2a=请先右键退出托盘中的星奕辅导，然后继续。
ButtonInstall=立即升级
FinishedLabel=升级完成，请从原来的桌面快捷方式启动。手机首次访问需在电脑首页点击「手机授权」。
[Files]
Source: "bundle\app\apps\api\app\api\pair.py"; DestDir: "{app}\app\apps\api\app\api"; Flags: ignoreversion
Source: "bundle\app\apps\web\index.html"; DestDir: "{app}\app\apps\web"; Flags: ignoreversion
Source: "bundle\app\apps\web\js\step_explain.js"; DestDir: "{app}\app\apps\web\js"; Flags: ignoreversion
Source: "bundle\app\apps\web\js\student.js"; DestDir: "{app}\app\apps\web\js"; Flags: ignoreversion
Source: "bundle\assets\welcome.wav"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "bundle\launcher\starplus_launcher.py"; DestDir: "{app}\launcher"; Flags: ignoreversion
Source: "bundle\VERSION"; DestDir: "{app}"; Flags: ignoreversion
Source: "bundle\launcher\seed_check.py"; DestDir: "{app}\launcher"; Flags: ignoreversion
Source: "bundle\app\apps\api\app\main.py"; DestDir: "{app}\app\apps\api\app"; Flags: ignoreversion
Source: "bundle\app\apps\api\app\core\config.py"; DestDir: "{app}\app\apps\api\app\core"; Flags: ignoreversion
Source: "bundle\app\apps\web\admin.html"; DestDir: "{app}\app\apps\web"; Flags: ignoreversion
[Code]
function Matches(Name, Expected: String): Boolean;
var P: String;
begin
  P := ExpandConstant('{app}\') + Name;
  Result := FileExists(P) and (CompareText(GetSHA256OfFile(P),Expected)=0);
end;
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  Log(ExpandConstant('{app}'));
  if (CompareText(ExpandConstant('{app}'),ExpandConstant('{localappdata}\Programs\StarPlus'))<>0) or
     FileExists(ExpandConstant('{app}\VERSION')) or
     not FileExists(ExpandConstant('{localappdata}\StarPlus\pgdata\PG_VERSION')) or
     not FileExists(ExpandConstant('{localappdata}\StarPlus\.env')) or
     FileExists(ExpandConstant('{localappdata}\StarPlus\family-key-import.pending')) or
     not FileExists(ExpandConstant('{app}\launcher\family_keys.py')) or
     not FileExists(ExpandConstant('{app}\runtime\python\pythonw.exe')) or
     not ((Matches('app\apps\api\app\api\pair.py', '7dd14dcf5512560d8a486faff7d1190ea612e8d3bdfb151cb2bdd8e26c6da1d0') or Matches('app\apps\api\app\api\pair.py', '3db49d281bbd0f8b7461c36f4dd757b444cd4753631d1454adb8f12186f98ec8')) and (Matches('app\apps\web\index.html', 'd4c3ed7049325e54077c4313f5255d56767eb738f3569e472013b5f3513795de') or Matches('app\apps\web\index.html', 'ce869631beb22900a45568339bedc7212e032b9b9842c3cf7ea95cc1bb421d4f') or Matches('app\apps\web\index.html', 'b1230050e4443629899610d66a7a67b9c1fff2e7e930b4fa6ce62b83f1b3768f')) and (Matches('app\apps\web\js\step_explain.js', 'c342eb4ce1cba8813960d7c294ee702e883ef2125bbba4322b01b5c6453c72c7') or Matches('app\apps\web\js\step_explain.js', '7e96589ed0b9051a39f7d173a3c61f326b0e8500d4b241594b481b76164ea9be')) and (Matches('app\apps\web\js\student.js', '148d5f0785407b0f3859cfd4db32602f23b5f4267cf648a0da68436f211ebfe8') or Matches('app\apps\web\js\student.js', 'cc67896f8b0e95efb00b85c66a0d2ccc022ed6860fee27bc8c45d826c7351d3c'))) then
    Result := '未找到匹配的星奕辅导家庭版 1.0.10、1.0.11 或 1.0.12，未修改任何数据。请在原安装账户下运行。'
  else if (CompareText(ExpandConstant('{app}'),ExpandConstant('{localappdata}\Programs\StarPlus'))=0) and CheckForMutexes('Local\StarPlus10LauncherMutex') then
    Result := '请从右下角托盘右键退出星奕辅导，再继续升级。';
end;
