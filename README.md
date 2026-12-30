![StarPlus V1.1.0 HomeEdition Installer](site/public/banner.svg)

# StarPlus V1.1.0 HomeEdition Installer

**[Windows 家庭版 v1.1.0 · Android v1.1.0](CHANGELOG.md)**

[安装与升级](site/guide/install.md) · [数据备份与恢复](site/guide/backup.md) · [English](README_EN.md) · [使用手册](site/guide/index.md) · [16 张架构图](site/architecture/index.md) · [开发目录](site/development/index.md) · [接口](site/development/api.md) · [数据字典](site/development/database.md) · [版本记录](CHANGELOG.md)

星奕辅导面向 K12 学生。学生用手机或电脑拍下题目，检查框选范围，再按自己的节奏阅读解答。遇到没看懂的一步，可以展开讲解、听语音、换解法或追问。家长通过管理入口配置模型与语音。

[功能全景](site/guide/features.md) · [Windows 升级](site/guide/upgrade.md) · [Android 升级](site/guide/android-upgrade.md) · [教学数据质量](site/architecture/data-quality.md) · [隐私说明](PRIVACY.md) · [已知限制](KNOWN_ISSUES.md) · [软件物料](SBOM.spdx.json)

**私有评审中。** 本仓库提供 Windows、Web/H5 和 Android 源码与文档。含个人配置的家庭安装包和真实学习资料在本地加密保存，不在本仓库提供下载。项目自有代码采用 [Apache-2.0](LICENSE)。参阅[授权范围](LICENSING.md)、[发布检查](site/release/index.md)和[自动检查](.github/workflows/docs.yml)。

**[下载 Windows 和 Android 试用版](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/releases/latest)** · 需登录有仓库访问权限的 GitHub 账号。HomeEdition 首次安装提供[公共教学库](data/README.md)（14,272 道题、3,767 个考点、12,100 个知识点，限非商业使用），Windows 完整包用于新装，升级包适配 catalog.3 用户目录版，默认关闭局域网。Android 试用签名版内部版本码为 13，支持识别到的原版试用库升级。普通 Clean 版从空库开始。联网辅导需自备模型配置。已有家庭版请勿用试用包升级。

## 第一次来，从这里开始

| 我想做什么 | 入口 |
|---|---|
| 用电脑、手机浏览器或安卓独立版 | [选择平台](site/guide/index.md) → [安装与授权](site/guide/install.md) → [家长配置](site/guide/models.md) |
| 看一张试卷如何拆题 | [约 7 秒的框选演示](site/public/demo.mp4) · [整卷与多小问操作](site/guide/study.md) |
| 跟踪一张照片的请求 | [时序与并发分支](site/architecture/solve.md) → [接口索引](site/development/api.md) → [Windows 求解入口](windows/bundle/app/apps/api/app/api/v2_solve.py) |
| 搭建环境或参与开发 | [构建条件](site/development/build.md) · [测试分层](site/development/testing.md) · [参与贡献](CONTRIBUTING.md) |
| 想直接浏览交互站 | [在本机启动文档站](#本机文档站) · [搜索与源码导航说明](site/handbook.md) |

![Windows 学生端，使用空接口响应和自编例题展示上传预览](site/public/crop.png)

## 从一道题到复习

| 功能 | 怎样使用 | 对应实现 |
|---|---|---|
| 拍照与整卷识题 | 从相册、截图或相机取图，旋转、框选，整卷按题选择 | [图片与分题](windows/bundle/app/apps/web/js/student.js) |
| 手机拍照，电脑辅导 | 扫码配对传图，在电脑预览后确认。手机直接用 H5 走单独授权 | [配对服务](windows/bundle/app/apps/api/app/api/pair.py) |
| 多层套问、分步理解 | 切换小问，完全理解后展开下一步，卡住时放大讲解 | [问题树](windows/bundle/app/apps/web/js/step_tree.js) · [反馈状态](site/architecture/learning.md) |
| 教师语音、追问与多解 | 选择讲解深度，按需朗读或换一种方法 | [单步讲解](windows/bundle/app/apps/web/js/step_explain.js) · [语音](windows/bundle/app/apps/api/app/api/speech.py) |
| 考点星云、知识星河 | 从标准考点查看关联题，沿先修关系回顾知识 | [数据关系](site/architecture/data.md) |
| 公共题库与错题本 | 收藏、查看复习内容、整理练习 | [学习流程](site/guide/study.md) |
| 家长后台 | 配置四个模型角色、语音、提示词和解题限制 | [后台页面](windows/bundle/app/apps/web/admin.html) · [常见问题](site/guide/faq.md) |

## 系统怎样工作

```mermaid
flowchart LR
  W["Windows / Web / H5"] --> F["FastAPI"]
  F --> V["视觉感知"]
  V --> A["提示词编排与文字或图文求解"]
  V --> B["Haystack 检索"]
  B --> P[("PostgreSQL + pgvector")]
  A --> S["SSE 流式反馈"]
  B --> S
  S --> W
  M["Android WebView"] --> J["Java 桥与本地数据"]
  J --> N["配置的模型服务"]
```

这张简图展示 Windows 默认路径。感知后，求解与召回并发启动。教材依据模式会先等检索结果。Android 独立版可以脱离电脑运行，新解答仍需模型网络连接。两端本地验算能力不同，手机记录也不自动回写电脑。

[运行环境](site/architecture/runtime.md) · [模型分工与五层编排](site/architecture/solve.md) · [判题与渲染边界](site/architecture/learning.md) · [并发与构建](site/architecture/delivery.md)

## 源码在哪里

```text
windows/
  bundle/launcher/         Windows 家庭版启动器与托盘
  bundle/app/apps/api/     FastAPI、模型服务、检索和迁移
  bundle/app/apps/web/     学生端、家长端与手机传图
  family-overlay/          家庭版专用的导入模块
android/
  app/                     Java 原生桥、界面资源、验算
  tests/                   安卓本地与设备测试
legacy-mvp/                独立的早期工程
site/                      当前手册、架构与交互站
scripts/                   图表、源码地图与发布检查
```

[Windows 基线说明](windows/README.md) · [安卓版本与签名边界](android/README.md) · [旧工程](legacy-mvp/README.md)

## 本机文档站

安装 Node.js 24、Python 3.11+ 和 Chrome 或 Edge。在仓库根目录运行以下命令。无系统浏览器时，安装依赖后执行 `npx playwright install chromium`。

```sh
npm ci --ignore-scripts
npm run docs:build
npm run docs:test
npm run docs:preview
```

首次构建完成后，Windows 用户下次可直接双击 [打开星奕文档.cmd](打开星奕文档.cmd)。使用 npm 时，打开终端显示的本机地址，路径为 `/StarPlus-V1.1.0-HomeEdition-Installer/`。在「源码地图」中选择功能、接口、函数或表，沿引用查看上下游。静态匹配不能覆盖所有运行时调用。文档构建不需要业务数据库、管理码或模型密钥。

[贡献规范](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) · [安全反馈](SECURITY.md) · [第三方组件](THIRD_PARTY_NOTICES.md) · [路线图](ROADMAP.md)
