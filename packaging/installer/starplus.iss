; StarPlus V1.0-Dev Build (星奕辅导) Windows 一键安装包脚本（Inno Setup 6）
; 零 Docker / 零 WSL2 / 内置便携 PG16+pgvector + 独立 Python 3.13 + 种子题库

#define MyAppName "星奕辅导"
#define MyAppEnName "StarPlus V1.0-Dev Build"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "StarPlus Local"
#define MyAppExeRel "runtime\python\pythonw.exe"
#define MyAppLauncherRel "launcher\starplus_launcher.py"

[Setup]
AppId={{8D6B4F21-7F6A-4C93-9B3E-5A2E1C8D1001}
AppName={#MyAppName} ({#MyAppEnName})
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\StarPlus
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir=..\..\dist
OutputBaseFilename=StarPlus-V1.0-Dev-Build-Installer-x64
SetupIconFile=..\assets\starplus.ico
UninstallDisplayIcon={app}\assets\starplus.ico
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式（星奕辅导）"; GroupDescription: "快捷方式："
Name: "allowlan"; Description: "允许局域网设备访问（给孩子平板/手机用，自动放行端口 18765）"; GroupDescription: "家庭网络共享："

[Files]
Source: "..\build\stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\cache\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeRel}"; Parameters: """{app}\{#MyAppLauncherRel}"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\starplus.ico"
Name: "{group}\使用与首次配置指南"; Filename: "{app}\README_INSTALL.txt"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeRel}"; Parameters: """{app}\{#MyAppLauncherRel}"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\starplus.ico"; Tasks: desktopicon

[Run]
; 1. 静默补装 VC++ 2015-2022 运行库（已装时 1638 / 3010 均不报错）
Filename: "{tmp}\vc_redist.x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "正在检查并安装 Microsoft Visual C++ 运行库..."; Flags: runhidden waituntilterminated skipifdoesntexist
; 2. 若勾选局域网访问，添加 Windows 防火墙入站放行规则
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""StarPlus 1.0 (TCP 18765)"""; Flags: runhidden waituntilterminated; Tasks: allowlan
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""StarPlus 1.0 (TCP 18765)"" dir=in action=allow protocol=TCP localport=18765 profile=any"; StatusMsg: "正在配置家庭局域网防火墙放行规则 (TCP 18765)..."; Flags: runhidden waituntilterminated; Tasks: allowlan
; 3. 安装完成后立即启动星奕辅导
Filename: "{app}\{#MyAppExeRel}"; Parameters: """{app}\{#MyAppLauncherRel}"""; WorkingDir: "{app}"; Description: "立即启动 {#MyAppName}（首次启动将自动初始化题库，约需 15-30 秒）"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; 卸载时自动清理防火墙规则
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""StarPlus 1.0 (TCP 18765)"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveStarPlusFirewallRule"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var
  PrefsPath: String;
  JsonContent: String;
begin
  if CurStep = ssPostInstall then
  begin
    PrefsPath := ExpandConstant('{app}\install_prefs.json');
    if WizardIsTaskSelected('allowlan') then
      JsonContent := '{"allow_lan": true}'
    else
      JsonContent := '{"allow_lan": false}';
    SaveStringToFile(PrefsPath, JsonContent, False);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\StarPlus');
    if DirExists(DataDir) then
    begin
      if MsgBox(
        '是否同时删除孩子的错题本、原图和本地学习数据？' + #13#10 + #13#10 +
        '数据目录：' + DataDir + #13#10 +
        '（选择“否”将保留所有错题与配置，方便以后重装或升级）',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2
      ) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
