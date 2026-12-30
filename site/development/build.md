# 开发环境、构建与部署

[工程地图](./index.md) · [测试分层](./testing.md) · [数据字典](./database.md)

## 选择可执行的目标

需要恢复家庭构建材料时，按本地备份中的恢复说明操作。解密目录必须与源码工作区分开。

|目标|只用源代码能完成吗|还需准备|
|---|---|---|
|阅读代码、检查 Python 与 JavaScript 语法|可以|本机 Python、Node.js|
|Android 局部验算回归|可以|Python 3.10 或更高版本、Node.js|
|Windows HomeEdition|需本机工具|匹配运行时、Python 3.11+、Inno Setup 6 和仓库的 data 目录|
|Android HomeEdition|需本机工具|JDK 17、Android SDK、PowerShell 7、Python、独立测试签名和 data 目录|
|运行 Windows 家庭版完整服务|不能直接运行|匹配的 Python、PostgreSQL 16、pgvector、独立用户数据目录及初始化材料|
|复建 Windows 私人家庭迁移包|不能直接生成|Inno Setup、运行时、种子、家庭配置和安装密码|
|复建 Android 私人快照 APK|不能直接生成|JDK、Android 工具链、内置 Python、家庭快照与签名材料|

**不要把家庭构建当成公开发行流程。** 这套源码没有提供可公开派发的家庭数据、模型密钥或预先签名的通用安装包。空库构建路径见下文。对外分发仍需另行审核。

## 只读开发环境

从仓库根目录检查工具和文件。以下命令不会安装依赖、启动服务或连接模型。

```powershell
git status --short
python --version
node --version
Get-Content windows/runtime-inventory.txt
Get-Content android/app/AndroidManifest.xml
```

`windows/runtime-inventory.txt` 是安装环境的依赖清单，包含 FastAPI、Alembic、Haystack、pgvector、SymPy 等。它不包含 Python 解释器、PostgreSQL 二进制、数据库扩展文件或各平台系统依赖。`legacy-mvp` 的依赖、迁移和启动脚本不能代替 Windows 家庭版。

## 新开发机准备 Windows 运行时

1. 为源码、构建输出、测试账户和签名材料使用不同目录。先查仓库根目录的 VERSION 和 packaging/runtime.sha256。保留一份原始校验清单。不要复制使用中的家庭资料目录。
2. 优先取同批可信、已验证的 x64 运行时。若从头组装，按 windows/runtime-inventory.txt 准备 81 个匹配版本的离线 wheel，并按 [Windows 构建说明](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/blob/main/windows/README.md) 检查解释器、驱动和扩展。所需软件为 CPython 3.13.2、PostgreSQL 16.9 和同架构 pgvector 1.0.0。软件可从各自官方发行渠道取得，需另核签名和文件摘要。
3. 保持 `runtime/python` 与 `runtime/pgsql` 并列。确认 Python 有对应标准库、site-packages 和桌面模块，PostgreSQL 有可执行文件、共享库、初始化资源及匹配的 vector 扩展。不要把 pgdata 或上一次测试的资料放进 runtime。
4. 先运行下列检查。版本一致不保证运行时字节一致。clean.py 复制后忽略 Python 缓存并复算整个运行时的固定指纹。如果不一致，先找回已核准的版本。不可直接改写指纹绕过校验。

~~~powershell
python -B windows/prepare.py --bundle windows/bundle --runtime '..\runtime'
python -B packaging/catalog.py
~~~

下文安装路径仅作示例。没有既有安装时，把每条命令中的 `C:\Program Files\StarPlus\runtime` 替换为上述独立的 `..\runtime`。编译器 `ISCC.exe` 应可从当前会话调用。

## Windows 家庭版运行路径

1. 在独立 Windows 测试账户或虚拟机准备 `windows/bundle` 副本。不要直接在已有正式账户启动第二份启动器，系统托盘单实例、默认数据目录和端口会互相影响。
2. 配齐 `runtime/python/python.exe`、`runtime/pgsql/bin/pg_ctl.exe`、pgvector 及配套初始化材料。启动器在 `seed/starplus_seed.dump` 存在时恢复种子，并处理 `seed/media`。HomeEdition 无需家庭种子，首次启动在迁移后从 launcher/catalog 初始化。Clean 默认不装入公共题库。
3. 在独立测试环境检查 `install_prefs.json`、数据根目录与网络边界。用户数据默认位于 `%LOCALAPPDATA%\StarPlus`，可由 `STARPLUS_DATA_ROOT` 指定独立目录。检查 `.env` 时不要把内容输出到日志。仅在可信的隔离网络中测试。
4. 入口 `launcher/starplus_launcher.py` 启动或复用 PostgreSQL，组装数据库连接，在 `app/apps/api` 内运行 Alembic 迁移检查，然后启动 `uvicorn app.main:app`。应用生命周期还会初始化学习、组卷和时限表，不能以迁移文件数量判断全库结构。
5. 查看运行时状态文件的实际端口。在本地访问 `/healthz`，确认 `db_ok` 和 `pgvector_enabled`，对照预期题库行数。使用内存回退时整体状态可能显示 `degraded`，要分项判断。最后检查学生端 `/` 和家长入口 `/admin`。

Windows 家庭版默认 API 端口 18765，数据库端口 55436。启动器可重新选择可用端口，已运行的本应用数据库按其实际端口复用。若迁移日志有警告，应进一步核对实际表结构。

## Windows 家庭版构建边界

- `mobile.iss` 指定 Windows 10 起、x64 兼容环境。用独立私有副本准备 `bundle`，按 `windows/README.md` 叠加 `family-overlay`，配齐 `bundle/runtime`、`bundle/seed` 和同级 `profile13`。
- 编译完整包前通过受控构建环境提供 `SP_BUILD_PASSWORD`，脚本要求至少 24 个字符。这是安装包密码，与模型密钥分开。用 Inno Setup 编译 `mobile.iss`，安装时检查目标账户路径。该脚本默认位置是 `%LOCALAPPDATA%\Programs\StarPlus`，与本机 Windows 家庭版的 `C:\Program Files\StarPlus` 安装路径不同。
- 家庭完整包需要使用 windows/prepare.py 核对种子和媒体。update13.iss 适用家庭版 1.0.10、1.0.11 和 1.0.12，仅更新明确列出的程序文件。不要用于新装。

## 空库构建与隔离测试

在源码库根目录使用 Python 3.11+、受信任的匹配运行时和 Inno Setup。目标目录必须尚不存在，且位于源码库外。检查通过后才会生成编译脚本。不要在生成目录添加额外文件。

~~~powershell
python -B packaging/clean.py 'C:\Program Files\StarPlus\runtime' '..\clean-stage'
ISCC.exe '..\clean-stage\clean.iss'
~~~

运行时按相对路径与内容计算摘要，排除 Python 字节码缓存，再核对已锁定的包版本。空库版默认只在本机监听，不带家庭种子、媒体目录和模型配置。安装时拒绝覆盖已有用户目录。

## Android 构建

Android API 29 起，目标 API 35。使用 JDK 17、Android 35 平台、构建工具、PowerShell 7 和可配置的 Python。详情见仓库 android/README.md。

~~~powershell
pwsh -File android/build.ps1 -Mode Clean -ToolsRoot '..\tools' -Vault '..\test-signing' -InitializeSigning
~~~

仅首次创建独立测试签名时使用初始化开关。后续复用相同的签名目录。家庭版选择 Family，提供原始私有快照、原签名材料和受信任的证书 SHA-256。禁止用测试证书覆盖家庭应用。Android 源 Manifest 默认版本码为 8，HomeEdition 在临时构建目录改为 13。

## HomeEdition 内置公共教学库

首次创建资料时加载 14,272 道题、3,767 个考点、12,100 个知识点、16,241 条知识关系和 18,039 条预计算向量。旧试用库迁移条件见[安装表](../guide/install.md)。离线可浏览，在线模型需自行配置。构建只读取主仓库 [data 目录](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/tree/main/data)，无需连接原始数据库。教学数据仅限非商业用途，署名及许可随包附于 NOTICE.txt。

~~~powershell
python -B packaging/clean.py 'C:\Program Files\StarPlus\runtime' '..\home-stage' --home --previous '..\previous-stage\bundle'
ISCC.exe '..\home-stage\clean.iss'
ISCC.exe '..\home-stage\update.iss'
pwsh -File android/build.ps1 -Mode Clean -HomeEdition -ToolsRoot '..\tools' -Vault '..\test-signing'
python -B tests/public_examples.py android/release/StarPlus-V1.1.0-HomeEdition-Android.apk ../home-stage/bundle/launcher/catalog
~~~

上例 previous-stage 是适配的 catalog.3 原版构建目录，按该标签在全新目录用同一运行时生成。缺少可信旧版时仅构建完整包，去掉 --previous 参数及对应路径，跳过 update.iss。

Windows 安装程序以 HomeEdition 命名，家庭数据迁移包仍通过 mobile.iss 单独构建。Windows 首次迁移完成后用单个事务写入公共教学库与现有向量。Android HomeEdition 内部版本码为 13，家庭版与普通空库版仍为 8。Android HomeEdition 和普通空库版使用同一试用签名，历史家庭签名与试用签名不同。请勿卸载已有家庭版来试用。
