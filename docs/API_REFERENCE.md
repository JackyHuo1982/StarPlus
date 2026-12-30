# 星奕辅导（StarPlus V1.0-Dev Build）API 与 SSE 接口参考

本文件面向**前端、小程序及第三方集成开发者**，汇总在线业务 API、管理后台 API、鉴权约定及 SSE 流式事件契约。

> 💡 启动本地服务后，也可直接访问 FastAPI 自动生成的交互式文档：
> - Swagger UI：`http://127.0.0.1:18765/docs`
> - ReDoc：`http://127.0.0.1:18765/redoc`

---

## 一、鉴权与公共请求头

| 场景 | 请求头 | 说明 |
| :--- | :--- | :--- |
| **学生端 / 私有资源** | `X-User-Id: <user_id>` 或 `Authorization: Bearer <token>` | 隔离错题本、题图资源与作答记录，绝不混入模型提示词 |
| **管理后台 (`/api/admin/*`)** | `X-Admin-Token: <admin_token>` | 校验 `STARPLUS_ADMIN_TOKEN`（生产环境强制 ≥16 位高熵口令） |
| **流式接口 (SSE)** | `Accept: text/event-stream` | 服务端按 `id` / `event` / `data` 推送 JSON 负载，支持断线续传 |

---

## 二、健康检查与基础接口

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/healthz` | 返回数据库方言、pgvector 状态、Redis 状态、`index_outbox` 积压量、公共题与考点总数 |
| `GET` | `/api/options` | 获取学生端可用的学科、学段与检索协作模式枚举 |
| `GET` | `/api/read` | 获取只读基础运行元数据 |

---

## 三、拍照解题与四级单步精讲（核心热路径）

### 1. 题图资产管理（`/api/v2/assets`）

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `POST` | `/api/v2/assets` | 上传题图（自动校验字节上限、像素上限、剥离 EXIF 并返回 `asset_id`） |
| `GET` | `/api/v2/assets/{asset_id}` | 读取当前用户归属的题图资源（含权限越权校验） |
| `DELETE` | `/api/v2/assets/{asset_id}` | 删除指定题图资源并记录删除审计日志 |

### 2. 流式解题与会话控制

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `POST` | `/api/v2/solve/stream` | **图片拍照解题 SSE 流式入口**（支持并发检索 / 教材依据模式、换种解法、整题追问） |
| `POST` | `/api/v2/solve/text/stream` | **纯文字题干解题 SSE 流式入口** |
| `GET` | `/api/v2/solves/{sid}` | 查询某次解题的持久化完整快照（含各修订版 `revisions`） |
| `POST` | `/api/v2/solves/{sid}/cancel` | 中止正在运行的流式解题任务 |
| `POST` | `/api/v2/solves/{sid}/feedback` | 提交整题纠错工单（题干识别错误 / 推理错误 / 超纲 / 考点不准等） |
| `POST` | `/api/v2/solves/{sid}/client-timing` | 上报前端首字渲染等客户端时序观测指标 |

### 3. 四级理解反馈与单步原地拆解

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `POST` | `/api/v2/telemetry/step-feedback` | 上报单步四级理解反馈（看懂了 / 有点模糊 / 没看懂 / 追问） |
| `POST` | `/api/v2/solve/step-explain/stream` | **单步原地精讲 SSE 流式接口**（围绕指定步骤生成更细粒度的拆解与公式说明） |

### 4. SSE 流式事件契约（示例）

服务端通过 `apps/api/app/api/sse_hub.py` 定序下发，典型事件帧结构如下：

```text
id: 1
event: status
data: {"stage": "perception", "message": "正在识别题图与公式..."}

id: 2
event: stem
data: {"stem_md": "解方程组：...", "subject": "math", "grade_level": "junior_high"}

id: 3
event: delta
data: {"text": "第一步：由方程 (1) 得..."}

id: 4
event: retrieval
data: {"exam_points": [...], "similar_questions": [...]}

id: 5
event: verification
data: {"status": "verified", "detail": "SymPy 独立验算通过"}

id: 6
event: done
data: {"solve_id": "...", "revision": 1}
```

---

## 四、3D 考点星云、知识星河与星港公共题库

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/v2/atlas/exam-points` | 获取考点星云节点、聚类星轨与掌握度光晕（支持 `subject` / `grade_level` / `keyword` / `limit`） |
| `GET` | `/api/v2/atlas/knowledge-graph` | 获取知识星河 3D DAG 节点与关系边（支持按 `node_type` 筛选概念/实验/技能与 `focus_code` 邻居展开） |
| `GET` | `/api/v2/atlas/knowledge-nodes/{node_id}/ancestors` | 查询指定知识节点的前置先修链路与后继解锁节点 |
| `GET` | `/api/v2/atlas/textbooks` | 查询教材目录树 |
| `GET` | `/api/v2/questions` | 分页检索公共题库（支持学科、学段、题型、难度光谱 1–5、考点锁定、排序与盲盒/冲刺抽题） |
| `GET` | `/api/v2/questions/{question_id}` | 获取单题完整题干、答案、解析、考点映射与教材坐标 |

---

## 五、私有错题本与每日回炉

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/v2/mistakes` | 查询当前用户的私有错题本列表（含原图与配图引用） |
| `POST` | `/api/v2/mistakes` | 将解题结果或题库题目收藏到错题本 |
| `POST` | `/api/v2/mistakes/{mistake_id}/attempts` | 提交错题复习作答记录（驱动间隔重复复习计划） |
| `GET` | `/api/v2/reviews/today` | 获取「今天学会了吗？」今日待回炉错题队列 |

---

## 六、教研与运维管理后台（`/api/admin/*`）

需携带 `X-Admin-Token` 请求头：

| 分组 | 核心接口 | 说明 |
| :--- | :--- | :--- |
| **模型与密钥** | `GET /models` · `PUT /models/{role}` · `POST /models/{role}/test` | 读写四角色模型配置、加密保存密钥与连通性测试 |
| **Prompt 插件** | `GET /prompts` · `POST/PUT /prompts` · `POST /prompts/{id}/publish` · `POST /prompts/{id}/rollback` · `POST /prompts/preview` | L1–L5 分层插件编辑、发布、回滚与编译预览 |
| **单步模板** | `GET /step-templates` · `PUT /step-templates` | 四级理解单步精讲模板管理 |
| **标准考点** | `GET /exam-points` · `POST /exam-points` · `PUT /exam-points/{id}` | 公共标准考点增改查 |
| **题库与批量导入** | `GET /questions` · `POST /questions` · `PUT /questions/{qid}` · `POST /questions/{qid}/publish`<br/>`GET /questions/import-template` · `POST /questions/batch-import` · `POST /questions/ai-ingest`<br/>`POST /questions/batch-publish` · `POST /questions/batch-delete-drafts` · `GET /questions/import-batches` | 单题管理、表格模板批量导入、AI 清洗采集、分桶去重草稿箱与批量审核发布 |
| **知识图谱** | `GET/POST /graph/nodes` · `GET/POST /graph/edges` | 知识星河节点与 DAG 关系维护（内置 DFS 防环校验） |
| **工单与观测** | `GET /overview` · `GET /feedback` · `POST /feedback/{id}/close` · `GET /ops/traces` · `GET /ops/traces/{solve_id}` | 后台总览统计、纠错工单闭环与单题耗时瀑布追踪 |
