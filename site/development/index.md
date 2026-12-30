# 工程地图

[环境与构建](./build.md) · [测试分层](./testing.md) · [接口索引](./api.md) · [数据字典](./database.md) · [用户手册](../guide/index.md)

从一道题入手，先找到呈现页面，再跟进网络请求、模型路由和结果保存。以下路径均相对仓库根目录。文档以最初归档提交 `d9907a5` 为代码基准。这里保留了不同版本的文件边界，避免将旧工程误当作桌面后端。

## 先看顶层

配套的加密备份保存在独立私有仓库 [StarPlus-Installer-Data](https://github.com/JackyHuo1982/StarPlus-Installer-Data)。仅浏览文档或源码无需访问该仓库。

|位置|职责|阅读建议|
|---|---|---|
|`windows/bundle/`|Windows 本机正式版源码和静态资源|从 `launcher/starplus_launcher.py` 开始|
|`windows/family-overlay/`|家庭包特有的启动和导入逻辑、安装偏好差异|与正式版对照，只在独立构建目录叠加|
|`windows/mobile.iss`、`windows/update13.iss`|家庭完整包与特定旧版本升级脚本|先核对适用版本与私有输入|
|`android/`|独立 APK 代码、资源、测试和家庭打包脚本|先读 `app/Main.java`、`app/assets/app.js`|
|`legacy-mvp/`|旧版扁平后端、前端、实验和测试|仅历史参考，测试结果不能代表正式版|
|`docs/`|原始方案和历史图表|用于了解意图，实际边界应回查源码|
|`site/`|当前用户与开发文档|文档生成物与私有恢复材料分开保存|

## 跟踪 Windows 拍照辅导

下面的路径相对于 `windows/bundle/app/apps/`。启动器准备数据库、用户目录和服务端口，`api/app/main.py` 挂载 API、学生页和管理页。

|想核对的行为|从前端跟到后端|
|---|---|
|裁剪、屏幕截图、整卷编辑|`web/index.html`、`web/js/fs_cropper.js`、`paper_editor.js` → `api/app/api/v2_assets.py`、`api/app/services/paper.py`|
|电脑接收手机照片|`web/phone.html`、`web/js/phone.js`、`pairdesk.js` → `api/app/api/pair.py`|
|题图识别与题干修订|`web/js/student.js` → `api/app/api/v2_solve.py` → `api/app/schemas/perception.py`|
|提示词与模型调用|`api/app/services/prompt_compiler.py`、`api/app/prompts/`、`api/app/services/model_registry.py`|
|考点召回及索引|`api/app/haystack_pipes/rag_pipeline.py`、`api/app/services/vector_outbox.py`|
|流式输出与局部验算|`api/app/api/sse_hub.py`、`api/app/haystack_pipes/sandbox_verify.py` → `web/js/sse.js`、`render.js`|
|小问、逐步解锁、语音|`web/js/step_tree.js`、`step_explain.js`、`step_speech.js` → `api/app/api/v2_step_explain.py`、`speech.py`|
|题库、错题、专项练习|`web/js/atlas.js`、`learning.js`、`exampaper.js` → `api/app/api/v2_atlas.py`、`v2_mistakes.py`、`learning.py`、`exampaper.py`|
|家长后台、数据和运行观测|`web/admin.html`、`web/js/admin.js` → `api/app/api/admin.py`、`archives.py`、`solve_limits.py`、`api/app/services/solve_trace.py`|

同一行中省略目录的文件沿用前面最近一个完整路径所在目录。查看解题耗时应区分普通并发模式 `concurrent` 与需要先获取教材参考的 `textbook_grounded`。不能仅凭函数用了异步语法就推断所有配置都不等待检索。

## 跟踪 Android 独立版

|位置（相对 `android/app/`）|职责|
|---|---|
|`AndroidManifest.xml`、`Main.java`|应用声明、Activity、WebView、`Phone` 和 `Parent` 桥接|
|`Admin.java`、`Mobile.java`、`Capture.java`、`Screen.java`|家长功能与移动设备交互|
|`assets/app.js`、`mobile.js`、`paper.js`|页面、移动工具和试卷编辑|
|`assets/solver.js`、`prompts.json`、`verify.js`|解题展示、提示词资源与本地数值检查|
|`assets/learn.js`、`learn_exam.js`、`admin.js`|学习记录、练习与管理|

Android 使用独立前端和本地桥接，不能把 Windows 的 102 条路由当作 Android 接口契约。跨端核对时先选相同样例与操作，再比较输入、展示结果、持久化位置和权限。
