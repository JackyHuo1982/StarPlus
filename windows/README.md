# Windows 源码核对

正式安装版位于 C:\Program Files\StarPlus。bundle 内 146 个文件与正式安装目录逐项 SHA-256 相同，包括 app、assets、launcher、install_prefs.json、README_INSTALL.txt。排除缓存、旧启动器备份、卸载程序、运行时和数据库种子。runtime-inventory.txt 来自内置 Python 的 81 项安装元数据，仅用于核对依赖，无法替代完整运行时。

## 正式版与家庭版

以 20261229-1542 归档内 StarPlusFamilyBuild-20261224 的 bundle 为家庭版 1.0.12 基准。146 个对应文件中 144 个一致。两个 install_prefs.json 均设置 allow_lan 为 true，空白不同。正式版启动器包含复用已运行数据库端口的修复，与工作目录 tmp/launcher-port-1226 的版本一致。家庭版启动器保留家庭导入逻辑，另有 family_keys.py，三个差异文件原样保存在 family-overlay。tmp/family/mobile13/stage 仅有 pair.py 和 index.html，两者与正式版相同。legacy-mvp 为另一套较早的扁平工程，不能覆盖正式版。

## 恢复与构建边界

正式版的加密备份和恢复说明见 [StarPlus-Installer-Data](https://github.com/JackyHuo1982/StarPlus-Installer-Data)。

- 恢复本机正式版时使用 bundle 与匹配的正式版 runtime、seed、用户数据和配置。保持用户数据目录独立，禁止向现有数据目录直接覆盖数据库。Windows DPAPI 绑定的凭据跨账户时需要另外迁移。
- 如需重建家庭版，请在独立、未纳入版本控制的临时目录中复制 bundle、mobile.iss、update13.iss。将 family-overlay 结构合并入该副本的 bundle，保留 launcher 下的两个家庭版脚本。不要直接用正式启动器替换家庭版启动器。
- 恢复匹配的家庭版 bundle/runtime、bundle/seed 以及与 bundle 同级的 profile13。家庭版种子和凭据导入标记必须配套。完整构建用 Inno Setup 编译 mobile.iss，构建密码通过临时环境变量 SP_BUILD_PASSWORD 提供，至少 24 个字符。旧家庭版增量构建使用 update13.iss，仅适用于脚本校验通过的 1.0.10 或 1.0.11。
- 这些脚本来自原有构建归档。此备份未重新生成安装包，不代表家庭版已合入后续正式版端口修复。运行时、种子、profile13、配置和密钥不得提交源码仓库。
