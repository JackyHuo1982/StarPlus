# StarPlus 1.0（K12 拍照解题系统）技术架构与部署设计汇总

本文档完整汇总了围绕 `deepset-ai/haystack`（Haystack 3.x）开展的技术调研，以及 **StarPlus 1.0** 基于 **FastAPI + Haystack + PostgreSQL (pgvector)** 的四层技术架构、双模型并发编排、数据库与图谱设计、理科特种元素前后端渲染及 Docker Compose 部署蓝图。

---

## 一、 Haystack 3.x 框架调研与选型定位

### 1. 核心定位与特性
**Haystack** 是由 deepset 主导开发的开源 Python AI 编排框架（Apache-2.0），3.x 版本以“面向生产环境的上下文工程与 Agent 编排”为核心：
* **生产级 Agent 护栏：** 内置生命周期钩子（`before_llm`、`before_tool`、`after_run` 等），支持 `ToolBudgetHook`（限制工具调用次数）、`BackupAnswerHook`（步数耗尽兜底）及 `SkillToolset`（渐进式技能加载）。
* **显式强类型管道：** 支持 DAG、条件路由（`ConditionalRouter`）、原生循环（Loops）以及完整的 YAML 序列化，便于版本管理与单元测试。
* **原生异步与评估：** 支持 `AsyncPipeline` 异步并发，内置 `LLMEvaluator`、`FaithfulnessEvaluator` 等评估器；配套 **Hayhooks** 可直接封装为 REST API 或 MCP Server。

### 2. 在拍照解题与教研业务中的职责边界
**核心原则：热路径极简，重能力解耦。** FastAPI 独占流式热路径，PostgreSQL 承载结构化业务与图谱，Haystack 负责 AI 加工与检索引擎。

| 业务模块 | 底层存储与热路径（不用 Haystack） | AI 加工与检索（非常适合 Haystack） |
| :--- | :--- | :--- |
| **拍照解题主链路** | FastAPI + `AsyncOpenAI` 直连流式输出（最低 TTFT） | 考点/母题 RAG、SymPy 独立子进程沙箱验算 |
| **题库** | PostgreSQL 业务表（CRUD、富文本、OSS 媒体） | 向量入库、语义搜相似母题、题库查重 |
| **错题本** | PostgreSQL（错题记录、艾宾浩斯复习计划） | 错因诊断归类、基于薄弱点推送变式题 |
| **标准考点** | PostgreSQL（考纲目录树、通用易错点资产） | “先检索候选 + 再 LLM 精选”防幻觉自动打标 |
| **知识点图谱** | PostgreSQL 递归 CTE（节点/边存储、DAG 防成环） | 教材抽取知识点关系、图谱增强推题（GraphRAG） |

---

## 二、 StarPlus 1.0 四层技术架构总览

系统自上而下划分为四个解耦层级：

1. **多端交互与特种渲染层（Client Layer）**
   * **端形态：** 桌面浏览器（Web/H5）与微信小程序（`<web-view>` 复用核心渲染页）。
   * **三段式渐进渲染：** 基于 `POST` SSE 流依次点亮「学科标签与可编辑题干」→「标准考点与通用易错点卡片」→「流式解析步骤」。
   * **增强交互：** 支持学生修改识别题干后**跳过 LLM 1 直连纯文本重解**；集成 `modern-screenshot` 离屏 2x 导出高清分享海报。
2. **FastAPI 网关与双路并发编排层（Orchestration Layer）**
   * **双入口路由：** `/api/v2/solve/stream`（完整拍照链路）与 `/api/v2/solve/text/stream`（纯文本重解链路）。
   * **阶段 1（感知与配图预处理）：** 轻量多模态 **LLM 1** 在 1~1.5s 内输出极简 JSON；若含图，触发 **OpenCV 光照除法漂白引擎**裁剪原题图并上传 OSS。
   * **阶段 2（`asyncio.Queue` 双路并发扇出）：** 感知完成后零等待劈分两路——**热路径**（5 层动态 Prompt 编译器 + LLM 2 流式求解）与**旁路**（Haystack 考点召回 + PG 零延迟带出通用易错点）。
3. **AI 与 Haystack 智能引擎层（AI Engine Layer）**
   * **在线能力：** 双模型路由、高并发考点向量检索、解题尾声 **SymPy 沙箱验算**（`MathSandboxVerifier`）。
   * **离线能力：** 题库查重入库、局部索引防幻觉打标、**DSPy 离线提示词优化**（最优模板固化回线上插件库）。
4. **统一数据与知识底座（Data & Storage Layer）**
   * **单库双表解耦：** PostgreSQL 15+ 业务主表作为唯一可信源，Haystack `PgvectorDocumentStore` 独立维护向量表，通过 UUID 主键与 JSONB 元数据双向对齐；配合 Redis 缓存与 OSS/COS 对象存储。

---

## 三、 双模型分工与动态 Prompt 编译器

### 1. 双模型分工与避坑原则
* **LLM 1（极简感知路由，1~1.5s）：** 仅提取 `grade`、`subject`、`question_type`、`stem_md`、`has_diagram`。**严禁让 LLM 1 生成解题技巧与易错点**，避免产生“锚定效应”误导 LLM 2 并拖慢前置响应。
* **技巧与易错点双源拆分：**
  * **通用易错点与策略：** 沉淀在 PostgreSQL `exam_points` 表中，Haystack 召回后零延迟带出。
  * **本题专属技巧与避坑点：** 由做完题的 **LLM 2** 在解析末尾顺带输出。
* **模态自动降级：** 当 `has_diagram: false` 时，剥离原图路由至纯文本强推理模型（如 `deepseek-reasoner`），节省 50%+ 视觉 Token 成本；当 `has_diagram: true` 时，传原图 + OCR 草稿并注入“图文冲突以原图为准”防呆指令。

### 2. 动态 Prompt 编译器（5 层插槽）

| 层级 | 插槽名称 | 触发条件 | 核心职责 |
| :--- | :--- | :--- | :--- |
| **L1** | **基础底座（Base Kernel）** | 必选 | 名师人设、4 段式 Markdown 结构、KaTeX 公式规范 |
| **L2** | **学段防超纲约束** | `grade` | 严控解题工具边界（如初中禁用微积分/洛必达法则） |
| **L3** | **学科与题型插件** | `subject` + `question_type` | 注入学科规范（化学 `\ce{}`、物理单位制、证明题三段论） |
| **L4** | **模态与防呆指令** | `has_diagram` | 有图挂图文纠偏指令；纯文本剥离图片切纯文本模型 |
| **L5** | **动态上下文** | 追问/一题多解 | 注入排除已用解法（`exclude_methods`）或参考考点 |

---

## 四、 数据库与知识点图谱设计（PostgreSQL + pgvector）

* **核心业务表：**
  * `knowledge_nodes` & `knowledge_edges`：知识点图谱节点与前置依赖边，使用 PostgreSQL 递归 CTE（`WITH RECURSIVE`）完成 2~3 跳前置溯源及 DAG 防成环校验。
  * `exam_points` & `exam_point_knowledge_map`：标准考纲体系，内置 `common_pitfalls`（通用易错点）与 `general_tips`（通用策略）JSONB 字段。
  * `questions` & `question_exam_points`：题库主表（含 `content_hash` 精确查重与 `vector_sync_status` 同步状态）及考点关联表。
  * `user_mistakes`：用户错题本（错因诊断、掌握度、艾宾浩斯下次复习时间）。
* **Haystack 向量表对齐：** 独立建表 `haystack_questions_vec` 与 `haystack_exam_points_vec`，强制 `Document.id = str(业务主键UUID)`，并将 `subject`、`grade_level`、`kp_codes` 冗余进 `Document.meta` 供硬过滤。
* **防幻觉打标铁律：** 严禁让 LLM 直接输出 36 位随机 UUID（极易抄错且浪费 Token）。进模型前映射为**短业务编码**或**临时局部索引（1~10）**，出模型后由 Python 白名单字典还原为真实 UUID 再批量 Upsert 入库。

---

## 五、 理科特种元素识别、处理与前端渲染

遵循**“能转标准符号的转文本，能切原图的绝不重画，必须画辅助图的用坐标驱动”**原则：

| 视觉元素 | 后端识别与处理 | SSE 传输协议 | 前端渲染引擎 |
| :--- | :--- | :--- | :--- |
| **数学符号与公式** | 转录为标准 LaTeX | 混排在文本中（`$...$` / `$$...$$`） | **KaTeX**（占位符保护，防 Marked 破坏下划线与转义） |
| **化学方程式与结构式** | 方程式转 `\ce{...}`；有机结构提取 **SMILES** | 方程式放 LaTeX；结构式用 ```` ```smiles ```` | **KaTeX + `mhchem`**；结构式用 **SmilesDrawer** |
| **原题几何/电路/受力图** | BBox 裁剪 + **OpenCV 光照除法漂白**（去阴影留抗锯齿） | 随 `perception_done` 推送 OSS URL | `<img>` 展示（加 `crossorigin="anonymous"` 防导出污染） |
| **解题辅助图** | LLM 2 在 `<coord_calc>` 算坐标后输出 SVG | 随 `llm_chunk` 推送 ```` ```svg ```` | 隐藏 `<coord_calc>`，**DOMPurify** 清洗后注入 DOM |

* **流式防闪烁：** 当 ```` ```svg ```` 或 ```` ```smiles ```` 尚未收到闭合标记时，前端先展示轻量骨架占位提示，闭合后再一次性渲染。

---

## 六、 StarPlus 1.0 Monorepo 目录与 Docker Compose 部署蓝图

### 1. Monorepo 项目目录结构

```text
starplus-1.0/
├── .env.example                      # 环境变量模板（API Key、PG、Redis、OSS）
├── docker-compose.yml                # 核心服务编排（API / PG-pgvector / Redis / Nginx）
├── apps/
│   ├── api/                          # FastAPI 后端与 Haystack 引擎
│   │   ├── Dockerfile                # python:3.12-slim + OpenCV headless + Haystack
│   │   ├── pyproject.toml
│   │   ├── migrations/               # Alembic 数据库迁移脚本
│   │   └── app/
│   │       ├── main.py               # FastAPI 入口与 lifespan 预热
│   │       ├── api/v2_solve.py       # /solve/stream & /solve/text/stream SSE 路由
│   │       ├── services/             # diagram_cleaner.py / prompt_compiler.py / llm_client.py
│   │       ├── haystack_pipes/       # rag_pipeline.py / sandbox_verify.py / tagger_offline.py
│   │       └── prompts/              # 外置可热更新的学科/题型插件
│   ├── web/                          # 桌面浏览器 & H5 核心渲染页（支持 <web-view> 复用）
│   └── miniprogram/                  # 微信小程序壳工程（拍照裁剪 + <web-view>）
├── infra/
│   ├── nginx/nginx.conf              # 反向代理、静态托管、SSE 零缓冲配置
│   └── postgres/init.sql             # 首次启动初始化 pgcrypto 与 vector 扩展
└── scripts/
    └── sync_exam_points.py           # 标准考点库批量向量化同步脚本
```

### 2. 部署核心配置要点
* **容器编排（`docker-compose.yml`）：**
  * `postgres`：`pgvector/pgvector:pg16`，挂载 `init.sql` 自动启用扩展，配置 `pg_isready` 健康检查。
  * `redis`：`redis:7-alpine`，开启 AOF 持久化与 LRU 内存淘汰策略。
  * `api`：依赖 `postgres` 与 `redis` 健康后启动，通过 `uvicorn` 多 Worker 运行。
  * `nginx`：`nginx:1.27-alpine`，默认映射宿主机 `8080:80`，同时托管 `apps/web` 静态页与代理 `/api/`（免跨域）。
* **Nginx SSE 零缓冲关键配置：** 在 `/api/` 路由下务必设置 `proxy_buffering off;`、`proxy_cache off;`、`proxy_read_timeout 300s;` 及 `add_header X-Accel-Buffering no;`，防止流式解题输出被缓冲卡顿。
* **本地启动与 Windows 避坑：** 执行 `cp .env.example .env && docker compose up -d --build` 即可一键拉起；Windows 环境下需确保 `init.sql` 和 `nginx.conf` 使用 **LF** 换行符。