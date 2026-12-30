# 版本与核对历史 · Changelog

本记录区分源码快照、安装包标识和文档工作。没有根据文件时间推断已正式发布的版本。

## v1.1.0-catalog.4 · HomeEdition

- 保留应用版本 1.1.0，Android 内部码 13。新增 Windows 上一版增量更新及回退、教学库证据与图谱可达检查、双端草稿安装验收和软件物料清单。
- [24 项核对表](site/release/catalog-4.md) · [数据报告](site/architecture/data-quality.md) · [已知限制](KNOWN_ISSUES.md)

## v1.1.0-catalog.3 · Apache-2.0

- 项目自有代码、构建脚本和自有开发文档切换到 Apache-2.0。Windows 和 Android 交付许可原文，Android 试用版内部版本码 12。教学资料许可保持不变。

## v1.1.0-catalog.2 · HomeEdition

- 两端显示 1.1.0。Android HomeEdition 内部版本码 11。主仓库保持私有，家庭快照仅在本地加密保管。
- 新增 52 道原创题和 1,047 条有章节证据的 RELATED 关系。全新教学库包含 14,272 道题、3,767 个考点、12,100 个知识点、15,645 条知识关系和 18,039 条向量。
- Android 调整字体打包和试用库升级，统一 HTTPS 地址前缀，区分空白事件、正文及异常结束。Windows 补充教材定位导入与初始化核验。
- 更新[安装表](site/guide/install.md)、[备份手册](site/guide/backup.md)、[构建说明](site/development/build.md)和[发行检查](site/development/testing.md)。

## 历史 HomeEdition

- `v1.1.0-catalog.1` 对应提交 `e9fc692`，Android 版本码 10，教学库 14,220 题。历史示例版 Android 版本码 9，仅含 18 题。旧版和当前版的校验清单不得混用。
- `7c0d477` 更新了主仓库名称与构建文件名。旧脚本生成的 `StarPlus-V1.1-HomeEdition-*` 在 Releases 中采用 `StarPlus-V1.1.0-HomeEdition-*`。原标签未移动。校验时按标签选择对应文件与 SHA-256。

## 1.1.0 · 早期私人安装版

- Windows 与 Android 显示版本统一。Android 内部版本码从 7 升至 8，沿用原签名时支持从历史 1.1.4 覆盖升级。
- 统一 Windows 启动器，校验已有集群、种子、媒体和迁移。新增空库构建、隔离回归与安装检查。
- Android 改进数值验算与签名检查。数据工具支持隔离恢复和增量备份，旧快照保存在本地加密备份中。
- [分阶段核对清单](site/release/history-36.md)记录适用范围和仍需外部验证的项目。

## 历史文档评审

- 历史版本授权见对应标签。源码仓库保持私有。
- 将文档构建、许可核对、敏感内容扫描和公开发布阻断测试接入 GitHub Actions。
- 建立使用、开发、架构和发布文档入口。
- 提供贡献、安全、行为准则、双语反馈模板、第三方清单和只读检查脚本。
- 发行边界保持关闭。文档工作不代表桌面版、安卓业务版本升级或新安装包上线。

## 2026-12-30 · 源码快照 `d9907a5`

| 对象 | 已核对内容 | 证据 |
|---|---|---|
| Windows 家庭版（本机安装） | 146 份文件作为运行基准，包含复用运行中 PostgreSQL 端口的启动器 | [Windows 核对记录](windows/README.md) |
| Windows 家庭版安装脚本 | 1.0.12，使用独立的家庭数据导入模块 | [mobile.iss](windows/mobile.iss) |
| Android 家庭应用 | 1.1.4，versionCode 7。62 份静态资源和 DEX 与当时安装包一致 | [安卓核对记录](android/README.md) |
| 历史开发目录 | 旧版 MVP 单独归档 | [旧工程说明](legacy-mvp/README.md) |

上述记录不证明在全新设备上重建了相同二进制，也不表示存在可公开下载的家庭发行物。
