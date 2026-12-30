# 星奕辅导（StarPlus V1.0-Dev Build）生产部署与环境变量指南

本文档面向需要在 **Linux 服务器 / Docker 容器环境** 长期稳定部署星奕辅导的运维与开发者，同时提供全量 `STARPLUS_*` 环境变量参考表。

---

## 一、Linux 服务器 Docker Compose 生产部署

### 1. 准备高熵密钥（非 Windows 环境必须）

生产环境（`STARPLUS_ENV=production`）启动时会执行严格安全校验（`apps/api/app/core/security.py`）：
- `STARPLUS_SECRET_KEY` 长度 **≥ 32 位**（用于 Fernet 加密数据库中的模型 API Key 与签发令牌）；
- `STARPLUS_ADMIN_TOKEN` 长度 **≥ 16 位**（用于保护 `/admin` 管理后台）；
- `POSTGRES_PASSWORD` 必须修改为强密码，切勿沿用开发环境默认值。

生成随机高熵密钥示例：

```bash
python3 -c "import secrets; print('STARPLUS_SECRET_KEY=' + secrets.token_urlsafe(48))"
python3 -c "import secrets; print('STARPLUS_ADMIN_TOKEN=' + secrets.token_urlsafe(24))"
python3 -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_urlsafe(24))"
```

### 2. 配置 `.env` 并启动容器栈

```bash
cp .env.example .env
# 编辑 .env，填入上方生成的密钥、强密码与实际域名 CORS
nano .env

# 构建并后台启动（Nginx:8080 + FastAPI + PG16/pgvector + Redis 7）
docker compose up -d --build
```

核验服务健康状态：

```bash
curl -fsS http://127.0.0.1:8080/healthz
```

### 3. Nginx HTTPS 反代与 SSE 零缓冲要点

若在宿主机的前置 Nginx / Caddy 上配置 HTTPS 域名反代到 `127.0.0.1:8080`，**必须对 SSE 流式路径关闭缓冲**，否则解题页面会出现“卡住几十秒后一次性吐出全部内容”：

```nginx
location /api/v2/ {
    proxy_pass http://127.0.0.1:8080;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header Connection "";

    # SSE 流式逐字推送必备配置
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 300s;
    chunked_transfer_encoding on;
}
```

---

## 二、数据库备份与恢复（PostgreSQL 16）

### 1. 定期备份（推荐加入 cron）

```bash
# 容器名在 compose.yaml 下默认为 starplus-postgres（compose.windows.yaml 下为 starplus-win-postgres）
docker exec starplus-postgres pg_dump -U starplus -d starplus -Fc --no-owner --no-privileges \
  > "starplus_backup_$(date +%Y%m%d_%H%M%S).dump"
```

### 2. 从备份或公开种子库恢复

```bash
docker cp starplus-public-seed-v1.0.0.dump starplus-postgres:/tmp/seed.dump
docker exec starplus-postgres pg_restore -U starplus -d starplus \
  --clean --if-exists --no-owner --no-privileges /tmp/seed.dump
docker exec starplus-postgres rm -f /tmp/seed.dump
```

> ⚠️ 注意：如果在 Windows 换机或 Linux 换密钥后恢复包含旧 `model_configs` 的备份，请同步保留原 `STARPLUS_SECRET_KEY`，或在恢复后进入 `/admin` 重新录入模型 API Key。

---

## 三、全量环境变量参考表（`apps/api/app/core/config.py`）

所有环境变量均以 `STARPLUS_` 为前缀，不区分大小写（另支持 `STARPLUS_ENV_FILE` 指定外部 `.env` 绝对路径，供桌面安装版使用）。

### 1. 基础服务与运行模式

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `STARPLUS_ENV` | `development` | 运行环境：`development` / `staging` / `production` / `test` |
| `STARPLUS_APP_NAME` | `StarPlus V1.0-Dev Build` | 应用展示名称（用于 OpenAPI 文档与日志标识） |
| `STARPLUS_APP_VERSION` | `1.0.0` | 应用语义化版本号 |
| `STARPLUS_PROTOCOL_VERSION` | `v2` | 前端与服务端 SSE 协议版本号 |
| `STARPLUS_HOST` | `127.0.0.1` | 监听地址（需局域网访问时设为 `0.0.0.0`） |
| `STARPLUS_PORT` | `18765` | API 与 Web 服务监听端口 |
| `STARPLUS_LOG_LEVEL` | `INFO` | 日志级别：`DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `STARPLUS_MOCK_MODE` | `false` | 是否启用离线 Mock 解题模式（生产环境必须 `false`） |

### 2. 数据库与缓存底座

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `STARPLUS_DATABASE_URL` | `postgresql+asyncpg://...` | SQLAlchemy 异步数据库连接串 |
| `STARPLUS_DATABASE_SYNC_URL` | `postgresql+psycopg://...` | Alembic 迁移与同步脚本连接串 |
| `STARPLUS_REQUIRE_POSTGRES` | `false` | 设为 `true` 时强制要求 PostgreSQL（禁止回退 SQLite） |
| `STARPLUS_DB_ECHO` | `false` | 是否打印 SQLAlchemy 原始 SQL 调试日志（仅本地排障开启） |
| `STARPLUS_DB_POOL_SIZE` | `10` | 异步连接池常驻连接数 |
| `STARPLUS_DB_MAX_OVERFLOW` | `20` | 连接池峰值额外允许连接数 |
| `STARPLUS_REDIS_URL` | `redis://127.0.0.1:56386/0` | Redis 连接地址；为空或 `memory://` 时走内存回落 |
| `STARPLUS_REDIS_FALLBACK_MEMORY` | `true` | Redis 不可用时是否允许自动降级为进程内内存缓冲 |
| `STARPLUS_REDIS_RECONNECT_COOLDOWN_SEC` | `15.0` | Redis 降级后尝试重连的冷却间隔（秒） |

### 3. 超时预算、并发削峰与沙箱限制

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `STARPLUS_PERCEPTION_TIMEOUT_SEC` | `35.0` | 视觉识题单次超时（秒） |
| `STARPLUS_RETRIEVAL_TIMEOUT_SEC` | `1.5` | 并发考点/母题检索超时（秒，超时不阻断精讲） |
| `STARPLUS_SOLVE_TIMEOUT_SEC` | `35.0` | 推理模型单次求解超时（秒；长推理模型建议设 `120`～`150`） |
| `STARPLUS_TOTAL_BUDGET_SEC` | `45.0` | 整题默认总预算（秒） |
| `STARPLUS_SSE_HEARTBEAT_SEC` | `10.0` | SSE 保活心跳间隔（秒） |
| `STARPLUS_RECONNECT_GRACE_SEC` | `10.0` | 前端断线后后台保留任务续传的宽限时间（秒） |
| `STARPLUS_VISION_MAX_CONCURRENCY` | `5` | 视觉模型最大并发闸门（防上游 429 限流） |
| `STARPLUS_SOLVE_MAX_CONCURRENCY` | `5` | 推理模型最大并发闸门 |
| `STARPLUS_EMBEDDING_MAX_CONCURRENCY` | `8` | 向量化最大并发闸门 |
| `STARPLUS_VISION_CACHE_TTL_SEC` | `3600` | 同图识图缓存 TTL（秒） |
| `STARPLUS_SANDBOX_MAX_CONCURRENCY` | `4` | SymPy 验算沙箱最大并发数 |
| `STARPLUS_SANDBOX_MEMORY_LIMIT_MB` | `512` | SymPy 验算沙箱内存上限（MB） |

### 4. 媒体存储、检索与安全鉴权

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `STARPLUS_MEDIA_ROOT` | `./data/media` | 私有题图与裁图存储目录 |
| `STARPLUS_MEDIA_TTL_HOURS` | `0` | 原图保留小时数；`<= 0` 表示永不过期，正数表示到期由后台协程清理 |
| `STARPLUS_MAX_UPLOAD_BYTES` | `10485760` | 单张题图上传体积上限（10 MiB） |
| `STARPLUS_MAX_IMAGE_PIXELS` | `16000000` | 单图最大像素数（16MP，防解压炸弹） |
| `STARPLUS_EMBEDDING_DIM` | `768` | pgvector 语义向量维度 |
| `STARPLUS_TAGGER_CONFIDENCE_THRESHOLD` | `0.75` | 考点自动打标最低置信度阈值 |
| `STARPLUS_DEFAULT_TUTORING_MODE` | `direct` | 默认辅导模式：`direct`（直接精讲）/ `socratic`（苏格拉底启发式） |
| `STARPLUS_EXPORT_ENABLED` | `true` | 是否允许学生端导出 2x 高清长图 |
| `STARPLUS_AI_WATERMARK_ENABLED` | `true` | 导出长图是否附带 AI 辅助生成声明水印 |
| `STARPLUS_SECRET_KEY` | `""` | 非 Windows / 生产环境必填（≥32 位高熵密钥） |
| `STARPLUS_ADMIN_TOKEN` | `""` | 管理后台登录口令（生产环境必填 ≥16 位） |
| `STARPLUS_USER_TOKEN_TTL_SEC` | `604800` | 学生/访客令牌默认有效期（秒，默认 7 天） |
| `STARPLUS_ALLOW_PRIVATE_MODEL_BASE_URL` | `None` | 是否允许模型 `base_url` 指向私网/本机（如 Ollama）；生产默认禁止以防 SSRF |
| `STARPLUS_CORS_ORIGINS` | `http://127.0.0.1:18765,...` | 逗号分隔的允许跨域来源列表 |

---

## 四、Windows 零 Docker 离线安装包自行编译指南

如需从源码自行编译适用于无 Docker / 无 Python 环境家庭电脑的 Windows 离线安装包：

### 1. 前置准备
- 安装 **Inno Setup 6**（如 `winget install --id JRSoftware.InnoSetup`）；
- 准备 `packaging/cache/` 中的离线运行包（便携 Python 3.13 Embeddable、便携 PostgreSQL 16 + pgvector、`vc_redist.x64.exe`）。

### 2. 导出脱敏种子库

```powershell
# 默认导出【纯净公开种子】（不含个人错题、原图、做题记录与 API Key，适合对外分发）
powershell -ExecutionPolicy Bypass -File .\packaging\scripts\export_seed.ps1

# 如仅用于自家电脑备份（保留本机错题与原图，仅清空 API Key 密文），显式追加 -IncludePrivate
powershell -ExecutionPolicy Bypass -File .\packaging\scripts\export_seed.ps1 -IncludePrivate
```

### 3. 一键组装与编译安装包

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\scripts\build_installer.ps1
```

编译成功后将在 `dist\StarPlus-V1.0-Dev-Build-Installer-x64.exe` 生成单文件离线安装包。若已提前导出好种子库，可追加 `-SkipSeedExport` 跳过导出步骤直接编译。
