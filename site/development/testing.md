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
