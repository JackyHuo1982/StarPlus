# StarPlus V1.1.0 HomeEdition Installer · Android

包名为 `cn.starplus.tutor`，最低 API 29，目标 API 35。统一显示版本为 **1.1.0**，本次 **HomeEdition 的 versionCode 为 12**。Clean 和私人 Family 使用源码默认的 8。旧家庭版 1.1.4 使用序号 7。核对升级时请同时检查包名、序号与签名证书，不能只看版本名称。测试签名无法覆盖原签名应用，切勿为绕过签名问题卸载旧应用。

## 选择构建

从[私有 Releases](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/releases/latest) 下载时优先选择 `StarPlus-V1.1.0-HomeEdition-Android.apk`。使用[安装和升级表](../site/guide/install.md)核对来源、包名、签名及当前安装。升级或换机前按[备份说明](../site/guide/backup.md)导出可恢复副本。

|模式|初始资料|用途|
|---|---|---|
|Clean 加 `-HomeEdition`|随包教学库和向量，家长自配模型与语音|本次下载版|
|Clean|空库，无凭据|开发、初装测试|
|Family|授权家庭快照和私有配置|仅限私人迁移|

## 独立构建与首次使用

使用 Windows、PowerShell 7.4+ 及 JDK 17。工具目录默认是 `android/tools`，可通过 `-ToolsRoot` 指定其他路径。该目录内需有唯一的 `jdk-17*` 文件夹、`android-15` 构建工具目录（含 D8、AAPT2、zipalign、apksigner 和 core-lambda-stubs.jar），以及 `android-35/android.jar`。请从可信 SDK 安装中准备这些文件。工具二进制及模拟器不随源码分发。

在仓库根目录执行以下命令。只有首次创建全新的开发签名目录时才加 `-InitializeSigning`。

```powershell
pwsh -File android/build.ps1 -Mode Clean -InitializeSigning
pwsh -File android/build.ps1 -Mode Clean
python -X utf8 android/tests/build_contract.py Clean
```

Clean 输出为 `android/release/StarPlus-Clean-1.1.0-code8.apk`。Clean 不需要电脑版、数据库、Python 或家庭快照即可打包，最后一条检查命令需要 Python 3.10+。首次打开后请由家长点击「家长后台」，设置本机管理码，在「模型与语音」配置视觉感知、文字求解和图文求解。向量模型和教师语音可另行配置。也可在「数据与备份」导入家庭快照。没有快照时，历史、题库及知识索引初始为空。真实模型请求仍需联网。

默认开发签名目录为 `%LOCALAPPDATA%/StarPlusAndroidCleanPrivate`。也可用 `-Vault` 指定仓库外的专用私有目录。保管好签名和口令。普通构建缺失签名会终止，显式初始化也不能写入已有目录。每次编译使用新的临时目录，仅打包 [资源清单](assets.list) 中的前端文件。新增资源后应同步更新清单和测试。

## 家庭版构建与升级

1. 从本地加密备份恢复原 `mobile112.spx`、签名 `sign.p12`、`sign.password` 及 `家庭导入密码.txt`。文件名中的 112 表示沿用的快照格式。默认快照路径为 `android/build/mobile112.spx`，默认私有目录为 `%LOCALAPPDATA%/StarPlusAndroidPrivate`。
2. 对可信的原始家庭 APK 运行 `apksigner.bat verify --print-certs`，取得签名证书的 SHA-256 摘要。原家庭 APK 1.1.4 文件的 SHA-256 为 `5497C0E4B74CA8AA7B845C2AB4C35767DBFC41A69363E6D4CB4A8A16CF4FC5CD`，文件摘要与证书摘要用途不同。
3. 在私有构建环境使用带 cryptography 的 Python。以下命令中的变量分别指向可信证书摘要、Python 可执行文件、快照及私有目录。

```powershell
pwsh -File android/build.ps1 -Mode Family -ExpectedCertSHA256 $cert -Python $python -Snapshot $snapshot -Vault $vault
python -X utf8 android/tests/build_contract.py Family
```

输出为 `android/release/StarPlus-Family-1.1.0-code8.apk`。脚本签名前后核对证书，Family 禁止生成新签名。家庭 APK 自带可还原的模型凭据和家庭记录，按明文敏感资料保管，不要上传到源码仓库或公开发布。覆盖安装前另行备份手机新增记录。已有的本机配置优先保留，如需更换快照，请在后台手动导入。

如需从运行中的 Windows 安装重新生成快照，使用桌面应用 Python 运行 `android/snapshot.py`。安装目录默认来自 `%ProgramFiles%/StarPlus`，数据目录默认来自 `%LOCALAPPDATA%/StarPlus`，可用 `STARPLUS_INSTALL_ROOT` 和 `STARPLUS_DATA_ROOT` 覆盖。脚本从所选数据目录的 `pgdata/postmaster.pid` 读取端口，核对可用的运行状态和数据库实际目录，仅建立只读连接。请先备份旧快照，重新生成会替换 `android/build/mobile112.spx`。旧版 `export.py` 还会重写部分前端资源，常规构建无需执行。

## HomeEdition 构建与旧试用库迁移

按上文准备独立试用签名，在仓库根目录执行以下命令。实际打包另需 Python，执行 Java 测试时将 JDK 17 的 bin 加入 PATH。

~~~powershell
python -B packaging/catalog.py
pwsh -File android/build.ps1 -Mode Clean -HomeEdition
python -B android/tests/home_edition.py
~~~

输出位于 `android/release/`。自行生成的签名无法覆盖仓库试用 APK。CatalogUpgrade 仅识别已知旧版试用基库，空库与版本码 10 的常规升级结果为 14,272 题，版本码 9 的示例另保留 18 题。若另行导入家庭快照或基库内容未知，避免自动覆盖。测试需核对二次启动、回滚和手机自有记录。见[双端校验表](../site/development/testing.md)。

## 回归验证

以下命令不访问正式数据。前两项依赖 Node.js，最后一项需要 Python Playwright 和 Chrome，测试用模拟桥接与隔离网络运行。

```powershell
python -X utf8 android/tests/verify114.py
python -X utf8 android/tests/solver_pc111.py --android-only
python -X utf8 android/tests/build_contract.py
python -X utf8 android/tests/solver_contract.py
```

`package114.py`、`verify112.py` 与 `verify113.py` 是对应历史版本的快照及二进制比对工具，依赖当时的私有 APK、快照和 DEX。请勿将它们用作当前版的通用检查。

## 历史回归索引

以下记录只说明原版本、原样例和原环境。新版本的验收按[测试分层](../site/development/testing.md)记录。

- 1.1.1 — [家长管理](tests/admin111.md)、[学习与交互](tests/learn111.md)、[求解与验算](tests/solver111.md)
- 1.1.4 — [学习模块复测](tests/learn114.md)
