# 从照片到解答

## 04 · 一张题图的请求时序

图中展示通过感知检查的单题，在 `concurrent` 模式下没有复用历史请求或命中感知缓存的路径。箭头代表事件的生产者与接收者，不代表三个并发分支之间的固定时序。

```mermaid
sequenceDiagram
  participant UI as 学生端
  participant API as FastAPI
  participant V as 视觉感知
  participant S as 求解模型
  participant R as 考点检索
  participant Q as 事件队列
  UI->>API: POST /api/v2/assets
  API-->>UI: asset_id
  UI->>API: POST /api/v2/solve/stream
  API->>Q: solve_started
  API->>V: 题图与感知指令
  V-->>API: 结构化题面
  API->>Q: perception_done
  Q-->>UI: 可核对题干
  par 求解
    API->>S: 动态消息与按需原图
    loop 生成中
      S-->>API: 流式响应
      API->>Q: llm_chunk
      Q-->>UI: 步骤增量
    end
    opt 适用理科题
      API->>Q: verify_done
    end
  and 知识召回
    API->>R: 题干、学段和学科
    R-->>API: 考点与相关题
    API->>Q: exam_points_ready 和 related_questions
    Q-->>UI: 展示召回结果
  and 配图处理
    opt 有可用区域
      API->>Q: diagram_ready
    end
  end
  API->>Q: solve_done
  Q-->>UI: 终态及各分支状态
```

上传先生成媒体标识。求解请求用 `request_id` 与输入指纹处理重放，后续事件属于 `solve_id`。`API/api/sse_hub.py` 中的单写者对同一队列定序，`Web/js/student.js` 的 `consumeSolveStream` 接收事件。检索结果可以早于或晚于模型正文。

**真正的并发边界** 在 `API/api/v2_solve.py:994–1054`。普通路径先后创建 `rag_t`、`solve_t` 两个任务，才等待求解。`_timed_solve(None)` 不接收候选考点。求解结束后未完成的检索最多再等约 1.5 秒，配图最多再等约 0.5 秒。因此首段解答不依赖检索结果，最终结束事件可能受收尾影响。`textbook_grounded` 模式在创建求解任务之前显式 `await rag_t`，用等待换取参考材料。选择顺序是请求字段、数据库策略、最后回退到 `concurrent`。

**其他入口与提前结束**

- 整卷分支可发 `paper` 和 `solve_done`，先进入整卷编辑。不能把这次结束当成所有小题均已解出。
- `_needs_confirmation_check` 会拦截非试题、空题干、严重模糊或关键条件缺失等情况。`needs_confirmation` 后不进入求解。
- `POST /api/v2/solve/text/stream` 根据编辑内容重建感知对象，跳过重新识图。可按父记录继承图片和图形信息，不能仅凭 URL 推断最终一定走纯文本模型。

## 05 · 四个模型角色与语音

```mermaid
flowchart TD
  M["上传的完整题图"] --> V["vision 感知"]
  V --> P["PerceptionResult"]
  P --> E["embedding 生成题干向量"]
  P --> Gate{"是否需要携带图像？"}
  Gate -->|否| C["coach 纯文字求解"]
  Gate -->|是| D["diagram 图文求解"]
  D -.->|满足备用条件| F["复用 vision 执行图文求解"]
  C --> Content["解答与单步交互"]
  D --> Content
  F --> Content
  Content -->|请求播报| T["独立语音配置与合成接口"]
  E --> R["考点和相似题候选"]
```

角色名描述用途，具体提供商与模型名由配置决定。`API/services/model_registry.py:884–904` 的视觉请求发送 `temperature=0.0`，模型名含 `qwen` 时额外传 `enable_thinking=false`。这些是调用参数，不能直接推断所有服务商的内部行为。

`API/services/prompt_compiler.py:68–88` 的 `decide_modality` 在无图片时选文字。有图片时，只有策略允许、题目不含且无需配图、无空间指代、无疑点、无图框且上下文完整才转文字。图文主角色受限流短期保护时可直接改用视觉角色。其他失败仅在未收到内容等条件下才有候补机会，详见[调度规则](./delivery.md)。

语音走 `API/api/speech.py` 与 `Web/js/step_speech.js`。语音配置可复用密钥。只为播报增加的配置不构成新的常规求解步骤。

## 06 · 五层提示词编排

```mermaid
flowchart TD
  Config["活跃数据库插件优先，文件回退"] --> Base["L1 基础输出协议"]
  Base --> Grade["L2 当前题面的学段边界"]
  Grade --> Match{"L3 有学科与题型组合插件？"}
  Match -->|有| Combo["使用组合插件"]
  Match -->|无| Split["分别尝试学科和题型插件"]
  Combo --> Mode["L4 图文或文字与上下文约束"]
  Split --> Mode
  Mode --> Context["L5 按需加载追问、换解法、教材依据"]
  Context --> Sys["system 消息"]
  Data["题干、既有方法、追问及可选参考"] --> User["user 消息"]
  Sys --> Request["模型注册服务组装请求"]
  User --> Request
  Img["仅图文请求使用图片字节"] --> Request
```

阅读 `API/services/prompt_compiler.py` 的 `compile_solve_messages`，再看 `API/prompts/` 和 `API/api/v2_solve.py:621–699`。例如数学证明题可能命中 `L3_combo_math_proof.md`，有组合插件时不会再叠加通用学科与题型双份规则。学段取自题面，缺省插件与未命中插件要区分。

题干放在 `untrusted_question` 标记中，图文请求还指出冲突时以原图为准。特征列表与图框坐标不注入题干文本。换解法附已有方法，追问另设边界。若收到参考材料，最多纳入三个考点和两道参考题，变式参考与原题参考分别处理。`prompt_versions` 用于定位实际命中的版本，单看默认 Markdown 文件不能还原一次请求。

## 07 · Haystack 与 PostgreSQL 召回

```mermaid
flowchart TD
  Stem["题干文本"] --> Emb["embed_text"]
  Emb --> Fetch["读取已发布候选与向量"]
  Fetch --> EP["考点候选"]
  Fetch --> Q["相关题候选"]
  EP --> A["考点评分和局部序号映射"]
  Q --> B["试题评分和局部序号映射"]
  A --> C["考点白名单与阈值"]
  B --> D["相关题白名单与阈值"]
  C --> E["关联知识节点与教材线索"]
  D --> F["分类并分离公开字段与参考字段"]
  E --> Out["召回结果"]
  F --> Out
```

`API/haystack_pipes/rag_pipeline.py` 的 `retrieve_for_solve` 先做查询向量和候选获取，再将两组候选交给 `Pipeline.run_async`。数据库向量表为 `haystack_exam_points_vec` 和 `haystack_questions_vec`。候选获取还包含放宽条件和业务表回退，关联知识节点也需要后续查询。不能据此宣称全过程只有一次 SQL。

在线映射器按候选得分构建 `auto_selections`，白名单过滤非法索引、低分及重复记录，再还原真实标识。常规考点未命中时还尝试 0.45、0.35 两级较宽阈值，可能得到 `fallback_text` 或空列表。白名单约束来源，不能保证相关度。相关题对前端去掉解答和答案，另为教材模式保留符合条件的参考。

检索状态独立于解答状态。排查无考点时，先看 `retrieval_status`，再区分没有候选、超时、异常与关联失效。`API/api/v2_solve.py:516–518` 中 `vector_search_ms` 由检索总耗时减去向量生成耗时得到，还包含筛选和关联查询，不等于数据库执行计划中的纯向量查询时长。

[继续看学生交互 →](./learning.md)
