# StarPlus 1.0 开发验证

本页保留历史回归入口。当前交付以[新架构 T01 至 T11 验收记录](../output/StarPlus%201.0%20新架构开发与验收记录.md)为准。

## 正式运行验收

1. Windows 使用 Python 3.13 和本机 Docker Desktop 的 Linux 容器引擎。按[部署说明](infra/README.md)运行 `start.cmd`，检查 [8765 健康接口](http://127.0.0.1:8765/healthz) 的 `status=ok`、`mode=desktop`、`database=postgres`。正式运行要求 PostgreSQL、pgvector、Haystack 和 Redis，数据库故障时不回退到 SQLite。
2. 后台核对四项模型分配和当前已发布的 Prompt。检查索引来源为 `haystack-pgvector-embedding` 或 `haystack-pgvector-ngram`，同步后 `pending=0`。健康接口仅确认数据库连通，不能单独证明检索可用。
3. 在新建的隔离实例核对题库、公共考点和知识图谱初始为空，重启后不自动出现样例。没有已发布题目时，首页隐藏例题区。发布适用题目后，主页只展示所选学科和年级的已发布题目，切换例题不提交解题请求。

## 对照原设计逐项检查

当前学生端按[原始架构的解题要求](../starplus_1_0_architecture.html#L623)直接提供思路、详细步骤、答案与易错点。选图后自动解题，条件不全时要求校对。学生不需要作答，查看解答不写入作答统计。

| 原架构模块 | 补齐后的行为 | 核对入口与范围 |
|---|---|---|
| 1. Web、H5 与微信 | 支持选图、裁剪、原图匹配、选图即解、先校对后解题、改题后跳过识别、追问和换方法 | Edge 已检查。微信 web-view 外壳已实现，实际业务域名和真机未验证 |
| 2. 流式渲染 | 解答分区展示，未闭合的公式与代码块延迟渲染，支持常用 Markdown、KaTeX、化学式、SMILES、函数图和清洗后的 SVG | `web/render.js` 与分段测试。使用受限 Markdown 解析器 |
| 3. 海报 | 等待字体与图片，原图默认不包含，勾选后可带图并预览、另存和关闭 | Edge 测试确认 2 倍输出，手机视口下预览图宽 1360 像素 |
| 4. SSE 网关 | 感知后由队列并发收取检索和解题事件。可重放、取消、在中断时清除不完整的解答。模型信息与模态随结束事件返回 | `sessions.py`。模拟上游等待客户端收到第一句后才发送后续内容 |
| 5. 配图处理 | 归一化图框、裁图、光照校正、柔和高光处理、PNG 无损编码。题库图和临时题图分开 | 真实 OpenCV 处理及模拟 S3 读写 |
| 6. 五层 Prompt | 基础、学段、学科与题型、模态、动态上下文。可排除已用方法。21 条基础规则支持 Markdown 热更新及后台版本管理 | `prompts/guide.md`、`tutoring.py`，发布后下一次请求读取新版本 |
| 7. 视觉感知 | 温度固定 0。支持严格 JSON Schema、JSON 对象、普通提示和兼容模式。可接收 stem_md，疑点触发核对 | `models.py`、`media.py`，回环模型验证。无 Windows OCR |
| 8. 解题模型 | 学生首次使用时选择智能解题或本地解题。按题面自动选择文字或图文解题。显示思路、步骤、答案与易错点，可选追问或换种解法 | `test_solutions.py`、`test_student_ui.py` 覆盖直接解题、失败状态与展示 |
| 9. 双路召回 | 学科与年级过滤，考点与题目并行检索。按版本回查公开内容，并结合知识点关联推荐相关题目 | Haystack 3 的 Pipeline.run_async，真实 PostgreSQL 与 pgvector，12 次并发检索 |
| 10. 数学验算 | 有理数运算、一次方程、二次方程实根。校验实际展示答案，失败允许一次纠正，支持的算式可回退到本地求解 | 受限语法和独立 SymPy 进程。每实例并发上限 4，单次超时 7 秒。Windows 未设进程内存硬上限 |
| 11. 离线处理 | 精确与文本查重、可选语义查重、候选编号白名单及置信度筛选、DSPy 编译、Haystack 评审和候选择优 | 评审使用独立测试集与交替顺序，测试模型已验证。编译与批量评估在开发环境执行 |
| 12. 业务数据库 | Alembic 升级、原有草稿与版本保留、JSONB 派生字段、错题收藏、图谱防环和三跳前置回溯 | `store.py`、`backend.py` 与 `windows_runtime.py`。Windows 应用连接独立的 PostgreSQL 持久卷 |
| 13. 双向量表 | 业务 UUID 对齐、HNSW 索引、元数据过滤、增量与全量同步，启动预热并复用连接 | `backend_vector.py` 和 `retrieval.py`。索引数以已发布内容为准，空库允许两表均为 0 |
| 14. 存储与缓存 | 私有对象经同源接口读取。Redis 处理热点考点、限流与会话状态。可回放记录保留在业务库 | Redis 已实测。S3 接口以 Moto 模拟，真实 OSS 或 COS 存储桶尚未接入 |

## 测试范围

项目目录中的历史 35 题素材包、解压素材和实测输出已清理。旧题量、草稿数及旧索引数量不作为正式实例的验收基准。独立测试可向临时库加载夹具，不会在正式启动时自动导入。下表列出回归入口，不代表每次版本更新均已重新运行所有测试。

| 范围 | 核对内容 |
|---|---|
| Windows 本机服务 | 8765 学生端、后台与健康检查，独立持久卷、迁移状态与索引来源 |
| 基础流程 | `check.py` 覆盖方程、模型配置、提示词、考点、数据隔离与复习 |
| 学生及管理联调 | `test_release.py` 覆盖九科、选择题格式、幂等重放、账号隔离、SSE、图文路由及带图 Prompt 对比 |
| 教学内容 | `test_catalog.py` 覆盖题库版本、导入、图谱关系、教材候选、模型标签白名单与非法输入 |
| 存储 | `test_storage.py` 检查正式数据库限制、发布保护与索引。`infra/test_postgres.py` 提供临时 PostgreSQL 及备份恢复检查 |
| 解题和网关 | `test_tutoring.py`、`test_gateway.py`、`test_solutions.py` 覆盖验算、修正、提示约束、SSE 时序、直接解题和规则回滚 |
| 分段与移动端 | `test_student_stream.py` 验证分段响应、重放、绘图时机、流式重置和带图预览 |
| 对象存储 | `test_objects.py` 验证模拟桶的 JPEG、PNG、越权拒绝和清理 |
| Edge | `check_ui.py`、`test_student_ui.py`、`test_catalog_ui.py` 覆盖空题库界面、已发布例题、移动布局、裁剪、公式、化学、图形、导出、授权、登录、冻结、题库发布和配图 |
| 原图匹配 | `photo_pack.py` 和 `test_photos.py` 需要另外提供符合格式的素材及原图，默认回归不依赖历史实测包 |
| 容器 | `infra/smoke.py` 检查空库直接解题、SSE、索引同步、Redis 缓存更新、取消、权限与数学验算 |
| 提示词 | `optimize.py` 离线编译和约束检查仅使用测试样例，不会自动发布 |

## 复现

在本目录打开未指定正式数据库、Redis 或对象存储连接的独立 PowerShell 终端。先运行 `install.cmd`。界面自动化另需 Edge 与 Playwright，离线编译另需 DSPy。临时 SQLite 测试库只用于隔离回归。正式 PostgreSQL 链路需要另行验证。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install playwright dspy==3.5.1 "moto[s3]==5.2.7" -r requirements-storage.txt -r requirements-migrations.in
& $python check.py
& $python test_release.py
& $python test_catalog.py
& $python test_storage.py
& $python test_tutoring.py
& $python test_gateway.py
& $python test_solutions.py
& $python test_objects.py
& $python check_ui.py
& $python test_student_ui.py
& $python test_student_stream.py
& $python test_catalog_ui.py
& $python optimize.py examples.json --evaluate
```

PostgreSQL 隔离测试见[部署说明](infra/README.md)。整套 Compose 冒烟测试要求全新项目与空闲端口。脚本会在独立实例内创建测试账号和考点，先核对空库可解题，再验证发布、索引和缓存更新。命令结束后停止该测试项目，保留其卷。

```powershell
$project = "starplus_verify_" + (Get-Date -Format "yyyyMMddHHmmss")
$previousPort = $env:STARPLUS_PORT
try {
    $env:STARPLUS_PORT = "8081"
    docker compose -p $project up --build -d --wait --wait-timeout 150
    if ($LASTEXITCODE) { throw "隔离项目启动失败" }
    & $python infra/smoke.py --project $project --port 8081
    if ($LASTEXITCODE) { throw "冒烟测试失败" }
} finally {
    docker compose -p $project stop
    $env:STARPLUS_PORT = $previousPort
}
```

## 使用范围

- 学生拍照后直接查看四部分解答，不提交答案。原图匹配使用文件指纹，视觉识别使用后台配置的模型，不使用 Windows OCR。
- 未配置第三方模型时，可使用已发布解析或受支持的本地数学计算。SymPy 支持的精确验算范围见第 10 项。证明题及开放题仍需核对推理和依据。
- 接口测试使用本机响应或模拟模型，未评测真实服务商的识别率、延迟和费用。外部对象存储未接入真实桶。微信小程序提供 web-view 项目，尚未配置实际 AppID、备案业务域名或进行真机发布。
