# StarPlus V1.1.0 HomeEdition Installer · Windows 家庭版

本目录保存 Windows 家庭版源码。历史基线来自本机安装目录和 1.0.12 构建归档。当前源码已修改，不能再按旧版 146 文件的校验值判断发布是否成功。业务配置、密钥、管理员口令、学习记录、原图、种子、运行时均不得提交到本仓库。正式数据的加密备份在本地单独保管。

## Windows 家庭版安装入口

[私有 Releases](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/releases/latest) 中的 `StarPlus-V1.1.0-HomeEdition-Installer-x64.exe` 用于全新安装。内置公共教学库，不包含家庭凭据或记录。已有资料请先核对[安装路径和版本](../site/guide/install.md)，再按[家庭备份手册](../site/guide/backup.md)处理。下文的私人迁移包与历史增量升级包有单独的适用范围。

## 运行时与版本

- 版本源为 `bundle/VERSION`，启动器、API 和两个 Inno 脚本读取它。学生页、家长页的预置标题在构建和测试时比对。Windows 单实例互斥名称沿用旧版，以防不同版本同时运行。
- Windows x64 使用 CPython 3.13.2、PostgreSQL 16.9 和 pgvector 1.0.0。优先从同批可信离线备份还原完整 runtime。需要重建时，在隔离目录放置 Windows x64 Python 发行版和 PostgreSQL 便携运行时，安装匹配 PostgreSQL 16 的 pgvector 扩展至 pgsql/lib 和 pgsql/share/extension，再使用独立 Python 从可信离线 wheel 目录按 runtime-inventory.txt 精确安装。该文件锁定 81 个分发包版本，不包含二进制文件或包哈希，仍需核对离线材料的签名或校验清单。
- 源码目录外的示例检查命令如下。用自有目录替换路径。

```powershell
python -m pip install --no-index --find-links D:\wheelhouse --only-binary=:all: --no-deps --target D:\stage\bundle\runtime\python\Lib\site-packages -r windows\runtime-inventory.txt
python -B windows\prepare.py --bundle windows\bundle --runtime D:\stage\bundle\runtime
python -B tests\windows_test.py
python -B tests\windows_pg.py --runtime D:\stage\bundle\runtime
```

最后一项创建临时数据库并只监听本机地址，通过模拟模型测试。它不需要正式数据库和真实凭据。干净构建不携带家庭导入脚本或种子，首次运行创建空库和本机配置。

## HomeEdition 教学库安装包

使用上文已验证的运行时和空白输出目录，从仓库根目录执行。构建时需要 Python 3.11 以上和 Inno Setup 6。

~~~powershell
python -B packaging/catalog.py
python -B packaging/clean.py 'D:\stage\bundle\runtime' '..\home-stage' --home
ISCC.exe '..\home-stage\clean.iss'
~~~

公共教学库通过 `launcher/catalog` 在首次迁移后导入。核对 14,272 道题、3,767 个考点、12,100 个知识点、15,645 条知识关系、教材目录关联和 18,039 个向量。只使用独立测试账户实测启动、重启、导入中断和本机监听。构建中不使用私人种子、profile13 或家庭签名。

## 私人家庭迁移包

1. 在不受 Git 管理的空白目录 D:\stage 复制 bundle、mobile.iss，再将 family-overlay 合并到该副本的 bundle。启动器仅有一份，家庭版增加 family_keys.py 用于首次导入。恢复匹配的 bundle\runtime 与 bundle\seed\starplus_seed.dump、可选 seed\media，以及同批的 profile13。profile13 只允许 .env、admin_code.local.txt、family-key-import.pending 和 media。必须使用为迁移导出的可移植密文和对应配置。无法直接把绑定原账户的 DPAPI 数据库与其他批次的资料混装。
2. 仅在首次准备可信、完整的家庭导出时使用 --record-seed。该步骤会在本机临时端口执行隔离恢复，核对核心表、向量、媒体和四个模型角色，并在临时库测试账户凭据绑定，生成不含密钥的私有 seed\manifest.json。缺少材料、签名校验不符或数据库未能恢复时停止。已有清单时只运行第二条命令，不要重新生成清单来掩盖校验失败。

```powershell
python -B windows\prepare.py --bundle D:\stage\bundle --profile D:\stage\profile13 --record-seed
python -B windows\prepare.py --bundle D:\stage\bundle --profile D:\stage\profile13
```

3. 验证通过后，仅向本次构建进程提供至少 24 字符的临时 SP_BUILD_PASSWORD，使用 Inno Setup 6 编译 D:\stage\mobile.iss。密码单独保管。只在尚无星奕安装或数据的 Windows 账户使用完整包。归档中空的 seed 目录不能作为有效输入。
4. 启动器恢复时使用单事务并检查退出码。初始化中断时保留 pg-bootstrap.pending 和资料，重试时核对来源。非空 pgdata 缺少 PG_VERSION、现有数据库缺少原配置、迁移失败、健康检查未就绪时停止并保留数据。请先查看当前账户 %LOCALAPPDATA%\StarPlus\logs，并使用同批备份恢复，避免删除 pgdata。凭据导入成功后才会移除家庭凭据待导入标记。

## 保留数据的家庭增量升级

使用 Inno Setup 6 编译 windows\update13.iss。该脚本只写程序文件，保留既有用户目录、runtime、seed 与家庭导入组件。请提前备份并完整退出托盘。只有默认当前用户安装目录、已经完成首次启动且通过旧版文件指纹检查的 1.0.10、1.0.11、1.0.12 家庭版可升级。此脚本不适用于安装在 `C:\Program Files\StarPlus` 的 Windows 家庭版。验证时请使用隔离 Windows 账户，检查旧配置、语音、四个模型、题库和媒体在升级前后保持一致。编译通过不等同于对真实家庭数据完成升级验收。
