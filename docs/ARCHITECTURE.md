# 星奕辅导（StarPlus V1.0-Dev Build）整体技术架构与开发地图

本文档面向**二次开发者与架构审阅者**，100% 对齐当前 `v1.0.0` 现网代码实现。

---

## 一、架构设计原则

1. **热路径极简，重能力解耦**：FastAPI 独占在线流式热路径（鉴权、幂等、SSE 事件定序与背压）；PostgreSQL 16 + pgvector 作为唯一可信数据源（SSOT）；检索、符号验算与向量化同步解耦为独立服务模块。
2. **空库洁净启动**：`init_database()` 初始化仅创建表结构、四角色空模型配置槽位（`vision` / `coach` / `diagram` / `embedding`）与系统默认检索策略，不自动灌入样题或硬编码密钥。
3. **零重型前端构建链**：学生端与管理后台采用原生 HTML5 + CSS3 + ES Modules（ESM），按需加载 KaTeX / DOMPurify / modern-screenshot，双击或静态托管即运行，极易调试与二次开发。
4. **双模式运行兼容**：同时兼容「Docker 开发/容器部署（PG16 + Redis 7）」与「零 Docker 单机桌面版（便携 PG16 + 内存 Redis 回落）」。

---

## 二、功能模块 → 代码开发地图

当你想定位或修改某个功能时，按此表直达对应前后端文件：

| 业务模块 | 后端路由与核心服务 | 前端入口文件 | 测试覆盖 |
| :--- | :--- | :--- | :--- |
| **应用启动 / 维护协程 / `/healthz`** | `apps/api/app/main.py` | — | `tests/conftest.py` |
| **拍照解题 / 换种解法 / 整题追问 (SSE)** | `apps/api/app/api/v2_solve.py`<br/>`apps/api/app/api/sse_hub.py`<br/>`apps/api/app/services/solve_trace.py` | `apps/web/index.html`<br/>`apps/web/js/student.js`<br/>`apps/web/js/sse.js` | `tests/test_t01_t04_perception_concurrency.py`<br/>`tests/test_concurrency_and_vision_cache.py`<br/>`tests/test_ops_trace_waterfall.py` |
| **四级理解与单步原地拆解** | `apps/api/app/api/v2_step_explain.py` | `apps/web/js/step_explain.js` | `tests/test_t05_t09_tagging_steps_versions.py` |
| **L1–L5 分层 Prompt 编译** | `apps/api/app/services/prompt_compiler.py`<br/>`apps/api/app/prompts/*.md` | `apps/web/js/admin.js` | `tests/test_t05_t09_tagging_steps_versions.py` |
| **公式归一化 & SymPy 验算沙箱** | `apps/api/app/services/formula_normalizer.py`<br/>`apps/api/app/haystack_pipes/sandbox_verify.py` | `apps/web/js/render.js` | `tests/test_formula_normalization_and_render.py`<br/>`tests/test_accuracy_verification_upgrade.py` |
| **考点/母题混合检索与向量发件箱** | `apps/api/app/haystack_pipes/rag_pipeline.py`<br/>`apps/api/app/services/vector_outbox.py` | — | `tests/test_t01_t04_perception_concurrency.py` |
| **3D 考点星云 / 3D 知识星河 / 公共题库** | `apps/api/app/api/v2_atlas.py`<br/>`apps/api/app/db/dag.py`<br/>`apps/api/app/services/catalog_service.py` | `apps/web/js/atlas.js`<br/>`apps/web/js/starfield3d.js`<br/>`apps/web/js/galaxy3d.js` | `tests/test_atlas_and_qbank.py`<br/>`tests/test_k12_kgraph_import.py`<br/>`tests/test_textbook_catalog_import.py` |
| **错题本与每日回炉复习** | `apps/api/app/api/v2_mistakes.py` | `apps/web/js/student.js` | `tests/test_t10_t14_security_privacy_frontend.py` |
| **题图上传 / 去噪裁图 / 全屏截图 / 海报导出** | `apps/api/app/api/v2_assets.py`<br/>`apps/api/app/services/media_cleaner.py` | `apps/web/js/fs_cropper.js`<br/>`apps/web/js/poster.js` | `tests/test_t10_t14_security_privacy_frontend.py` |
| **管理后台 / 批量导入去重 / 模型密钥** | `apps/api/app/api/admin.py`<br/>`apps/api/app/services/model_registry.py`<br/>`apps/api/app/services/question_ingestor.py` | `apps/web/admin.html`<br/>`apps/web/js/admin.js`<br/>`apps/web/css/admin.css` | `tests/test_t10_t14_security_privacy_frontend.py` |
| **手机端极简适配（`≤ 768px`）** | — | `apps/web/css/student.css`<br/>`apps/web/js/student.js`<br/>`apps/web/js/atlas.js` | 移动端媒体查询与手势裁剪逻辑 |
| **Windows 零 Docker 打包与托盘启动器** | `packaging/launcher/starplus_launcher.py`<br/>`packaging/installer/starplus.iss` | — | `packaging/scripts/build_installer.ps1` |

---

## 三、核心数据模型（ER 关系概览）

所有表定义集中在 `apps/api/app/db/models.py`，增量变更由 `apps/api/migrations/versions/20261220_0001_init_schema.py` ～ `apps/api/migrations/versions/20261222_0006_solve_trace_metrics_and_qvec.py` 管理（已同时兼容 PostgreSQL 16 与 SQLite 单元测试）：

```mermaid
erDiagram
  exam_points ||--o{ exam_point_knowledge_map : "maps"
  knowledge_nodes ||--o{ exam_point_knowledge_map : "maps"
  knowledge_nodes ||--o{ knowledge_edges : "source_or_target"
  knowledge_nodes ||--o{ knowledge_textbook_refs : "anchored_in"
  textbook_catalog ||--o{ knowledge_textbook_refs : "contains"

  questions ||--o{ question_exam_points : "tagged_with"
  exam_points ||--o{ question_exam_points : "referenced_by"
  questions ||--o{ question_versions : "versioned"
  question_import_batches ||--o{ questions : "imports"

  media_assets ||--o{ solve_runs : "input_image"
  solve_runs ||--o{ solve_snapshots : "revisions"
  solve_runs ||--o{ step_explanations : "step_drilldown"
  solve_runs ||--o{ step_feedback_logs : "4_level_feedback"
  solve_runs ||--o{ model_calls : "llm_trace"
  solve_runs ||--o{ user_mistakes : "collected_as"
  user_mistakes ||--o{ mistake_attempts : "review_history"
  solve_runs ||--o{ whole_feedback_tickets : "error_ticket"
```

此外包含配置与运维支撑表：`model_configs`（四角色模型与加密密钥）、`prompt_plugins`（L1–L5 插件）、`step_explain_templates`（单步讲解模板）、`retrieval_config` / `retrieval_state`、`index_outbox`（事务发件箱）、`haystack_exam_points_vec` / `haystack_questions_vec`（pgvector 向量表）、`users` 与 `deletion_audit_log`。

---

## 四、核心引擎深度拆解

### 1. SSE 流式定序与断线宽限 (`sse_hub.py`)
- 解题请求采用 `POST /api/v2/solve` 建立或续接流式会话，每个事件带单调递增序号（`event_id`），通过 Redis（或单机内存回落 `InMemoryRedisFallback`）缓存近期事件窗口；
- 前端 `apps/web/js/sse.js` 支持断线自动重连并携带上次序号续传，配合后台固定心跳（`STARPLUS_SSE_HEARTBEAT_SEC`）防止 Nginx/代理超时断流；
- 生产环境在 `infra/nginx/nginx.conf` 中对流式接口关闭 `proxy_buffering`，保障逐字实时推送。

### 2. L1–L5 分层 Prompt 编译管线 (`prompt_compiler.py`)
每次调用 Coach 模型前，编译器按优先级拼接 5 层可热更新的 Prompt 插件（后台「2. Prompt 插件」可直接在线编辑）：
- **L1 基础规范**：角色定位、输出结构约束、安全与教学原则；
- **L2 学段约束**：小学 / 初中 / 高中认知边界，避免超纲方法；
- **L3 学科与题型**：九科专项 + 选择/填空/计算/方程/证明题型组合插件；
- **L4 模态适配**：多模态图文解题 vs 纯文本题干；
- **L5 上下文注入**：教材依据模式、换种解法、整题追问与检索到的标准考点/易错点。

### 3. 公式归一化与 SymPy 白名单 AST 验算沙箱
- **公式归一化（`formula_normalizer.py`）**：修复大模型输出中常见的 LaTeX 定界符错配、化学式 `\ce{}`、中文全角标点混入公式等问题，前端由 `render.js` 结合 KaTeX + DOMPurify 安全渲染；
- **独立验算沙箱（`sandbox_verify.py`）**：对可符号计算的题型解析表达式并在严格白名单 AST + SymPy 沙箱中执行，限制运算复杂度与超时，防止恶意表达式导致 CPU/内存 DoS。

### 4. 题库清洗、分桶去重与质量门禁 (`question_ingestor.py`)
- 支持表格模板批量导入与公开源采集，入库前自动执行：
  - 文本与选项前缀清洗归一化；
  - 按题干长度分桶 + n-gram 相似度去重 + SHA-256 精确去重；
  - 答案冲突检测与布鲁姆难度分级校验，先落草稿箱再由教研后台审核发布。

### 5. 后台维护协程 (`main.py` lifespan)
- 应用启动后拉起轻量后台协程（`env != "test"`）：
  - 每 60 秒温和消费最多 10 条 `index_outbox` 记录并写入 `haystack_*_vec`（避免突发打满上游 Embedding 限流）；
  - 每 10 分钟扫描一次过期媒体文件（当 `STARPLUS_MEDIA_TTL_HOURS > 0` 时自动清理过期原图，设为 `0` 则永久保留）。

---

## 五、安全架构设计

- **启动期安全校验（`core/security.py`）**：生产环境强制要求高熵 `STARPLUS_SECRET_KEY`（≥32 位）与 `STARPLUS_ADMIN_TOKEN`（≥16 位），拒绝弱默认口令启动；
- **模型密钥加密**：Windows 使用系统级 **DPAPI**，非 Windows 使用 **Fernet** 对称加密，前端接口仅返回脱敏掩码；
- **请求与数据隔离**：学生端错题本与媒体资源严格校验归属用户（`X-User-Id` / Bearer Token），防止水平越权；上传图片强制校验像素上限与文件大小并剥离 EXIF；
- **SSRF 防护**：对外部模型 `base_url` 与远端抓取 URL 校验协议与目标地址，阻断内网探测。

---

## 六、Windows 零 Docker 打包架构 (`packaging/`)

为让不懂技术的家庭用户也能双击即用，项目提供了独立的零 Docker 离线打包链：

1. **运行时组装（`packaging/scripts/build_installer.ps1`）**：
   - 将当前项目代码 + 便携版 Python 3.13 运行时 + 精简便携版 PostgreSQL 16 (含 pgvector 扩展) + 脱敏种子库组装到暂存目录；
2. **Win32 托盘启动器（`packaging/launcher/starplus_launcher.py`）**：
   - 首次启动自动在 `%LOCALAPPDATA%\StarPlus` 初始化便携 PG16 数据目录、导入种子库、生成随机高熵 `STARPLUS_SECRET_KEY` 与管理员口令文件；
   - 启动便携 PG16（`55436`）与 FastAPI（`0.0.0.0:18765`，Redis 自动回落内存模式），优先使用 Chrome 应用窗口打开学生端，并常驻系统托盘提供重启、局域网 IP 查看与安全退出；
3. **单文件封装（`packaging/installer/starplus.iss`）**：
   - 通过 Inno Setup 6 编译为单文件安装程序，安装时可选添加 Windows 防火墙入站规则（`TCP 18765`，`profile=any`）以兼容家庭 Wi-Fi 局域网手机访问。
