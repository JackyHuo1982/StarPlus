# K12 拍照解题系统技术方案与 Haystack 架构设计汇总

本文档汇总了围绕 `deepset-ai/haystack`（Haystack 3.x）开展的技术调研，以及基于 **FastAPI + Haystack + PostgreSQL (pgvector)** 构建高精度、低延迟 K12 拍照解题系统的完整后端架构、数据库设计、提示词工程与前端理科渲染方案。

---

## 一、 Haystack 3.x 框架调研与选型定位

### 1. 核心定位与特性
**Haystack** 是由 deepset 主导开发的开源 Python AI 编排框架（Apache-2.0），3.x 版本以**“面向生产环境的上下文工程与 Agent 编排”**为核心：
*   **生产级 Agent 护栏：** 内置生命周期钩子（`before_llm`、`before_tool`、`after_run` 等），支持 `ToolBudgetHook`（限制工具调用次数）、`BackupAnswerHook`（步数耗尽兜底）及 `SkillToolset`（渐进式技能加载）。
*   **显式强类型管道：** 支持 DAG、条件路由（`ConditionalRouter`）、原生循环（Loops）以及完整的 YAML 序列化，便于版本管理与单元测试。
*   **原生异步与评估：** 同一套 Pipeline 支持 `AsyncPipeline` 异步并发，内置 `LLMEvaluator`、`FaithfulnessEvaluator` 等评估器；配套 **Hayhooks** 可直接封装为 REST API 或 MCP Server。

### 2. 框架横向对比

| 维度 | Haystack (3.x) | LangChain / LangGraph | LlamaIndex |
| :--- | :--- | :--- | :--- |
| **核心定位** | 生产级 AI 编排与上下文工程 | 通用 LLM/Agent 编排生态 | 以数据索引为核心的 RAG 专家 |
| **架构风格** | 显式强类型组件图 + Agent Hooks | Runnable + 状态机图（LangGraph） | 文档解析、索引与 Query Engine |
| **语言支持** | 仅 Python | Python / TypeScript | Python / TypeScript |
| **工程化优势** | API 稳定、易单测、易序列化、低黑盒感 | 第三方工具集成最全 | 文档密集型 RAG 原型最快 |

### 3. 在拍照解题与教研业务中的职责边界
**核心结论：用 FastAPI 独占流式热路径，用 PostgreSQL 承载结构化业务与图谱，用 Haystack 做 AI 加工与检索引擎。**

| 业务模块 | 底层存储与热路径（不用 Haystack） | AI 加工与检索（非常适合 Haystack） |
| :--- | :--- | :--- |
| **拍照解题主链路** | FastAPI + `AsyncOpenAI` 直连流式输出（最低 TTFT） | 考点/母题 RAG、SymPy 沙箱验算校验 |
| **题库** | PostgreSQL 业务表（CRUD、富文本、OSS 媒体） | 向量入库、语义搜相似母题、题库查重 |
| **错题本** | PostgreSQL（错题记录、艾宾浩斯复习计划） | 错因诊断归类、基于薄弱点推送变式题 |
| **标准考点** | PostgreSQL（考纲目录树、通用易错点资产） | **“先检索候选 + 再 LLM 精选”**防幻觉自动打标 |
| **知识点图谱** | PostgreSQL 递归 CTE（节点/边存储、DAG 防成环） | 教材抽取知识点关系、图谱增强推题（GraphRAG） |

---

## 二、 核心业务架构：双模型并发解题方案

为兼顾**首字延迟（TTFT）、推理精度与视觉 Token 成本**，采用“**LLM 1 极简感知路由 → 并发扇出（LLM 2 动态求解 + Haystack/PG 考点召回）**”架构。

### 1. 双模型分工与关键避坑原则
*   **LLM 1（轻量多模态感知引擎，目标 1~1.5s）：**
    *   **只做纯粹的感知与分类：** 仅输出严格 JSON（`grade`、`subject`、`question_type`、`stem_md`、`has_diagram`）。
    *   **严禁让 LLM 1 生成解题技巧与易错点：** 不解题直接生成的技巧容易产生“锚定效应”误导 LLM 2，且徒增前置延迟。
*   **“技巧与易错点”双源拆分：**
    *   **通用易错点 & 通用策略：** 沉淀在 PostgreSQL 的 `exam_points` 表中，由 Haystack 召回考点后零延迟带出。
    *   **本题专属技巧与避坑点：** 交由真正做完题的 **LLM 2** 在解析末尾顺带输出。
*   **模态自动降级（省 50%+ 成本）：**
    *   当 `has_diagram: false` 时，剥离原图，直接调度纯文本强推理模型（如 DeepSeek-R1）。
    *   当 `has_diagram: true` 时，传原图 + OCR 草稿给多模态模型，并注入**“图文冲突以原图为准”**防呆指令。

### 2. 三段式渐进渲染 SSE 协议
前端通过 `POST /api/v2/solve/stream` 接收 4 类核心事件（同时提供 `/api/v2/solve/text/stream` 供学生修改识别题干后**跳过 LLM 1 直接纯文本重解**）：

| SSE `event` | 触发时机 | 载荷内容 | 前端渲染动作 |
| :--- | :--- | :--- | :--- |
| `perception_done` | LLM 1 完成（~1.2s） | `grade`, `subject`, `question_type`, `stem_md`, `has_diagram`, `cropped_diagrams` | 渲染学科/题型标签、裁剪原图与可编辑题干 |
| `exam_points_ready` | Haystack + PG 完成（~1.8s） | `exam_points`（含 `code`, `name`, `common_pitfalls`, `general_tips`） | 点亮标准考点胶囊 + 展开教研通用易错点卡片 |
| `llm_chunk` | LLM 2 流式输出中 | `delta`（增量 Markdown / LaTeX / SVG / SMILES） | 逐字渲染思路、步骤、答案与本题专属避坑点 |
| `solve_done` | 双路全部收尾 | `model_used`, `modality` | 结束加载态，解锁追问与一键导出长图按钮 |

---

## 三、 数据库与知识点图谱设计（PostgreSQL + pgvector）

采用**“业务主表与向量索引表解耦、同库不同表”**原则：业务表作为唯一可信数据源，Haystack 的 `PgvectorDocumentStore` 作为独立检索表，通过 `UUID` 对齐。

### 1. 核心表结构（DDL 要点）

```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

-- 1. 知识点图谱（节点 + DAG 边）
CREATE TABLE knowledge_nodes (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code        VARCHAR(64) NOT NULL UNIQUE,
    name        VARCHAR(128) NOT NULL,
    subject     VARCHAR(32) NOT NULL,
    grade_level VARCHAR(32) NOT NULL,
    node_level  SMALLINT NOT NULL DEFAULT 3
);

CREATE TABLE knowledge_edges (
    source_id     UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE CASCADE,
    target_id     UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE CASCADE,
    relation_type VARCHAR(32) NOT NULL DEFAULT 'PREREQUISITE',
    weight        REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (source_id, target_id, relation_type),
    CONSTRAINT chk_no_self_loop CHECK (source_id <> target_id)
);

-- 2. 标准考点体系（含教研通用易错点与策略资产）
CREATE TABLE exam_points (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code             VARCHAR(64) NOT NULL UNIQUE,
    name             VARCHAR(128) NOT NULL,
    subject          VARCHAR(32) NOT NULL,
    grade_level      VARCHAR(32) NOT NULL,
    syllabus_version VARCHAR(64) DEFAULT '通用版',
    common_pitfalls  JSONB DEFAULT '[]'::JSONB,
    general_tips     JSONB DEFAULT '[]'::JSONB
);

CREATE TABLE exam_point_knowledge_map (
    exam_point_id UUID NOT NULL REFERENCES exam_points(id) ON DELETE CASCADE,
    knowledge_id  UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE CASCADE,
    is_primary    BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (exam_point_id, knowledge_id)
);

-- 3. 题库主表与考点关联
CREATE TABLE questions (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject            VARCHAR(32) NOT NULL,
    grade_level        VARCHAR(32) NOT NULL,
    question_type      VARCHAR(32) NOT NULL,
    difficulty         SMALLINT NOT NULL DEFAULT 3 CHECK (difficulty BETWEEN 1 AND 5),
    stem_md            TEXT NOT NULL,
    stem_plain         TEXT NOT NULL,
    answer_md          TEXT NOT NULL,
    solution_md        TEXT NOT NULL,
    media_urls         JSONB DEFAULT '[]'::JSONB,
    content_hash       CHAR(64) UNIQUE,
    vector_sync_status VARCHAR(16) NOT NULL DEFAULT 'pending'
);

CREATE TABLE question_exam_points (
    question_id   UUID NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    exam_point_id UUID NOT NULL REFERENCES exam_points(id) ON DELETE CASCADE,
    confidence    REAL NOT NULL DEFAULT 1.0,
    tagged_by     VARCHAR(32) NOT NULL DEFAULT 'haystack_ai',
    PRIMARY KEY (question_id, exam_point_id)
);

-- 4. 用户错题本
CREATE TABLE user_mistakes (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID NOT NULL,
    question_id        UUID NOT NULL REFERENCES questions(id) ON DELETE RESTRICT,
    original_image_url TEXT,
    user_wrong_answer  TEXT,
    error_type         VARCHAR(32),
    ai_diagnosis       JSONB,
    mastery_level      SMALLINT NOT NULL DEFAULT 0 CHECK (mastery_level BETWEEN 0 AND 5),
    next_review_at     TIMESTAMPTZ,
    status             VARCHAR(16) NOT NULL DEFAULT 'active',
    UNIQUE (user_id, question_id)
);
```

### 2. 图谱 DAG 前置溯源与 Haystack 关联约定
*   **递归 CTE 查询前置知识点：** 无需引入 Neo4j，使用 `WITH RECURSIVE` 即可完成 2~3 跳前置依赖溯源以及写入新边时的防成环校验。
*   **分表隔离与主键对齐：**
    *   题库向量表：`haystack_questions_vec`，写入时强制 `Document.id = str(question.id)`，将 `subject`、`grade_level`、`kp_codes` 冗余进 `Document.meta` 供元数据硬过滤。
    *   考点向量表：`haystack_exam_points_vec`，写入时强制 `Document.id = str(exam_point.id)`。

---

## 四、 核心 AI 流水线与提示词工程

### 1. 防幻觉标准考点打标 & 局部索引映射
*   **三层防线：** `PgvectorEmbeddingRetriever`（按学科/学段硬过滤召回 Top-10）→ LLM 结构化输出（Pydantic Schema 精选 1~3 个）→ Python 白名单强校验与置信度过滤后异步 Upsert 入库。
*   **工程铁律（严禁让 LLM 输出 UUID）：** UUID 为 36 位高熵随机串，极易抄错且浪费 15~25 个 Token。最佳做法是在进模型前使用**短业务编码**（如 `EP-MATH-2026-014`）或**临时局部索引**（`1`~`10`），出模型后再由 Python 字典还原为真实 UUID。

### 2. 动态 Prompt 编译器（5 层插槽架构）
将发送给 LLM 2 的提示词设计为声明式分层插槽，由 LLM 1 的输出参数驱动装配：

| 层级 | 插槽名称 | 触发条件 | 核心职责 |
| :--- | :--- | :--- | :--- |
| **L1** | **基础底座（Base Kernel）** | 必选 | 名师人设、4 段式 Markdown 结构、KaTeX 公式规范 |
| **L2** | **学段防超纲约束** | `grade` | 严控解题工具边界（如初中禁用微积分/洛必达法则） |
| **L3** | **学科与题型插件** | `subject` + `question_type` | 注入学科规范（化学 `\ce{}`、物理单位制、证明题三段论） |
| **L4** | **模态与防呆指令** | `has_diagram` | 有图挂“图文冲突以原图为准”；纯文本剥离图片切纯文本模型 |
| **L5** | **动态上下文** | 追问/一题多解 | 注入排除已用解法（`exclude_methods`）或参考考点 |

### 3. 提示词编排与优化分工
*   **在线编排（Haystack 主导）：** 利用 `ChatPromptBuilder`（Jinja2 模板）+ YAML 序列化实现版本管理与动态组装。
*   **离线优化（DSPy 辅助）：** Haystack 不内置算法级自动改写 Prompt，推荐**离线用 DSPy**（可复用 Haystack Retriever 与 Evaluator）搜索最优指令与 Few-shot，**上线固化回 Haystack Pipeline**。

---

## 五、 理科特种元素识别、处理与前端渲染

遵循**“能转标准符号的转文本，能切原图的绝不重画，必须画辅助图的用坐标驱动”**原则：

### 1. 四类理科元素处理矩阵

| 视觉元素 | 后端识别与处理 | SSE 传输协议 | 前端渲染引擎 |
| :--- | :--- | :--- | :--- |
| **数学符号与公式** | 转录为标准 LaTeX | 混排在文本中（`$...$` / `$$...$$`） | **KaTeX**（渲染前先用占位符保护，防 Marked 破坏下划线与反斜杠） |
| **化学方程式与结构式** | 方程式转 `\ce{...}`；有机结构提取 **SMILES** | 方程式放 LaTeX；结构式走 ```` ```smiles ```` | 方程式：**KaTeX + `mhchem`**；结构式：**SmilesDrawer** |
| **函数图像与解析几何** | LLM 2 输出函数式与关键点坐标 JSON | 自定义代码块 ```` ```plot ```` | **function-plot** / **JSXGraph** |
| **几何图、电路图、受力图** | **原题图：** BBox 裁剪 + 去阴影漂白存 OSS<br>**辅助图：** 先在 `<coord_calc>` 算坐标再出 `<svg>` | **原题图：** `perception_done` 推 URL<br>**辅助图：** `llm_chunk` 推 ```` ```svg ```` | **原题图：** `<img crossorigin="anonymous">`<br>**辅助图：** **DOMPurify** 清洗后注入 DOM |

### 2. 关键工程实现要点
*   **后端原题图去阴影漂白（OpenCV）：** 采用**背景光照除法（膨胀 + 大核中值滤波估算光照背景 → `cv2.divide` 归一化）+ 软白点截断**，将纸张阴影漂白为纯白 `#FFFFFF`，同时保留几何斜线与虚线的抗锯齿平滑边缘。
*   **前端流式防闪烁（`StemRenderer`）：**
    *   正则剥离已闭合及流式输出中的 `<coord_calc>` 坐标草稿。
    *   检测未闭合的 ```` ```svg ```` 或 ```` ```smiles ```` 代码块，流式期间展示骨架占位提示，闭合后一次性渲染。
*   **高清分享长图导出（`modern-screenshot`）：**
    *   使用离屏专用海报容器（`#posterStage`）装配渲染后的题干、考点与解析，避开编辑框与按钮。
    *   导出前等待 `await document.fonts.ready` 确保 KaTeX 字体就绪，使用 `scale: 2` 导出高清 PNG；若含 SMILES Canvas，需在离屏容器重新触发绘制后再截图。