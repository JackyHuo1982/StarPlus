# 贡献指南（Contributing Guide）

感谢你关注 **星奕辅导（StarPlus V1.0-Dev Build）**！欢迎通过 Issue、Pull Request 共同完善本项目。

---

## 1. 本地开发环境搭建

前置要求：Python `3.13`（或 `>= 3.12`）、Node.js `20+`、Docker Desktop（用于拉起 PG16 + pgvector 与 Redis 7）。

```powershell
# 1. 克隆仓库
git clone https://github.com/JackyHuo1982/StarPlus-V1.0-Dev-Build.git
cd StarPlus-V1.0-Dev-Build

# 2. 创建虚拟环境并安装后端与测试依赖
.\scripts\install.cmd
# 或手动安装：
# python -m venv apps/api/.venv
# apps/api/.venv/Scripts/pip install -e "apps/api[dev]"

# 3. 启动本地开发服务（PG16:55436 + Redis7:56386 + FastAPI:18765）
.\start_starplus.ps1 -OpenBrowser
```

---

## 2. 提交前自检（必须通过）

在提交 Pull Request 前，请确保本地通过以下两项校验（与 `.github/workflows/ci.yml` 保持一致）：

```powershell
# 1. 后端全量自动化测试（应全部通过）
$env:PYTHONPATH = "$PWD\apps\api"
$env:STARPLUS_ENV = "test"
$env:STARPLUS_MOCK_MODE = "true"
.\apps\api\.venv\Scripts\python.exe -m pytest tests -q --tb=short

# 2. 前端原生 ESM 脚本语法检查
Get-ChildItem apps/web/js/*.js | ForEach-Object { node --check $_.FullName }
```

---

## 3. 代码与提交规范

- **最小改动原则**：每个 PR 尽量聚焦一个明确目标（修一个 Bug 或做一个独立功能），避免顺手格式化无关代码。
- **前端约定**：学生端与管理后台采用原生 HTML/CSS/ESM（零重型构建工具），注意区分桌面端与手机竖屏（`@media (max-width: 768px)`）布局，更新静态文件后请同步递增 `index.html` / `admin.html` 中的 `?v=` 版本参数。
- **数据库迁移**：任何表结构变更必须通过 `apps/api/migrations/versions/` 新增 Alembic 迁移脚本，并同时兼容 PostgreSQL 16 与 SQLite 单测（SQLite 变更约束请使用 `op.batch_alter_table`）。
- **提交信息风格**：推荐使用 Conventional Commits，例如：
  - `feat(solve): 支持多解法对比切换`
  - `fix(mobile): 修复触屏裁剪旋转后的选框边界`
  - `docs(readme): 补充 Docker 部署说明`

---

## 4. 开源协议与数据合规

- **源代码**：向本项目提交的代码将遵循 **[Apache License 2.0](LICENSE)** 协议开源。
- **安全红线**：严禁提交任何真实 API Key、密码、`.env`、`admin_code.local.txt` 或包含个人隐私的题图/数据库文件。
- **教育数据**：请勿向仓库直接提交受版权或商业限制的教材 PDF、付费题库；如涉及开源教育数据导入脚本，必须清晰标注上游出处与原始许可协议（如 `CC BY-NC-SA 4.0`）。
