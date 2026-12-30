# 星奕辅导（StarPlus V1.0-Dev Build）常见问题与排障手册（FAQ）

本文档汇总家庭局域网部署、手机拍照适配、管理后台运维与本地开发中最常遇到的问题及解决方案。

---

## 一、安装与启动

### 1. 双击桌面「星奕辅导」后窗口一直转圈或打不开？
- **原因 A（首次初始化中）**：首次启动需初始化便携 PostgreSQL 16 数据库并导入 14,000+ 道种子题库，通常耗时 **15–30 秒**，请稍候片刻。
- **原因 B（端口 `18765` 被占用）**：若本机同时运行了 Docker 开发版或其他占用 `18765` 端口的进程，会导致托盘启动失败。请先运行 `stop_starplus.ps1 -All` 停止开发服务，再启动桌面安装版。
- **原因 C（WebView / 系统浏览器兼容）**：可直接在 Chrome / Edge 地址栏访问 `http://127.0.0.1:18765/` 验证后端是否已就绪；若日志排查需要，可右键系统托盘图标 → 打开日志目录 `%LOCALAPPDATA%\StarPlus\logs\`。

### 2. 开发模式在命令行启动 `start_starplus.ps1` 后，关闭窗口服务也停了？
- 开发脚本会前台或绑定当前终端拉起 `uvicorn`。如需后台常驻，请保持启动窗口开启，或直接安装零 Docker 的 Windows 桌面版（自带系统托盘常驻）。

### 3. 安装包默认数据存在哪里？卸载重装会丢错题吗？
- 数据默认保存在 `%LOCALAPPDATA%\StarPlus`（包含 `pgdata\` 数据库、`media\` 错题原图、`logs\` 日志与管理员口令文件）。
- 卸载或覆盖升级时会弹出提示，选择**「否（保留数据）」**即可无损保留所有错题本、原图与配置。

---

## 二、手机与平板局域网使用

### 1. 手机浏览器打不开 `http://192.168.x.x:18765/`？
请按以下 4 步逐项排查：
1. **确认同一 Wi-Fi**：手机与电脑必须连接同一个路由器局域网（非访客隔离网络）。
2. **确认地址格式**：IP 与端口之间必须是**英文冒号 `:`**（如 `http://192.168.1.100:18765/`），且务必在浏览器**地址栏**输入，不要输入到搜索引擎框中。
3. **确认放行监听与防火墙**：
   - Windows 安装版：安装时勾选「允许局域网设备访问」，或手动放行入站 TCP `18765` 端口，并确保 `install_prefs.json` 中 `"allow_lan": true`；
   - 开发模式：启动时将 `STARPLUS_HOST` 设为 `0.0.0.0`。
4. **路由器绑定固定 IP**：建议在路由器管理后台给电脑 MAC 地址绑定固定局域网 IP，防止重启后地址变动。

### 2. 手机点击「拍照解题」只弹出相册，没有直接调起摄像头？
- 浏览器出于隐私安全限制，在局域网非 HTTPS（`http://192.168.x.x`）环境下可能会限制网页直接调用摄像头或仅显示文件选择器：
  - **推荐方案（安卓 Chrome）**：打开 `chrome://flags/#unsafely-treat-insecure-origin-as-secure`，将 `http://192.168.x.x:18765` 加入白名单并重启 Chrome，同时在手机系统设置中授予 Chrome 相机权限；
  - **通用方案**：系统文件选择器中点击「相机 / 拍摄照片」即可直接拍照上传；拍照后页面内置了手机端专属的**四角大把手裁剪 + 一键旋转 90°**工具，方便框选单题。

---

## 三、大模型配置与解题异常

### 1. 换机或恢复种子库后，后台提示 API Key 解密失败？
- Windows 默认使用当前用户作用域的 **DPAPI** 加密存储 `model_configs.api_key_encrypted`，换机或换系统账号后旧密文无法解密（公开种子库已主动清空该字段）。
- **解决**：进入 `http://127.0.0.1:18765/admin` → **「1. 模型与密钥管理」**，重新填入对应模型的 API Key 并保存即可。

### 2. 解题中途超时或报错？
- 长推理模型（如 DeepSeek-R1、o1/o3 系列、强推理多模态模型）首字或总耗时较长，请检查：
  - `.env` 中的 `STARPLUS_PERCEPTION_TIMEOUT_SEC` 建议设为 `35.0`；
  - `STARPLUS_SOLVE_TIMEOUT_SEC` 建议设为 `120.0`～`150.0`；
  - 若使用 Nginx 反向代理，务必保持 `proxy_buffering off;` 与 `proxy_read_timeout 300s;`（参见 [DEPLOYMENT.md](DEPLOYMENT.md)）。

### 3. Linux Docker 容器启动时报错退出：`生产环境启动被拒绝：必须配置至少 32 位的高熵 STARPLUS_SECRET_KEY`？
- 这是安全启动门禁（[security.py](../apps/api/app/core/security.py)）的预期保护：Linux 非 Windows 环境无 DPAPI，生产模式必须显式配置强随机 `STARPLUS_SECRET_KEY`（≥32 位）和 `STARPLUS_ADMIN_TOKEN`（≥16 位）。
- 请按 [DEPLOYMENT.md](DEPLOYMENT.md) 第一节使用 `python3 -c "import secrets; ..."` 生成随机密钥写入 `.env` 后再执行 `docker compose up -d`。

---

## 四、管理后台指标说明

### 1. 管理后台 `/healthz` 显示 `degraded`，且 `index_outbox 待同步积压` 有很多条，正常吗？
- **完全正常**，不影响拍照解题、3D 星云、3D 星河、公共题库与刷题舱的全部核心功能。
- **原因**：`index_outbox` 是 pgvector 语义向量同步发件箱。批量导入上万道公开题库后，如果尚未配置 `embedding` 向量模型，或后台温和协程（每 60 秒消费 10 条，防打满上游限流）正在逐步消化，就会显示待同步积压，此时 `/healthz` 提示 `degraded` 仅表示向量尚未 100% 追平，系统会自动使用**关键词 + 考点映射**兜底检索。
- 如已配置 `embedding` 模型并希望快速追平，可手动运行向量同步脚本：
  ```powershell
  $env:PYTHONPATH = "$PWD\apps\api"
  .\apps\api\.venv\Scripts\python.exe scripts\sync_exam_points.py
  .\apps\api\.venv\Scripts\python.exe scripts\reconcile_vectors.py
  ```

### 2. 如何导出纯净的公开种子库（不含个人错题与原图）？
- 直接运行 [export_seed.ps1](../packaging/scripts/export_seed.ps1) 默认即为**纯净公开模式**，会自动清零 `user_mistakes`、`media_assets`、`solve_runs`、`index_outbox` 及 API Key 密文，且不拷贝 `apps/api/data/media/`。
- 如需为自家电脑做含错题本与原图的私有备份，可显式附加 `-IncludePrivate` 参数（严禁将私有备份上传到公共仓库）。
