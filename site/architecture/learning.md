# 从模型输出到学生交互

## 08 · 多层套问如何分组

```mermaid
flowchart TD
  Input["步骤序列与题干"] --> Marker["剔除题干公式并识别步骤标题"]
  Marker --> Guard{"有足够的小问信号？"}
  Guard -->|否| Main["单题 main"]
  Guard -->|是| Group["按标题类型继承或替换祖先路径"]
  Group --> Common["标题前的公共步骤 common"]
  Group --> First["第一问 1"]
  Group --> Second["第二问 2"]
  Second --> A["子问 2.1"]
  Second --> B["子问 2.2"]
```

以上为分组示例。`Web/js/step_tree.js` 用 `readHeading` 解析强标题、数字、带圈序号及其他标记，`resolve` 保留祖先或替换同类兄弟，`groupStepsBySubQuestion` 以完整数字路径作为键。若第二问后只出现 ①、②，可沿用父级 2。无新标题的步骤继续沿用当前路径。

实际输出是带路径和步骤列表的分组，供 `student.js` 的 `syncStepsLayoutAndRender` 使用。此机制依赖题干标记与生成文本，不要求数据库为每个子问单建一棵树。只有孤立序号、公式编号或未完成的流式标题时，不应立刻建立新入口。排查错组请对照原始 `llm_chunk`、冻结后的步骤正文和题干编号。

## 09 · 理解反馈与逐步解锁

```mermaid
stateDiagram-v2
  [*] --> Receiving
  Receiving --> Ready: 本步冻结
  Ready --> Detail: 完全不理解
  Ready --> Hint: 不太理解
  Ready --> Ready: 基本理解
  Detail --> Ready: 回到步骤
  Hint --> Ready: 回到步骤
  Ready --> Mastered: 完全理解
  Mastered --> Receiving: 继续当前组
  Mastered --> Waiting: 仍有其他组或生成未完成
  Waiting --> Ready: 切换至未完成步骤
  Waiting --> Conclusion: 全部掌握且生成完成
  Mastered --> Conclusion: 全部掌握且生成完成
  Conclusion --> [*]
```

`Web/js/step_explain.js` 映射四种等级。前两种打开聚焦讲解，分别为深度拆解和关键点拨。`understood` 仅表示基本理解。`mastered` 才触发 `student.js:1344` 的 `advanceStep`，其中检查当前任务、修订号、可见卡片及冻结状态。切换小问保留已掌握集合。`canShowConclusion` 同时要求 `status === 'completed'` 以及所有步骤都已掌握。由此可区分服务端已经生成答案与界面是否展开答案。

反馈走 `POST /api/v2/telemetry/step-feedback`。需要补充讲解时，`POST /api/v2/solve/step-explain/stream` 校验步骤及反馈归属，利用缓存或生成子流。切换等级时，同一步的旧讲解可独立取消。具体见 `API/api/v2_step_explain.py`。

## 10 · 公式规范化与安全渲染

```mermaid
flowchart TD
  A["接收步骤文本"] --> B["增量拼接或步骤完成"]
  B --> C["保护围栏代码与数学片段"]
  C --> D{"公式闭合？"}
  D -->|未闭合且仍在流式生成| E["暂存尾部并等新片段"]
  E --> B
  D -->|闭合| F["KaTeX 禁用信任"]
  F -->|解析失败| G["修复后重试或显示转义文本"]
  C --> H["正文转义与受控 Markdown"]
  H --> I["清洗正文 HTML"]
  I --> J["回填隔离处理的片段"]
  F -->|成功| J
  G --> J
```

服务端 `API/services/formula_normalizer.py` 负责文本规范化，`API/api/v2_solve.py` 在步骤完成和答案汇总等位置使用它。浏览器对流式增量另有处理。`Web/js/render.js` 中 `protectStreamingTailMath` 延迟处理不完整公式，`renderKatexSafe` 使用 `trust: false` 并对报错表达式进行有限修复。正文清洗与数学输出分离，减少下划线被解释为强调、MathML 被意外过滤等问题。

若页面出现原始表达式，先看服务端是否发齐定界符，再区分流式暂存、渲染库不可用和语法错误后的文本回退。显示出公式不代表公式的数学内容正确。

## 11 · 本地验算与修订

```mermaid
flowchart TD
  Answer["汇总答案"] --> Gate{"适用学科、有答案且非追问？"}
  Gate -->|否| Skip["不进入本次验算"]
  Gate -->|是| Check["适用性与守恒检查"]
  Check --> Parse["可解析表达式转受限 AST"]
  Parse --> Worker["独立 SymPy 子进程"]
  Check --> State["汇总适用检查的结果"]
  Worker --> State
  State --> Conflict{"首次明确冲突？"}
  Conflict -->|是| Reset["清空旧冻结步骤并增加修订号"]
  Reset --> Solve["携纠错提示重新求解一次"]
  Solve --> Answer
  Conflict -->|否| Done["保留验算状态并结束"]
```

`API/api/v2_solve.py:896–985` 检查数学、物理、化学等标识，空学科也按数学兜底。通过 `asyncio.to_thread` 调用 `API/haystack_pipes/sandbox_verify.py` 的 `verify_math_solution`。适用时检查方程及解集、不等式区间、导数、化学配平和部分数值范围。能用确定性规则直接判断的内容无需经过 SymPy。`verify_done` 与 `solve_done` 是不同事件。

只有首次 `verified_conflict` 才触发该验算路径的 `llm_reset`。重新求解可能增加调用和等待时间，正常路径没有额外模型逐题复核。`unsupported`、异常或超时都不能当成验证通过。局部通过也不足以证明整篇推导正确。

**安卓边界**：`Android/assets/verify.js` 使用受限 JavaScript 解析和计算。`Android/assets/app.js:325–345` 遇到明确冲突可修订一次，失败时回退原解并提示。不能把桌面 SymPy 支持范围直接套用于手机。

## 12 · 手机拍照，电脑确认

```mermaid
sequenceDiagram
  participant PC as 电脑页面
  participant API as 本机配对服务
  participant H as 手机浏览器
  PC->>API: POST /api/pair/create
  API-->>PC: 配对资料
  H->>API: 扫码进入 /phone 并 join
  API-->>H: 会话信息
  H->>API: POST /api/pair/upload
  API-->>PC: WebSocket 通知待收图片
  PC->>API: GET /api/pair/image/{ident}
  PC->>PC: 验证并解码
  PC->>API: POST /api/pair/ack
  API-->>PC: 领取结果
  PC->>PC: 预览、调整、裁剪与确认
  PC->>API: 单题辅导或整卷流程
```

`API/api/pair.py` 将入会窗口设为 300 秒，配对会话期限为 8 小时。队列在服务进程内，单会话上限为 12 张，另受单会话和全局字节预算限制。WebSocket 传通知，图片通过 HTTP 领取。断线后客户端可重新连接并读取状态，不能保证重启服务后仍保留待收照片。

`Web/js/pairdesk.js:224–247` 在成功解码后确认领取。`ack` 只表示电脑已收到，预览中的照片还需要用户确认。`Web/js/phone.js` 负责手机侧传图。直接访问手机 H5 学生端的设备审批使用 `/api/device/` 路由，和扫码传图是两个入口。

[继续看数据关系 →](./data.md)
