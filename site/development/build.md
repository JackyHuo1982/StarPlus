# 开发环境、构建与部署

[工程地图](./index.md) · [测试分层](./testing.md) · [数据字典](./database.md)

## 选择可执行的目标

需要恢复家庭构建材料时，按 [StarPlus-Installer-Data](https://github.com/JackyHuo1982/StarPlus-Installer-Data) 的说明操作。解密目录必须与源码工作区分开。

|目标|只用源代码能完成吗|还需准备|
|---|---|---|
|阅读代码、检查 Python 与 JavaScript 语法|可以|本机 Python、Node.js|
|Android 局部验算回归|可以|Python 3.10 或更高版本、Node.js|
|运行本机正式版完整服务|不能直接运行|匹配的 Python、PostgreSQL 16、pgvector、独立用户数据目录及初始化材料|
|复建 Windows 家庭安装包|不能直接生成|Inno Setup、运行时、种子、家庭配置和安装密码|
|复建 Android 家庭 APK|不能直接生成|JDK、Android 工具链、内置 Python、家庭快照与签名材料|

**不要把家庭构建当成公开发行流程。** 这套源码没有提供可公开派发的家庭数据、模型密钥或预先签名的通用安装包。公开版若要从零搭建，需另行准备无私密材料的初始化、配置与构建流程。

## 只读开发环境

从仓库根目录检查工具和文件。以下命令不会安装依赖、启动服务或连接模型。

```powershell
git status --short
python --version
node --version
Get-Content windows/runtime-inventory.txt
Get-Content android/app/AndroidManifest.xml
```

`windows/runtime-inventory.txt` 是安装环境的依赖清单，包含 FastAPI、Alembic、Haystack、pgvector、SymPy 等。它不包含 Python 解释器、PostgreSQL 二进制、数据库扩展文件或各平台系统依赖。`legacy-mvp` 的依赖、迁移和启动脚本不能代替正式版。

## Windows 正式版运行路径

1. 在独立 Windows 测试账户或虚拟机准备 `windows/bundle` 副本。不要直接在已有正式账户启动第二份启动器，系统托盘单实例、默认数据目录和端口会互相影响。
2. 配齐 `runtime/python/python.exe`、`runtime/pgsql/bin/pg_ctl.exe`、pgvector 及配套初始化材料。启动器在 `seed/starplus_seed.dump` 存在时恢复种子，并处理 `seed/media`。无种子不能假定题库及两个向量表齐全。
3. 在独立测试环境检查 `install_prefs.json`、数据根目录与网络边界。用户数据默认位于 `%LOCALAPPDATA%\StarPlus`，可由 `STARPLUS_DATA_ROOT` 指定独立目录。检查 `.env` 时不要把内容输出到日志。仅在可信的隔离网络中测试。
4. 入口 `launcher/starplus_launcher.py` 启动或复用 PostgreSQL，组装数据库连接，在 `app/apps/api` 内运行 Alembic 迁移检查，然后启动 `uvicorn app.main:app`。应用生命周期还会初始化学习、组卷和时限表，不能以迁移文件数量判断全库结构。
5. 查看运行时状态文件的实际端口。在本地访问 `/healthz`，确认 `db_ok` 和 `pgvector_enabled`，对照预期题库行数。使用内存回退时整体状态可能显示 `degraded`，要分项判断。最后检查学生端 `/` 和家长入口 `/admin`。

正式版默认 API 端口 18765，数据库端口 55436。启动器可重新选择可用端口，已运行的本应用数据库按其实际端口复用。若迁移日志有警告，应进一步核对实际表结构。

## Windows 家庭版构建边界

- `mobile.iss` 指定 Windows 10 起、x64 兼容环境。用独立私有副本准备 `bundle`，按 `windows/README.md` 叠加 `family-overlay`，配齐 `bundle/runtime`、`bundle/seed` 和同级 `profile13`。
- 编译完整包前通过受控构建环境提供 `SP_BUILD_PASSWORD`，脚本要求至少 24 个字符。这是安装包密码，与模型密钥分开。用 Inno Setup 编译 `mobile.iss`，安装时检查目标账户路径。该脚本默认位置是 `%LOCALAPPDATA%\Programs\StarPlus`，与本机正式版的 Program Files 路径有别。
- `update13.iss` 只覆盖清单中的选定文件，适用目标为通过校验的家庭版 1.0.10 或 1.0.11。不可用它初始化一台新电脑。

## Android 家庭版构建边界

在专用的私有构建副本工作。`android/build.ps1` 调用 Android 命令行工具，不依赖仓库中不存在的 Gradle 包装器。

1. 在 `android/tools` 配置唯一的 `jdk-17*`、`android-15` 构建工具目录及 `android-35/android.jar`。确认 `core-lambda-stubs.jar`、`d8.bat`、`aapt2`、`zipalign`、`apksigner.bat` 可用。最低 API 为 29。
2. `bundle_family.py` 从 `build/mobile112.spx` 读取快照，并依赖用户私有目录中的家庭导入材料。构建脚本调用固定路径的 Windows 内置 Python。缺少这些输入时停止，不要提交替代密钥。
3. 若要覆盖升级，先恢复原有签名材料并核对证书。缺少签名文件时脚本会生成新签名。家庭包内含可直接使用的配置，务必限制成品访问。
4. 在具备上述条件的私有环境运行 `android/build.ps1`。脚本依次编译 Java、生成 DEX、链接资源、嵌入家庭快照、对齐和签名并校验。预期产物 `android/release/StarPlus-Family-1.1.4.apk`。测试签名一致性、升级保留和新装路径后再交付。

对现有家庭包的材料核对不能替代新构建、真机安装或真实模型验证。
