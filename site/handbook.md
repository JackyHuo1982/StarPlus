# 在本机阅读和维护文档

本站使用 VitePress 和本地搜索，不需要业务数据库或模型密钥。项目仍为私有，页面内的源码链接需要仓库权限。

## 首次启动

在仓库根目录使用 Node.js 22.13+ 或 24、Python 3.11+ 与 Chrome 或 Edge。无系统浏览器时执行 `npx playwright install chromium`。安装依赖使用锁文件，浏览器只在渲染架构图和自动检查时使用。

```sh
npm ci --ignore-scripts
npm run docs:build
npm run docs:preview
```

完成构建后，Windows 用户也可以双击仓库根目录的「打开星奕文档.cmd」。它在随机本机端口启动只读预览，关闭终端即可停止。使用 npm 时，打开终端显示地址的 `/StarPlus-V1.1.0-HomeEdition-Installer/` 路径。只供本人阅读时保持默认回环监听。发布物在 `site/.vitepress/dist`，不要把整个仓库当作网站根目录。开发时可用 `npm run docs:dev`，结构图或源码变动后重新运行构建。

## 文件位置

- `site/.vitepress/config.mts` 定义导航、搜索和图表渲染。
- `scripts/diagrams.mjs` 以无外网请求的浏览器预渲染 16 个 Mermaid 代码块。图表必须来自可信源码。
- `scripts/map.py` 静态提取 Windows 接口、函数和 ORM 关系，生成源码地图。
- `scripts/capture.mjs` 用合成题和空接口响应抓取前端界面，不连接产品服务。预览图和演示片已随仓库提供。
- `npm run docs:test` 在构建后自动启动临时预览，测试页面、链接、架构图及导航。使用含中文字体的浏览器查看图表。

## 维护约束

现行使用手册、架构说明和开发指南均在 `site/` 维护。双端功能有差异时分别描述。不要把实际用户图、配置或题库放入公开样例。若更新 GitHub 仓库名，同时检查站点基路径和源码链接。未启用 Pages、公开发行或自动发布。
