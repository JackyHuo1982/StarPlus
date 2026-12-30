# 数据与知识关系

## 13 · 正式库核心实体关系

图中挑出求解记录、反馈和题库相关的外键。`||` 表示必须关联一条，`o|` 表示零或一条，`o{` 表示零到多条。未画出全部列、管理配置与学习扩展表。对应 `API/db/models.py`。

```mermaid
erDiagram
  media_assets o|--o{ solve_runs : asset_id
  questions o|--o{ solve_runs : published_qid
  solve_runs o|--o{ solve_runs : parent_solve_id
  solve_runs ||--o{ solve_snapshots : solve_id
  solve_runs o|--o{ model_calls : solve_id
  solve_runs ||--o{ step_feedback_logs : solve_id
  solve_runs ||--o{ step_explanations : solve_id
  step_feedback_logs ||--o{ step_explanations : feedback_id
  solve_runs o|--o{ whole_feedback_tickets : solve_id
  question_import_batches o|--o{ questions : batch
  questions ||--o{ question_versions : versions
  questions o|--o{ user_mistakes : published_qid
  user_mistakes ||--o{ mistake_attempts : attempts
  questions ||--o{ question_exam_points : mapping
  exam_points ||--o{ question_exam_points : mapping
  exam_points ||--o{ exam_point_knowledge_map : mapping
  knowledge_nodes ||--o{ exam_point_knowledge_map : mapping
  knowledge_nodes ||--o{ knowledge_edges : source_id
  knowledge_nodes ||--o{ knowledge_edges : target_id
  knowledge_nodes ||--o{ knowledge_textbook_refs : node
  textbook_catalog ||--o{ knowledge_textbook_refs : textbook
```

### 三个容易混淆的标识

| 标识 | 表达的关系 | 典型位置 |
| --- | --- | --- |
| `parent_solve_id` | 关联父次求解，例如换解法或继续追问 | `solve_runs` 自引用 |
| `revision` | 同一次求解内部的修订版本 | `solve_snapshots` 对求解 ID 与版本联合唯一 |
| `step_id` | 某个版本内的步骤 | `solve_runs.frozen_steps`、步骤反馈和单步讲解 |

一条学生错题可引用正式题库，也可保存私有题干和媒体引用。只统计 `published_qid` 非空的记录会漏掉后一类。`owner_id` 等字段用于区分数据归属，不能仅凭字段名推断一定存在到 `users` 的外键。恢复验证要同时核对数据库及媒体，单看题目数量无法确认图片可读取。

## 14 · 考点星云、知识星河与题库

```mermaid
flowchart TD
  Q["题库 questions"] --> QE["question_exam_points"]
  QE --> E["考点星云 exam_points"]
  E --> Map["exam_point_knowledge_map"]
  Map --> N["知识星河 knowledge_nodes"]
  P["先修节点"] -->|PREREQUISITE| N
  N --> Ref["knowledge_textbook_refs"]
  Ref --> Book["教材目录 textbook_catalog"]
  Q -.-> Jobs["索引任务 index_outbox"]
  E -.-> Jobs
  Jobs --> Worker["向量同步消费者"]
  Worker --> VQ["haystack_questions_vec"]
  Worker --> VE["haystack_exam_points_vec"]
```

**从题找知识**：先经两张映射表连接考点与知识节点。`API/api/v2_atlas.py` 提供 `/api/v2/atlas/exam-points`、`/api/v2/atlas/knowledge-graph` 和 `/api/v2/questions` 等不同入口。界面关联依赖映射本身，语义相似不自动生成一条业务外键。

**从知识找先修**：`API/db/dag.py` 沿 `target_id` 反查 `source_id` 得到祖先。新增先修边之前，从目标检查是否能回到来源以阻止环路。无环规则只针对 `PREREQUISITE` 子图，`RELATED` 等其他类型不能一概视为先修。

**从变更到检索**：虚线表示异步索引任务，不表示外键。`API/main.py` 启动的消费逻辑调用 `API/services/vector_outbox.py` 的 `consume_index_outbox_batch`，按任务实体和操作同步向量。业务变更与检索结果之间可能有短暂延迟。遇到“题库能找到，检索却没有”的情况，可以先看 `/healthz` 的 `pgvector_enabled` 和 `outbox_pending_count`，再查发布状态、学科与学段过滤、向量及候选阈值。

## HomeEdition 数据快照

`v1.1.0-catalog.3` 内置 14,272 道题、3,767 个考点、12,100 个知识点和 15,645 条知识关系。新增 52 道原创题补足直接配题。另增的 1,047 条 RELATED 根据原图谱同章或同节信息关联，不能用来决定学习先后。考点和题目向量合计 18,039 条，核对时同时检查模型身份、维度和内容版本。

桌面端由 `packaging/import_examples.py` 批量导入教学数据和教材定位。安卓使用本机题库与目录线索。教材关系只提供目录位置，不能据此声称已读取对应课文。数据范围和许可见[数据目录](https://github.com/JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer/tree/main/data)。

[继续看调度与交付 →](./delivery.md)
