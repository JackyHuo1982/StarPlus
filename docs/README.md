# 星奕解题 · StarPlus 1.0

Windows 已安装环境双击 [一键启动星奕解题.cmd](一键启动星奕解题.cmd) 即可打开学生端。服务已运行时复用现有进程，否则自动启动本机 Docker Desktop、数据库和应用。启动失败时查看 `mvp/data/startup.log`。如需关闭应用，双击 [停止服务](mvp/stop.cmd)。

[学生端](http://127.0.0.1:8765/) · [管理后台](http://127.0.0.1:8765/admin) · [Windows 启动](mvp/start.cmd) · [使用说明](mvp/README.md) · [新架构验收记录](output/StarPlus%201.0%20新架构开发与验收记录.md) · [35 张原图复核](output/StarPlus%201.0%20原图验收明细.md)

项目代码在 `mvp` 目录。Windows 需要 Python 3.13 与运行 Linux 容器的本机 Docker Desktop。首次运行 [安装脚本](mvp/install.cmd)，随后运行 [启动脚本](mvp/start.cmd)。Windows 上的应用监听 `127.0.0.1:8765`，必须使用 PostgreSQL 16、pgvector、Haystack 和 Redis，无 SQLite 回退。可用[健康检查](http://127.0.0.1:8765/healthz)确认 `database` 为 `postgres`。

管理码保存在 `mvp/data/admin.key`。模型及密钥在后台配置。正式运行不会导入示例考点、知识图谱或题目。题库为空时仍可拍照解题。

[部署说明](mvp/infra/README.md)区分 Windows 本机 8765 服务与另行部署的完整容器服务。后者默认监听 8080，使用独立的数据库、账号、媒体和模型配置。
