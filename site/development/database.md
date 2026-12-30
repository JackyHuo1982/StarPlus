# 数据字典

[开发指南](./index.md) · [接口索引](./api.md)

基准目录为 `windows/bundle/app/apps/api/app/`。从类定义提取 **28 张 ORM 表、323 个字段**，再对照额外的 10 张表，合计 38 张。表注释中历史数量与代码有差异，以实际声明为准。这里只列结构，不包含数据或凭据。

## 关系导航

- 题库围绕 `questions`、`question_versions`、`question_exam_points` 展开。考点经 `exam_point_knowledge_map` 关联知识节点，`knowledge_edges` 描述边。
- 解题任务由 `solve_runs` 串起快照、模型调用与反馈。错题、笔记与练习结果按归属隔离。
- 模型配置、语音配置和任务快照均属敏感数据。正式库备份由 [StarPlus-Installer-Data](https://github.com/JackyHuo1982/StarPlus-Installer-Data) 单独保管。公开演示请使用合成内容。
- 字段表使用 ORM 类型或推断类型，`JSONType` 在 PostgreSQL 下为 JSONB。“必填”指数据库非空，可由默认值提供。“—”表示此处未标注。复合约束、默认值、级联规则和索引以各类及迁移为准。

## DDL、向量与版本表

以下路径也相对于上面的基准目录。表名和字段来自建表语句或显式写入列，不能替代完整 DDL。

|表|字段与类型|依据|
|---|---|---|
| `learning_links` | mistake_id uuid、solve_id uuid、fingerprint text | `api/learning.py` |
| `learning_notes` | mistake_id uuid、path text、cause text、note text | 同上，前两列组成主键 |
| `learning_variants` | id uuid、user_id uuid、mistake_id uuid、path text、stem text、answer text、difficulty text、created_at timestamptz | 同上 |
| `learning_results` | attempt_id uuid、path text、variant_id uuid、difficulty text | 同上 |
| `learning_pairs` | left_id uuid、right_id uuid、confirmed boolean | 同上，前两列组成主键 |
| `practice_papers` | id uuid、user_id uuid、title text、items jsonb、grades jsonb、created_at timestamptz | `api/exampaper.py` |
| `solve_limits` | id smallint、text_sec integer、diagram_sec integer、idle_sec integer、thinking_budget integer | `api/solve_limits.py` |
| `haystack_questions_vec` | id UUID、subject varchar(64)、grade_level varchar(32)、question_type varchar(64)、content_version integer、content text、embedding vector(768)、updated_at timestamptz | `services/vector_outbox.py` |
| `haystack_exam_points_vec` | id、code、subject、grade_level、content_version、content、embedding、updated_at | 同上，按 INSERT 列列举，未确认完整建表约束 |
| `alembic_version` | version_num | Alembic 迁移版本，与应用版本分开 |

## users

`db/models.py:83` · `User`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `tenant_id` | `String(64)` | 必填 |
| `external_key` | `String(128)` | 可空 |
| `username` | `String(64)` | 可空 |
| `display_name` | `String(128)` | 必填 |
| `role` | `String(32)` | 必填 |
| `status` | `String(16)` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## knowledge_nodes

`db/models.py:113` · `KnowledgeNode`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `code` | `String(64)` | 必填、唯一 |
| `name` | `String(128)` | 必填 |
| `subject` | `String(32)` | 必填 |
| `grade_level` | `String(32)` | 必填 |
| `grade_detail` | `String(32)` | 可空 |
| `node_type` | `String(32)` | 必填 |
| `source_ref` | `JSONType` | 必填 |
| `node_level` | `SmallInteger` | 必填 |
| `graph_version` | `Integer` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## knowledge_edges

`db/models.py:154` · `KnowledgeEdge`

|字段|类型声明|约束提示|
|---|---|---|
| `source_id` | `Uuid(as_uuid=True)` | 主键、→ `knowledge_nodes.id` |
| `target_id` | `Uuid(as_uuid=True)` | 主键、→ `knowledge_nodes.id` |
| `relation_type` | `String(32)` | 主键 |
| `weight` | `Float` | 必填 |

## exam_points

`db/models.py:189` · `ExamPoint`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `code` | `String(64)` | 必填 |
| `name` | `String(128)` | 必填 |
| `subject` | `String(32)` | 必填 |
| `grade_level` | `String(32)` | 必填 |
| `syllabus_version` | `String(64)` | 必填 |
| `definition_md` | `Text` | 必填 |
| `distinguish_hint` | `Text` | 必填 |
| `common_pitfalls` | `JSONType` | 必填 |
| `general_tips` | `JSONType` | 必填 |
| `content_version` | `Integer` | 必填 |
| `status` | `String(16)` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## exam_point_knowledge_map

`db/models.py:222` · `ExamPointKnowledgeMap`

|字段|类型声明|约束提示|
|---|---|---|
| `exam_point_id` | `Uuid(as_uuid=True)` | 主键、→ `exam_points.id` |
| `knowledge_id` | `Uuid(as_uuid=True)` | 主键、→ `knowledge_nodes.id` |
| `is_primary` | `Boolean` | 必填 |

## questions

`db/models.py:245` · `Question`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `subject` | `String(32)` | 必填 |
| `grade_level` | `String(32)` | 必填 |
| `grade_detail` | `String(32)` | 可空 |
| `question_type` | `String(32)` | 必填 |
| `difficulty` | `SmallInteger` | 必填 |
| `stem_md` | `Text` | 必填 |
| `stem_plain` | `Text` | 必填 |
| `answer_md` | `Text` | 必填 |
| `solution_md` | `Text` | 必填 |
| `media_keys` | `JSONType` | 必填 |
| `content_hash` | `String(64)` | 可空、唯一 |
| `license_scope` | `String(32)` | 必填 |
| `publish_status` | `String(16)` | 必填 |
| `current_version` | `Integer` | 必填 |
| `vector_sync_status` | `String(16)` | 必填 |
| `import_batch_id` | `Uuid(as_uuid=True)` | 可空、→ `question_import_batches.id` |
| `source_note` | `String(256)` | 可空 |
| `created_at` | `DateTime(timezone=True)` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## question_versions

`db/models.py:295` · `QuestionVersion`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `question_id` | `Uuid(as_uuid=True)` | 必填、→ `questions.id` |
| `version_no` | `Integer` | 必填 |
| `stem_md` | `Text` | 必填 |
| `stem_plain` | `Text` | 必填 |
| `answer_md` | `Text` | 必填 |
| `solution_md` | `Text` | 必填 |
| `media_keys` | `JSONType` | 必填 |
| `content_hash` | `String(64)` | 可空 |
| `change_note` | `Text` | 必填 |
| `editor_id` | `Uuid(as_uuid=True)` | 可空 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## question_exam_points

`db/models.py:325` · `QuestionExamPoint`

|字段|类型声明|约束提示|
|---|---|---|
| `question_id` | `Uuid(as_uuid=True)` | 主键、→ `questions.id` |
| `question_ver` | `Integer` | 主键 |
| `exam_point_id` | `Uuid(as_uuid=True)` | 主键、→ `exam_points.id` |
| `sort_order` | `SmallInteger` | 必填 |
| `confidence` | `Float` | 必填 |
| `tagged_by` | `String(32)` | 必填 |
| `reviewer_id` | `Uuid(as_uuid=True)` | 可空 |

## question_import_batches

`db/models.py:351` · `QuestionImportBatch`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `source_type` | `String(24)` | 必填 |
| `source_ref` | `Text` | 必填 |
| `status` | `String(16)` | 必填 |
| `config_json` | `JSONType` | 必填 |
| `total_fetched` | `Integer` | 必填 |
| `imported_count` | `Integer` | 必填 |
| `duplicate_exact_count` | `Integer` | 必填 |
| `duplicate_semantic_count` | `Integer` | 必填 |
| `failed_count` | `Integer` | 必填 |
| `error_samples_json` | `JSONType` | 必填 |
| `created_by` | `Uuid(as_uuid=True)` | 可空 |
| `created_at` | `DateTime(timezone=True)` | 必填 |
| `finished_at` | `DateTime(timezone=True)` | 可空 |

## media_assets

`db/models.py:386` · `MediaAsset`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `tenant_id` | `String(64)` | 必填 |
| `owner_id` | `Uuid(as_uuid=True)` | 必填 |
| `object_key` | `Text` | 必填 |
| `purpose` | `String(32)` | 必填 |
| `mime_type` | `String(64)` | 必填 |
| `byte_size` | `Integer` | 必填 |
| `width` | `Integer` | 必填 |
| `height` | `Integer` | 必填 |
| `sha256_hash` | `String(64)` | 必填 |
| `expires_at` | `DateTime(timezone=True)` | 必填 |
| `deleted_at` | `DateTime(timezone=True)` | 可空 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## solve_runs

`db/models.py:410` · `SolveRun`

|字段|类型声明|约束提示|
|---|---|---|
| `solve_id` | `Uuid(as_uuid=True)` | 主键 |
| `tenant_id` | `String(64)` | 必填 |
| `owner_id` | `Uuid(as_uuid=True)` | 必填 |
| `request_id` | `String(128)` | 必填 |
| `input_fingerprint` | `String(64)` | 必填 |
| `parent_solve_id` | `Uuid(as_uuid=True)` | 可空、→ `solve_runs.solve_id` |
| `revision` | `Integer` | 必填 |
| `action` | `String(32)` | 必填 |
| `asset_id` | `Uuid(as_uuid=True)` | 可空、→ `media_assets.id` |
| `published_qid` | `Uuid(as_uuid=True)` | 可空、→ `questions.id` |
| `status` | `String(32)` | 必填 |
| `modality` | `String(16)` | 可空 |
| `retrieval_status` | `String(24)` | 可空 |
| `verification_status` | `String(24)` | 可空 |
| `error_code` | `String(64)` | 可空 |
| `model_snapshot` | `JSONType` | 必填 |
| `prompt_versions` | `JSONType` | 必填 |
| `method_summary` | `JSONType` | 可空 |
| `frozen_steps` | `JSONType` | 必填 |
| `trace_metrics` | `JSONType` | 可空 |
| `last_seq` | `Integer` | 必填 |
| `expires_at` | `DateTime(timezone=True)` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## solve_snapshots

`db/models.py:463` · `SolveSnapshot`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `solve_id` | `Uuid(as_uuid=True)` | 必填、→ `solve_runs.solve_id` |
| `revision` | `Integer` | 必填 |
| `perception_json` | `JSONType` | 必填 |
| `idea_md` | `Text` | 必填 |
| `steps_json` | `JSONType` | 必填 |
| `answer_md` | `Text` | 必填 |
| `pitfalls_json` | `JSONType` | 必填 |
| `exam_points_json` | `JSONType` | 必填 |
| `related_questions_json` | `JSONType` | 必填 |
| `cropped_diagrams_json` | `JSONType` | 必填 |
| `last_seq` | `Integer` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## model_calls

`db/models.py:494` · `ModelCall`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `solve_id` | `Uuid(as_uuid=True)` | 可空、→ `solve_runs.solve_id` |
| `tenant_id` | `String(64)` | 必填 |
| `owner_id` | `Uuid(as_uuid=True)` | 可空 |
| `role_key` | `String(32)` | 必填 |
| `stage` | `String(32)` | 必填 |
| `provider` | `String(64)` | 必填 |
| `model_name` | `String(128)` | 必填 |
| `status` | `String(24)` | 必填 |
| `latency_ms` | `Integer` | 必填 |
| `prompt_tokens` | `Integer` | 必填 |
| `completion_tokens` | `Integer` | 必填 |
| `total_tokens` | `Integer` | 必填 |
| `estimated_cost` | `Float` | 必填 |
| `error_code` | `String(64)` | 可空 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## step_feedback_logs

`db/models.py:529` · `StepFeedbackLog`

|字段|类型声明|约束提示|
|---|---|---|
| `feedback_id` | `Uuid(as_uuid=True)` | 主键 |
| `owner_id` | `Uuid(as_uuid=True)` | 必填 |
| `solve_id` | `Uuid(as_uuid=True)` | 必填、→ `solve_runs.solve_id` |
| `revision` | `Integer` | 必填 |
| `step_id` | `String(32)` | 必填 |
| `step_body_hash` | `String(64)` | 必填 |
| `level` | `String(32)` | 必填 |
| `exam_point_code` | `String(64)` | 可空 |
| `request_id` | `String(128)` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## step_explanations

`db/models.py:561` · `StepExplanation`

|字段|类型声明|约束提示|
|---|---|---|
| `explain_id` | `Uuid(as_uuid=True)` | 主键 |
| `owner_id` | `Uuid(as_uuid=True)` | 必填 |
| `feedback_id` | `Uuid(as_uuid=True)` | 必填、→ `step_feedback_logs.feedback_id` |
| `solve_id` | `Uuid(as_uuid=True)` | 必填、→ `solve_runs.solve_id` |
| `revision` | `Integer` | 必填 |
| `step_id` | `String(32)` | 必填 |
| `level` | `String(32)` | 必填 |
| `template_version` | `String(64)` | 必填 |
| `cache_key` | `String(64)` | 必填 |
| `status` | `String(24)` | 必填 |
| `content_md` | `Text` | 可空 |
| `expires_at` | `DateTime(timezone=True)` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## user_mistakes

`db/models.py:604` · `UserMistake`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `user_id` | `Uuid(as_uuid=True)` | 必填 |
| `published_qid` | `Uuid(as_uuid=True)` | 可空、→ `questions.id` |
| `private_stem_md` | `Text` | 可空 |
| `original_media_key` | `Text` | 可空 |
| `diagram_refs_json` | `JSONType` | 必填 |
| `user_wrong_answer` | `Text` | 可空 |
| `error_type` | `String(32)` | 可空 |
| `error_source` | `String(16)` | 必填 |
| `mastery_level` | `SmallInteger` | 必填 |
| `next_review_at` | `DateTime(timezone=True)` | 可空 |
| `status` | `String(16)` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## mistake_attempts

`db/models.py:647` · `MistakeAttempt`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `mistake_id` | `Uuid(as_uuid=True)` | 必填、→ `user_mistakes.id` |
| `user_id` | `Uuid(as_uuid=True)` | 必填 |
| `submitted_answer` | `Text` | 必填 |
| `is_correct` | `Boolean` | 必填 |
| `used_hint` | `Boolean` | 必填 |
| `time_spent_sec` | `Integer` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## whole_feedback_tickets

`db/models.py:669` · `WholeFeedbackTicket`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `owner_id` | `Uuid(as_uuid=True)` | 必填 |
| `solve_id` | `Uuid(as_uuid=True)` | 可空、→ `solve_runs.solve_id` |
| `revision` | `Integer` | 必填 |
| `category` | `String(32)` | 必填 |
| `detail_text` | `Text` | 必填 |
| `closed` | `Boolean` | 必填 |
| `admin_note` | `Text` | 必填 |
| `handled_by` | `Uuid(as_uuid=True)` | 可空 |
| `handled_at` | `DateTime(timezone=True)` | 可空 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## index_outbox

`db/models.py:701` · `IndexOutbox`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `BigInteger().with_variant(Integer(), 'sqlite')` | 主键 |
| `entity_type` | `String(32)` | 必填 |
| `entity_id` | `Uuid(as_uuid=True)` | 必填 |
| `entity_version` | `Integer` | 必填 |
| `op_type` | `String(16)` | 必填 |
| `status` | `String(16)` | 必填 |
| `retry_count` | `SmallInteger` | 必填 |
| `last_error` | `Text` | 可空 |
| `next_retry_at` | `DateTime(timezone=True)` | 必填 |
| `created_at` | `DateTime(timezone=True)` | 必填 |

## model_configs

`db/models.py:743` · `ModelConfig`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `role_key` | `String(32)` | 必填、唯一 |
| `provider` | `String(64)` | 必填 |
| `model_name` | `String(128)` | 必填 |
| `base_url` | `Text` | 必填 |
| `api_key_encrypted` | `Text` | 必填 |
| `supports_vision` | `Boolean` | 必填 |
| `supports_structured_output` | `Boolean` | 必填 |
| `embedding_dim` | `Integer` | 可空 |
| `temperature` | `Float` | 必填 |
| `timeout_sec` | `Float` | 必填 |
| `extra_params` | `JSONType` | 必填 |
| `enabled` | `Boolean` | 必填 |
| `version` | `Integer` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## speech_config

`db/models.py:776` · `SpeechConfig`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Integer` | 主键 |
| `enabled` | `Boolean` | 必填 |
| `voice` | `String(128)` | 必填 |
| `rate` | `Float` | 必填 |
| `autoplay` | `Boolean` | 必填 |
| `cache_enabled` | `Boolean` | 必填 |
| `version` | `Integer` | 必填 |
| `api_key_encrypted` | `Text` | 必填 |

## prompt_plugins

`db/models.py:790` · `PromptPlugin`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `layer` | `String(8)` | 必填 |
| `plugin_key` | `String(64)` | 必填 |
| `title` | `String(128)` | 必填 |
| `content_md` | `Text` | 必填 |
| `version` | `Integer` | 必填 |
| `status` | `String(16)` | 必填 |
| `is_active` | `Boolean` | 必填 |
| `updated_by` | `Uuid(as_uuid=True)` | 可空 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## step_explain_templates

`db/models.py:820` · `StepExplainTemplate`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `level` | `String(32)` | 必填 |
| `template_version` | `String(64)` | 必填 |
| `system_prompt_md` | `Text` | 必填 |
| `user_prompt_template` | `Text` | 必填 |
| `max_chars` | `Integer` | 必填 |
| `status` | `String(16)` | 必填 |
| `is_active` | `Boolean` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## retrieval_config

`db/models.py:846` · `RetrievalConfig`

|字段|类型声明|约束提示|
|---|---|---|
| `config_key` | `String(64)` | 主键 |
| `retrieval_mode` | `String(32)` | 必填 |
| `top_k_exam_points` | `SmallInteger` | 必填 |
| `top_k_questions` | `SmallInteger` | 必填 |
| `max_display_exam_points` | `SmallInteger` | 必填 |
| `confidence_threshold` | `Float` | 必填 |
| `retrieval_timeout_ms` | `Integer` | 必填 |
| `allow_text_only_routing` | `Boolean` | 必填 |
| `tutoring_mode` | `String(16)` | 必填 |
| `export_enabled` | `Boolean` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## retrieval_state

`db/models.py:868` · `RetrievalState`

|字段|类型声明|约束提示|
|---|---|---|
| `index_name` | `String(64)` | 主键 |
| `embedding_model` | `String(128)` | 必填 |
| `embedding_dim` | `Integer` | 必填 |
| `active_table_name` | `String(64)` | 必填 |
| `indexed_count` | `Integer` | 必填 |
| `status` | `String(24)` | 必填 |
| `last_synced_at` | `DateTime(timezone=True)` | 可空 |
| `last_reconciled_at` | `DateTime(timezone=True)` | 可空 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## deletion_audit_log

`db/models.py:888` · `DeletionAuditLog`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `tenant_id` | `String(64)` | 必填 |
| `owner_id` | `Uuid(as_uuid=True)` | 必填 |
| `resource_type` | `String(32)` | 必填 |
| `resource_id` | `Uuid(as_uuid=True)` | 必填 |
| `reason` | `String(64)` | 必填 |
| `status` | `String(24)` | 必填 |
| `requested_at` | `DateTime(timezone=True)` | 必填 |
| `purged_at` | `DateTime(timezone=True)` | 可空 |

## textbook_catalog

`db/models.py:915` · `TextbookCatalog`

|字段|类型声明|约束提示|
|---|---|---|
| `id` | `Uuid(as_uuid=True)` | 主键 |
| `sha256` | `String(64)` | 必填、唯一 |
| `stage` | `String(16)` | 必填 |
| `subject` | `String(32)` | 必填 |
| `subject_label` | `String(32)` | 必填 |
| `grade` | `SmallInteger` | 必填 |
| `volume` | `String(32)` | 必填 |
| `edition` | `String(64)` | 必填 |
| `status_label` | `String(64)` | 必填 |
| `is_revised_2022` | `Boolean` | 必填 |
| `pages` | `Integer` | 必填 |
| `bytes` | `BigInteger().with_variant(Integer(), 'sqlite')` | 必填 |
| `repo_path` | `String(256)` | 必填 |
| `platform_url` | `Text` | 可空 |
| `kebiao_url` | `Text` | 可空 |
| `source_name` | `String(128)` | 必填 |
| `toc_json` | `JSONType` | 必填 |
| `toc_synced_at` | `DateTime(timezone=True)` | 可空 |
| `created_at` | `DateTime(timezone=True)` | 必填 |
| `updated_at` | `DateTime(timezone=True)` | 必填 |

## knowledge_textbook_refs

`db/models.py:964` · `KnowledgeTextbookRef`

|字段|类型声明|约束提示|
|---|---|---|
| `knowledge_id` | `Uuid(as_uuid=True)` | 主键、→ `knowledge_nodes.id` |
| `textbook_id` | `Uuid(as_uuid=True)` | 主键、→ `textbook_catalog.id` |
| `chapter_title` | `String(200)` | 主键 |
| `page_no` | `Integer` | 可空 |
| `match_method` | `String(32)` | 必填 |
| `match_score` | `Float` | 必填 |
