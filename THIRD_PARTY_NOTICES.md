# 第三方组件与素材核对表

用于私有代码评审。以各组件原始授权、版权和随附声明为准。项目自有部分适用 [AGPL-3.0-only](LICENSING.md)，本表不替换任何随附许可。构建依赖、网站依赖和最终再分发的资产须分开核对。

## Windows 运行基准

| 组件 | 取证位置 | 复核结论与待办 |
|---|---|---|
| QR Code Generator | `windows/bundle/app/apps/web/js/qrcode.js` 文件头 | 保留 Kazuhiko Arase 2009 MIT 标识及商标说明，打包前补齐对应完整声明 |
| jsQR | [exam_qr.LICENSE.txt](windows/bundle/app/apps/web/js/exam_qr.LICENSE.txt) | 随附 Apache 2.0 文本，核对压缩脚本来源及变更 |
| 远程渲染资源 | `windows/bundle/app/apps/web` 中 jsDelivr 地址 | KaTeX/mhchem 0.16.11、DOMPurify 3.1.7、modern-screenshot 4.6.6。核对实际下载的文件、字体和服务可用性，不能用旧版 vendor 清单替代 |
| 外部计算页面 | 同目录中 GeoGebra calculator 链接 | 复核触发条件、发送参数和第三方条款，不能宣称全过程离线 |
| Python、DB 及运行库 | [运行时清单](windows/runtime-inventory.txt) | 81 条安装记录，含 FastAPI、Haystack、SymPy 等。清单未涵盖所有原生二进制声明。Python 运行时、PostgreSQL、pgvector 扩展需按实际发行物另审 |

## Android 静态资源

脚本依赖版本以 [工具锁文件](android/tools/package-lock.json) 为证。锁中的版本不证明压缩文件未经修改。

| 随附文本 | 核对 |
|---|---|
| [jsQR](android/app/assets/jsQR.LICENSE) | Apache 2.0，工具锁定 1.4.0 |
| [KaTeX](android/app/assets/katex.LICENSE) | MIT，工具锁定 0.16.22。另核对 mhchem、20 个 WOFF2 与独立字体授权 |
| [Marked](android/app/assets/marked.LICENSE) | 工具锁定 15.0.12，保留完整文本，包括 Markdown 原作者的声明 |
| [DOMPurify](android/app/assets/purify.LICENSE) | 随附 Apache 2.0 文本，工具锁定 3.5.2 |
| [海报脚本](android/app/assets/solver-poster.LICENSE) | MIT，核对实际构建来源和修改记录 |
| [二维码生成](android/app/assets/learn_qrcode.js) | 文件头保留 Kazuhiko Arase 2009 的 MIT 标识，区别于读取二维码的 jsQR |

JDK、Android SDK、`@resvg/resvg-js` 等工具不作为应用源码授权的一部分。构建环境、签名证书、家庭 APK 和运行资料不得打入公开示例。

## 历史目录和文档工具

- [旧版 vendor 清单](legacy-mvp/web/vendor/README.md) 与 [锁文件](legacy-mvp/web/vendor/package-lock.json) 记录 KaTeX 0.19.1、DOMPurify 3.5.1、modern-screenshot 4.7.0、smiles-drawer 2.4.2。保留目录内五份 LICENSE，含 chroma.js 声明。不得据此推断正式端拥有同一实现。
- 文档工具以 [根锁文件](package-lock.json) 为准。VitePress、Vue、Mermaid 标记 MIT，Playwright 标记 Apache-2.0。构建后须核对最终分发的脚本、字体、图标、样式和嵌入内容及其传递依赖。
- 应用 LOGO、ICO、启动音 `welcome.wav` 和 `intro.mp3`、截图、试题、考点映射、提示词、第三方数据及文档图片均需逐项记录来源与可用范围。无法证明权利的内容保持私有。示例须使用独立编写的合成数据。

完整对外清单须为最终产物逐个记录文件摘要、来源、固定版本、版权说明、授权原文、修改情况和复核人。以上仅为本仓已见资料清单，不等于完成再分发许可核准。

## 教学数据 / Teaching catalog

[数据署名及许可](data/NOTICE.txt)随 HomeEdition 分发。肖杨 cn-math-taxonomy 采用 CC BY-NC 4.0。Hao Liang 等 K12-KGraph 图谱及其改编采用 CC BY-NC-SA 4.0。商业使用需另行授权。

The teaching catalog is licensed separately for noncommercial use. See [sources and terms](data/NOTICE.txt).
