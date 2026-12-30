# 测试分层与验收

[工程地图](./index.md) · [环境与构建](./build.md) · [接口索引](./api.md)

## 不启动应用的自检

从仓库根目录执行。第一个命令检查 Windows 家庭版 Python 源码语法，第二个检查学生脚本语法，第三个将合成样例输入 Android 的本地验算函数。

```powershell
python -B -X utf8 -c "import ast,pathlib; files=list(pathlib.Path('windows/bundle').rglob('*.py')); assert files; [ast.parse(p.read_text(encoding='utf-8-sig'),str(p)) for p in files]; print(len(files))"
node --check windows/bundle/app/apps/web/js/student.js
python -B -X utf8 android/tests/verify114.py
```

验算脚本输出实际断言数。这些断言包括应通过、应冲突和不支持的表达式。它们不能证明真实试题正确率、完整证明可验算或与桌面 SymPy 能力相同。

## Windows 隔离回归

在 Windows 上使用经过校验的运行时，执行以下命令。测试会在临时目录中初始化独立的 PostgreSQL 和 pgvector，使用模拟模型验证图片上传、流式求解、文本重解、删除、后台权限与重启。不会连接家庭数据库。

~~~powershell
python -B -m unittest discover -s tests -p windows_test.py
python -B tests/windows_pg.py --runtime 'C:\Program Files\StarPlus\runtime'
python -B -X utf8 android/tests/solver_pc111.py --android-only
python -B -X utf8 android/tests/build_contract.py
~~~

### 家庭版安装与升级回归

仅在无真实家庭资料的隔离工作目录执行。下列命令会编译加密测试包，并对重定向到临时路径的升级脚本进行静默测试。需具备完整的 Git 历史，供旧版文件指纹对照。

~~~powershell
python -B tests/windows_family.py --runtime 'C:\Program Files\StarPlus\runtime' --iscc 'D:\tools\ISCC.exe'
python -B tests/windows_update.py --iscc 'D:\tools\ISCC.exe'
~~~

升级测试保留合成配置、管理码、媒体及运行时标志文件，检查导入中断时拒绝升级、历史 1.0.12 程序更新及重复安装拦截。

## 先了解依赖，再选择测试

|入口|覆盖范围|前置条件或风险|
|---|---|---|
|`android/tests/admin114.py`|抽取 Java 管理逻辑进行本地断言|依赖 `android/tools/jdk-17*/bin`，使用临时目录|
|`android/tests/flows114.py`|移动端模拟视口与交互流程|Python Playwright 和 Edge，替换原生桥接、音频，无法验证真实录放效果|
|`android/tests/package114.py`|快照向量、配置、APK 资源和 DEX 校对|读取家庭私有材料、构建产物和本机数据库，不适用于通用 CI|
|`legacy-mvp/test_*.py`|旧工程回归|逐个检查测试是否依赖模型、图片或数据库，不能代替 Windows 家庭版回归|

不要在正式账户批量运行所有测试。涉及模型、语音、数据库写入或恢复的场景只在隔离环境执行，先明确测试范围与费用。

## 发布前手工矩阵

|场景|输入与操作|最低验收条件|
|---|---|---|
|冷启动、重复打开|隔离账户冷启再双击，最小化后再次打开|数据库可读、学生窗口正常唤醒、无重复后台|
|单题与多层小问|自拟文字题、含图题和共用材料的套问|核对识别文本、模态选择、小问归属、每问的步骤与答案|
|召回与流式输出|对照普通并发模式与教材参考模式|记录两个分支开始和结束时刻，不用事件展示顺序代替并发证据|
|整卷和跨端|两道独立题连续传图；断开再重连|队列无丢失、电脑确认前不开始辅导、可调整题框|
|反馈与语音|先不太理解，再完全理解|讲解对应当前步骤；完成后解锁下一步；真机核对可听性|
|学习与备份|隔离用户收藏、记错因、生成练习、导出后恢复|核对题目、图片、笔记、进度及归属，保留恢复前副本|
|Android 安装与升级|使用同签名测试包分别新装、覆盖升级|核对记录保留、权限、相机和音频；另测电脑离线时的手机独立使用|

记录平台、提交、前置条件、样例编号、预期与实际结果。把未执行项目标为待验证，测试附件只使用脱敏资料。

## HomeEdition 交付验收表

先按[构建说明](./build.md)准备两个本次生成的制品和上一版可信 APK。在当前终端配置 JDK 17 的 java、javac 和 Android 构建工具。执行以下命令时按实际目录替换示例路径。

~~~powershell
python -B android/tests/home_edition.py --previous-apk '..\previous\StarPlus-V1.1.0-HomeEdition-Android.apk'
python -B tests/public_examples.py android/release/StarPlus-V1.1.0-HomeEdition-Android.apk ../home-stage/bundle/launcher/catalog
apksigner.bat verify --verbose --print-certs android/release/StarPlus-V1.1.0-HomeEdition-Android.apk
~~~

下表列出每次发布的验收要求。执行后记录标签、Git 提交、设备型号或模拟器、系统版本、构建工具版本、运行时指纹和两个制品的 SHA-256。没有执行的场景标注待验证，避免将自动断言、模拟器运行和实体设备测试混记。

|检查项|应看到的结果|
|---|---|
|版本与签名|当前发行标签 v1.1.0-catalog.3，界面 1.1.0，HomeEdition APK 内部码 12。核对包名、签名证书和受信任的升级来源|
|APK 文件|ZIP 原始条目无反斜杠或重名，KaTeX CSS 指向 20 个可读字体。断网核对根号、分式、大小括号和化学式|
|双端新装|无预置家庭密钥、授权设备和学习记录。题数 14,272，考点 3,767，节点 12,100，知识关系 15,645，向量 18,039。抽查教材定位|
|Windows 重启|独立目录首次导入后重新启动，检查关系、版本、向量与初始化标记。中断后只在隔离目录重试|
|Android 迁移|同签名试用空库、18 题版、code 10 及 code 11 分别覆盖到 12。旧示例共 14,290 题，其他未改动基库为 14,272。二次启动不重复导入，个人记录不丢失。私人快照不自动替换|
|模型与检索|用模拟服务检查默认与自定义前缀、空事件超时、已有正文的断流和异常结束。记录检索与 LLM 2 开始时间、考点与相似题到达时间|
|许可与制品|对照许可声明、发布附件名称和下载后的 SHA-256，确认未带入个人配置、测试数据及签名文件|

无参数的 `tests/public_examples.py` 只覆盖静态示例与教学数据。双端实包校验必须提供 APK 与 Windows 已暂存的 catalog 目录。运行结果附在对应私有 Release 的说明或脱敏验收记录中。
