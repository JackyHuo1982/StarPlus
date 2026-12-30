## 变更说明（Summary）

<!-- 请简述本次 PR 解决的问题、新增的功能或修改的模块 -->

## 关联 Issue

Closes #

## 变更类型

- [ ] Bug 修复（fix）
- [ ] 新功能（feat）
- [ ] 文档更新（docs）
- [ ] 样式 / 手机端适配（style / ui）
- [ ] 重构 / 性能优化 / 测试（refactor / perf / test）

## 自测与核验清单

提交前请逐项确认：

- [ ] 已在本地运行后端全量测试：`PYTHONPATH=apps/api pytest tests -q`（全部通过）
- [ ] 若修改了前端 JS，已执行语法校验：`node --check apps/web/js/*.js`
- [ ] 若涉及数据库表结构变更，已新增 Alembic 迁移脚本并兼容 PostgreSQL 与 SQLite 单测
- [ ] **安全与隐私核验**：未硬编码任何真实 API Key、密码、本机绝对路径或个人错题/照片数据
- [ ] 遵守项目开源协议：原创代码遵循 **Apache License 2.0**，未引入与协议冲突的第三方代码或受限数据

## 截图或验证输出（如有）

<!-- 如涉及界面改动，请附上桌面端或手机端（≤768px）对比截图 -->
