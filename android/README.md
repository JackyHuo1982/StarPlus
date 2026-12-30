# 安卓源码核对与恢复

本次核对的应用包为 cn.starplus.tutor，版本 1.1.4，versionCode 7，最低 Android API 29，目标 API 35。AndroidManifest.xml、build.ps1 的输出文件名及 release 目录最高版本一致。

- 原始文件 StarPlus-Family-1.1.4.apk 的 SHA-256 为 5497C0E4B74CA8AA7B845C2AB4C35767DBFC41A69363E6D4CB4A8A16CF4FC5CD。
- 对照原包，app/assets 下 62 份文件逐一与 APK 内对应资源的 SHA-256 一致，原 build/dex/classes.dex 与 APK 内 classes.dex 一致。无新于此 APK 的 app 源文件。此项核对未从 Java 重新编译或在手机安装。
- 收录 app、tests、四份构建与导出脚本、工具依赖清单和锁文件，共 97 份原文件，复制后逐份按 SHA-256 比对。Main.java 中保留了识别历史导入版本的摘要常量。测试中的 testing-only 为模拟口令。

## 恢复要点

1. 仅恢复已有应用时，从私密备份还原上述原始 APK 并核对摘要。它内含家庭数据和访问凭据，须按敏感文件保管。手机安装后新增的学习记录须从该手机另行备份。
2. 重新生成家庭 APK 时，先在可信 Windows 环境恢复 StarPlus 电脑版及其 Python 运行环境。按 build.ps1 准备 tools/jdk-17*、tools/android-15 构建工具及 tools/android-35/android.jar。工具二进制文件和模拟器不在源码中。
3. 从 [StarPlus-Installer-Data](https://github.com/JackyHuo1982/StarPlus-Installer-Data) 的加密备份取回 build/mobile112.spx 和原用户 LocalAppData 下的 StarPlusAndroidPrivate 目录（含 sign.p12、sign.password、家庭导入密码.txt）。务必在执行 build.ps1 前恢复原签名材料，缺失时脚本会生成新的签名，无法覆盖升级原签名安装的应用。原始 spx 快照对应当时的家庭包；需要刷新快照时再核对 snapshot.py 的本机路径和数据库连接。
4. 仅在私有构建目录运行 build.ps1。打包会生成随机加密材料，新 APK 不保证与留存 APK 逐字节相同。请确认包名、版本、签名和功能后再分发给家庭成员。
