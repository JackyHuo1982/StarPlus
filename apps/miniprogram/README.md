# StarPlus 1.0 微信小程序 `<web-view>` 壳工程

本目录为 StarPlus 1.0 微信小程序最小壳工程，直接复用 `apps/web/` 提供的 H5 学生端核心渲染页与 POST SSE 协议（参见架构方案第 11.1 节）。

## 目录结构

- `app.json`：小程序页面路由与导航栏配置
- `app.js`：全局配置（`webBaseUrl`、身份参数透传）
- `pages/index/index.wxml`：全屏 `<web-view>` 挂载容器
- `pages/index/index.js`：URL 拼接、消息接收（`bindmessage`）与分享转发配置

## 本地联调说明

1. 启动 StarPlus 1.0 后端服务（默认监听 `http://127.0.0.1:18765`）。
2. 使用微信开发者工具导入 `apps/miniprogram` 目录。
3. 在开发者工具「详情 → 本地设置」中勾选 **不校验合法域名、web-view（业务域名）、TLS 版本以及 HTTPS 证书**。
4. 生产发布前，请在微信公众平台配置 HTTPS 业务域名，并将 `app.js` 中的 `webBaseUrl` 替换为正式域名。
