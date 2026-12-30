# 调度与交付

## 15 · 并发、超时和重试

```mermaid
flowchart TD
  A["识图请求"] --> B["视觉信号量与感知超时"]
  B --> C["感知通过并选择检索模式"]
  C --> D["检索分支有独立时限"]
  C -->|默认并发| Start["启动求解计时"]
  D -.->|仅教材依据模式等候| Start
  Start --> Compile["编译提示词并按模态设置截止时间"]
  Compile --> Pool["角色并发闸门与上游请求"]
  Pool --> Next{"输出状态"}
  Next -->|正常| Stream["流式写入并冻结步骤"]
  Next -->|可处理的超时| Retry{"无内容、首次且预算足够？"}
  Retry -->|是| Again["同角色限时重试一次"]
  Again --> Pool
  Retry -->|否| Fail["结束并记录超时类型"]
  Next -->|其他上游错误| Alt{"尚未收到内容且还有候选？"}
  Alt -->|是| Fallback["改用下一候选角色"]
  Fallback --> Pool
  Alt -->|否| Fail
  Stream --> Finish["按需验算并收尾"]
```

- **分阶段计时**：视觉阶段的外层等待使用 `settings.perception_timeout_sec`。`API/api/solve_limits.py` 的代码默认值为文字 180 秒、图文 300 秒、连续无数据 60 秒。后台配置可改变这些值。图文预算与文字预算是二选一，不能相加当成每题保障时间。
- **总预算**：`API/api/v2_solve.py:577–587, 673–675` 先以较长预算保护编排，再按实际模态从同一求解起点计算截止时刻。超时重试不会重新获得整段预算。用户看到的总时长还可能包含上传、识别和收尾。
- **有限重试**：`API/api/v2_solve.py:811–858` 对进入分类处理的超时要求剩余秒数至少达到 `max(20, min(60, seconds × 0.2))`，且没有重试、没有修订、尚未发出正文。外层 `asyncio.TimeoutError` 可直接结束。图文角色遇到 `RateLimitError` 时还会进入 60 秒限流保护。无正文时的切换与验算冲突后的修订是不同机制。
- **重连与取消**：`API/api/sse_hub.py` 缓存有序事件并保留快照。相同请求的 `Last-Event-ID` 可用于续传。`API/api/v2_solve.py` 的 `_schedule_disconnect_grace_cancel` 在宽限期后检查是否已恢复。带 `x-keep-solve` 的请求另有持续任务路径，主动取消走 `POST /api/v2/solves/{sid}/cancel`。连接中断不一定表示上游模型已经停止。

追踪一次慢请求时，优先查看 `API/services/solve_trace.py` 和 `Web/js/monitor.js`。并发区间会重叠，直接相加会高估墙钟时长。模型池等待、首段正文、上游连续静默和验证冲突分别定位，不要只看一个错误码。

## 16 · 两条构建路径与发行边界

```mermaid
flowchart TD
  Repo["核对源码版本"] --> Win["windows/bundle 正式版基线"]
  Win --> Family["独立构建目录合入 family-overlay"]
  Family --> Runtime["匹配运行时、种子与私有材料"]
  Runtime --> Full["mobile.iss 家庭完整包"]
  Family --> Patch["update13.iss 家庭升级包"]
  Repo --> Android["android/app 与 build.ps1"]
  Android --> Dex["javac 与 D8 生成 classes.dex"]
  Android --> Base["AAPT2 编译资源并链接 APK"]
  Base --> Pack["bundle_family.py 加入家庭快照"]
  Pack --> Sign["合入 DEX、对齐、签名与校验"]
  Dex --> Sign
  Full --> Private["仅限私有家庭交付"]
  Patch --> Private
  Sign --> Private
  Repo -.-> Future["公开发行前另备无私密数据的构建路径"]
```

上图整理的是构建依赖及发布限制。它不代表仓库每次提交会自动生成或发布安装包。

**Windows**：见 `windows/README.md`、`windows/mobile.iss` 和 `windows/update13.iss`。安装版启动器与家庭包的差异文件要分开保留。不要直接在当前安装目录覆盖或把家庭导入逻辑当成当前启动流程。完整包需要运行时与私有材料，源码目录中的依赖清单不能代替实际二进制环境。升级包仅覆盖脚本列出的六个文件，面向已有家庭版，不能在新电脑上替代完整安装。

**Android**：`android/build.ps1:17–37` 用 `javac`、`d8`、`aapt2` 构建。`android/bundle_family.py` 依赖本地 `build/mobile112.spx`，会将家庭数据写入 `family.bin`。源码仓缺少快照和原签名材料时，不能承诺单靠克隆即可重建可覆盖升级的家庭包。`apksigner verify` 验证包签名，不验证家庭材料适合公开，也不替代设备上的升级测试。

**发布前检查**：公开构建路径必须去除家庭配置、学习记录、测试图片、签名材料和可还原个人信息的日志，另行确认依赖、题库及媒体授权。旧安装包和已解密快照均不得用作公开样例。此页仅说明边界，不触发构建、部署或可见性修改。

[返回技术架构导览](./index.md)
