<div align="center">
  <img src="apps/web/assets/starplus-logo.svg" alt="星奕辅导 StarPlus V1.0-Dev Build Logo" width="84" height="84" />
  <h1>星奕辅导 · StarPlus V1.0-Dev Build</h1>
  <p><strong>面向 K12 学生的开源拍照辅导与知识图谱学习系统</strong></p>
  <p>
    <img src="https://img.shields.io/badge/License-Apache--2.0-blue.svg" alt="License: Apache-2.0" />
    <img src="https://img.shields.io/badge/Python-3.13-3776AB.svg" alt="Python 3.13" />
    <img src="https://img.shields.io/badge/FastAPI-SSE%20Streaming-009688.svg" alt="FastAPI" />
    <img src="https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-336791.svg" alt="PostgreSQL 16 + pgvector" />
    <img src="https://img.shields.io/badge/Frontend-Native%20ESM%20%2B%20KaTeX-F59E0B.svg" alt="Native ESM" />
    <a href="https://github.com/JackyHuo1982/StarPlus/actions/workflows/ci.yml"><img src="https://github.com/JackyHuo1982/StarPlus/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  </p>
</div>

---

## 项目简介

**星奕辅导（StarPlus）** 是一套可完全部署在个人电脑或家庭局域网中的 K12 智能拍照解题与按步辅导系统。它不止于“调用大模型直接给答案”，而是将 **视觉纠偏去噪、L1–L5 分层 Prompt 编译、教材考点并发检索、SymPy 符号独立验算、四级理解原地追问、3D 考点星云 / 知识星河图谱、星港题库与沉浸刷题舱** 融为一体，同时支持 **Docker 开发部署** 与 **零 Docker 的 Windows 一键桌面安装包**。

---

## 版本选择（同仓双分支）

本仓库同时维护两个开源版本分支，按需选择：

| 版本分支 | 适用人群与平台 | 核心特点 | 直达入口 |
| :--- | :--- | :--- | :--- |
| **V1.0 开发版（当前 `main` 分支）** | 开发者 / 二次开发 / Windows 桌面与局域网浏览器 | 极简原生全栈架构、Docker 开发底座、Windows 离线安装包、完整 37 项 CI 测试 | [浏览源码 (`main`)](https://github.com/JackyHuo1982/StarPlus/tree/main) · [下载 `v1.0.0`](https://github.com/JackyHuo1982/StarPlus/releases/tag/v1.0.0) |
| **V1.1.0 家庭版（`v1.1.0-home-edition` 分支）** | 家庭日常使用（**Windows + Android 独立 App + Web/H5**） | 基于 V1.0 演进，新增**手机拍题转电脑学习、整卷识题、分步解锁、语音讲解（TTS）与 Android 独立版** | [查看家庭版导览](docs/HOME_EDITION.md) · [切换分支源码](https://github.com/JackyHuo1982/StarPlus/tree/v1.1.0-home-edition) · [下载 `v1.1.0`](https://github.com/JackyHuo1982/StarPlus/releases/tag/v1.1.0-catalog.4) |

---

## 文档导航

| 文档 | 适用对象 | 主要内容 |
| :--- | :--- | :--- |
| **[V1.1.0 家庭版导览 (docs/HOME_EDITION.md)](docs/HOME_EDITION.md)** | 家庭用户 / Android & Windows | 了解基于 V1.0 演进的 **Windows + Android 家庭版**特性、版本对比与安装包下载入口 |
| **[用户使用指南 (docs/USER_GUIDE.md)](docs/USER_GUIDE.md)** | 家长 / 学生 / 首次部署者 | 模型 API Key 配置、拍照与四级精讲、3D 星云/星河/刷题舱玩法、手机局域网配置、后台管理与 FAQ |
| **[技术架构与开发地图 (docs/ARCHITECTURE.md)](docs/ARCHITECTURE.md)** | 开发者 / 架构审阅者 | 功能→代码精准映射表、数据库 ER 图、SSE 流式与 L1–L5 Prompt 引擎、SymPy 沙箱、安全架构与 Windows 打包原理 |
| **[API 与 SSE 接口参考 (docs/API_REFERENCE.md)](docs/API_REFERENCE.md)** | 前端 / 小程序 / 集成开发者 | 全量 REST 与 SSE 流式接口清单、鉴权请求头、SSE 事件契约与 Swagger 交互文档入口 |
| **[生产部署与环境变量指南 (docs/DEPLOYMENT.md)](docs/DEPLOYMENT.md)** | 运维 / 服务器部署者 | Linux Docker 生产部署、高熵密钥生成、Nginx HTTPS SSE 零缓冲反代、备份恢复、Windows 打包与全量 `STARPLUS_*` 变量表 |
| **[常见问题与排障手册 (docs/FAQ.md)](docs/FAQ.md)** | 所有用户 | 局域网手机访问与相机权限、`/healthz` 与 `index_outbox` 指标解读、API Key 换机重填、端口冲突排障 |
| **[贡献指南 (CONTRIBUTING.md)](CONTRIBUTING.md)** | 开源贡献者 | 开发环境搭建、37 项 `pytest` 与 JS 自检命令、迁移/提交规范与协议合规 |
| **[安全政策 (SECURITY.md)](SECURITY.md)** | 所有用户 | 密钥加密保护机制、漏洞私下报告流程与 Issue 脱敏规范 |
| **[更新日志 (CHANGELOG.md)](CHANGELOG.md)** | 所有用户 | `v1.0.0` 完整功能与安全加固里程碑 |

---

## 界面预览

| 拍照解题工作台与每日回炉 | 3D 考点星云（3,767 颗标准考点） |
| :---: | :---: |
| ![拍照解题工作台](docs/screenshots/01-home-scanner.png) | ![3D 考点星云](docs/screenshots/02-exam-starfield-3d.png) |
| **3D 知识星河 DAG（12,100 个知识星团）** | **星港公共题库与智能刷题大厅** |
| ![3D 知识星河](docs/screenshots/03-knowledge-galaxy-3d.png) | ![星港公共题库](docs/screenshots/04-starport-qbank.png) |

---

## 核心功能一览

| 模块 | 核心能力 |
| :--- | :--- |
| **📷 拍照解题与四级按步精讲** | 支持拍照、相册上传、屏幕全屏框选截图与纯文字输入；自动去噪纠偏并剥离 EXIF；流式输出结构化解题步骤，每一步均支持「看懂了 / 有点模糊 / 没看懂 / 追问」原地拆解，支持换种解法、整题追问与 2x 高清长图导出。 |
| **🧮 SymPy 独立符号验算** | 针对方程/方程组、代数化简、数值计算等题型，在白名单 AST 沙箱中独立求值与交叉核验，避免纯大模型“一本正经地算错数”。 |
| **✦ 考点星云（3D 交互星图）** | 全屏 3D 深空聚类可视化展示学科与学段考点分布，标注掌握度光晕，支持搜索定位、查看通用策略/易错点与一键联动刷题。 |
| **☄ 知识星河（3D DAG 图谱）** | 概念 / 实验 / 技能多类型节点 DAG 拓扑星河，点击任意节点自动点亮前置先修（Ancestors）与后继解锁链路，辅助溯源补基础。 |
| **🚀 星港题库与沉浸刷题舱** | 支持难度光谱筛选、盲盒抽 1 题、5 题限时冲刺、透明手写演草纸、三级渐进提示（破题锦囊 → 答案解析 → 舱内 AI 流式精讲）与错题本回炉复习。 |
| **📱 手机端局域网极简适配** | 针对手机竖屏（`≤ 768px`）专属优化：极简拍照首页、触屏四角大把手裁剪 + 一键旋转 90°、解题页双悬浮球折叠考点抽屉与操作菜单、星云/星河/题库按需展开。 |
| **🛠 教研与运维管理后台 (`/admin`)** | 6 大管理模块：模型与加密密钥管理、L1–L5 Prompt 插件、单步讲解模板、公共考点管理、题库与 DAG 图谱批量导入/去重审核、工单与运行追踪瀑布。 |
| **📦 零 Docker Windows 打包** | 内置便携 Python 3.13 + 便携 PostgreSQL 16 (pgvector) + Win32 托盘启动器 + Inno Setup 6 脚本，可编译为单文件离线安装包供家庭电脑直接安装。 |

---

## 技术架构

### 1. 系统整体分层架构

```mermaid
flowchart TB
  subgraph Client["客户端层（零重型框架 · 原生 ESM + KaTeX）"]
    WebPC["桌面学生端<br/>拍照解题 / 3D 星云 / 3D 星河 / 题库"]
    WebMobile["手机端（≤768px 局域网）<br/>极简拍照 / 触屏裁剪 / 悬浮抽屉"]
    AdminUI["教研管理后台 /admin<br/>模型密钥 / Prompt / 题库审核 / 观测"]
  end

  subgraph API["在线热路径（FastAPI + Uvicorn · SSE 零缓冲流式）"]
    Routes["REST & SSE 路由<br/>v2_solve / v2_step_explain / v2_atlas / v2_mistakes / admin"]
    Prompt["L1-L5 Prompt 编译器<br/>学段 × 学科 × 题型 × 模态 × 上下文"]
    Verify["SymPy 白名单 AST 验算沙箱<br/>+ 公式归一化渲染"]
    Ingest["题库清洗与去重引擎<br/>分桶 n-gram 去重 + 质量门禁"]
  end

  subgraph Data["持久化与检索底座"]
    PG[("PostgreSQL 16 + pgvector<br/>唯一可信数据源 SSOT")]
    Redis[("Redis 7 / 内存回落<br/>SSE 断线缓冲与并发协调")]
    Outbox["事务发件箱 index_outbox<br/>后台温和向量化同步"]
    Media["本地私有媒体存储<br/>EXIF 剥离 + 原图/裁图"]
  end

  subgraph LLM["外部模型服务（管理员后台配置 · 零硬编码）"]
    Vision["Vision 视觉识别模型"]
    Coach["Coach 推理精讲模型"]
    Embed["Embedding 语义向量模型"]
  end

  WebPC & WebMobile & AdminUI -->|HTTP / SSE| Routes
  Routes --> Prompt & Verify & Ingest
  Routes <--> PG & Redis & Media
  PG --> Outbox --> Embed
  Prompt --> Vision & Coach
```

### 2. 一次拍照解题的 4 步并发流式引擎

```mermaid
sequenceDiagram
  autonumber
  participant U as 学生端（PC / 手机）
  participant API as FastAPI SSE 热路径
  participant V as Vision 视觉模型
  participant RAG as pgvector 并发检索
  participant C as Coach 推理模型
  participant S as SymPy 验算沙箱

  U->>API: 上传题图（自动纠偏、裁图、剥离 EXIF）
  API->>V: 识别题干、公式与学科/学段元信息
  V-->>API: 返回归一化 LaTeX 题干
  API-->>U: SSE 推送题干识别结果（星光流动态）
  par 并发执行
    API->>RAG: 检索标准考点、前置知识与相似母题
  and
    API->>C: 编译 L1-L5 Prompt 流式生成分步讲解
  end
  C-->>U: SSE 逐字流式推送思路与解题步骤
  RAG-->>U: SSE 推送推荐考点、易错点与举一反三
  API->>S: 对可验算题型执行独立符号求值核验
  S-->>U: 返回验算徽标（通过 / 差异提示 / 暂不支持）
```

---

## 开发目录结构（按功能快速定位）

```text
StarPlus-V1.0-Dev-Build/
├── apps/
│   ├── api/                                # FastAPI 后端工程
│   │   ├── alembic.ini                     # Alembic 数据库迁移配置
│   │   ├── migrations/versions/            # 0001~0006 增量数据库迁移脚本（兼容 PG16 & SQLite 单测）
│   │   └── app/
│   │       ├── main.py                     # 应用入口、生命周期、路由挂载与 /healthz
│   │       ├── api/                        # 接口层
│   │       │   ├── v2_solve.py             # 拍照解题、换种解法、整题追问与 SSE 流式接口
│   │       │   ├── v2_step_explain.py      # 四级理解反馈与单步原地拆解
│   │       │   ├── v2_atlas.py             # 考点星云、知识星河 DAG、公共题库与刷题舱接口
│   │       │   ├── v2_mistakes.py          # 私有错题本与每日回炉复习
│   │       │   ├── v2_assets.py            # 题图上传、去噪裁剪与安全读取
│   │       │   ├── sse_hub.py              # SSE 事件定序与断线重连缓冲
│   │       │   └── admin.py                # 后台管理 6 大 Tab 接口与批量导入/审核
│   │       ├── core/                       # config.py（配置）、security.py（鉴权/DPAPI/Fernet）、logging.py（脱敏日志）
│   │       ├── db/                         # models.py（24+ ORM 表）、session.py、init_db.py、dag.py
│   │       ├── haystack_pipes/             # rag_pipeline.py（混合检索）、sandbox_verify.py（SymPy 验算）、tagger_offline.py
│   │       ├── services/                   # prompt_compiler / formula_normalizer / model_registry / question_ingestor / vector_outbox / solve_trace / media_cleaner
│   │       ├── schemas/                    # Pydantic 请求/响应模型
│   │       └── prompts/                    # L1~L5 分层提示词与单步讲解模板
│   ├── web/                                # 前端学生端与管理后台（原生 HTML/CSS/ESM）
│   │   ├── index.html                      # 学生端 SPA（解题 / 考点星云 / 知识星河 / 公共题库）
│   │   ├── admin.html                      # 管理后台页面
│   │   ├── assets/starplus-logo.svg        # 方案 D「星奕矩阵」纯矢量品牌 LOGO
│   │   ├── css/                            # student.css（含 ≤768px 手机端全套适配）、admin.css
│   │   └── js/                             # student.js / atlas.js / starfield3d.js / galaxy3d.js / render.js / step_explain.js / fs_cropper.js / poster.js / sse.js / admin.js
├── packaging/                              # Windows 零 Docker 离线一键安装包工程
│   ├── launcher/starplus_launcher.py       # Win32 托盘启动器（拉起便携 PG16 + FastAPI + 局域网检测）
│   ├── installer/starplus.iss              # Inno Setup 6 安装脚本（含防火墙 TCP 18765 放行）
│   ├── scripts/                            # export_seed.ps1（脱敏导出种子库）、build_installer.ps1（一键出包）
│   └── assets/starplus.ico                 # 多分辨率 Windows 桌面与托盘图标
├── scripts/                                # 数据导入与运维脚本
│   ├── import_cn_math_taxonomy.py          # 导入中小学数学考点、知识节点与题库
│   ├── import_k12_kgraph.py                # 导入 K12-KGraph 理科多类型图谱
│   ├── import_textbook_catalog.py          # 导入小学/初中教材目录坐标
│   ├── sync_exam_points.py                 # 考点同步脚本
│   └── reconcile_vectors.py                # pgvector 向量对账与补建
├── tests/                                  # 后端自动化测试套件（pytest，37 项全绿）
├── infra/                                  # postgres/init.sql、nginx/nginx.conf
├── compose.windows.yaml                    # Windows 本机开发底座（PG16:55436 + Redis7:56386）
├── compose.yaml                            # 完整容器化部署（Nginx:8080 + API + PG16 + Redis7）
├── start_starplus.ps1 / stop_starplus.ps1  # Windows 本机开发一键启停脚本
├── .env.example                            # 非密钥环境变量模板
└── LICENSE                                 # Apache License 2.0 开源协议
```

---

## 快速开始

### 方式 1：Windows 本机开发模式（推荐开发者）

前置要求：Python 3.13、Docker Desktop。

```powershell
# 1. 首次初始化虚拟环境与依赖
.\scripts\install.cmd

# 2. 一键拉起 Docker (PG16:55436 + Redis7:56386) 与 FastAPI (18765)
.\start_starplus.ps1 -OpenBrowser
```

访问入口：
- 学生端首页：`http://127.0.0.1:18765/`
- 管理后台：`http://127.0.0.1:18765/admin`（默认开发口令见 `start_starplus.ps1` 或 `.env` 中的 `STARPLUS_ADMIN_TOKEN`）
- 健康检查：`http://127.0.0.1:18765/healthz`

停止服务：

```powershell
.\stop_starplus.ps1          # 仅停止 FastAPI
.\stop_starplus.ps1 -All     # 同步停止 PG16 与 Redis 容器
```

### 方式 2：完整 Docker Compose 容器部署

```bash
docker compose up -d --build
```

部署完成后访问 `http://127.0.0.1:8080/`。

### 方式 3：构建零 Docker 的 Windows 离线一键安装包

如需安装到没有 Docker / Python 环境的家庭电脑（安装需提前准备 Inno Setup 6 及 `packaging/cache/` 中的便携运行包）：

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\scripts\build_installer.ps1
```

产物输出至 `dist\StarPlus-V1.0-Dev-Build-Installer-x64.exe`。

---

## 首次使用：配置模型与导入公开数据

1. **配置大模型 API Key（安全零硬编码）**
   - 本项目**严禁在代码、Git 或 `.env.example` 中硬编码任何 API Key**；
   - 启动后进入 `http://127.0.0.1:18765/admin` → **「1. 模型与密钥管理」**，按需填入兼容 OpenAI 接口协议的 `vision`（视觉识题）、`coach`（解题精讲）、`embedding`（语义向量，可选）模型配置；
   - 密钥由服务端自动加密落库（Windows 使用 **DPAPI**，Linux/macOS 使用 **Fernet** 加密），日志系统自动脱敏。
2. **导入公开种子库（一键点亮星云、星河与题库，推荐）**
   - 仓库初始化默认保持**空库洁净启动**；如需 1 分钟拥有完整的 **3,767 个标准考点 + 12,100 个知识节点 + 14,598 条图谱边 + 239 册教材目录 + 14,320 道公共题库**，请从 [GitHub Releases (`v1.0.0`)](https://github.com/JackyHuo1982/StarPlus/releases/tag/v1.0.0) 下载已彻底脱敏的 `starplus-public-seed-v1.0.0.dump`（不含任何个人错题、原图或 API Key），在服务启动后执行：
     ```powershell
     docker cp starplus-public-seed-v1.0.0.dump starplus-win-postgres:/tmp/seed.dump
     docker exec starplus-win-postgres pg_restore -U starplus -d starplus --clean --if-exists --no-owner --no-privileges /tmp/seed.dump
     docker exec starplus-win-postgres rm -f /tmp/seed.dump
     ```
   - 如需从零自行拉取上游数据源清洗导入，也可直接运行 `scripts/import_cn_math_taxonomy.py`、`scripts/import_k12_kgraph.py`、`scripts/import_textbook_catalog.py`。

---

## 运行自动化测试

```powershell
$env:PYTHONPATH = "$PWD\apps\api"
.\apps\api\.venv\Scripts\python.exe -m pytest tests -q
```

当前基线 `v1.0.0` 全量 **37/37 测试通过**（涵盖感知并发、公式归一化、SymPy 验算沙箱、考点/图谱/题库导入与接口、工单与追踪瀑布、权限隔离与隐私剥离）。

---

## 开源数据与项目致谢

星奕辅导（StarPlus V1.0-Dev Build）仅面向个人学习与非商业研究使用，其知识图谱、标准考点、教材坐标与部分公共题库数据融合或借鉴自以下优秀开源项目，在此诚挚致谢：

| 开源项目 | 许可协议 | 融合 / 借鉴内容 | 对应导入与治理脚本 |
| :--- | :--- | :--- | :--- |
| **[xiaoyang111222/cn-math-taxonomy](https://github.com/xiaoyang111222/cn-math-taxonomy)** | CC BY-NC 4.0 | 中小学数学知识节点、前置依赖边、标准考点及公开数学题库 | `scripts/import_cn_math_taxonomy.py` |
| **[haolpku/K12-KGraph](https://github.com/haolpku/K12-KGraph)** | CC BY-NC-SA 4.0 | 数学、物理、化学三科细粒度概念/技能/实验知识图谱节点与关系边 | `scripts/import_k12_kgraph.py` |
| **[NBrangerF/China-Textbook-New](https://github.com/NBrangerF/China-Textbook-New)** | 公益整理（原教材版权归出版社） | 小学与初中教材目录元数据及课标章节目录（仅引用目录坐标，不分发教材 PDF） | `scripts/import_textbook_catalog.py` |
| **[mtvtopcom/k12-question-bank](https://github.com/mtvtopcom/k12-question-bank)** | 数据 CC BY 4.0 / 代码 MIT | 小学数学试导题库草稿；同时借鉴其按长度分桶 n-gram 去重、答案冲突检测与布鲁姆难度门禁规范 | `apps/api/app/services/question_ingestor.py` |

---

## 开源许可协议（License）

- **源代码许可**：本项目原创源代码采用 **[Apache License 2.0 (Apache-2.0)](LICENSE)** 协议开源。你可以自由使用、修改、分发或商业化使用本项目源代码框架，仅须保留版权声明与本协议文本。
- **第三方数据声明**：本项目导入脚本所引用的第三方开源题库、标准考点、教材目录与知识图谱数据，其版权与许可均归原开源项目与对应出版社所有（如 `CC BY-NC 4.0` / `CC BY-NC-SA 4.0`），**仅供个人学习与非商业研究使用**；如需对外分发或使用相关数据，请严格遵守各自原许可协议。
