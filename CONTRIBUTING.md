# 参与星奕辅导 · Contributing

此仓库处于私有评审阶段。仅向受邀成员开放。公开授权和贡献条款待权利人确认。参与评审不表示已有对外分发授权。

## 选择正确的目录

| 要做的事 | 入口 | 复核重点 |
|---|---|---|
| 使用、功能说明 | [用户指南](site/guide/index.md) | 写出从哪个页面进入，哪些平台可用 |
| 技术实现、构建 | [开发指南](site/development/index.md)、[架构](site/architecture/index.md) | 追溯到真实路径、函数、接口和分支条件 |
| Windows 运行基准 | [windows](windows/README.md) | 区分本机启动器和家庭版覆盖文件 |
| 手机独立端 | [android](android/README.md) | 区分独立 APK、H5 和配对传图 |
| 旧实现 | [legacy-mvp](legacy-mvp/README.md) | 仅用于追溯，不合并到正式目录 |
| 发布准备 | [安全说明](SECURITY.md)、[发布检查](site/release/index.md) | 不上传任何家庭资料或构建产物 |

## 在本机复现文档

在独立克隆的仓库根目录使用带 npm 的 Node.js 和 Python 3，确保 `python` 指向正确解释器。先读根目录 `package.json` 的脚本与锁文件。有权限的开发者可运行以下命令。

```powershell
npm ci
npm run docs:dev
```

停止开发服务器后验证发布预览。浏览器测试按项目测试脚本选择可用的 Chromium 环境。

```powershell
npm run docs:build
npm run docs:test
python scripts/release-audit.py --self-test
git diff --cached --check
python scripts/release-audit.py
```

扫描读取 Git 暂存快照。先用 `git status --short` 查看未跟踪内容，只暂存逐一审过的路径。提交前用 `git diff --cached --stat` 确认范围。未暂存的草稿不在扫描范围内。公共发布检查的退出码另见 [发布检查](site/release/index.md)。

## 从问题到合并

1. 使用问题模板描述平台、版本、可复现的合成输入及预期结果。涉及凭据、学生信息时按 [安全说明](SECURITY.md) 私下处理。
2. 从已同步的 main 建独立短分支，如 `docs/windows-onboarding`。一个 PR 聚焦一个问题。文档工作不要顺带更新业务逻辑、数据库或依赖。
3. 为功能说明注明源码路径、适用平台、降级分支及验证方式。演示使用 [合成题](site/release/demo.json)，截图不含真实学习记录。
4. 配图、字体、音频、外部实现分别列来源、版本和随附授权。新增依赖需同步锁文件及 [第三方清单](THIRD_PARTY_NOTICES.md)。
5. 在 PR 中附检查结果、未执行项目、回退方式及风险。维护者检查差异、隐私和构建结果后再合并。CI 通过不代表允许公开发布。

## English quick start

Invited reviewers only. Start from a clean branch, reproduce using synthetic inputs, stage audited paths individually and follow the checks above. Identify the platform and exact source path. Keep documentation changes separate from runtime changes. Use [private reporting](SECURITY.md) for sensitive issues. Do not attach family installers, screenshots containing student records, private databases, keys or local configuration.

## 自动检查配置

[GitHub Actions 模板](scripts/docs.yml.example) 只授予仓库读取权限，不执行发布或安装包构建。当前未启用。获得工作流管理授权后，由维护者将模板移至 `.github/workflows/docs.yml` 并在私有分支验证。日常本地检查使用 `npm run docs:build` 和 `npm run docs:test`，另执行上方列出的安全检查。
