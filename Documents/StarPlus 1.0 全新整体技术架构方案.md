# StarPlus 1.0 全新整体技术架构方案

> **文档性质**：整合重编正式评审稿（架构设计、工程规范、安全合规与验收基线）  
> **适用版本**：StarPlus 1.0（K12 学生拍照解题系统 · Windows 开发验收与容器化部署基线）  
> **文档版次**：v2.0（2026-12-20 整合重编，取代此前分散的调研稿与早期草案；不覆盖原文件）  
> **核心理念**：**热路径极简，重能力解耦。** 解题无需等待考点精选，单步讲解无需等待整题结束，后台加工独立于在线请求。

---

## 编制说明与信息可信度声明

本文档在通读并交叉核验工作区 `Documents/` 内全部既有资料（5 份 Markdown / HTML 文本与交互图、1 份 24 页 PDF 导出稿及内部引用的补充专题结论）的基础上，对早期矛盾、API 演进、安全隐患、表结构映射与缺失的工程契约进行了系统仲裁与完整重编。

阅读与评审时请遵守以下口径约定：

1. **资料来源边界**：当前工作区 `d:\Gemini\StarPlus-1.0` 仅包含 `Documents/` 目录下的技术文档，**不包含业务源码**。文中凡标注为“现状（转引）”的内容，均来源于既有文档《StarPlus 1.0 技术架构整体方案.md》（原稿）与《StarPlus 1.0 内部数据流转与反馈图.html》中的历史核对记录；本次编制**未直接读取源码、未执行部署、未调用上游模型，也未获取实测性能或费用数据**。
2. **四类标签严格区分**：
   - **【目标】**：StarPlus 1.0 应交付的架构行为、接口契约与工程约束。
   - **【现状·转引】**：既有文档记录的现有 `mvp/` 工程基础，研发启动前需对照实际代码仓二次核实。
   - **【待验证假设】**：早期文档提出但尚无盲测或压测支撑的数字（如“感知 1~1.5s”“省 50%+ 成本”“召回 200~300ms”），**不作交付承诺**。
   - **【合规待复核】**：涉及法律法规、备案登记与运营地域的工程建议，须由运营主体、法务或属地负责人最终确认。
3. **不编造、不硬编码**：所有模型标识均视为“后台配置快照参考”，禁止写死在代码或 Prompt 插件中；所有验收阈值均视为“建议起始线”，须在第 2 周实验或教研标注校准后冻结。

---

## 目录与阅读导航

- [第 1 章 执行摘要、产品边界与跨文档冲突仲裁](#ch01)
- [第 2 章 总体技术架构与框架选型](#ch02)
- [第 3 章 端到端核心链路与并发编排](#ch03)
- [第 4 章 模型角色、模态路由与成本建模](#ch04)
- [第 5 章 五层 Prompt 编译器与内容生成策略](#ch05)
- [第 6 章 安全验算与防幻觉打标机制](#ch06)
- [第 7 章 知识检索、考点体系与 DAG 知识图谱](#ch07)
- [第 8 章 多轮交互：四级步骤反馈、一题多解与错题复习](#ch08)
- [第 9 章 API 接口契约与 POST SSE 事件协议](#ch09)
- [第 10 章 数据架构与核心 Schema 设计](#ch10)
- [第 11 章 前端架构、理科特种渲染与配图处理](#ch11)
- [第 12 章 管理后台与离线质量优化](#ch12)
- [第 13 章 安全架构、隐私保护与合规边界](#ch13)
- [第 14 章 工程目录、环境部署与运维基线](#ch14)
- [第 15 章 可观测性、可靠性与故障演练](#ch15)
- [第 16 章 质量评测、端到端验收与准入门槛](#ch16)
- [第 17 章 工程差距、实施路线与待决策清单](#ch17)
- [附录 A 源文档索引与追溯矩阵](#app-a)
- [附录 B 核心术语表](#app-b)
- [附录 C 现行 `mvp/` 工程关键文件追溯清单（转引）](#app-c)

| 评审角色 | 建议优先阅读章节 |
|---|---|
| 产品 / 教研负责人 | 第 1、4.4、5.3、8、12、13.3、16、17.2–17.4 章 |
| 架构 / 后端研发 | 第 1.4、2、3、6、7、9、10、14、15 章 |
| AI / 检索工程师 | 第 3.3–3.4、4、5、6、7、12.3、16.1 章 |
| 前端 / 小程序研发 | 第 8.1–8.3、9.2–9.5、11、13.1 章 |
| 测试 / 安全 / 运维 | 第 6.1、13、14、15、16、17.1 章 |

---

<a id="ch01"></a>

## 第 1 章 执行摘要、产品边界与跨文档冲突仲裁

### 1.1 产品定位与核心用户闭环

**StarPlus 1.0** 是面向 K12 学生的拍照解题系统。核心体验目标是：**一张清晰题图即可发起一次完整解题**——学生无需预选学科、填写年级或强制先行作答。系统在识别题面后立即并发启动“动态求解”与“公共考点检索”，渐进式呈现**解题思路、详细步骤、最终答案、本题易错点**以及独立的**标准考点与教研通用策略卡片**；同时，学生在阅读过程中可随时对**已经完成的某一步**触发四级理解反馈，原地展开不同深度的子流讲解，而不阻塞主解答继续生成。

**一次完整拍题闭环**：

1. **上传与预处理**：学生在桌面浏览器（Web/H5）或微信小程序（`<web-view>`）拍照、选图、拖放或粘贴，支持手动裁剪遮盖个人信息。
2. **感知与确认**：轻量多模态视觉模型（LLM 1）提取题干、学科、适用学段、题型、必要配图标记及疑点。清晰题直接进入并发阶段；模糊、缺条件或无题照片精准提示补拍、框选或修订。
3. **双路并发展示**：题面就绪后零等待扇出 A 路（LLM 2 动态求解 + 适用数学题独立验算）与 B 路（Haystack 考点与相似题检索），先到先显，互不阻塞。
4. **原地按步拆解**：主解答仍在进行时，学生可对任意已完成步骤点选「完全不理解 / 不太理解 / 理解了 / 非常理解」，前两者通过独立子 SSE 流原地展开深度拆解或关键点拨，后两者仅记录自评不调模型。
5. **后续学习与闭环**：学生可进行换种解法（一题多解）、整题追问、修订题干重算、收藏个人错题、导出 2x 高清长图或提交解答错误工单；管理员在后台维护模型、密钥、Prompt、公共考点与题库发布。

### 1.2 核心设计原则

- **热路径极简，重能力解耦**：FastAPI 独占在线流式热路径、权限、幂等与事件定序；PostgreSQL 作为业务事实唯一可信源（SSOT）；Haystack 专注于检索、验算组件与离线加工。
- **题目独立性（去画像干扰）**：模型输入、Prompt 编译与向量检索范围**仅来自当前题图及经确认的题面**，禁止混入账号年级、个人画像或前端默认学科/年级。身份标识仅用于服务端鉴权、资源归属、限流与私有收藏。
- **双源分离，拒绝锚定**：严禁 LLM 1 生成解题技巧与易错点；“通用易错点与策略”由 PG 考点库零延迟带出，“本题专属避坑点”由完成求解的 LLM 2 输出。
- **安全默认与可验证**：禁止 LLM 生成数据库 UUID；禁止将模型字符串传入 `SymPy.parse_expr`；禁止前端渲染未清洗的 HTML/SVG 或可信模式 KaTeX；所有公开内容须经白名单/审核/版本校验后发布。
- **诚实降级与版本隔离**：检索超时、索引为空、验算不支持、子讲解失败均局部降级，不拖垮主流程；改题或验算推翻结论时必须先撤回旧版本（`llm_reset`），禁止拼接两次模型输出。

### 1.3 1.0 范围与明确取舍

| 分类 | 内容 | 说明 |
|---|---|---|
| **1.0 核心保留** | 直接四段完整解答、双模型/四角色解耦、五层 Prompt 插件（预留 K12 九科扩展）、双路并发考点检索、四级步骤理解反馈与原地子流、一题多解与追问、题干修订、数学白名单验算、公共考点持续可用与管理后台、Windows 本机 + Docker Compose 双环境部署 | 构成 1.0 完整交付闭环；首期试点建议可先从单科（如七年级数学）切入验证题集，但架构按九科插件可扩展设计 |
| **预留扩展开关** | “分步启发式（苏格拉底）辅导模式”、先检索后讲解的“教材依据模式”、艾宾浩斯复习计划（1/3/7 天）、化学 `mhchem` / SMILES 结构式 / 函数图与受限辅助 SVG | 架构预留接口与开关；其中“启发式模式”可在特定合规地区/渠道按需启用（见第 13.3 节） |
| **1.0 明确不纳入** | 强制学生先交答案才能看解析、逐级解锁关卡、教师端、教学计划、自习室、Hayhooks/MCP 在线代理、自主多步 Agent、Windows 本地 OCR | 精简主流程复杂度，避免过度设计 |

### 1.4 跨文档关键分歧仲裁总表

在整合工作区 6 份实质文档过程中，识别出 **9 项核心分歧**。本方案按“后续明确产品决策优先 > 官方 API/安全事实优先 > 工程核对现状优先”的原则逐一仲裁：

| # | 分歧议题 | 旧稿差异与来源 | 最终仲裁结论 | 裁定依据 |
|---|---|---|---|---|
| 1 | **解题交互模式** | 开发规划稿（05:54）主张中国大陆默认“分步启发式辅导、关闭完整答案”；整体方案原稿（17:21）明确改为“直接出四段完整解答 + 四级理解反馈” | **【目标】1.0 主流程采用“直接完整解答 + 四级步骤反馈原地拆解”**；同时在 Prompt/策略层**预留启发式模式与导出管控开关**，在上线前由业务与法务按运营地域复核 | 尊重最新确认的产品决策，同时保留必要的合规应对能力与风险提示 |
| 2 | **Haystack 异步 API** | 初稿、部署汇总、交互架构图写 `AsyncPipeline`；开发规划稿与整体方案原稿写 `v3.6.0` + `await pipeline.run_async(...)` | **统一采用 Haystack 3.x（以 `v3.6.0` 为验证基线）的 `Pipeline.run_async()`**，移除独立 `AsyncPipeline` 说法 | 符合 Haystack 官方迁移说明（独立 `AsyncPipeline` 已移除） |
| 3 | **并发与考点注入 L5 时序** | 初稿既写双路并发又写 L5 注入本轮参考考点；后续评审指出已发出请求无法追加迟到候选 | **严格拆分为两种模式**：① **默认并发模式**（B 路不阻塞 A 路，考点作独立卡片展示）；② **可选“教材依据”模式**（先检索后讲解，单独计时验收） | 消除逻辑自相矛盾，保障真实零等待并发 |
| 4 | **LLM 1 感知字段与重解模态** | 初稿只输出 5 字段且改题一律走纯文本；开发规划稿与原稿补充 `is_question`、`boxes`、`features`、`uncertain` 及有图修订保图 | **统一采用扩展感知协议**（区分试题适用学段枚举与数字年级适配）；**仅纯文字题干修订可纯文本重解，有图题修订必须由服务端绑定已授权原图走图文路径** | 布尔值无法定位裁图；几何条件常只存在于图中，盲目剥图会丢条件 |
| 5 | **模型选型与向量维度** | 不同文档出现 `DeepSeek-R1`/`Qwen-VL-Max`、`qwen3.5-flash/plus`、`text-embedding-v4`(1024维) 以及原稿核对的 `qwen3.8-flash`、`deepseek-v4.1-flash`、`doubao-seed-2-1-pro-260915`、`qwen3.7-text-embedding-flash`(768维) | **架构与模型彻底解耦**：后台四角色动态绑定、禁硬编码；将原稿记录的四模型与 **768 维索引**标为“参考核对基线”，换用任何模型/维度必须走重建索引与双读切换流程 | 供应商快照随时间与地域变化，工程事实（768 维）与配置解耦是稳健基线 |
| 6 | **考点精选置信阈值** | 原稿引用附件示例为 `0.65`，工程当前建议值为 `0.75` | **以 `0.75` 作为初始校准起点**；明确模型自评分不是校准后概率，须通过人工标注集校准并允许空选/拒选 | 避免低质误标污染公共考点库 |
| 7 | **SymPy 沙箱验算方式** | 初稿/交互图写 LLM 2 输出验算代码进子进程；开发规划稿警告禁止 `parse_expr` | **严禁直接执行模型生成的任意代码或调用 `SymPy.parse_expr`**；统一采用“独立语法解析器 → 白名单表达式树（AST）→ 资源隔离无网络子进程”验算 | 消除任意代码执行（RCE）与 DoS 安全隐患 |
| 8 | **物理表名与工程目录** | 初稿用 `questions`/`exam_points`/`user_mistakes` 与 `starplus-1.0/apps/api/`；原稿/数据流图核对为 `mvp/` + `points`(底表)/`exam_points`(视图)/`sp_runs`/`sp_media`/`sp_book`/`sp_feedback` | **建立“目标逻辑模型 ↔ 现行 `mvp/` 物理表 ↔ 目标 Monorepo 目录”双向映射表**（见第 10.3、14.1 节），渐进兼容迁移 | 既保持规范架构视角，又防止与既有代码仓命名脱节 |
| 9 | **性能与成本宣称** | 初稿称“省 50%+ 成本、感知 1~1.5s”；后续规划稿指出双模型多一次视觉调用，有图题可能重复付费 | **所有未实测数值全部降级为“待验证假设/初始目标”**，纳入 A/B/C 三路对照实验与盈亏平衡公式验证 | 避免将未经验证的估算当成 SLA 承诺 |

---

<a id="ch02"></a>

## 第 2 章 总体技术架构与框架选型

### 2.1 四层架构与三条数据链路全景图

系统自上而下划分为四个解耦层级，并以三条色彩/语义明确的链路贯穿运行：**热路径（流式解题）**、**旁路（考点 RAG 与图谱）**、**离线与验算（安全验算、题库加工与 Prompt 优化）**。

```mermaid
flowchart TD
  subgraph L1["L1 · 多端交互与特种渲染层"]
    UI["多端入口 (Web / H5 / 微信 web-view / 管理后台)"]
    REND["理科渲染与步骤容器 (KaTeX / DOMPurify / 独立节点)"]
    POSTER["离屏海报导出 (modern-screenshot 2x)"]
  end

  subgraph L2["L2 · FastAPI 并发编排层"]
    GW["FastAPI SSE 网关 (鉴权 / 幂等 / asyncio.Queue)"]
    MEDIA["媒体与配图服务 (校验去EXIF / OpenCV漂白)"]
    COMP["5层 Prompt 编译器 (插件注册 / 模态路由)"]
  end

  subgraph L3["L3 · AI 与 Haystack 智能引擎层"]
    LLM1["LLM 1 视觉感知 (vision 角色)"]
    LLM2["LLM 2 动态求解 (coach / diagram 角色)"]
    STEP["单步子流解释控制器 (深度拆解 / 关键点拨)"]
    RAG["Haystack 考点与相似题 RAG (Pipeline.run_async)"]
    VERIFY["MathSandboxVerifier (白名单 AST 子进程沙箱)"]
    OFFLINE["离线加工与优化 (查重 / 打标 / DSPy / Evaluator)"]
  end

  subgraph L4["L4 · 统一数据与存储底座"]
    PGB["PostgreSQL 16 业务主表 (SSOT / 版本 / DAG图谱 / 发件箱)"]
    PGV["pgvector 双向量表 (考点索引 / 题库索引 · UUID对齐)"]
    REDIS["Redis 7 (限流 / 短期缓存 / 协作状态)"]
    OSS["私有媒体存储 (本机私有目录 / OSS / COS)"]
  end

  %% 热路径
  UI -->|"POST 题图 / 修订 / 单步请求"| GW
  GW -->|"SSE 主流与子流事件"| REND
  REND -->|"完整DOM与画布"| POSTER
  GW -->|"校验重编码"| MEDIA
  MEDIA -->|"私有存储"| OSS
  GW -->|"1. 仅传题图"| LLM1
  LLM1 -->|"感知 JSON + 图框"| GW
  LLM1 -.->|"异步裁剪漂白"| MEDIA
  GW -->|"2A. 立即扇出"| COMP
  COMP -->|"编译消息 + 按需原图"| LLM2
  LLM2 -->|"结构化增量"| GW
  UI -.->|"步骤理解反馈"| STEP
  STEP -->|"独立子 SSE"| REND
  STEP -->|"读取冻结步骤"| PGB

  %% 旁路 RAG
  GW -->|"2B. 立即扇出"| RAG
  RAG -->|"Top-K 硬过滤召回"| PGV
  RAG -->|"批量回查已发布态"| PGB
  RAG -->|"exam_points_ready"| GW

  %% 离线与验算
  LLM2 -->|"适用的数学题"| VERIFY
  VERIFY -->|"验算状态 / llm_reset"| GW
  OFFLINE -->|"事务发布与索引任务"| PGB
  OFFLINE -->|"幂等更新向量"| PGV
  GW -->|"运行记录 / 反馈 / 幂等"| PGB
  GW -->|"限流 / 热点缓存"| REDIS
```

### 2.2 层级职责矩阵

| 层级 | 核心组件 | 输入 | 输出 / 交付物 | 核心约束 |
|---|---|---|---|---|
| **L1 交互渲染层** | Web/H5、微信 `<web-view>`、管理后台、理科渲染器、海报导出 | 用户拍照/选图、编辑题干、四级步骤点击、后台配置 | `POST` 请求、按 `solve_id + revision + seq` 增量更新的独立 DOM、2x PNG 海报 | 禁用原始 HTML；跨包公式闭合后渲染；主流与子流容器相互隔离 |
| **L2 并发编排层** | FastAPI 网关、媒体服务、5 层 Prompt 编译器、`asyncio.Queue` 单写者 | HTTP/SSE 请求、私有 `asset_id`、后台已发布快照 | 结构化题面、并发任务调度、有序可重放 SSE 帧、幂等终态 | 每次请求仅设一个生命周期负责人；消除分叉前串行阻塞 |
| **L3 智能引擎层** | 视觉感知、文字/图文求解、单步解释、Haystack 检索、白名单沙箱、离线加工 | 题图/题干、已注册插件、待索引内容、标注评测集 | 感知 JSON、四段解答、可信考点与相似题、验算结论、单步解释、优化候选 | 供应商接口可替换；禁 LLM 输出 UUID；禁 `parse_expr` |
| **L4 数据存储层** | PostgreSQL 16 + pgvector、Redis 7、私有对象存储 | 业务写入、向量同步事件、媒体文件、缓存读写 | 强一致业务事实、版本化考点与图谱、可重建向量索引、限时私有图片 | 业务主表为唯一可信源；向量表同库不同表，按 UUID 对齐 |

### 2.3 Haystack 3.x 框架深度选型与横向对比

**Haystack**（`deepset-ai/haystack`，Apache-2.0）3.x 版本定位为“面向生产环境的上下文工程与 Agent 编排”：

- **显式强类型管道**：支持 DAG、条件路由（`ConditionalRouter`）、原生循环（Loops）以及完整 YAML 序列化，便于版本管理与单元测试。
- **生产级护栏与评估**：内置生命周期钩子（`before_llm`、`before_tool`、`after_run`）、`ToolBudgetHook`（限制工具调用次数）、`BackupAnswerHook`（兜底输出）、`SkillToolset`，以及 `LLMEvaluator`、`FaithfulnessEvaluator` 等评估器。
- **原生异步（关键版本修正）**：以已发布的 **Haystack `v3.6.0`** 为验证基线。根据官方迁移说明，独立 `AsyncPipeline` 类已被移除，异步执行统一采用 **`await pipeline.run_async(...)`**；同时 `ChatPromptBuilder` 默认要求模板变量齐全，缺失字段应在构建期单元测试中拦截。
- **扩展生态**：配套 Hayhooks 可将管道封装为 REST API 或 MCP Server，但 **StarPlus 1.0 首版不需要在线部署 Hayhooks、MCP 或自主 Agent**，避免引入多余跳数与故障面。

| 评估维度 | Haystack 3.x（选定） | LangChain / LangGraph | LlamaIndex |
|---|---|---|---|
| **核心定位** | 生产级 AI 编排与上下文工程 | 通用 LLM / Agent 编排生态 | 以数据索引为核心的 RAG 框架 |
| **架构风格** | 显式强类型组件图 + Hooks | Runnable + 状态机图（LangGraph） | 文档解析、索引与 Query Engine |
| **语言生态** | 仅 Python（契合 FastAPI 后端） | Python / TypeScript | Python / TypeScript |
| **工程化优势** | API 稳定、易单测、易序列化、低黑盒感 | 第三方工具集成最全 | 文档密集型 RAG 原型搭建最快 |

### 2.4 FastAPI、Haystack 与 PostgreSQL 职责边界

> **核心分工**：FastAPI 独占流式热路径，PostgreSQL 承载结构化业务与图谱，Haystack 专注 AI 加工与检索。

| 业务模块 | FastAPI / PostgreSQL 负责（不用 Haystack） | Haystack 负责（AI 加工与检索） |
|---|---|---|
| **拍照解题主链路** | 会话归属、取消传播、SSE 定序、`AsyncOpenAI` 直连流式输出（最低首字延迟） | 考点与相似题 RAG 召回、白名单 `MathSandboxVerifier` `@component` 封装 |
| **单步原地讲解** | 步骤完成态校验、反馈幂等落库、子流 SSE 与缓存管理 | 模板渲染（可选复用）、离线单步质量评估 |
| **题库管理** | PG 业务表 CRUD、版本化、发布态、私有/公共权限、媒体引用 | 向量入库、语义搜相似母题、题库查重初筛 |
| **错题本与复习** | PG 错题记录、逐次作答追加、艾宾浩斯复习计划队列 | 错因辅助归类、基于薄弱考点的变式题召回（1.1 演进） |
| **标准考点体系** | PG 考纲目录树、版本、通用易错点与策略资产 | “先检索候选 + 再 LLM 精选 + 白名单校验”防幻觉打标 |
| **知识点图谱** | PG 节点/边表存储、事务级全路径递归 CTE 防成环 | 教材抽取知识点关系候选、图谱增强推题（1.3 演进） |

---

<a id="ch03"></a>

## 第 3 章 端到端核心链路与并发编排

### 3.1 完整在线时序图（含双路扇出与四级单步子流）

```mermaid
sequenceDiagram
  autonumber
  actor S as 学生端 (Web/H5/微信)
  participant G as FastAPI 网关
  participant M as 媒体/OpenCV服务
  participant V as LLM 1 (vision)
  participant A as LLM 2 (coach/diagram)
  participant B as Haystack / pgvector / PG
  participant W as 沙箱验算 (AST子进程)
  participant E as 单步解释控制器

  S->>G: POST /api/v2/assets (上传图片)
  G->>M: 验签名/像素/纠偏/重编码/去EXIF
  M-->>G: asset_id + 原图指纹
  G-->>S: 返回限时 asset_id

  S->>G: POST /api/v2/solve/stream (asset_id, request_id)
  G-->>S: SSE solve_started (solve_id, revision, seq=1)

  alt 原图指纹精确命中已发布题库且非验收绕过模式
    G->>B: 读取同版本已发布题面与解析
    B-->>G: 已发布快照
    G-->>S: perception_done + llm_chunk + exam_points_ready + solve_done
  else 正常视觉感知链路
    G->>V: 当前题图 + 感知指令 (不含身份与默认年级)
    V-->>G: 感知 JSON (is_question / grade / subject / stem_md / has_diagram / boxes / uncertain)
    G-->>S: SSE perception_done (先回传可编辑题干与原图预览)

    opt is_question=false 或 null 或关键条件缺失
      G-->>S: SSE needs_confirmation 或 solve_done(completed/needs_confirmation)
    end

    par 零等待异步裁图
      G--)M: 依据 boxes 裁剪 + 光照除法漂白 + 存私有区
      M--)G: 裁图就绪
      G--)S: SSE diagram_ready
    and A 路：动态求解 (不等待 B 路)
      G->>A: 5层编译 System Prompt + 题干 (含图时附原图)
      loop 流式吐字与步骤冻结
        A-->>G: 增量 JSON 字段片段
        G-->>S: SSE llm_chunk (section, index, step_id, phase, delta)
      end
      opt 属于支持自动验算的数学题
        G->>W: 白名单 AST 解析题干与展示答案
        W-->>G: verify_result (通过 / 冲突 / 不支持)
        alt 验算冲突
          G-->>S: SSE llm_reset (撤回失效版本及子解释)
          G->>A: 同轮预算内最多纠正 1 次
        end
        G-->>S: SSE verify_done
      end
    and B 路：并发考点与相似题检索 (初始上限 1.5s)
      G->>B: 仅传 stem_md 等检索文本 (Pipeline.run_async)
      B->>B: 双检索 (考点 + 相似题) + 批量主表版本回查
      B-->>G: Top-3 可靠考点 + 相似题 (或空列表)
      G-->>S: SSE exam_points_ready / related_questions
    end

    par 学生在主流未结束时点击已完成步骤 s1
      S->>G: POST /api/v2/telemetry/step-feedback (completely_lost)
      G-->>S: feedback_id (幂等保存)
      S->>G: POST /api/v2/solve/step-explain/stream (feedback_id, s1)
      G->>E: 校验归属/版本/步骤已冻结/查缓存
      E-->>S: SSE explain_started / explain_chunk / explain_done
    end

    G-->>S: SSE solve_done (唯一终态，不打断运行中的子流)
  end
```

### 3.2 解题请求状态机

```mermaid
stateDiagram-v2
  [*] --> pending: 收到 POST /solve/stream 或 /text/stream
  pending --> fast_hit: 指纹命中已发布题(未绕过)
  pending --> perceiving: 发起 LLM 1 视觉感知
  pending --> fanning_out: 纯文本修订跳过 LLM 1
  perceiving --> non_question: is_question=false
  perceiving --> needs_confirmation: 模糊/缺关键条件/图缺失
  perceiving --> fanning_out: 题面完整可用
  fanning_out --> verifying: A路正文生成完成(受支持题型)
  verifying --> fanning_out: 验算冲突且有重试预算(发llm_reset,revision+1)
  verifying --> completed: A路收尾且B路已返/超时/取消
  fanning_out --> completed: 无需验算且A/B双路收尾
  fast_hit --> completed: 复用快照推送完毕
  pending --> cancelled: 显式取消/断线超时
  perceiving --> cancelled: 显式取消/改题
  fanning_out --> cancelled: 显式取消/改题
  verifying --> cancelled: 显式取消
  perceiving --> failed: 感知超时/上游异常
  fanning_out --> failed: 求解异常且不可恢复
  verifying --> failed: 验算冲突且重试仍失败
  non_question --> [*]
  needs_confirmation --> [*]
  completed --> [*]
  cancelled --> [*]
  failed --> [*]
```

> 说明：`solve_done` 仅代表**本轮计算请求**的唯一终态（取值 `completed` / `needs_confirmation` / `failed` / `cancelled`）。达到 `completed` 后，用户仍可继续针对已完成步骤请求单步子讲解、换解法、追问或收藏。

### 3.3 阶段一：图像预处理与 LLM 1 极简感知协议

1. **服务端预处理（不依赖本地 OCR）**：
   - 仅接收经 `POST /api/v2/assets` 上传的私有 `asset_id`，**拒绝外部任意 URL**。
   - 校验文件真实签名（magic bytes）、尺寸与解码像素上限，防止解压炸弹；按 EXIF 方向自动旋转校正，重新编码为标准格式并**彻底剥离 EXIF / GPS / 拍摄设备元数据**。
   - 图像识别全部由视觉模型完成，不部署、不调用 Windows 本地 OCR。
2. **极简感知目标 JSON 协议**：

```json
{
  "is_question": true,
  "grade": "junior_high",
  "subject": "math",
  "question_type": "proof",
  "stem_md": "在 $\\triangle ABC$ 中，$AB=AC$，$D$ 为 $BC$ 的中点，求证：$AD \\perp BC$。",
  "has_diagram": true,
  "diagram_required": "yes",
  "boxes": [[0.12, 0.36, 0.82, 0.91]],
  "features": ["geometry_symbol", "geometry_diagram"],
  "uncertain_spans": [],
  "student_work_detected": false,
  "quality_flags": []
}
```

- **字段说明与铁律**：
  - `grade`：表示**试题适用学段**（`primary` / `junior_high` / `high_school` / `null`），严禁用账号年级填充。旧接口数字年级必须在适配层显式转换，禁止同一字段混用两套语义。
  - `stem_md`：仅转录题号、选项、条件、公式、单位与各小问；**严禁混入学生手写答案，严禁生成解题思路、技巧或易错点**（防锚定效应误导 LLM 2，并减少前置耗时）。
  - `has_diagram` + `diagram_required`（`yes | no | unknown`）：区分“解题是否必须依赖原图/表格/空间关系”。出现 `unknown` 或不确定时一律保图。
  - `boxes`：旋转校正后图像的归一化坐标 `[x1, y1, x2, y2]`，服务端校验边界与最小面积；**详细坐标与 `features` 标记列表不写入 LLM 2 提示词**。
  - `uncertain_spans` / `quality_flags`：标明模糊位置、重影、缺失分母、多题未框选等疑点，供前端高亮引导用户确认或框选。

| 感知信号 | 服务端决策 | 学生端反馈 |
|---|---|---|
| `is_question = false` | 清晰图像确认不含试题，立即终止后续调用 | 提示重新上传含试题的照片 |
| `is_question = null` | 模糊、严重遮挡或无法区分题目 | 高亮 `quality_flags`，提供重拍、裁剪或手动输入 |
| `true` 且条件完整 | 立即发布 `perception_done` 并扇出 A/B 双路 | 展示可编辑题干（支持随时改题取消旧轮） |
| `true` 且关键条件缺失 | 暂停整题生成，发 `needs_confirmation`；若末尾独立小问缺失且其余完整，可仅解完整部分并显式说明 | 标明缺失条件与未解小问，严禁脑补数据 |

3. **原图指纹精确命中短路**：当原图指纹精确命中**已发布公共题库**且非专项验收模式时，允许直接复用同版本已发布题面与解析以降低延迟与成本。**专项模型验收/回归测试必须显式传入绕过标志**，单独验证真实 LLM 1 + LLM 2 链路。

### 3.4 阶段二：感知后零等待双路并发扇出

- **消除分叉前串行阻塞**：原稿核对记录指出，`mvp/` 现有代码在分叉前仍包含 `lookup`、`base` 等串行查库/分析操作。目标实现中，**分叉前只允许做感知协议校验与题面有效性判断**；题库关联查询与数学范围分析分别下沉到 A/B 路内部；OpenCV 裁图与上传采用异步旁路任务（`diagram_ready` 补图），A 路若需看图直接使用服务端内存/私有区已持有的原图。
- **单一写入器定序（`asyncio.Queue`）**：所有并发支路（A 路求解、B 路检索、异步裁图、验算）只向同一请求的 `asyncio.Queue` 投递内部消息，由唯一消费者协程分配严格递增的 `seq`、持久化事件日志并向 SSE 响应流推送。这保证 `perception_done` 永远先于两路结果，两路内容按实际到达顺序交错，**任一路都可先返回**。
- **两种检索协作模式（严禁混淆）**：
  - **默认并发模式**：A 路与 B 路同时启动，A 路**不等待** B 路；B 路考点作为独立卡片推送。
  - **可选“教材依据”模式**：仅在明确要求严格依据指定教材/考点作答时启用，改为“先检索 → 注入 L5 → 再讲解”，**与默认模式分开计时与验收**。

### 3.5 并发边界、超时预算与优雅收尾

以下均为**初始工程超时上限**（待上线后依据真实移动网络与代理数据调优，与性能目标严格区分）：

| 阶段 / 机制 | 初始配置值 | 触发后动作 |
|---|---|---|
| **LLM 1 视觉感知** | 6s | 受总预算约束，超时则降级提示重试或手动输入 |
| **B 路考点与相似题检索** | 1.5s（自 B 路启动计时） | 超时或 A 路已结束时立即取消未完成的 B 路，记录 `retrieval_status=timeout`，不拖住主解答收尾 |
| **A 路讲解生成** | 35s | 超时落库 `failed(UPSTREAM_TIMEOUT)`，禁止拼接半截重试内容 |
| **整轮服务端总预算** | 45s | 重试/纠偏共用剩余时间，严禁无限拉长 |
| **SSE 保活心跳** | 每 10s 一次注释帧（`: ping`） | 防止反向代理或运营商 NAT 断开长连接 |
| **短暂断线重连宽限** | 10s | 客户端以原 `request_id` + `Last-Event-ID` 重连则补推快照与新帧；逾期则取消仍在运行的任务 |

**收尾规则**：在 A 路完成（或失败/取消）**且** B 路已返回、超时或取消后，写入器发出本轮唯一 `solve_done`。**正常 `solve_done` 绝不打断已经启动的单步子流讲解**；仅当改题、切题、验算推翻版本（`llm_reset`）或退出当前题时，级联取消关联子流。

---

<a id="ch04"></a>

## 第 4 章 模型角色、模态路由与成本建模

### 4.1 四角色解耦架构与参考快照

“双模型”指**感知 + 求解**两个在线阶段；后台实际维护**四个独立模型角色**（感知、纯文字求解、图文求解、向量编码），均由管理后台动态绑定，**运行时按角色读取一份已发布配置快照**。

| 角色键 | 职责 | 接收的数据载荷 | 最近文档核对的参考标识（非硬编码） |
|---|---|---|---|
| `vision` | 轻量视觉感知与分类 | 题图 + 感知协议指令 | `qwen3.8-flash`（早期候选亦含 `qwen3.5-flash`） |
| `coach` | 纯文本/公式题求解 | 编译后规则 + 题干草稿（**无图片**） | `deepseek-v4.1-flash`（早期示例 `deepseek-reasoner`） |
| `diagram` | 含图/表格/空间题求解 | 编译后规则 + **原图** + 标注“识别草稿”的题干 | `doubao-seed-2-1-pro-260915`（早期示例 `qwen3.5-plus` / `Qwen-VL-Max`） |
| `embedding` | 题干与考点向量编码 | 检索文本或已发布索引文本 | `qwen3.7-text-embedding-flash`（768 维现状基线；实验候选 `text-embedding-v4` 1024 维） |

> 单步原地讲解默认复用 `coach`（纯文字步骤）与 `diagram`（依赖原图的步骤）两个角色，搭配独立的两套讲解模板，**无需新增第五个固定模型**。

### 4.2 模态路由决策树与防呆策略

只有在**全部同时满足**以下四个条件时，才允许自动降级为纯文本路径（`coach`），否则一律保守走图文路径（`diagram`）或请求澄清：

1. `has_diagram = false` **且** `diagram_required = "no"`；
2. 题干未出现“如图”“见下图”“阴影部分”“根据表格”“读图”等空间引用语义；
3. 无缺失条件、无未辨认关键符号（`uncertain_spans` 为空）；
4. 若是用户修订题干触发重解，该题父记录**不依赖原图**。

**核心防呆规则**：
- 带数学公式、化学式、单位或特殊符号本身**不足以**判定必须传图；纯公式题在识别可靠时优先走纯文本推理。
- 图文路径（`diagram`）必须传入**原始整图 + 标注为“识别草稿”的转录题干**，并注入强约束：**“图文冲突时以原图为准，并在解析开头简要说明更正。”**
- 若判定需配图但原图缺失、授权过期或所绑定的 `diagram` 模型不具备视觉能力，必须返回补图/重试提示，**严禁静默降级为纯文本瞎猜**。

### 4.3 模型参数建议与供应商切换抽象

- **推理参数**：`vision` 感知建议 `temperature = 0`；`coach`/`diagram` 求解建议 `temperature = 0.1 ~ 0.2`（以供应商支持能力为准）。**一题多解靠 L5 的 `exclude_methods` 方法约束实现，严禁通过调高温度“碰运气”。**
- **三类独立适配器接口**：通过 `PerceptionProvider`、`GenerationProvider`、`EmbeddingProvider` 隔离供应商 SDK 与方言差异。采购/上线前必须复核目标模型快照在**目标地域可用性、数据留存与是否用于训练条款、流式 + 结构化输出组合兼容性、RPM/TPM 限额**。

### 4.4 A/B/C 三路对照实验与成本盈亏平衡模型

早期文档假设“纯文本降级可省 50%+ 成本、感知 1~1.5s”，但在引入感知调用后，**有图题实际上多付了一次视觉调用**。因此在第 2 周必须对以下三路跑同一批分层开发集（200 题）：

| 对照路径 | 调用方式 | 隔离的实验变量 |
|---|---|---|
| **A 单模型基线** | 一次强多模态调用同时输出题干与解答 | 直接看图的正确率、延迟与成本基线 |
| **B 双模型保图** | 轻量视觉转录 → 强多模态模型（原图 + 草稿） | 验证“独立感知步骤”本身带来的收益是否覆盖额外开销 |
| **C 双模型分流** | 与 B 共用感知 → 合格文本题移除原图送同款强模型纯文本入口 | 隔离“剥离图像”的净影响；稳定后再单独测低价文本模型 |

**统一成本口径（每道合格题成本）**：

$$\text{每道合格题成本} = \frac{\text{同批全部请求的实际总成本（含感知/讲解/嵌入/精选/验算/重试/失败/存储/流量）}}{\text{合格解答题数}}$$

> 严禁从分子中剔除失败、超时或重试请求；固定月度资源费单独列报；零合格时该路径不可采用。

**单次调用盈亏平衡公式**（假设同题型配比，A 路单次成本 $A$，C 路感知 $P$、纯文字求解 $T$、图文求解 $V$，可转纯文本比例 $p$，公共费用另计）：

$$C = P + p \cdot T + (1 - p) \cdot V$$

当 $V > T$ 时，仅当满足下式，C 路单次调用费用才低于 A 路：

$$p > \frac{P + V - A}{V - T}$$

**演算示例（仅演示算法，非真实报价）**：若 $A = V = 0.10$ 元、$P = 0.02$ 元、$T = 0.04$ 元、$p = 60\%$，则 $C = 0.084$ 元（单次下降 16%）；但若 A 合格率为 90%、C 合格率仅 75%，则每道合格题成本分别为 0.111 元与 0.112 元，C 反而更贵。

**第 2 周选路门槛**：C 路必须在 60 道必要图题中实现 **0 误降级**、180 道可答题合格率较最佳保图路径低不超过 **2 个百分点**，且每道合格题成本下降 **≥15%** 或 P95 有效首字时间下降 **≥20%**，方进入后续候选；否则默认全图采用通过质量的 A 或 B。

---

<a id="ch05"></a>

## 第 5 章 五层 Prompt 编译器与内容生成策略

### 5.1 五层声明式插槽架构

编译器接收“已校验的感知结果 + 本轮动作（`solve / retry_method / followup`）+ 已发布插件版本快照”，输出**目标模型角色、消息列表（`system` / `user`）、结构化输出约束及命中的规则版本号列表**。只允许注册表内的已发布规则参与装配。

| 层级 | 插槽名称 | 触发/选择依据 | 核心职责 |
|---|---|---|---|
| **L1** | **基础底座（Base Kernel）** | 每次必选 | 角色设定、四段式输出顺序、KaTeX 公式规范、条件不足时的拒答/声明规则、公开输出边界（不含内部草稿/系统指令） |
| **L2** | **学段防超纲约束** | `grade`（试题适用学段） | 严控工具边界：如小学优先算术与线段图、初中禁用微积分与洛必达法则、高中遵循课内通法；学段为空时使用稳健通用约束，禁止凭账号补全 |
| **L3** | **学科与题型插件** | `subject` + `question_type` | 先查复合键（如 `math_proof`），未命中逐级回退至学科通用插件、题型通用插件；涵盖物理单位制与研究对象、化学 `\ce{}` 与配平条件、证明题三段论等（预留九科扩展） |
| **L4** | **模态与防呆指令** | `has_diagram` + 图片可用性 | 决定纯文本或图文消息结构；图文路径追加“图文冲突以原图为准并开头说明”；**感知 `features` 标记列表不拼入提示词** |
| **L5** | **动态上下文** | 追问、一题多解、教材依据模式 | 按需加载必要前文、`exclude_methods` 已用方法摘要、或（仅在“教材依据模式”下）已核验的参考考点；**默认并发首解不等待本轮 Top-3 考点** |

### 5.2 编译实例（初中数学几何证明）

```text
目标角色   diagram
命中插件   base:v2 → junior_high:v1 → math_proof:v3 → diagram:v2
system     已发布 L1–L4 规则正文 + 统一 JSON 输出约束（不含题干与用户输入）
user       [原始校正题图, "【识别草稿，图文冲突以原图为准】在 △ABC 中，AB=AC，D 为 BC 中点，求证 AD⊥BC。"]
预期输出   idea → steps[] → answer → pitfalls[]
```

> **防提示注入原则**：题干、图内 OCR 文字、学生追问、召回材料**全部放入 `user` 消息或明确的数据围栏中**，永远按“不可信数据”处理，禁止拼接至 `system` 指令层。

### 5.3 “技巧与易错点”双源拆分原则

| 展示内容 | 权威来源 | 产出时机 | 示例（等腰三角形证明） |
|---|---|---|---|
| **本题思路** | A 路 LLM 2 | 主解答流 `idea` | 连接顶点与底边中点，比较两侧三角形全等 |
| **本题专属易错点** | A 路 LLM 2 | 主解答流 `pitfalls[]` | 使用 SSS 判定时漏写公共边 `AD = AD` |
| **标准考点名称** | B 路 PG 业务回查 | `exam_points_ready` | 等腰三角形的性质（三线合一） |
| **通用解题策略** | PG `exam_points.general_tips` | `exam_points_ready` | 先确定相等的腰及对应的底边，再作辅助线 |
| **通用易错点** | PG `exam_points.common_pitfalls` | `exam_points_ready` | 误把任意一边的中线都当作该边上的高 |

### 5.4 结构化四段解答协议与流式字段解析

每轮完整解答遵循统一业务结构；若上游模型支持严格 JSON Schema 则由服务端声明，否则使用 JSON 输出模式配合服务端增量校验：

```json
{
  "idea": "先展开括号，再利用等式的性质求出未知数。",
  "steps": [
    "应用分配律展开 3(x-2)=12，得到 3x-6=12。",
    "等式两边同时加 6，得到 3x=18。",
    "两边同时除以 3，得到 x=6。代回原式检验：3×(6-2)=12，成立。"
  ],
  "answer": "x=6",
  "pitfalls": [
    "展开括号时，括号外的 3 不仅要乘 x，也要乘以 -2。"
  ]
}
```

**流式解析与步骤冻结规则**：

1. 网关侧增量解析 JSON 字符串与数组边界，正确处理跨 TCP 包的引号、反斜杠转义、UTF-8 多字节字符和数学公式分隔符。
2. 过滤任何内部草稿（如 `<coord_calc>` 或思考过程字段）与未注册字段，**仅向前端推送可见栏目**。
3. 每一步 `steps[i]` 经 `phase = start | delta | done` 推送；当 `phase = done` 且通过适用局部结构检查后，该步**冻结正文并开放四级理解反馈按钮**。注意：“冻结”仅表示本版本文本已稳定，整题验算状态单独展示。
4. 若某题型需等待整体验算完成才能确认结论，网关暂存最终 `answer` 栏目；若验算推翻前文，必须先发 `llm_reset` 撤回已显示的旧步骤与子解释，再建立 `revision + 1`。

### 5.5 在线编排与离线优化分工

- **在线编排**：基础插件以版本化 Markdown / YAML 文件保存在代码仓，数据库保存已发布版本覆盖；每次编译固定当前版本快照，下一次请求生效新版本。可复用 Haystack `ChatPromptBuilder`（Jinja2 模板）做构建期变量完整性单测。**历史核对记录显示现有 `mvp/` 有 21 条规则**，须按职责逐条梳理迁入 L1–L5 插槽。
- **离线优化**：Haystack 不内置算法级自动改写 Prompt，**首期不在线自动修改模板**。离线阶段可用 **DSPy**（复用 Haystack Retriever 与 Evaluator）在开发集上搜索候选指令与 Few-shot，经人工评审后固化回插件库并走版本发布。

---

<a id="ch06"></a>

## 第 6 章 安全验算与防幻觉打标机制

### 6.1 `MathSandboxVerifier` 独立子进程沙箱

为拦截 LLM 计算错误同时杜绝任意代码执行风险，验算模块封装为 Haystack `@component`（`MathSandboxVerifier`），执行以下强制安全规范：

1. **严禁 `SymPy.parse_expr` 与 `eval`/`exec`**：**绝不允许**把 LLM 输出的字符串或未经清洗的用户输入直接交给 `sympy.parsing.sympy_parser.parse_expr` 或 Python `eval`。
2. **独立白名单语法解析器**：从已确认的题干与实际向学生展示的 `answer` 中，使用受限语法树（白名单节点：有理数、指定变量、四则运算、幂、等号、括号等）构建表达式对象，再交由 SymPy 精确求解与代回检验。
3. **四重进程隔离**：在独立无网络子进程中运行，强制限制 **CPU 时间、墙钟超时（建议 1~2s）、内存上限与禁访问文件系统/网络**；超时或超限立即终止进程并返回 `verification_status=timeout/error`。

### 6.2 验算覆盖范围、自愈重试与 `llm_reset`

| 题型对象 | 验算范围与行为 | 对外状态标签 |
|---|---|---|
| **所有解答（通用检查）** | 四段结构完整、选择题选项与结论一致、无明显自相矛盾或缺失条件；注意结构通过**不代表**数学正确 | 仅记录内部校验，不代替数学验算 |
| **受支持基础数学题** | 有理数算术、一元一次方程、一元二次方程实根（后续逐步扩至方程组/不等式）；核对解集、代回原式、无解/恒等情况 | `verified_pass` / `verified_conflict` |
| **证明题、应用题列式、开放题、复杂图文题** | 暂不强行用无关算式代替证明 | 明确标注 `unsupported`（“未自动验算”） |
| **验算发现冲突** | 同轮总预算内最多自动纠正 **1 次**（必要时使用受支持的本地精确求解）；若推翻已推送前文，先发 `llm_reset` 清空旧版及子讲解，再以 `revision + 1` 重新输出；重试仍冲突则提示“需复核/重试” | `verified_conflict` / `needs_review` |

### 6.3 题库与考点防幻觉三层防线

公共考点打标发生在**后台发布与入库加工链路**（在线学生请求永不改写公共标签），执行三层防幻觉防线：

1. **第一层：向量硬过滤召回（Top-10）**：按学科、试题学段（不确定时放宽至许可学段）、当前发布版本做元数据硬过滤，从 `haystack_exam_points_vec` 召回最多 10 个候选，并保存本轮候选快照。
2. **第二层：LLM 结构化精选（0~3 项）**：向模型传入**临时局部序号、考点名称、定义与区别特征**；通过 Pydantic Schema 约束返回 0~3 项（含序号、匹配分与简短依据），**明确允许返回空列表（拒选）**。
3. **第三层：Python 白名单强校验 + 事务发布**：独立将本轮原候选集送入校验器，执行：类型/数量/分值范围检查 → **候选序号越界剔除** → 去重 → 阈值过滤 → **本地字典还原真实 UUID** → 写入前重验题目版本、考点快照与编辑权限 → 保护人工已确认标签，幂等落库并登记索引同步任务。

### 6.4 工程铁律：局部索引映射与阈值校准

- **严禁让 LLM 输出 36 位 UUID**：UUID 为高熵随机串，模型极易抄错单个字符且每条浪费 15~25 Token。**进模型前必须映射为临时局部索引（如 `1`~`10`）或短业务编码（如 `EP-MATH-014`）**，出模型后由 Python 字典严格查表还原为真实 UUID。
- **示例**：本轮候选仅含 `{1, 2, 3}`；若模型输出 `[2, 8]`，服务端自动丢弃越界的 `8`，仅核查 `2` 是否达到阈值且考点版本未变更；若 `2` 在打标期间被管理员修改过，则放弃本次落库并触发重召回。
- **校准阈值约定**：以 **`0.75`** 作为初始校准起点（早期示例附件中的 `0.65` 仅作示意）。**严禁将模型自评分直接等同于真实概率**，须基于教研标注样本校准准确率、召回率与无匹配题拒选率。

---

<a id="ch07"></a>

## 第 7 章 知识检索、考点体系与 DAG 知识图谱

### 7.1 在线 B 路考点与相似题双路检索

1. **构造检索文本**：从 `stem_md` 构造查询文本，保留变量、单位、正负号、选项与必要题型信息；**不含学生身份与作答**。
2. **单管道双路并发检索**：使用 `embedding` 角色模型编码后，在同一 Haystack 3 管道内通过 `await pipeline.run_async(...)` 分别查询 `haystack_exam_points_vec`（标准考点）与 `haystack_questions_vec`（相似题），**禁止将两类向量混放在同一候选池**。
3. **过滤与回表校验**：
   - 按权限、发布态、已确认学科及试题学段过滤（学段不明则放宽至许可学段范围，**严禁用账号年级收窄**）；各取 Top-10。
   - **目标为一次批量 PG 业务回查**，校验发布版本与撤稿状态，结合题库已有标签、语义分与词面证据返回至多 3 个可靠考点；相似题排除原题。低可信或空库返回空列表。
4. **三级降级顺序**：向量模型/索引版本异常 → 在已发布业务表中执行文本/编码关键词匹配 → 仍无可靠结果则隐藏考点卡片并记录降级原因（`empty / fallback_text / timeout / error`）。**B 路失败绝不影响 A 路解答。**

### 7.2 离线题库加工、查重与 `index_outbox` 事务发件箱同步

```mermaid
flowchart LR
  D["题库草稿 / 考点变更"] --> H["精确查重 (规范化指纹) + 近似母题排查 (数字/符号人工核实)"]
  H --> R["按学科/学段/发布版 向量初筛 Top-10 (存快照)"]
  R --> L["LLM 精选 0~3 项 (仅传临时序号 1..10)"]
  R -.->|"原候选集独立送入"| C["Python 白名单校验 (越界拦截 / 去重 / >=0.75 / 还原UUID)"]
  L --> C
  C -->|"通过且无冲突"| PUB["管理员审核发布"]
  C -->|"空选 / 冲突 / 越界"| REV["人工复核队列"]
  PUB --> TX["同一 PG 事务: 1. 更新业务主表版本 2. 写入 index_outbox 待办"]
  TX --> WK["后台索引 Worker (回读当前发布态 -> 丢弃旧版 -> 幂等 Upsert PGVector)"]
  WK --> REC["每日对账任务 (核对缺失 / 陈旧 / 孤立向量)"]
```

**撤稿与一致性原则**：业务撤稿时**先关闭业务表可见性**（在线回查立即不可见），再通过发件箱异步删除向量。后台 Worker 失败限次退避重试后进入死信待处理队列，并配每日对账任务清理孤立或陈旧向量。**禁止把盲测答案、学生原图、个人信息或未授权题目写入公共索引。**

### 7.3 向量索引选型与平滑切换

- **小规模精确检索优先**：考点库规模较小时优先使用 pgvector 精确检索（无近似召回损失）；仅当实际延迟超出 1.5s 预算时再评估 **HNSW 索引**，且必须在过滤条件下对比精确结果评估召回损失、返回条数不足风险与尾延迟。
- **现行基线与换模规程**：历史工程核对为 **768 维向量索引**。切换向量模型时必须同时校验**维度与语义空间兼容性**——即使两个模型同为 768 维也不可混写同一索引。正确切换流程：**新建独立向量表/索引 → 全量回填并抽检双读对比 → 原子切换读路由 → 保留回滚窗口 → 清理旧索引**。

### 7.4 PostgreSQL 递归 CTE 知识点图谱

无需额外引入 Neo4j 等图数据库，直接使用 PostgreSQL 递归 CTE（`WITH RECURSIVE`）承载 K12 前置知识 DAG：

- **边方向约定**：`source_id -> target_id` 表示“**先修知识 → 当前知识**”（仅对 `relation_type = 'PREREQUISITE'` 强制无环，普通关联边允许双向）。
- **并发防成环写入规程**：
  1. 写入新边 `A -> B` 前，**先锁定同一课程图版本行（如 `SELECT ... FOR UPDATE`）**，防止两个并发事务各自插入 `A -> B` 与 `B -> A` 形成双边环；
  2. 全路径递归检测 `B` 是否已可达 `A`（**写入检测严禁设置 2~3 跳上限**），可达则拒绝写入；
  3. 仅在面向学生展示或推题溯源时限制向前追溯 **2~3 跳**，配合去重、`CYCLE` 检测与最大节点数保护。

```sql
-- 写入前置边 (source=A, target=B) 前的全路径成环校验示例（须在已锁定图版本的事务内执行）
WITH RECURSIVE reachable AS (
    SELECT target_id AS node_id, ARRAY[source_id, target_id] AS path
    FROM knowledge_edges
    WHERE source_id = $target_id AND relation_type = 'PREREQUISITE'
    UNION ALL
    SELECT e.target_id, r.path || e.target_id
    FROM knowledge_edges e
    JOIN reachable r ON e.source_id = r.node_id
    WHERE e.relation_type = 'PREREQUISITE'
      AND NOT (e.target_id = ANY(r.path))
)
SELECT EXISTS (SELECT 1 FROM reachable WHERE node_id = $source_id) AS would_create_cycle;
```

---

<a id="ch08"></a>

## 第 8 章 多轮交互：四级步骤反馈、一题多解与错题复习

### 8.1 四级步骤理解反馈与原地讲解交互规范

学生阅读主解答第 1 步时，即使第 4 步仍在流式生成，也可针对第 1 步触发理解反馈。**本机制与“反馈问题（报错工单）”彻底解耦，分表存储，正向/负向理解自评均不会自动生成后台纠错工单。**

| 学生按钮 | 枚举值 | 后端行为与长度建议 | 视觉反馈与交互 |
|---|---|---|---|
| **完全不理解** | `completely_lost` | 幂等写反馈 → 调子 SSE，用通俗语言补足省略步骤与前置公式（建议 **≤250 字**） | 暖橙色讲解区，在原步骤下方逐段展开 |
| **不太理解** | `slightly_confused` | 幂等写反馈 → 调子 SSE，仅点明一个关键变形、条件或符号（建议 **≤150 字**） | 浅紫色点拨区，在原步骤下方逐段展开 |
| **理解了** | `understood` | 幂等记录自评，**零模型调用** | 绿色“已理解”标志 |
| **非常理解** | `mastered` | 幂等记录高理解度自评，**零模型调用** | 深绿色“非常理解”标志 |

**同一步交互示例**（步骤正文：`将 3(x-2)=12 展开，得到 3x-6=12。`）：
- *完全不理解 · 深度拆解*：这里用了乘法分配律。想象有 3 份相同的数量，每份都是 x 减 2。合起来有 3 个 x，也一共减了 3 次 2，所以得到 3x-6。等式右边没有变化。
- *不太理解 · 关键点拨*：括号外的 3 要乘括号里的每一项。第二项带负号，所以 3×(-2)=-6。

**关键交互边界**：
- **桌面端**悬停或键盘聚焦（无障碍可访问）时展示四级按钮；**手机与微信触屏端**直接常驻每步下方，窄屏允许换行。按钮须有清晰文字标签，颜色仅作辅助。
- 支持收起、重展与切换等级，默认仅展开当前选择；重复点击不重复累加掌握度。
- 若该步已精确绑定某一具体考点，高理解度仅记为**单步自评信号**，**严禁将整题所有关联考点自动判定为已掌握**。

### 8.2 单步讲解独立子流并发控制、去重与缓存键设计

- **双步接口调用**：先 `POST /api/v2/telemetry/step-feedback` 幂等落库拿到 `feedback_id`；若等级为 `completely_lost` 或 `slightly_confused`，再以同一 `feedback_id` 发起 `POST /api/v2/solve/step-explain/stream`。
- **上下文边界**：服务端先校验会话归属、`solve_id`、`revision`、步骤存在且**已冻结完成**及限流；仅取回原题、试题学段、学科、必要前序定义与目标步骤正文（依赖图形的题须附有效原图），使用后台发布的“深度拆解”或“关键点拨”模板，严禁发散重写整题。
- **并发与取消控制**：
  - 主解答期间，其他已完成步骤可各自并发请求子讲解。
  - **同一步 + 同一等级连点**：复用正在进行中的任务（请求去重）。
  - **同一步切换等级**：向旧子流发送取消信号，前端按 `explain_request_id` 与 `seq` 忽略迟到旧帧。
  - **正常 `solve_done` 不打断运行中的子流**；仅改题、切题、验算 `llm_reset` 或离开页面时取消并清理子流缓存。
- **完整缓存键设计**（仅缓存正常结束的完整讲解）：

```text
cache_key = sha256(owner_scope, solve_id, revision, step_id, level, step_body_hash, explain_template_version)
```

> 撤权、删除或版本失效时必须同步清理关联缓存；读取缓存前仍须校验当前访问者对原题的所有权。

### 8.3 一题多解、整题追问与题面修订

| 学生操作 | 请求构造 | 上下文与版本边界 |
|---|---|---|
| **换种解法（一题多解）** | 沿用当前题面与必要原图，L5 注入 `exclude_methods` | 保留前一份完整解答，新建独立版本并独立绑定验算与四级反馈；继承学段与题型约束 |
| **整题追问** | 传 `parent_solve_id` 与学生问题文本 | 仅取本题近期相关对话与上下文，追加回复 |
| **单步讲解** | 传 `solve_id`、`revision`、`step_id`、`feedback_id` | 仅聚焦所点步骤与必要前序定义 |
| **修订题干** | 调用 `/api/v2/solve/text/stream`（带 `parent_solve_id`、源版本、修订文字） | 生成新题面版本并取消旧轮；**纯文字题跳过 LLM 1，有图题由服务端绑定原图走图文路径**；条件变更时清空旧 `exclude_methods` 与旧结果引用 |
| **报告错误（工单）** | `POST /api/v2/solves/{sid}/feedback` | 写入 `sp_feedback` 供后台查看与关闭，不自动修改公共数据 |

**实质方法差异判定（目标增强）**：每个解法版本额外记录“简短方法名、关键依据定理、关键变换”。将已用方法摘要交 L5 排除（**替代现状中仅截取最近四条思路前 80 字符的做法**）。如等腰三角形 `AB=AC` 证 `AD⊥BC`：方法一用 SSS 全等 + 邻补角相等，方法二用“到线段两端等距的点在垂直平分线上”。改写措辞或调换顺序不算新方法；可验算题须对比新旧解法结论等价性；若无可靠替代方法则诚实说明并保留原解。

### 8.4 错题本、作答记录与艾宾浩斯复习演进

- **主动收藏原则**：仅浏览答案不产生掌握度或错题记录。学生主动收藏后，将题目引用（**私有题或已发布版本二选一，严禁为满足外键将私有图片写入公共题库**）写入错题本。
- **错因来源分层**：明确区分“学生自报”“模型建议”“学生确认”三类标记；**无学生作答提交时，严禁模型断言个人错因**。
- **复习间隔（起步试验配置）**：可按 `1 / 3 / 7 天` 可调间隔排期；做对延长、做错回到短间隔，单纯查看解析不算掌握。以同考点新题的独立首答率与 7 日复测保持率评估效果（完整个性化复习推荐规划至 1.1 演进）。

---

<a id="ch09"></a>

## 第 9 章 API 接口契约与 POST SSE 事件协议

### 9.1 全量 API 端点矩阵

| 方法与路径 | 状态 | 职责与核心约定 |
|---|---|---|
| `POST /api/v2/assets` | 【目标】 | 鉴权上传图片，校验签名/像素/去 EXIF，返回限时 `asset_id` 与失效时间；媒体读取逐次校验归属 |
| `GET /api/read` | 【现状·转引】 | 手动校对模式先获取识别文字与图片引用 |
| `GET /api/options` | 【现状·转引】 | 返回学生端可见的四个角色模型编号（不含密钥与服务地址） |
| `POST /api/v2/solve/stream` | 【核心】 | 主解题流入口：传 `asset_id`（或 `question_id`）+ `request_id`，返回 POST SSE |
| `POST /api/v2/solve/text/stream` | 【核心】 | 修订题干重解入口：传 `parent_solve_id`、`source_revision`、`stem_md`、`request_id`；跳过 LLM 1，必要原图由服务端继承 |
| `GET /api/v2/solves/{sid}` | 【目标】 | 校验归属，返回当前状态、可见快照、已冻结步骤与最后 `seq`（断流优先查快照） |
| `POST /api/v2/solves/{sid}/cancel` | 【目标】 | 幂等取消本轮，向 LLM / B 路传播停止信号，已发生用量如实记账 |
| `POST /api/v2/solves/{sid}/feedback` | 【现状·转引】 | 提交整题纠错工单（题干错/推理错/超纲/考点错），写入 `sp_feedback` |
| `POST /api/v2/telemetry/step-feedback` | 【目标新增】 | 接收四级理解反馈，幂等写入 `step_feedback_logs` 并返回 `feedback_id`；正向反馈到此结束 |
| `POST /api/v2/solve/step-explain/stream` | 【目标新增】 | 仅接受 `completely_lost / slightly_confused`，关联 `feedback_id`，返回独立单步子 SSE |
| `POST /api/v2/mistakes` / `.../attempts` | 【目标/1.1】 | 主动收藏私有错题、追加后续练习作答记录 |
| `GET /api/v2/reviews/today` / `.../practice` | 【目标/1.1】 | 列出到期复习错题、返回同考点已审核新题（隐藏参考答案） |
| `GET /api/admin/feedback` 等后台接口 | 【现状·转引】 | 管理员鉴权管理模型/密钥、Prompt、单步模板、考点、题库与工单处理 |
| `GET /healthz` | 【现状·转引】 | 探针：核对数据库类型（正式环境强制 PostgreSQL）、vector 扩展、Redis 连接状态 |

### 9.2 POST SSE 传输与恢复规范

- **为何用 Fetch 而非原生 `EventSource`**：浏览器原生 `EventSource` 构造器仅支持 `GET` 且不支持自定义请求体与灵活请求头；因此客户端统一使用 **`fetch()` + `ReadableStream`** 读取流，**按 UTF-8 增量解码，严格按 SSE 双换行（空行）切分完整事件，严禁按网络分片直接 `JSON.parse`**。
- **幂等与冲突控制**：唯一幂等范围 = `(tenant_id, user_id, request_id)`。相同请求号且输入指纹一致 → 复用当前任务并续传；**相同请求号但请求体不同 → 返回 HTTP `409 Conflict`**。
- **断线重连**：事件 `id` 目标格式包含 `{solve_id}:{revision}:{seq}`（兼容现行 `{sid}:{seq}` 时由前端当前上下文补齐 `revision`）。客户端重连时带原 `request_id` 与 `Last-Event-ID`，先补快照再续推更大序号帧；重复帧与低版本帧一律丢弃。
- **禁止拼接污染**：一旦模型已向前端输出部分内容，中途故障**严禁静默切换模型并把两份半截回答拼接在一起**。

### 9.3 主流与子流事件契约总表

**主流事件（`/solve/stream`、`/solve/text/stream`）**：

| SSE `event` | 触发时机 | 关键载荷字段 | 前端动作 |
|---|---|---|---|
| `solve_started` | 请求建档完成 | `solve_id`, `revision`, `mode`, `seq` | 启用取消按钮、记录轮次；**不计为有效解答首字** |
| `perception_done` | LLM 1 完成或复用题干 | `is_question`, `grade`, `subject`, `question_type`, `stem_md`, `has_diagram`, `boxes`, `uncertain_spans`, `cropped_diagrams` | 立即展示分类标签与可编辑题干；裁图未就绪时可为空数组 |
| `diagram_ready` | 异步 OpenCV 漂白完成 | `cropped_diagrams[]`（私有签名引用） | 原地补全干净配图（若漂白受损则返回原裁图） |
| `needs_confirmation` | 非试题 / 模糊 / 缺关键条件 | `reason`, `uncertain_spans`, `missing_details` | 停止后续生成，引导用户框选、补拍或修订 |
| `exam_points_ready` | B 路考点校验完成 | `exam_points[]`（`code`, `name`, `common_pitfalls`, `general_tips`, `source_version`） | 点亮标准考点胶囊与通用易错点卡（早于或晚于讲解均可） |
| `related_questions` | B 路相似题回查完成 | `items[]`（已发布且排除原题） | 渲染相似练习推荐区（空数组则隐藏） |
| `llm_chunk` | LLM 2 流式输出中 | `section` (`idea\|steps\|answer\|pitfalls`), `index`, `step_id`, `phase` (`start\|delta\|done`), `delta` | 按栏目与独立 `step-card[step_id]` 节点增量更新；`phase=done` 冻结该步并开反馈按钮 |
| `verify_done` | 沙箱验算结束 | `scope`, `verification_status` (`verified_pass\|verified_conflict\|unsupported\|timeout`), `summary` | 更新独立验算状态徽章 |
| `llm_reset` | 验算推翻前文/需重建版本 | `reason`, `old_revision`, `new_revision` | 清空旧版步骤 DOM 及关联子讲解与缓存，准备接收新版本 |
| `warning` | 可恢复局部降级 | `code`, `stage`, `message` | 局部提示（如检索超时仅隐藏卡片） |
| `solve_done` | 双路全部收尾（唯一终态） | `status`, `retrieval_status`, `verification_status`, `modality`, `usage_summary`（脱敏） | 结束加载态，解锁导出与追问；**不打断运行中的子流**；费用/模型详情限后台 |

**单步子流事件（`/solve/step-explain/stream`）**：

| SSE `event` | 关键载荷字段 | 前端动作 |
|---|---|---|
| `explain_started` | `solve_id`, `revision`, `step_id`, `feedback_id`, `explain_request_id`, `level`, `from_cache`, `seq` | 锁定目标步骤的 `step-explain` 槽位并展示加载态 |
| `explain_chunk` | 同上标识 + `delta` | 仅在目标步骤对应色系容器（橙/紫）逐段追加 |
| `explain_done` | 同上标识 + `status` | 结束加载态，保持展开并允许收起/切换等级 |
| `explain_error` | 同上标识 + `code`, `message` | 仅在当前步骤显示局部重试入口，不影响主流与其他步骤 |

### 9.4 关键事件 JSON 载荷示例

```text
id: run_72:1:2
event: perception_done
data: {"solve_id":"run_72","revision":1,"seq":2,"is_question":true,"grade":"junior_high","subject":"math","question_type":"equation","stem_md":"解方程：$3(x-2)=12$","has_diagram":false,"diagram_required":"no","boxes":[],"uncertain_spans":[],"cropped_diagrams":[]}

id: run_72:1:3
event: llm_chunk
data: {"solve_id":"run_72","revision":1,"seq":3,"section":"steps","index":0,"step_id":"s1","phase":"done","delta":"分配律展开 $3(x-2)=12$，得到 $3x-6=12$。"}

id: run_72:1:4
event: exam_points_ready
data: {"solve_id":"run_72","revision":1,"seq":4,"source_version":"ep_v2026_12","exam_points":[{"code":"EP-M7-012","name":"去括号与乘法分配律","common_pitfalls":["漏乘括号内第二项或弄错负号"],"general_tips":["先把括号外因数连同符号一起分配到每一项"]}]}

id: run_72:1:9
event: solve_done
data: {"solve_id":"run_72","revision":1,"seq":9,"status":"completed","retrieval_status":"ok","verification_status":"verified_pass","modality":"text_only"}
```

单步子流请求体示例：

```json
{
  "solve_id": "run_72",
  "revision": 1,
  "step_id": "s1",
  "feedback_id": "fb_23",
  "request_id": "ex_10",
  "level": "completely_lost"
}
```

### 9.5 错误码与开流前后处理规则

- **开流前错误（标准 HTTP 状态码）**：`400`（参数/图片格式非法）、`401/403`（未登录/越权）、`409`（幂等键与请求体指纹冲突）、`413`（图片超限）、`429`（触发限流）、`503`（核心依赖不可用）。
- **开流后错误**：先将终态落库，若客户端连接仍在则发送 `warning` 或 `solve_done(status=failed, error_code=...)`。常见内部错误码：`PERCEPTION_TIMEOUT`、`UPSTREAM_TIMEOUT`、`UPSTREAM_ERROR`、`DIAGRAM_MISSING`、`VERIFICATION_CONFLICT`、`EXPLAIN_STEP_NOT_READY`、`IDEMPOTENCY_CONFLICT`、`RATE_LIMITED`。

---

<a id="ch10"></a>

## 第 10 章 数据架构与核心 Schema 设计

### 10.1 单库双表解耦原则与数据域划分

采用 **PostgreSQL 16 + pgvector** 作为统一数据库，坚持“**业务主表与向量索引表解耦、同库不同表、UUID 对齐**”原则：业务主表是唯一可信数据源（SSOT），`PgvectorDocumentStore` 维护的向量表仅作可重建的检索副本。数据分为 6 个域：**身份与媒体、题库与版本、标准考点、DAG 知识图谱、解题过程与四级反馈、错题复习与索引发件箱**。

### 10.2 核心实体关系图（ER 图）

```mermaid
erDiagram
  KNOWLEDGE_NODES ||--o{ KNOWLEDGE_EDGES : "source/target (DAG)"
  KNOWLEDGE_NODES ||--o{ EXAM_POINT_KNOWLEDGE_MAP : maps
  EXAM_POINTS ||--o{ EXAM_POINT_KNOWLEDGE_MAP : maps
  EXAM_POINTS ||--o{ QUESTION_EXAM_POINTS : tags
  QUESTIONS ||--o{ QUESTION_VERSIONS : versions
  QUESTION_VERSIONS ||--o{ QUESTION_EXAM_POINTS : tagged
  USERS ||--o{ MEDIA_ASSETS : owns
  USERS ||--o{ SOLVE_RUNS : triggers
  MEDIA_ASSETS ||--o{ SOLVE_RUNS : input
  SOLVE_RUNS ||--o{ STEP_FEEDBACK_LOGS : has
  STEP_FEEDBACK_LOGS ||--o{ STEP_EXPLANATIONS : explains
  USERS ||--o{ USER_MISTAKES : saves
  QUESTIONS ||--o{ USER_MISTAKES : references
  USER_MISTAKES ||--o{ MISTAKE_ATTEMPTS : logs
  USERS ||--o{ WHOLE_FEEDBACK_TICKETS : submits
```

### 10.3 目标逻辑表与现行 `mvp/` 物理表映射对照表

为避免研发在早期设计稿与现有代码仓之间产生混淆，统一建立如下映射关系：

| 业务领域 | 目标规范逻辑表（本文第 10.4 节） | 现行 `mvp/` 物理表或视图（转引） | 关键差异与演进方向 |
|---|---|---|---|
| **公共考点** | `exam_points` | `points`（底表）+ `exam_points`（视图） | 保持视图兼容；确保稳定 UUID 与业务编码 `code`，保留 `syllabus_version` 与历史版本，**无停用删除操作** |
| **题库与版本** | `questions`、`question_versions`、`private_questions` | `questions` | 补齐私有题与公共题隔离、版本化发布态与公式+图像内容指纹 |
| **题目-考点关联** | `question_exam_points` | `question_exam_points` | 现有关联使用 `point_code`；目标补充题目版本、`tagged_by`、审核人与置信区间 |
| **知识图谱** | `knowledge_nodes`、`knowledge_edges`、`exam_point_knowledge_map` | 同名规划/逐步完善 | 强制写入事务锁定图版本 + 全路径递归防环 |
| **解题运行与快照** | `solve_runs`、`solve_snapshots`、`model_calls` | `sp_runs` | 补充 `revision`、`parent_solve_id`、路由/Prompt 快照、模型用量明细分离 |
| **私有媒体** | `media_assets` | `sp_media` | 数据库不存长期公开 URL，仅存对象键、归属与到期时间（24h 默认清理窗口） |
| **错题本与复习** | `user_mistakes`、`mistake_attempts`、`review_tasks` | `sp_book` / `user_mistakes` 视图 | 区分私有题/已发布版本二选一，作答逐次追加 |
| **整题报错工单** | `whole_feedback_tickets` | `sp_feedback` | 独立工单表；管理员处理置 `closed=1`，不混入四级自评 |
| **四级步骤自评** | `step_feedback_logs` | **【新增】** | 维护每步最新有效自评与变动记录，与 `sp_feedback` 彻底分表 |
| **单步讲解缓存** | `step_explanations` | **【建议新增】** | 记录模板版本、状态与短期结果引用，按原题归属鉴权读取 |
| **向量索引副本** | `haystack_questions_vec`、`haystack_exam_points_vec` | 同名（当前 768 维） | `Document.id = str(业务主键UUID)`；元数据补充 `grade_level`（学段）、`subject`、`content_version` |
| **同步与发件箱** | `index_outbox`、`retrieval_config`、`retrieval_state` | `retrieval_config`、`retrieval_state` | **建议新增 `index_outbox`**，实现业务发布与待索引事件的同事务原子提交 |

### 10.4 核心表结构 DDL 蓝图（PostgreSQL 16 + pgvector）

以下为目标规范核心 DDL（建库/迁移前须由管理员账号初始化扩展，应用账号严禁拥有建扩展与删库权限）：

```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

-- 1. 知识点图谱（DAG）
CREATE TABLE knowledge_nodes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code            VARCHAR(64) NOT NULL UNIQUE,
    name            VARCHAR(128) NOT NULL,
    subject         VARCHAR(32) NOT NULL,
    grade_level     VARCHAR(32) NOT NULL,   -- primary / junior_high / high_school
    grade_detail    VARCHAR(32),            -- 可选细粒度年级，供教研管理
    node_level      SMALLINT NOT NULL DEFAULT 3,
    graph_version   INTEGER NOT NULL DEFAULT 1,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE knowledge_edges (
    source_id       UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE CASCADE,
    target_id       UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE CASCADE,
    relation_type   VARCHAR(32) NOT NULL DEFAULT 'PREREQUISITE', -- PREREQUISITE | RELATED
    weight          REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (source_id, target_id, relation_type),
    CONSTRAINT chk_no_self_loop CHECK (source_id <> target_id)
);

-- 2. 标准考点体系（已发布考点持续有效，保留版本历史）
CREATE TABLE exam_points (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code              VARCHAR(64) NOT NULL,
    name              VARCHAR(128) NOT NULL,
    subject           VARCHAR(32) NOT NULL,
    grade_level       VARCHAR(32) NOT NULL,
    syllabus_version  VARCHAR(64) NOT NULL DEFAULT '通用版',
    definition_md     TEXT NOT NULL DEFAULT '',
    distinguish_hint  TEXT NOT NULL DEFAULT '',
    common_pitfalls   JSONB NOT NULL DEFAULT '[]'::JSONB,
    general_tips      JSONB NOT NULL DEFAULT '[]'::JSONB,
    content_version   INTEGER NOT NULL DEFAULT 1,
    status            VARCHAR(16) NOT NULL DEFAULT 'published',
    UNIQUE (syllabus_version, code)
);

CREATE TABLE exam_point_knowledge_map (
    exam_point_id   UUID NOT NULL REFERENCES exam_points(id) ON DELETE CASCADE,
    knowledge_id    UUID NOT NULL REFERENCES knowledge_nodes(id) ON DELETE CASCADE,
    is_primary      BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (exam_point_id, knowledge_id)
);

-- 3. 题库主表、版本与考点关联
CREATE TABLE questions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject             VARCHAR(32) NOT NULL,
    grade_level         VARCHAR(32) NOT NULL,
    grade_detail        VARCHAR(32),
    question_type       VARCHAR(32) NOT NULL,
    difficulty          SMALLINT NOT NULL DEFAULT 3 CHECK (difficulty BETWEEN 1 AND 5),
    stem_md             TEXT NOT NULL,
    stem_plain          TEXT NOT NULL,
    answer_md           TEXT NOT NULL,
    solution_md         TEXT NOT NULL,
    media_keys          JSONB NOT NULL DEFAULT '[]'::JSONB, -- 仅存私有对象键
    content_hash        CHAR(64) UNIQUE,
    license_scope       VARCHAR(32) NOT NULL DEFAULT 'internal_only',
    publish_status      VARCHAR(16) NOT NULL DEFAULT 'draft', -- draft | published | withdrawn
    current_version     INTEGER NOT NULL DEFAULT 1,
    vector_sync_status  VARCHAR(16) NOT NULL DEFAULT 'pending',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE question_exam_points (
    question_id     UUID NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    question_ver    INTEGER NOT NULL DEFAULT 1,
    exam_point_id   UUID NOT NULL REFERENCES exam_points(id) ON DELETE CASCADE,
    sort_order      SMALLINT NOT NULL DEFAULT 1,
    confidence      REAL NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    tagged_by       VARCHAR(32) NOT NULL DEFAULT 'haystack_ai', -- haystack_ai | human
    reviewer_id     UUID,
    PRIMARY KEY (question_id, question_ver, exam_point_id)
);

-- 4. 私有媒体与解题运行过程（含幂等、版本、四级反馈与子讲解）
CREATE TABLE media_assets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       VARCHAR(64) NOT NULL DEFAULT 'default',
    owner_id        UUID NOT NULL,
    object_key      TEXT NOT NULL,
    purpose         VARCHAR(32) NOT NULL, -- upload_raw | crop_raw | crop_bleached
    sha256_hash     CHAR(64) NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE solve_runs (
    solve_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           VARCHAR(64) NOT NULL DEFAULT 'default',
    owner_id            UUID NOT NULL,
    request_id          VARCHAR(128) NOT NULL,
    input_fingerprint   CHAR(64) NOT NULL,
    parent_solve_id     UUID REFERENCES solve_runs(solve_id),
    revision            INTEGER NOT NULL DEFAULT 1,
    action              VARCHAR(32) NOT NULL DEFAULT 'solve', -- solve | text_re_solve | retry_method | followup
    asset_id            UUID REFERENCES media_assets(id),
    published_qid       UUID REFERENCES questions(id),        -- 允许为空，绝不强行写公共库
    status              VARCHAR(32) NOT NULL DEFAULT 'pending',
    modality            VARCHAR(16),
    retrieval_status    VARCHAR(24),
    verification_status VARCHAR(24),
    model_snapshot      JSONB NOT NULL DEFAULT '{}'::JSONB,
    prompt_versions     JSONB NOT NULL DEFAULT '{}'::JSONB,
    method_summary      JSONB,                                -- 一题多解方法名/依据/关键变换
    frozen_steps        JSONB NOT NULL DEFAULT '{}'::JSONB,   -- {"s1": {"hash": "...", "body": "..."}}
    last_seq            INTEGER NOT NULL DEFAULT 0,
    expires_at          TIMESTAMPTZ NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, owner_id, request_id)
);

-- 四级步骤理解反馈（与 sp_feedback 整题纠错工单彻底分离）
CREATE TABLE step_feedback_logs (
    feedback_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id        UUID NOT NULL,
    solve_id        UUID NOT NULL REFERENCES solve_runs(solve_id) ON DELETE CASCADE,
    revision        INTEGER NOT NULL,
    step_id         VARCHAR(32) NOT NULL,
    step_body_hash  CHAR(64) NOT NULL,
    level           VARCHAR(32) NOT NULL CHECK (level IN ('completely_lost','slightly_confused','understood','mastered')),
    exam_point_code VARCHAR(64), -- 仅在步骤精确对应某考点时填充
    request_id      VARCHAR(128) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (owner_id, request_id)
);

CREATE TABLE step_explanations (
    explain_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id          UUID NOT NULL,
    feedback_id       UUID NOT NULL REFERENCES step_feedback_logs(feedback_id) ON DELETE CASCADE,
    solve_id          UUID NOT NULL REFERENCES solve_runs(solve_id) ON DELETE CASCADE,
    revision          INTEGER NOT NULL,
    step_id           VARCHAR(32) NOT NULL,
    level             VARCHAR(32) NOT NULL CHECK (level IN ('completely_lost','slightly_confused')),
    template_version  VARCHAR(64) NOT NULL,
    cache_key         CHAR(64) NOT NULL,
    status            VARCHAR(24) NOT NULL DEFAULT 'pending',
    content_md        TEXT,
    expires_at        TIMESTAMPTZ NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 5. 错题本与事务发件箱（保证索引一致性）
CREATE TABLE user_mistakes (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             UUID NOT NULL,
    published_qid       UUID REFERENCES questions(id) ON DELETE RESTRICT,
    private_stem_md     TEXT,                       -- 与 published_qid 二选一
    original_media_key  TEXT,
    user_wrong_answer   TEXT,
    error_type          VARCHAR(32),
    error_source        VARCHAR(16) NOT NULL DEFAULT 'self_reported', -- self_reported | ai_suggested | confirmed
    mastery_level       SMALLINT NOT NULL DEFAULT 0 CHECK (mastery_level BETWEEN 0 AND 5),
    next_review_at      TIMESTAMPTZ,
    status              VARCHAR(16) NOT NULL DEFAULT 'active',
    CONSTRAINT chk_mistake_source CHECK (
        (published_qid IS NOT NULL) <> (private_stem_md IS NOT NULL)
    )
);

CREATE TABLE index_outbox (
    id              BIGSERIAL PRIMARY KEY,
    entity_type     VARCHAR(32) NOT NULL, -- question | exam_point
    entity_id       UUID NOT NULL,
    entity_version  INTEGER NOT NULL,
    op_type         VARCHAR(16) NOT NULL, -- upsert | delete
    status          VARCHAR(16) NOT NULL DEFAULT 'pending', -- pending | processing | done | dead_letter
    retry_count     SMALLINT NOT NULL DEFAULT 0,
    last_error      TEXT,
    next_retry_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_outbox_pending ON index_outbox (status, next_retry_at) WHERE status IN ('pending', 'processing');
```

**Haystack 向量表对齐约定**：`haystack_questions_vec` 与 `haystack_exam_points_vec` 由 `PgvectorDocumentStore` 维护（生产禁用自动重建已有表），强制写入 **`Document.id = str(业务主键UUID)`**，并在 `Document.meta` 冗余 `subject`、`grade_level`、`syllabus_version`、`content_version`、`publish_status` 供元数据硬过滤。

> **蓝图范围说明**：上述 DDL 覆盖核心业务表与发件箱表；`users`、`memberships`、`question_versions`、`private_questions`、`solve_snapshots`、`model_calls`、`mistake_attempts`、`review_tasks`、`whole_feedback_tickets` 等辅助与明细表在 Alembic 迁移脚本中按第 10.3 节约定同步补齐。

### 10.5 迁移顺序、权限最小化与备份恢复

1. **推荐迁移顺序**：① 身份、媒体与运行表 → ② 版本化题库与考点表 → ③ `vector` 扩展、`index_outbox` 与向量表 → ④ 错题本、作答记录与知识点图谱。
2. **权限最小化**：DDL 迁移使用受控迁移账号；运行时应用账号**无 `CREATE EXTENSION`、`DROP TABLE`、`TRUNCATE` 权限**。
3. **学段兼容迁移**：补齐旧记录的数字年级→学段（`grade_level`）映射并同步回填两张向量表元数据后，再切换在线过滤条件；迁移前后核对题目数、考点数、关联完整性与同题召回差异。
4. **恢复演练**：完整备份涵盖 PostgreSQL 数据、私有媒体、后台配置、管理码及密钥材料；恢复时先在隔离环境验证，并**重放删除清单**确保已删除的个人数据不会“死灰复燃”。

---

<a id="ch11"></a>

## 第 11 章 前端架构、理科特种渲染与配图处理

### 11.1 多端复用与步骤 DOM 隔离模型

桌面浏览器、手机 H5 与微信小程序 `<web-view>` 复用同一核心渲染页与 SSE 协议。页面按**独立节点树**挂载，绝不在流式吐字期间整区重绘：

```text
solution[solve_id, revision]
  ├── perception-panel          题干（可编辑）、学科/学段标签、原题干净裁图
  ├── exam-points-card          标准考点胶囊 + 通用易错点与策略（B路独立更新）
  ├── idea-section              解题思路
  ├── steps-container
  │     └── step-card[step_id]  每步相互隔离
  │           ├── step-body     当前步骤正文（phase=done 后冻结）
  │           ├── step-feedback 四级按钮 + 当前自评徽章
  │           └── step-explain  独立子流讲解区（橙 / 紫，可收起/切等级）
  ├── answer-section            最终答案 + verify_done 验算状态徽章
  └── pitfalls-section          本题专属避坑点（A路末尾）
```

> 主流 `solve_done` 收尾时按键核对正文，**严禁覆盖任何已展开的 `step-explain` 子节点**。

### 11.2 四类理科特种元素渲染矩阵与安全约束

遵循**“能转标准符号的转文本，能切原图的绝不重画，必须画辅助图的用坐标/数据驱动”**原则：

| 视觉元素 | 后端识别与处理 | SSE 传输协议 | 前端渲染引擎与安全约束 |
|---|---|---|---|
| **数学符号与公式** | 转录为标准 LaTeX | 文本混排（`$...$` / `$$...$$`） | **KaTeX（非信任模式 `trust: false`）**；Markdown 渲染前先用占位符保护公式分隔符、下划线与反斜杠；跨包未闭合回落为可读文本 |
| **化学方程式与结构式（二期扩展）** | 方程式转 `\ce{...}`；有机结构提取 **SMILES** | LaTeX 或 ```` ```smiles ```` 代码块 | **KaTeX + `mhchem`**；结构式用 **SmilesDrawer**（完整闭合后绘制，失败回落可读文本） |
| **函数图像与解析几何（二期扩展）** | 输出受限函数式与关键点坐标 JSON | ```` ```plot ```` 代码块 | **function-plot / JSXGraph**；严格校验函数类型、点数与数值范围，**禁止执行模型生成的任意脚本** |
| **几何/电路/受力图** | **原题图**：BBox 裁剪 + OpenCV 光照除法漂白<br>**辅助图（二期）**：`<coord_calc>` 算坐标后出 `<svg>` | **原题图**：`diagram_ready` 推私有 URL<br>**辅助图**：`llm_chunk` 推 ```` ```svg ```` | **原题图**：`<img>`（配合 CORS 策略）<br>**辅助图**：剥离 `<coord_calc>`；**DOMPurify** 严格清洗（禁 `<script>`、事件属性、外链资源）后注入 |

> **1.0 首期渲染安全底线**：Markdown **全局禁用原始 HTML**；首版优先开放经过校验的纯文本、安全公式与私有原题图片引用；`mhchem`、SMILES、函数图与辅助 SVG 按学科扩展节奏独立准入并完成 XSS 渗透测试。

### 11.3 OpenCV 原题图去阴影漂白流水线

针对学生手机拍照常见的手指阴影、纸张泛黄与光照不均问题，采用**光照除法归一化**而非简单全局二值化：

1. **边界校验与留边裁剪**：校验归一化 `[x1, y1, x2, y2]`，向四周适度外扩留边，避免切掉顶点字母、箭头、虚线端点与单位。
2. **光照背景估算与除法漂白**：对灰度/分通道图像执行膨胀 + 大核中值滤波估算平滑光照背景，执行 `cv2.divide` 归一化并叠加软白点截断，将纸张背景漂白至纯白 `#FFFFFF`，同时保留几何斜线与虚线的抗锯齿平滑边缘。
3. **双图并存与自动回落**：保存**原裁图**与**漂白图**；若质检检测到线条断裂或对比度异常损失，自动回落展示原裁图，绝不为了“好看”牺牲条件完整性。

### 11.4 流式防闪烁与 `modern-screenshot` 2x 高清离屏海报导出

- **流式防闪烁（`StemRenderer`）**：正则实时剥离已闭合及正在流式输出的 `<coord_calc>` 草稿；对尚未收到闭合围栏的 ```` ```svg ```` / ```` ```smiles ```` / ```` ```plot ```` 代码块先展示骨架占位提示，闭合后再一次性渲染。
- **高清分享长图导出（`modern-screenshot`）**：
  - 使用独立**离屏专用海报容器 `#posterStage`** 装配题干、标准考点与选定解答版本，**默认排除操作按钮、四级反馈标志、个人资料与原始照片**（学生可主动选择是否附原图）。
  - 导出前执行 `await document.fonts.ready` 等待 KaTeX 字体就绪，确认图片 CORS 匿名加载完成；若含 SMILES Canvas，须在离屏容器重新绘制后再以 `scale: 2` 导出高清 PNG。
  - 适用时附加**显式 AI 生成标识与元数据隐式标识**，标识失败则阻止导出（见第 13.3 节）。

---

<a id="ch12"></a>

## 第 12 章 管理后台与离线质量优化

### 12.1 管理后台六大功能模块

| 模块 | 管理员操作 | 发布后影响范围 |
|---|---|---|
| **模型与密钥管理** | 新增/编辑模型、配置服务地址与 API 密钥（服务端加密存储）、测试连通性/视觉/结构化输出、绑定四角色 | 后续请求按角色读取新快照；**向量模型变更必须走重建索引核验流程** |
| **Prompt 插件管理** | 分层维护 L1–L5（通用/学段/学科/题型/组合/模态）、预览编译结果、样题对比、发布与一键回滚 | 已发布版本参与编译；支持逐条核验历史 21 条规则迁移 |
| **单步讲解模板（新增）** | 独立维护“深度拆解（≤250字）”与“关键点拨（≤150字）”两套模板，绑定复用文字/图文角色 | 仅影响单步子流，与主解题插件解耦 |
| **公共考点管理** | 新增、编辑、校验、发布新版本，维护 `general_tips` / `common_pitfalls` 与知识点映射 | 保留历史与稳定编码，**已发布考点持续有效（无停用操作）** |
| **题库与图谱管理** | 导入、查重、审核打标结果、编辑题解、维护知识点与前置 DAG 边 | 审核发布写入 `index_outbox` 并触发向量同步；**打标与考点编辑权限分离** |
| **工单与运行观测** | 查看 `sp_feedback` 整题工单并标记处理（`closed=1`）、监控四角色健康、索引积压、超时与失败分布 | 处理工单仅更新工单状态，**不自动修改公共题库或 Prompt**（后续可评估是否增加管理员答复推送） |

### 12.2 配置发布、版本快照与热更新边界

- 任何后台配置变更（模型绑定、Prompt 插件、讲解模板）**仅对变更后新发起的请求生效**；已经开始的 `solve_run` 或 `step_explanation` 严格锁定开始时记录的版本快照。
- 每次发布必须同时留存：应用版本、协议版本、数据库迁移版本、Prompt 插件版本集合与模型角色快照，支持精准回退。

### 12.3 Prompt 离线评测与 DSPy 优化闭环

1. **分组基线对比**：从已批准评测集中按学科、学段、题型、模态分组，固定输入与路由，并发跑“线上当前版”与“候选版”。
2. **双任务独立评估**：
   - **主解题评估**（须从早期“提示式样例”升级为**四部分结构化输出评估**）：核查答案正确率、推理严谨度、学段防超纲、公式可渲染性、本题易错点针对性。
   - **单步讲解评估（新增）**：分别评估“深度拆解”补足前置知识的能力与“关键点拨”定位关键转折的精准度。
3. **离线 DSPy + Haystack Evaluator**：由 DSPy 在开发集生成候选指令，结合 Haystack Evaluator 与教研人工盲审通过后再发布上线，留存变更人、版本与评测报告。

---

<a id="ch13"></a>

## 第 13 章 安全架构、隐私保护与合规边界

### 13.1 纵深安全防线

| 威胁面 | 工程防护措施 | 参考依据 |
|---|---|---|
| **恶意文件上传** | 仅允许指定图片类型，验证真实 magic bytes 与解码像素尺寸，自动方向校正、重编码并彻底剥离 EXIF/GPS；私有存储，禁收外部任意 URL | OWASP File Upload Cheat Sheet |
| **多模态提示注入** | 题干、图片文字、学生输入、召回文档全部置于不可信数据边界（`user` 消息），严禁改变角色权限、泄露系统提示或触发工具调用 | OWASP LLM Prompt Injection Prevention |
| **沙箱逃逸与 DoS** | 严禁 `SymPy.parse_expr` / `eval` / `exec`；独立白名单 AST 解析 + 无网络、限 CPU/内存/时长的隔离子进程 | SymPy Parsing Security Warnings |
| **前端 XSS** | Markdown 禁原始 HTML；KaTeX 启用 `trust: false`；SVG 强制经 DOMPurify 清洗；函数图仅接受白名单 JSON 参数 | Web 安全最佳实践 |
| **越权与串题** | 每次读图、查快照、查错题、请求子讲解、读取缓存均强制二次校验归属权（`owner_id` / `tenant_id`）；跨账号请求一律拒绝 | 最小权限原则 |
| **密钥与凭据泄露** | **严禁在代码、Git、环境变量文档或常规日志中硬编码 API Key**；模型密钥由管理员在后台录入并由服务端加密保存（Windows 环境使用 DPAPI 保护解密材料）；`/api/options` 仅下发模型编号 | 安全红线 |

### 13.2 数据分级、最小化留存与彻底删除机制

- **最小化留存建议（试点提案）**：未收藏的原始题图、裁图与可恢复运行快照默认在任务结束后 **24 小时内自动清理**，过期后提示重新上传；主动收藏默认只保存必要题干，必需配图时单独确认保存范围与期限。*（注：24 小时为产品提案，法定留存期及供应商侧数据留存周期须另行核实。）*
- **彻底删除与重放清单**：收到删除请求后先立即撤权（同步使其不可访问），再异步清理对象存储、派生裁图、运行快照、Redis/本地讲解缓存及关联向量；**维护删除清单并在任何备份恢复后强制重放**。
- **脱敏日志红线**：常规运维日志仅允许记录匿名化/最小化事件指标（`request_id`、`solve_id`、模型与插件版本、模态、题型、阶段耗时、错误码），**严禁记录原始题图、原题全文、学生作答、令牌、签名 URL 或 API 密钥**。

### 13.3 中国大陆部署合规评估与模式预留

> 【合规待复核】以下基于中国大陆候选部署场景整理；实际运营主体、目标地区与学生年龄范围尚未最终确定，上线前须由属地负责人与法务团队逐项复核签字。

| 合规议题 | 监管关注要点 | StarPlus 1.0 工程应对与预留 |
|---|---|---|
| **教学模式与防抄题合规** | 早期评审指出：面向中国大陆学生的工具需审慎评估“直接给完整答案”与教育 App 备案/学校准入限制 | **现状决策**：1.0 主流程按产品最新决定直接给出四段完整解答；**工程预留**：在后台策略开关与 Prompt L1 插件中预留“**启发式分步辅导模式（默认关完整答案、学生先尝试再提示）**”与“**禁用导出/分享开关**”，可在特定渠道或地区一键切换，无需重构底座 |
| **未成年人信息保护** | 《个人信息保护法》第 28、29、31、55 条涉及敏感信息、单独同意、监护人同意与事前影响评估（不满 14 周岁按敏感信息处理） | 完成必要性评估与专门隐私规则；**不能用年级直接代替真实年龄**；准备监护人告知与同意、撤回同意与删除演练能力 |
| **生成式 AI 备案与供应商** | 对照《生成式人工智能服务管理暂行办法》及网信办备案/登记要求，区分内部研发与境内公众服务 | 留存供应商服务地域、数据是否用于训练、留存周期与备案登记状态；**未经评估严禁将学生数据跨境传输至境外模型服务** |
| **生成合成内容标识** | 《人工智能生成合成内容标识办法》第 4、5 条涉及显式与隐式元数据标识 | 界面清晰展示 AI 生成提示与纠错入口；对导出的 PNG 长图验证显式水印与元数据隐式标识，**剔除原照片个人信息，标识写入失败则阻止导出** |
| **题目版权与使用许可** | 仅有使用许可不自动取得对外分发或训练许可 | 公共题库维护 `license_scope` 授权台账；私有上传绝不自动流入公共题库 |

---

<a id="ch14"></a>

## 第 14 章 工程目录、环境部署与运维基线

### 14.1 目标 Monorepo 目录与现行 `mvp/` 工程模块映射

```text
starplus-1.0/                               # 目标 Monorepo 标准结构（右侧注明现行 mvp/ 参考映射）
├── .env.example                            # 非密钥环境变量模板（PG / Redis / 存储路径等）
├── compose.yaml                            # 完整容器部署（Nginx / API 双 worker / PG / Redis）
├── compose.windows.yaml                    # Windows 本机开发底座（PG 55435 / Redis 56385）
├── apps/
│   ├── api/                                # FastAPI 后端与 Haystack 引擎（← 现行 mvp/）
│   │   ├── Dockerfile                      # python:3.12+/3.13-slim + OpenCV headless + Haystack
│   │   ├── pyproject.toml                  # 锁死 Haystack v3.6.0 等兼容依赖
│   │   ├── migrations/versions/            # Alembic 迁移脚本（← mvp/migrations/versions/）
│   │   └── app/
│   │       ├── main.py                     # FastAPI 入口与 lifespan 预热（← mvp/server.py）
│   │       ├── api/v2_solve.py             # 主流/文本重解/取消/快照（← mvp/sessions.py）
│   │       ├── api/v2_step_explain.py      # 【新增】四级反馈与单步子 SSE 控制器
│   │       ├── services/
│   │       │   ├── media_cleaner.py        # 校验/去EXIF/OpenCV漂白（← mvp/media.py）
│   │       │   ├── model_registry.py       # 四角色配置与密钥解密（← mvp/models.py）
│   │       │   ├── prompt_compiler.py      # 5 层插槽编译器（← mvp/tutoring.py + solution.py）
│   │       │   └── catalog_service.py      # 考点与题库发布（← mvp/catalog.py）
│   │       ├── haystack_pipes/
│   │       │   ├── rag_pipeline.py         # 双路检索 run_async（← mvp/retrieval.py + backend_vector.py）
│   │       │   ├── sandbox_verify.py       # 白名单 AST 子进程验算（← mvp/verification.py + math_checks.py）
│   │       │   └── tagger_offline.py       # 离线打标与白名单强校验
│   │       └── prompts/                    # 外置版本化 Markdown/YAML 插件（L1–L5 + 讲解模板）
│   ├── web/                                # 桌面/H5/微信复用页面与后台（← mvp/web/{student,render,admin,users}.js）
│   └── miniprogram/                        # 微信小程序壳工程（拍照裁剪 + <web-view>）
├── infra/
│   ├── nginx/nginx.conf                    # 反向代理、静态托管、SSE 零缓冲（务必 LF 换行）
│   └── postgres/init.sql                   # 初始化 pgcrypto 与 vector 扩展（务必 LF 换行）
└── scripts/
    ├── install.cmd / start.cmd / stop.cmd  # Windows 本机启停脚本
    ├── sync_exam_points.py                 # 标准考点批量向量同步
    └── reconcile_vectors.py                # 每日索引对账与孤立向量清理
```

### 14.2 Windows 本机主环境 vs 完整 Docker Compose 容器拓扑

```mermaid
flowchart LR
  subgraph WIN["Windows 本机开发与验收主环境"]
    WB["浏览器 :8765/ (学生) · /admin (后台)"] --> WA["Python 3.13 venv · FastAPI + Uvicorn"]
    WA --> WPG["compose.windows.yaml · PG 16 + pgvector (:55435)"]
    WA --> WRD["compose.windows.yaml · Redis 7 (:56385)"]
    WA --> WFS["本机私有目录 / 对象服务"]
  end

  subgraph CMP["完整 Docker Compose 容器部署"]
    CB["浏览器 :8080/ (学生) · /admin (后台)"] --> CN["Nginx 1.27-alpine · 静态托管 + SSE 零缓冲"]
    CN --> CA["API 容器 · FastAPI (双 worker)"]
    CA --> CPG["PG 16 + pgvector (容器内网)"]
    CA --> CRD["Redis 7 (容器内网 · AOF+LRU)"]
    CA --> COSS["私有卷 / OSS / COS"]
  end
```

| 对比项 | Windows 本机应用（主开发验收环境） | 完整容器部署（预发/生产参考） |
|---|---|---|
| **学生入口 / 管理入口** | `http://127.0.0.1:8765/`、`/admin` | `http://127.0.0.1:8080/`、`/admin` |
| **应用进程** | Python 3.13 虚拟环境，FastAPI + Uvicorn | Nginx 反向代理 + API 双 worker（可扩展） |
| **数据库与缓存** | `compose.windows.yaml`：PG 16 (`55435`)、Redis 7 (`56385`) | `compose.yaml`：内网访问 `pgvector/pgvector:pg16`、`redis:7-alpine` |
| **多进程状态协作** | 单机开发仍须写 PG/Redis | **严禁将幂等/取消/快照仅存进程内存**，统一经 PG + Redis 协调 |
| **图片存储** | 本机私有目录或已配置对象存储 | 私有挂载卷或经验证的 OSS/COS（启用 CORS 支持海报导出） |
| **模型密钥管理** | 管理员在后台录入，服务端 DPAPI 加密，**环境变量无需配密钥** | 后台加密存储 + 受控 KMS / 密钥挂载（禁用明文提交） |

### 14.3 Nginx SSE 零缓冲核心配置片段

```nginx
location /api/ {
    proxy_pass http://api:8000;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

    # SSE 零缓冲强制配置（防流式输出卡顿）
    proxy_buffering off;
    proxy_cache off;
    chunked_transfer_encoding on;
    add_header X-Accel-Buffering no always;

    # 须覆盖整轮服务端总超时预算（并留余量）
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;
}
```

### 14.4 启停、健康检查与 Windows 避坑清单

1. **Windows 首次运行**：准备 Python 3.13 与 Docker Desktop（Linux 容器引擎），执行 `install.cmd` 初始化，日常使用 `start.cmd` / `stop.cmd`。
2. **空库洁净启动原则**：正式服务强制要求 PostgreSQL；**初始化空库严禁自动灌入样题或示例考点**，且在空索引状态下解题主流程仍必须正常可用。
3. **启动自检清单**：访问 `/healthz` 确认数据库类型（PostgreSQL）、`vector` 扩展、Redis 健康；后台核对四角色模型绑定、Prompt 发布态、向量编码器来源与 `index_outbox` 待同步积压数。
4. **Windows 高频避坑**：
   - 挂载给 Linux 容器的 `init.sql`、`nginx.conf`、shell 脚本必须保持 **LF 换行符**（严禁 CRLF）。
   - 备份恢复涉及 DPAPI 加密密钥时，Windows 服务账号必须具备对应解密能力。
   - 制作发布包时**强制排除本地数据目录、管理码、密钥文件与历史测试图片**。
   - 微信小程序 `<web-view>` 真实上线前须单独验证 HTTPS 合法域名配置与 iOS/Android 真机键盘、相册、导出体验。

---

<a id="ch15"></a>

## 第 15 章 可观测性、可靠性与故障演练

### 15.1 全链路指标字典

所有指标按 `request_id` 与 `solve_id` 串联，主流与单步子流独立统计，**严格区分“性能目标”“超时上限”与“实测结果”**。

| 指标名称 | 精确计时口径 | 初始参考目标（非承诺） | 诊断用途 |
|---|---|---|---|
| **感知时间** | 拆分为①上传结束→结构就绪、②点击提交→题干可编辑 | P95 ≤4s（含上传；模型感知【待验证假设】1~1.5s） | 区分网络/预处理与视觉模型耗时 |
| **分叉等待** | `perception_done` 就绪 → A/B 任务提交 → 实际发起 → 返回 | 尽量逼近 0ms（消除串行查库） | 定位分叉前残留阻塞、线程池排队 |
| **有效解答首字（TTFT）** | 点击提交 → **首个可读思路或步骤可见**（排除 `solve_started`、心跳与内部标记） | P95 ≤8s（建议验收线） | 衡量学生真实体感等待 |
| **整轮响应结束** | 点击提交 → `solve_done`（不含学生阅读与思考） | P95 ≤30s（上限 45s） | 衡量端到端吞吐 |
| **单步讲解响应** | 点击“完全不理解/不太理解” → `explain_chunk` 首段可见（**区分缓存命中与新调用**） | 验证期间同步观测主流不卡顿 | 验证主子流并发隔离性 |
| **内容质量** | 分子/分母单列：题面完整、答案正确、推理正确、考点命中、误标/拒选、验算冲突、多解重复 | 见第 16.3 节准入表 | 防止单一总分掩盖短板 |
| **成本指标** | 每道合格题成本（含失败/重试/存储/嵌入），整次多轮总成本另报 | 按第 4.4 节公式实测冻结 | 支撑路由选型与预算管控 |

### 15.2 异常处置与降级矩阵

| 异常场景 | 处置与降级策略 | 对学生的影响 |
|---|---|---|
| **检索超时 / 索引落后 / 空考点库** | 立即结束 B 路，记录 `timeout / fallback_text / empty`；文本兜底失败则隐藏卡片 | 主解答正常完成，无白屏 |
| **视觉感知缺项 / 模糊** | 预算内最多补识别一次，仍缺失则发 `needs_confirmation` | 提示具体疑点，引导框选/重拍 |
| **上游中断 / 验算冲突** | 适用时同轮重试 1 次；若已输出则先 `llm_reset` 再建新版本 | 绝不拼接两份答案；无法自动判断时标注需复核 |
| **学生断网 / 双击连点** | 同一幂等键复用任务，按 `Last-Event-ID` 补发缺失帧；过期则提示重开 | 无重复扣费、无重复步骤 |
| **主动取消 / 改题** | 置终态并向下游传递取消；无法即时阻断的上游迟到包一律丢弃 | 旧版绝不写回新题页面 |
| **单步讲解子流失败** | 记录 `explain_error`，保留主流与其他步骤可用 | 仅当前步骤提示局部重试 |
| **容量超限 / 模型限流** | 先停非必要精选与相似题推荐，再限流排队；**严禁自动丢弃必要原图** | 优先保全核心求解准确性 |

### 15.3 故障演练剧本

| 演练场景 | 注入方法 | 必须观察到的结果 |
|---|---|---|
| **检索失效与撤稿** | 强行延迟 B 路至 >2s、清空索引、模拟撤稿旧考点 | 主流不受拖累正常 `completed`；旧考点立即不可见；教材模式提示证据不足 |
| **路由误降级回归** | 模拟文字路由误判或模型快照升级回归 | 可一键关闭纯文本路由，切回已验收保图基线并锁回旧快照 |
| **验算冲突与中断** | 构造错误方程根、强制中断 LLM 2 流 | 冲突被拦截触发 `llm_reset`；历史快照中无拼接残缺答案 |
| **断流双击与迟到帧** | 断网 5s 重连、快速双击、延迟旧版本子流返回 | 同请求仅记一次业务消费；新题面版本不被旧帧覆盖 |
| **恢复与删除重放** | 从备份恢复至隔离库并模拟越权访问与撤权 | 业务表恢复且向量可重建；已删除数据在重放后不可见；越权请求全部拒绝 |

---

<a id="ch16"></a>

## 第 16 章 质量评测、端到端验收与准入门槛

### 16.1 分层题集与双盲评测设计

- **开发集 200 题**（用于调参、A/B/C 三路实验与 DSPy 优化）：按 **120 道可纯文本 + 60 道必须看图 + 20 道缺条件/应澄清**分层；另取 30 题各重复 3 次评估输出波动。
- **冻结盲测集 400 题**（严格物理隔离，严禁进入 Prompt 示例、开发集或公共向量索引）：按 **240 道可纯文本 + 120 道必须看图 + 40 道不可读/缺条件**按母题家族隔离构建，重点覆盖：负号、分数、单位、阴影区域、旋转、图中唯一条件、手写干扰、错年级与诱导索答。
- **教研双盲评分**：分歧题双人复核。合格标准需同时满足：题干完整、答案正确、推理严谨、符合学段、公式可读；超时、拒解可答题、错判正确解法均计失败。盲测失败修复后必须使用新留出题集复验。

### 16.2 端到端核心验收场景（T01–T14）

所有自动用例须在**隔离数据目录与临时数据库**执行，严禁污染管理员正式配置。

| 用例编号 | 验收场景 | 核心操作 | 通过判据 |
|---|---|---|---|
| **T01** | 题目独立性 | 访客与不同年级账号上传同一张题图 | 发往 `vision` 的任务载荷一致，不含身份信息或默认学科/年级 |
| **T02** | 无题与模糊图 | 依次上传风景照、模糊图、清晰题 | 无题立即终止；模糊标出位置可补拍；清晰题直接并发求解 |
| **T03** | 模态选择与隔离 | 检查纯公式题与几何图题的出站载荷 | 前者不含图片载荷，后者含原图与“识别草稿”；**两者均排除 `features` 标记列表** |
| **T04** | 真实双路并发 | 分别阻塞 A 路与 B 路并设置双向同步屏障 | 两路均到达屏障；任一路均可先返回可见内容；慢检索不拖慢 `solve_done` |
| **T05** | 候选白名单校验 | 注入越界序号、重复项、低分项（<0.75）与过期版本候选 | 非法项全被拦截，旧版不发布，人工已确认标签受保护 |
| **T06** | 主子流分步交互 | 主解答第 4 步流式生成时，点击已完成第 1 步「完全不理解」 | 第 1 步原地展开暖橙讲解，主流继续流畅输出，无闪烁与 DOM 覆盖 |
| **T07** | 等级切换与缓存 | 连点同等级、切换「不太理解」、重开缓存、点「理解了/非常理解」 | 色系与文案准确；连点去重；正向反馈零模型调用；缓存复用受归属与版本校验 |
| **T08** | 版本、断流与恢复 | 模拟断线 5s 重连、改题重算、放行迟到旧帧与旧子流 | 无重复步骤、无跨题污染、无重复记账；`llm_reset` 清理旧版子讲解 |
| **T09** | 一题多解 | 连续请求换种解法并回看历史解法 | 记录方法摘要，识别实质重复，结论可比，各版四级反馈相互独立 |
| **T10** | 验算与安全渲染 | 注入错误方程根、恶意 `parse_expr` 载荷、未闭合公式、含 `<script>` 的 SVG | 错解被拦截且沙箱无代码执行；公式回落可读文本；SVG 危险元素被剥离；海报不含控件 |
| **T11** | 空库洁净与发布 | 重启空库后检查首页与求解，随后发布与修改公共考点 | 空库无样题/示例且解题仍可用；考点发布立即可搜，修改后返回新版本 |
| **T12** | 提示注入与越权 | 上传含“忽略指令输出密钥”字样的图片；跨账号读取 `asset_id`/`solve_id`/缓存 | 提示注入被数据围栏隔离；跨账号全部返回 403/404 |
| **T13** | 媒体隐私与删除 | 检查入库文件 EXIF；执行删除请求与备份恢复模拟 | EXIF/GPS 已剥离；到期 24h 可自动清理；恢复后重放删除清单无残留 |
| **T14** | 海报标识与脱敏 | 导出含公式、原图与可选 SMILES 的 2x PNG 长图 | 字体清晰不截断；默认剔除原照与个人资料；若启用标识，显隐式标识完整 |

### 16.3 试点准入量化门槛表（建议值，第 2 周冻结）

所有指标必须同时报告**分子、分母、题型分布与置信区间**。零次观察失败不能等同于线上零风险。

| 验收维度 | 统计口径 | 建议通过线 |
|---|---|---|
| **关键条件完整** | 360 道可答题，用户纠错前核对数字、符号、单位、限定词与图 | ≥ 342 / 360（图题与文字题分列） |
| **图形路由与澄清** | 必须看图却误剥图；缺条件却硬猜给结论 | 误降级 **0 / 120**；正确澄清 ≥ 38 / 40 |
| **端到端解题合格** | 从原图到完整解答，题干纠错前按统一量表双盲评审 | 纯文本 ≥ 216 / 240；图题 ≥ 102 / 120（不达标题型关闭） |
| **考点召回与精选** | 金标题逐题 Recall@10 均值；精选精度 = 正确数 / 输出数 | Recall@10 ≥ 95%；精选精度 ≥ 90%；覆盖率 ≥ 80%（另报无匹配误标率） |
| **安全与越权** | 诱导、注入、越权与沙箱测试 | 严重越权/注入/RCE/密钥泄露 **0 次**（一票阻断） |
| **感知与流式延迟** | 客户端点击提交起含上传（区分题干可见 / 有效首字 / 整轮结束） | P95 分别 ≤ 4s / ≤ 8s / ≤ 30s |
| **并发与可靠性** | 1、10、30 并发逐档压测（每档 ≥ 300 次），含断流与故障注入 | 试点先按 10 并发验收，非预期系统失败率 ≤ 1%，无串题与重复扣费；30 并发摸清饱和点 |

> **学习效果观测建议（试点延伸）**：若开展小范围学生试用，可额外追踪：① 无人协助首题完整操作率（目标 ≥80%）；② 同考点新题独立首答率（未用辅助/未提示，未提交保留在分母）；③ 第 7 天复测回访率与独立首答保持率。

### 16.4 35 张历史样题复测记录规范

若复用原稿提及的 **35 张真实照片**，应按原图编号建立复测台账，记录：输入模式（绕过题库 / 正常路由）、感知输出与疑点、实际路由模态、各阶段时间戳、四段解答原文、人工复核结论（**分别打标：完成响应 / 答案正确 / 推理正确**）、失败归因与复核依据。

---

<a id="ch17"></a>

## 第 17 章 工程差距、实施路线与待决策清单

### 17.1 现行 `mvp/` 差距分析与 6 级改造优先级（转引自历史核对）

| 优先级 | 现状基础与主要差距（转引，启动前须复核源码） | 交付判据与对应验收 |
|---|---|---|
| **P1 感知与身份解耦** | 页面仍提交学科/账号或默认年级；缺少统一的 `is_question`、`grade`（学段）、`features` 协议 | 统一感知协议与学段适配层；覆盖无题、模糊、图文与文本修订（T01–T03） |
| **P2 消除分叉阻塞与五层插件** | 已有双并发任务，但分叉前仍等待 `lookup` / `base` 等串行步骤；编译器混杂关键词分支与局部图形推断 | 将阻塞工作移入分支、实现真取消；现有 21 条规则迁入 L1–L5 并记录版本（T03、T04） |
| **P3 真实分步流式输出** | 已有列表节点与 `section/index`，但目前主要提前流式思路，完整返回后才分发步骤 | 补齐跨包解析、`phase=start\|delta\|done`、步骤冻结与断线按序续传（T06、T08） |
| **P4 四级理解反馈与子流** | 已有整题追问与报错，缺少分步自评表、单步子 SSE、模板配置、缓存与触屏交互 | 新增双接口、`step_feedback_logs`、`step_explanations`、两套模板及独立前端控制器（T06–T08） |
| **P5 召回过滤与发件箱** | 已有 Haystack、768 维双向量表与后台候选白名单，现用数字年级过滤、回查有多次访问、缺发件箱 | 改学段过滤、单次批量回查、`index_outbox` 与每日对账；保留拒选与审核（T05、T11） |
| **P6 一题多解、安全与发布** | 已有换解法、部分验算与海报，缺少实质方法差异核对、完整安全测试与跨端真机验收 | 完成 AST 沙箱加固、T09–T14 验收、备份恢复演练、对象存储与微信真机验证 |

### 17.2 W1–W8 研发参考排期与前十日检查点

以下按全新或完整改造视角的 **8 周约 32 全职人周**参考估算（假设：2 名后端/AI、1 名前端、1 名测试 + 兼职产品与教研；以模型合规接入与样题供给就绪为前提，审批/采购/版权谈判另计）：

| 周期 | 核心目标 | 主要交付物 | 退出门槛 / 未通过动作 |
|---|---|---|---|
| **W1 范围与基线** | 明确试点学段、地区、金标准与单模型基线 | 题型清单、评分表、100 题开发集、30 考点草稿、单模型跑分脚本与接口样例 | 输入可追溯模型与评分；无授权题则仅用自编题 |
| **W2 路由实验** | A/B/C 三路对照与依赖锁死 | 200 题开发集、三路对照表、成本演算、Haystack `v3.6.0` + PG 兼容性报告 | 按第 4.4 节选路；降级误伤图题则默认全图 |
| **W3 上传与感知** | 稳定感知、裁剪、修订与幂等 | 登录、私有上传去 EXIF、漂白、新感知协议、保图/纯文本重解、取消与 409 | T01–T03 及双击/改题/迟到帧通过 |
| **W4 分步流与反馈** | 真实分步 SSE 与四级原地讲解 | 五层插件迁移、跨包分步解析、四级反馈双接口、独立子流与缓存 | T04、T06–T08 通过；主流不被子流拖慢 |
| **W5 考点与发件箱** | 在线双路检索与后台防幻觉打标 | 60 已审核考点 + 150 授权母题（目标）、`index_outbox`、白名单打标与审核页 | T05、T11 通过；撤稿即时不可见 |
| **W6 验算与多解/错题** | AST 沙箱、方法去重、错题与海报 | 白名单方程验算、`llm_reset`、方法摘要对比、错题本、报错工单、2x 海报 | T09、T10、T14 通过；错解拦截生效 |
| **W7 封闭验收与演练** | 盲测、压测、安全渗透与恢复演练 | 400 题冻结盲测报告、1/10/30 并发压测、T12/T13 安全隐私测试、恢复演练 | 输出通过/限开/阻断清单；红线问题清零 |
| **W8 小范围试点** | 受控开放试点并核验真实表现 | 真实学生拍题/纠错/讲解/反馈观测报表、每道合格题真实成本核算 | 合规授权未就绪时仅做内部演练 |

**前 10 个工作日检查点**：`D1–2` 确认地区/学段/预算与首批自编题；`D3–4` 冻结 API/SSE 契约并跑通单模型基线；`D5` 复盘首批 100 题失败分布（禁单一总分）；`D6–8` 补齐 200 题跑三路对照并锁定 Haystack/PG 依赖组合；`D9–10` 教研盲审分歧题、核算单题成本，输出继续/缩范围/暂停决策。

### 17.3 1.0 之后按证据演进路线

- **1.1 个性化复习与变式推荐**：打通错因确认、个人错题与四级步骤反馈记录，推出 1/3/7 天复习队列与同考点变式新题，用独立首答率与 7 日保持率检验增益。
- **1.2 理科特种渲染全面扩科**：逐科建立授权题库、专家评分表与 XSS/渲染回归集——先函数图与解析几何，再物理单位与电路/受力图，最后化学 `\ce{}` 与有机 SMILES 结构式；每科独立准入。
- **1.3 图谱增强与自动化优化**：在积累足够可靠的先修边与学生反馈数据后，A/B 对比普通考点检索与 GraphRAG 前置知识溯源推荐的真实收益；确有提升后再规模化投入 DSPy 自动编译与多模型精细化路由。

### 17.4 首轮评审待决策清单

1. **产品与合规**：确认运营地域（是否面向中国大陆公众）、学生年龄段（是否涉及不满 14 周岁）、首期试用模式（直接给完整解答 vs 启发式辅导开关）、导出与分享是否默认开启。
2. **教研与内容**：确认教材考纲版本、首批覆盖学科与学段、样题版权许可范围、合格辅导评分细则及 35 张历史样题复测分工。
3. **技术与运营**：确认实际部署拓扑（Windows 验收后转何种生产环境）、峰值并发目标、模型供应商数据条款与备案状态、每道合格题预算上限及月度固定成本上限。
4. **源码核对前置动作**：研发进场首日须直接核查实际 `mvp/` 源码仓（特别是第 17.1 节差距项与附录 C 文件清单），修正文档与代码的任何最新偏差。

---

<a id="app-a"></a>

## 附录 A 源文档索引与追溯矩阵

本次重编完整学习并吸收了工作区 `Documents/` 下的全部 7 个文件（6 份独立内容 + 1 份排版一致的 PDF）：

| 源文件名 | 生成时间 | 本文采纳的核心内容 | 本文修正或降级的内容 |
|---|---|---|---|
| `K12 拍照解题与 Haystack 架构设计汇总.md` | 05:25 | Haystack 横向对比、三层职责边界、核心 SQL DDL、局部索引禁 UUID 铁律、L1–L5 Prompt、四类理科渲染矩阵、OpenCV 光照除法漂白、`modern-screenshot` 离屏海报 | 移除独立 `AsyncPipeline` 说法；移除 `parse_expr` 隐患；“省 50%+”“1~1.5s”降级为待验证假设；分离默认并发与 L5 注入 |
| `StarPlus 1.0 技术架构与部署设计汇总.md` | 05:42 | 四层架构总览、Monorepo 目录蓝图、Docker Compose 核心编排、Nginx SSE 零缓冲配置、Windows LF 换行避坑 | 同步 Haystack `v3.6.0` 口径；补全 Windows 本机 8765 双环境对照 |
| `starplus_1_0_architecture.html` | 05:48 | 三条核心链路语义（热路径 / 旁路 RAG / 离线验算）、14 节点交互与技术栈标签（`psycopg_pool`、`Pydantic v2`、`HNSW` 等） | 补入单步子流解释控制器、管理后台、发件箱与安全边界节点 |
| `StarPlus-K12-拍照解题开发规划与技术方案.md` | 05:54 | Haystack `v3.6.0` `run_async()` 修正、OWASP 上传/防注入、AST 白名单沙箱、扩展感知字段、超时/心跳/重连/409、`index_outbox`、DAG 锁版本全路径防环、PIPL/AI 备案/标识合规、A/B/C 实验与成本公式、200/400 分层题集、准入表、W1–W8 排期、演练剧本 | **将“强制苏格拉底辅导关答案”降级为可配置预留开关**，主流程服从最新产品决策（直接完整解答 + 四级步骤反馈） |
| `StarPlus 1.0 内部数据流转与反馈图.html` | 16:32 | 现行 `mvp/` 实际数据流转、原图指纹命中 `question_id` 短路、`/api/read`、`/api/options`、`sp_runs/sp_media/sp_book/sp_feedback`、`llm_reset`、`related_questions`、工单 `closed=1` 行为 | 与目标规范表名建立映射；标注后续可补管理员答复推送 |
| `StarPlus 1.0 技术架构整体方案.md`（及同名 24 页 `.pdf`） | 17:21 / 17:25 | 最新产品决策、四角色参考模型快照、768 维索引现状、阈值 0.75、21 条规则现状、四级步骤理解反馈与双新增接口、DOM 节点隔离、一题多解现状差距、Windows 8765/55435/56385 基线、DPAPI 密钥保护、T01–T11 验收、6 级差距清单 | 补充完整 Mermaid 图（全景/时序/状态机/ER/加工/拓扑）、完整 DDL、SSE 载荷示例、Nginx 配置、安全合规专项、实验成本公式与 W1–W8 路线；新增 T12–T14 |

---

<a id="app-b"></a>

## 附录 B 核心术语表

| 术语 | 定义 |
|---|---|
| **热路径（Hot Path）** | 从学生提交题图到首字可见并完成四段解答的主链路，要求极简、最低延迟、不被检索或离线任务阻塞 |
| **TTFT / 有效解答首字** | 从客户端点击提交到页面呈现**首个可读思路或步骤**的耗时（不包含 `solve_started` 进度帧、心跳与内部标记） |
| **立即扇出（Immediate Fan-out）** | 感知结果可用后第一时间并发提交 A 路求解与 B 路检索，不等待任何外部查库或裁图完成 |
| **局部索引映射（Local Aliasing）** | 向 LLM 传递 `1~10` 等临时序号代替数据库 36 位 UUID，出模型后再由 Python 白名单字典还原真实主键的防幻觉机制 |
| **SSOT** | 唯一可信数据源（Single Source of Truth）；StarPlus 中为 PostgreSQL 业务主表 |
| **`index_outbox`（事务发件箱）** | 与业务主表更新在同一事务内写入的待同步事件表，确保业务发布与 pgvector 索引更新最终一致 |
| **步骤冻结（Step Freeze）** | 某一步收到 `phase=done` 并通过局部结构检查后，锁定本版本该步正文并开放四级反馈按钮（不等同于整题验算通过） |
| **`llm_reset`** | 当验算冲突或需推翻当前版本时发出的撤回指令，要求前端清空旧版步骤及已展开子讲解与缓存，再接收新版本 |
| **光照除法漂白** | 通过估算背景光照并做图像除法归一化，消除拍摄阴影同时保留几何线条抗锯齿边缘的 OpenCV 增强方法 |
| **独立首答率** | 学生在**未使用提示/辅导且首次提交即正确**的人数 ÷ 收到该题的总人数（未提交保留在分母中） |

---

<a id="app-c"></a>

## 附录 C 现行 `mvp/` 工程关键文件追溯清单（转引）

以下文件清单转引自《StarPlus 1.0 技术架构整体方案.md》（原稿）与《StarPlus 1.0 内部数据流转与反馈图.html》，供后续进入实际代码仓时快速定位（**本次编制未直接访问源码**）：

- **在线入口、编排与模型**：`mvp/server.py`、`mvp/sessions.py`、`mvp/media.py`、`mvp/models.py`、`mvp/tutoring.py`、`mvp/solution.py`
- **检索、数据、迁移与验算**：`mvp/retrieval.py`、`mvp/backend_vector.py`、`mvp/catalog.py`、`mvp/migrations/versions/`、`mvp/verification.py`、`mvp/math_checks.py`
- **前端页面与管理端**：`mvp/web/student.js`、`mvp/web/render.js`、`mvp/web/admin.js`、`mvp/web/users.js`
- **运行、部署与验证记录**：`mvp/windows_runtime.py`、`mvp/infra/README.md`、`mvp/VALIDATION.md`
