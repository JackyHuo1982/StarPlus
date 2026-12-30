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

## 16 · 安装包构建与数据边界

```mermaid
flowchart TD
  Repo["审核源码、版本及输入目录"] --> Public["HomeEdition · 教学库"]
  Public --> Verify["catalog.py · 清单、关联与向量校验"]
  Verify --> Win["clean.py --home · 运行时与教学库"]
  Win --> Exe["Inno Setup · Windows 家庭版"]
  Verify --> Android["build.ps1 -Mode Clean -HomeEdition"]
  Android --> Apk["APK · 字体、教学库、DEX、签名"]
  Apk --> Compare["双端资源与安装检查"]
  Exe --> Compare
  Compare --> Release["私有 Releases · 校验清单"]
  Repo --> Empty["Clean · 空库测试构建"]
  Repo --> Private["仅限私人迁移"]
  Private --> Family["mobile.iss · 家庭种子与加密配置"]
  Private --> Patch["update13.iss · 历史升级"]
  Private --> Sign["Family · 家庭快照和原签名"]
```

**HomeEdition** 在两个平台均使用主仓库的教学资料，排除私人模型、学习记录与家庭签名。安装包版本显示 1.1.0。发布前核对[构建步骤](../development/build.md)与[交付验收表](../development/testing.md)，无需在目标机器重新生成已有向量。

**Windows** 由 `packaging/clean.py --home` 写入 launcher/catalog 和导入器，首次建库迁移完成后执行批量导入。保留安装中断标记供重试。私人迁移包使用 `windows/mobile.iss` 与私有配置。历史增量更新使用 `windows/update13.iss`，仅支持指定当前用户版本，不能替代新装程序。

**Android** 使用 javac、D8、AAPT2 和 jar 构建。HomeEdition 在临时 Manifest 设置内部版本码 11，试用签名与私人签名分开。应用由 CatalogUpgrade 判断原基础资料是否可迁移，先准备替换目录，再切换和校验。旧示例库保留 18 道额外题。导入私人家庭快照或未知版本的本地库时不自动覆盖。

**分发控制**　只有经过核对的 HomeEdition 才进入本次私有发布。独立保管旧版私人安装包、加密配置和签名。应用源码许可与非商业教学数据许可分别适用。公开分发前另行核对资料和授权。

[返回技术架构导览](./index.md)
