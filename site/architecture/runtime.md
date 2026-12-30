# 运行环境

## 01 · 系统总体架构

```mermaid
flowchart TB
  Desk["电脑学生窗口与家长后台"] --> Web["浏览器页面"]
  H5["已获授权的移动浏览器"] --> Web
  Phone["扫码拍照页"] --> Pair["配对会话"]
  Pair --> Desk
  Web -->|HTTP 与 SSE| API["本机 FastAPI"]
  API --> Registry["模型注册与调度"]
  API --> RAG["Haystack 召回"]
  API --> Check["本地验算"]
  RAG --> PG[("PostgreSQL 与 pgvector")]
  API --> PG
  API --> Media["本机媒体文件"]
  Registry --> Cloud["配置的上游模型服务"]
  APK["安卓独立应用"] --> Bridge["手机 Java 原生桥"]
  Bridge --> Cloud
  Bridge --> Local["手机私有文件与向量快照"]
```

- **电脑与 H5** 共用电脑进程中的服务。浏览器直接进入学生端的设备授权，与只传照片的短期配对分开处理，详见[图 12](./learning.md)。
- **安卓 APK** 能自行发起推理请求。家庭数据是打包或导入时的快照，图中没有从安卓私有记录到电脑库的自动同步链路。
- **持久化** 由业务表、向量表及媒体文件共同承担。事件缓存在 Redis 不可用时还可能使用内存，进程退出后不能依赖内存恢复全部帧。

定位：`API/main.py`、`API/api/pair.py`、`API/db/session.py`、`API/services/media_cleaner.py`、`Android/Main.java`。

## 02 · Windows 桌面运行架构

```mermaid
flowchart TD
  Link["快捷方式调用启动器"] --> Mutex{"已有启动实例？"}
  Mutex -->|是| Tray["通知托盘唤醒学生窗口"]
  Mutex -->|否| Config["选择候选端口并读取用户配置"]
  Config --> PG{"本应用数据库已运行？"}
  PG -->|是| Port["读取 postmaster.pid 的实际端口"]
  PG -->|否| Boot["初始化或启动本机 PostgreSQL"]
  Port --> Env["构造 API 进程环境"]
  Boot --> Env
  Env --> Migration["检查 Alembic 迁移"]
  Migration --> Catalog{"首次初始化 HomeEdition？"}
  Catalog -->|是| Import["事务写入或复核教学库与向量"]
  Import -->|成功| Server["启动 Uvicorn"]
  Import -->|失败| Halt["保留初始化标记并提示重试"]
  Catalog -->|否| Server
  Server --> Probe{"健康检查及 db_ok 通过？"}
  Probe -->|通过| Open["记录运行端口并启动学生窗口"]
  Probe -->|超时或进程退出| Fail["停止本次服务并报告日志"]
```

启动器以 `18765` 和 `55436` 为 API、数据库的候选端口。若本应用数据库还在运行，直接使用新选的空闲端口会连错实例。Windows 家庭版通过 `pg_ctl status` 确认数据目录，再从 `postmaster.pid` 第四行读取实际端口。启动阶段还检查 `/healthz` 的 `db_ok`，只收到 HTTP 200 不足以证明数据库可用。健康探测也不等价于模型连通性测试。

窗口和后台生命周期不同。关闭页面后服务可能仍在托盘中，安全退出由启动器负责。若首个实例尚未创建托盘，第二次点击不会启动第二套服务。

入口见 `Launcher` 的 `_start_postgres_process`、`_initialize_catalog`、`StarPlusService.start`、`stop`、`main`，以及 `API/main.py`。HomeEdition 按安装包中教学数据的大小计算初始化时限，复核时需检查题目与向量、映射和教材定位。实际览题前先查看启动日志中的导入耗时。

## 03 · Android 独立运行架构

```mermaid
flowchart TD
  Activity["Main Activity"] --> View["本地 WebView"]
  View --> JS["app.js 与 solver.js"]
  JS -->|Phone| Bridge["Main.Bridge"]
  View -->|Parent| Admin["Admin 家长操作"]
  Bridge --> Lanes["视觉、求解、向量、语音线程池"]
  Lanes --> HTTP["HttpURLConnection 访问模型"]
  Bridge --> Data["私有目录、快照及本地索引"]
  Admin --> Data
  JS --> Verify["verify.js 受限验算"]
  View --> Capture["系统相机与文件选择器"]
  Capture --> View
```

`Android/Main.java` 按角色分配线程池，使用 `Phone` 和 `Parent` 两个 JavaScript 接口。`Mobile.java` 接收相机、文件及系统分享结果，`Capture.java` 为相机提供内容入口。`Admin.java` 封装家长操作。家庭包的数据入口可读取 `family.bin`，不能用携带私人配置的包做公开演示。

`Android/assets/app.js` 的 `solve` 先启动 `getPoints`，教材依据模式才显式等待结果。`solver.js` 对本地候选评分。`Main.java` 的 `snapshotSpace` 核对维度及模型标识，向量空间不匹配时不能假定旧向量适用。此路径没有启动 PostgreSQL 或 Python 服务。`verify.js` 与电脑 SymPy 的覆盖边界见[图 11](./learning.md)。

HomeEdition 的 `CatalogUpgrade.java` 负责判断旧试用库能否迁移。`Provider.java` 统一模型 HTTPS 地址。`StreamState.java` 区分空事件和实际输出，只有正常完成并收到正文或音频才结束交付。服务拒绝、长度截断等状态单独处理。

检索分支收到向量后先返回考点候选，再完成相似题扫描。两次返回使用同一请求标识。排查等待时区分考点候选到达时间、前端重排时间、相似题完成时间和主解答首字时间。

[继续看求解和检索 →](./solve.md)
