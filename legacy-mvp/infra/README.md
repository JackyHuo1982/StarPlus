# StarPlus 数据与部署操作

以下命令在 `mvp` 目录运行。两种运行方式均使用 PostgreSQL 16、pgvector、Haystack 和 Redis，正式服务没有 SQLite 回退。两套环境的数据库、账号、媒体和模型配置相互独立。首次启动会初始化表结构、默认提示词和任务设置。题目、考点和知识图谱从空库开始，重启不会加载样例。

## Windows 本机 8765

安装 Python 3.13，启动本机 Docker Desktop 的 Linux 容器引擎。首次运行 `.\install.cmd`，其后使用 `.\start.cmd`。无需单独启动完整容器服务。

- [windows_runtime.py](../windows_runtime.py) 使用 [compose.windows.yaml](../compose.windows.yaml) 启动 `starplus10-windows` 项目。PostgreSQL 通过本机 55435 端口连接，Redis 使用本机 56385 端口。FastAPI 和 Haystack 运行在 Windows 的 Python 虚拟环境中。
- 打开[健康检查](http://127.0.0.1:8765/healthz)，核对 `status=ok`、`mode=desktop`、`database=postgres`。另在[管理后台](http://127.0.0.1:8765/admin)核对模型绑定及索引状态。密钥由管理员录入，使用当前 Windows 账号的 DPAPI 加密，无需提供模型密钥环境变量。
- 首次初始化后，`data/windows-pg/ready.json` 记录就绪状态。已迁移实例缺少原数据库或连接文件时，应检查原数据卷与备份。若发现未迁移的旧 `data/starplus.db`，启动会停止。此时须在停写、备份后使用 [迁移工具](migrate_desktop.py) 迁往全新本地目标库并核对数据、重建索引。不要删除就绪记录来绕过检查。
- `.\stop.cmd` 只关闭 Windows 应用。需要同时停止本项目数据库和缓存时，等应用退出后执行 `docker compose -p starplus10-windows -f compose.windows.yaml stop`。保留持久卷。

备份 Windows 实例时，先停止应用写入，使用 PostgreSQL 的 `pg_dump` 备份 `starplus` 数据库，并一同备份整个 `mvp/data` 目录，包含管理码、本地媒体和 `windows-pg` 连接文件。单独复制目录无法还原数据库。恢复时应保留原 Windows 用户的 DPAPI 解密能力，核对角色绑定、Prompt、账号与媒体后再使用。下文的 `ops.py` 针对完整容器部署。

## 独立完整容器部署 8080

启动 Docker Desktop 的 Linux 容器引擎后执行

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose exec api cat /var/lib/starplus/admin.key
```

打开 [学生端](http://127.0.0.1:8080/) 与 [管理端](http://127.0.0.1:8080/admin)。妥善保管上一步输出的管理码。可用 `$env:STARPLUS_PORT="8081"` 在启动前更改本机端口。应用健康检查地址为 `/healthz`。排查启动问题可执行 `docker compose logs --tail 100 api postgres nginx`。停止用 `docker compose stop`。请保留数据卷，包括两个数据库密码卷。

- 仅 Nginx 在本机回环地址开放端口，代理 SSE 时关闭缓冲。两个 API Worker 开启登录要求，依赖 PostgreSQL 16、pgvector 和 Redis 7。Redis 限流计数允许淘汰。直接在公网开放该配置会缺少 TLS 和可信代理边界。
- 数据库管理员与应用角色的随机密码分别生成并持久化到独立卷。应用账号拥有 `public` 建表权限。后台录入的模型密钥使用 Fernet 加密，密钥文件为应用卷中的 `vault.key`。不要把模型密钥写入环境变量、镜像或源文件。
- 另接已有 PostgreSQL 时，先为专用空库启用 `vector`、`pgcrypto`，授予应用账号 `public` 下建表权限，设置 `STARPLUS_DATABASE_URL` 和可选的 `STARPLUS_DATABASE_PASSWORD_FILE`。在桌面基础依赖之外运行 `python -m pip install -r requirements-storage.txt -r requirements-migrations.in`。所有 Worker 要共享同一个独立的 `STARPLUS_DATA` 目录。首次启动会执行 Alembic 升级，版本记录表为 `starplus_alembic_version`，部署更新前备份数据卷和数据库。
- 默认媒体存于应用卷。使用自有 S3 兼容存储可设置 `STARPLUS_S3_BUCKET`、`STARPLUS_S3_ENDPOINT`、`AWS_DEFAULT_REGION` 和受限的存储凭据。备份工具不包含远端桶内容。

## 检索

Windows 服务启动后，可在管理后台操作索引，或用 `.\.venv\Scripts\python.exe retrieval.py health` 查看状态。完整容器部署使用下列命令。

```powershell
docker compose exec api python retrieval.py health
docker compose exec api python retrieval.py sync
docker compose exec api python retrieval.py rebuild
```

服务启动、发布和向量任务配置变更会触发后台同步。增量任务比对已发布版本、同步清单和实际向量表，只重写发生变化或缺失的记录，并移除已失效的题目。全量重建重新计算全部公开记录。检查 `pending`、`changed`、`removed` 和 `error`，失败时修复配置后重试。重建期间仍可能命中旧索引，返回内容以当前已发布业务记录为准。索引不保存答案和解析文本。

Haystack 3 并行查询两个 pgvector HNSW 索引，题目沿用业务 UUID，考点从稳定编码派生 UUID。未绑定向量模型时采用 768 维字符特征，索引来源为 `haystack-pgvector-ngram`。需要语义检索时，在管理后台为向量任务绑定兼容 `/embeddings`、支持 `dimensions=768` 和批量输入的模型，完成同步后来源为 `haystack-pgvector-embedding`。绑定后，公开题干和公开考点说明将发送到所选服务建立索引，重建会再次发送并可能产生费用。学生选择本地解题且索引需要外部模型、索引不可用或当前模型不匹配时，可在 PostgreSQL 已发布内容中按文本匹配。空库同步完成时，题目数、考点数和待同步数均可为 0。

## 完整容器部署的备份与恢复

备份前进入维护窗口并关闭所有写入进程。以下命令针对默认 Compose 项目。备份目录必须新建，放在受限、加密的位置，包含数据库、管理码、媒体和解密材料。请勿上传至代码仓库。

```powershell
docker compose stop nginx api
python infra/ops.py backup D:\StarPlusBackups\snapshot-01
docker compose up -d api nginx
```

仅从可信备份恢复。工具校验文件摘要并要求目标 Compose 项目为空。默认项目、已有容器或已有项目卷会触发拒绝。恢复在独立项目中创建新数据库角色与密码，复用备份中的管理码和应用密钥。Redis 限流缓存不恢复。若使用外部对象存储，请单独恢复和核对对象与权限。

```powershell
python infra/ops.py restore D:\StarPlusBackups\snapshot-01 --project starplus_restore01
$env:STARPLUS_PORT="8081"
docker compose -p starplus_restore01 up -d
docker compose -p starplus_restore01 exec api python retrieval.py health
```

切换前核对题库数量、考点、历史记录、文件和模型连接。

## 隔离验证

```powershell
.\.venv\Scripts\python.exe test_storage.py
.\.venv\Scripts\python.exe infra/test_postgres.py --bin "C:\路径\PostgreSQL\16\bin"
.\.venv\Scripts\python.exe infra/test_postgres.py --bin "C:\路径\PostgreSQL\16\bin" test_release.py
```

仅在未指定正式数据库连接的独立终端运行测试。部分脚本显式启用临时 SQLite 测试库。PG 测试要求本机有带 pgvector 的完整二进制目录，使用随机本地端口和临时数据目录，不注册系统服务。默认测试覆盖非超级用户写入、发布保护、模型密钥、检索命中、授权、异常处理以及备份到新库的恢复。外部向量响应在测试中使用替身。
