[Setup]
AppId=StarPlusHomePatch4
AppName=星奕辅导 Windows 家庭版更新
AppVersion=1.1.0
AppPublisher=StarPlus
CreateAppDir=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=StarPlus-V1.1.0-HomeEdition-Update-x64
SetupIconFile=bundle\assets\starplus.ico
Uninstallable=no
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
DisableWelcomePage=no
UsePreviousAppDir=no
[Files]
Source: "home_update.py"; Flags: dontcopy
Source: "update.zip"; Flags: dontcopy
[Code]
function InitializeSetup(): Boolean;
begin
  Result := True;
  if not WizardSilent and (ExpandConstant('{param:ACTION|UPDATE}')='ROLLBACK') then
    Result := MsgBox('确认回退到 catalog.3？将保留家庭配置及个人学习记录。', mbConfirmation, MB_YESNO)=IDYES;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  PythonExe, Profile, Action: String;
  Status: Integer;
begin
  Result := '';
  PythonExe := ExpandConstant('{localappdata}\Programs\StarPlus\runtime\python\python.exe');
  Profile := ExpandConstant('{localappdata}\StarPlus');
  Action := ExpandConstant('{param:ACTION|UPDATE}');
  if (Action <> 'UPDATE') and (Action <> 'ROLLBACK') then
    Result := '不支持此操作。'
  else if CheckForMutexes('Local\StarPlus10LauncherMutex') or FileExists(Profile+'\pgdata\postmaster.pid') then
    Result := '请右键点击托盘图标，安全退出星奕辅导并等待数据库关闭后再继续。'
  else if not FileExists(PythonExe) or not FileExists(Profile+'\.env') or not FileExists(Profile+'\pgdata\PG_VERSION') then
    Result := '仅支持已完成首次启动的 Windows 家庭版 catalog.3。请勿卸载已有版本。'
  else if CompareText(GetSHA256OfFile(PythonExe), '#PYTHON_SHA#') <> 0 then
    Result := '运行时版本不匹配。已保留原有安装和资料。'
  else begin
    ExtractTemporaryFile('home_update.py');
    ExtractTemporaryFile('update.zip');
    WizardForm.PreparingLabel.Caption := '正在核对安装版本、更新教学数据并检查回退条件，请勿关闭电脑。';
    if not Exec(PythonExe, '-I -B -X utf8 "' + ExpandConstant('{tmp}\home_update.py') + '" "' + Profile + '" ' + Action,
                ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Status) then
      Result := '更新程序启动失败。'
    else if Status <> 0 then
      Result := '更新未完成。请核对原版及备份，检查资料目录的 home-update.log。请勿卸载已有版本。';
  end;
end;
