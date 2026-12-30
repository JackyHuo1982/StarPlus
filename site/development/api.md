# Windows 接口索引

[开发指南](./index.md) · [数据字典](./database.md)

从 `windows/bundle/app/apps/api/app/` 下的 `main.py` 挂载关系和路由装饰器提取 **102 个方法与路径组合**，含 HTML 页面和 WebSocket。未统计静态资源目录、框架自动端点与隐式方法。下表为快照定位索引，参数和响应以相应函数、`schemas/` 和端点内联模型为准。Android 本地桥接不经过这一整套接口。

## 先跟一次请求

1. 图片由 `api/v2_assets.py` 接收。取得资源标识后，学生端向 `POST /api/v2/solve/stream` 发 JSON，其中包含唯一的 `request_id`、`asset_id`，可带 `paper_mode`。不要将图片再次塞入此 JSON。
2. 文本入口为 `POST /api/v2/solve/text/stream`。给出 `request_id` 和 `stem_md`，关联原题时还需核对父任务、版本和动作。用 `web/js/sse.js` 与 `api/v2_solve.py` 对照流式处理。HTTP 建连成功不代表求解成功，检查终止事件与状态。
3. 用以下示例在隔离环境观察纯文本请求体。这里只展示结构，不会提交请求。

```json
{"request_id":"demo-text-001","stem_md":"求 12 和 18 的最大公因数。","action":"text_re_solve"}
```

学生、管理和配对通道分开核验。先读 `api/pair.py` 的 `DesktopBoundary`，再看 `core/security.py` 的 `get_current_user`、`require_admin` 及各路由依赖。开发环境允许的行为不能直接套用到 Windows 家庭版。不要将令牌、管理码、原题或真实请求日志贴到问题单。管理、备份恢复、删除、模型试调端点可能改写数据或产生费用，勿在正式库探测。

## 启动与页面

`main.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/healthz`|`healthz:172`|
|GET|`/favicon.ico`|`serve_favicon:292`|
|GET|`/`|`serve_student_index:299`|
|GET|`/admin`|`serve_admin_index:306`|

## 家长会话

`core/security.py`

|方法|路径|处理函数及行号|
|---|---|---|
|POST|`/api/admin/desktop-ticket`|`desktop_ticket:547`|
|POST|`/api/admin/parent-session`|`parent_session:554`|
|DELETE|`/api/admin/parent-session`|`end_parent_session:566`|

## 家长管理

`api/admin.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/api/admin/models`|`list_admin_models:224`|
|PUT|`/api/admin/models`|`upsert_admin_model:233`|
|POST|`/api/admin/models`|`upsert_admin_model:233`|
|PUT|`/api/admin/models/{role}`|`upsert_admin_model_by_role:244`|
|POST|`/api/admin/models/{role}/test`|`test_admin_model_connection:253`|
|GET|`/api/admin/prompts`|`list_admin_prompts:304`|
|POST|`/api/admin/prompts`|`upsert_admin_prompt:318`|
|PUT|`/api/admin/prompts`|`upsert_admin_prompt:318`|
|POST|`/api/admin/prompts/{plugin_id}/publish`|`publish_admin_prompt:365`|
|POST|`/api/admin/prompts/{plugin_id}/rollback`|`rollback_admin_prompt:387`|
|POST|`/api/admin/prompts/preview`|`preview_admin_prompt:424`|
|GET|`/api/admin/step-templates`|`list_step_templates:471`|
|PUT|`/api/admin/step-templates`|`upsert_step_template:485`|
|POST|`/api/admin/step-templates`|`upsert_step_template:485`|
|GET|`/api/admin/exam-points`|`list_exam_points:540`|
|POST|`/api/admin/exam-points`|`create_or_upgrade_exam_point:570`|
|PUT|`/api/admin/exam-points/{exam_point_id}`|`update_exam_point:623`|
|GET|`/api/admin/questions`|`list_questions:664`|
|GET|`/api/admin/questions/import-template`|`download_question_import_template:698`|
|POST|`/api/admin/questions/batch-import`|`batch_import_questions:718`|
|POST|`/api/admin/questions/batch-publish`|`batch_publish_questions:749`|
|POST|`/api/admin/questions/batch-delete-drafts`|`batch_delete_draft_questions:794`|
|GET|`/api/admin/questions/import-batches`|`list_question_import_batches:813`|
|POST|`/api/admin/questions/ai-ingest`|`trigger_ai_question_ingest:855`|
|GET|`/api/admin/questions/import-batches/{batch_id}`|`get_question_import_batch_detail:880`|
|POST|`/api/admin/questions/import-batches/{batch_id}/cancel`|`cancel_question_import_batch:906`|
|POST|`/api/admin/questions`|`create_question:918`|
|PUT|`/api/admin/questions/{qid}`|`update_question:975`|
|POST|`/api/admin/questions/{qid}/publish`|`publish_question:1065`|
|GET|`/api/admin/graph/nodes`|`list_graph_nodes:1096`|
|POST|`/api/admin/graph/nodes`|`create_graph_node:1122`|
|GET|`/api/admin/graph/edges`|`list_graph_edges:1147`|
|POST|`/api/admin/graph/edges`|`create_graph_edge:1197`|
|GET|`/api/admin/feedback`|`list_feedback_tickets:1261`|
|POST|`/api/admin/feedback/{ticket_id}/close`|`close_feedback_ticket:1285`|
|GET|`/api/admin/overview`|`get_admin_overview:1307`|
|GET|`/api/admin/ops/traces`|`list_ops_traces:1389`|
|GET|`/api/admin/ops/traces/{solve_id}`|`get_ops_trace_detail:1404`|

## 备份与恢复

`api/archives.py`

|方法|路径|处理函数及行号|
|---|---|---|
|POST|`/api/admin/archives/export`|`export:126`|
|POST|`/api/admin/archives/restore`|`merge:130`|

## 组卷与批改

`api/exampaper.py`

|方法|路径|处理函数及行号|
|---|---|---|
|POST|`/api/v2/exams`|`assemble:166`|
|GET|`/api/v2/exams`|`history:183`|
|GET|`/api/v2/exams/{pid}`|`detail:198`|
|POST|`/api/v2/exams/{pid}/check`|`check:271`|
|POST|`/api/v2/exams/{pid}/confirm`|`confirm:306`|

## 错题与学习

`api/learning.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/api/v2/learning`|`student:460`|
|GET|`/api/admin/learning`|`parent:468`|
|POST|`/api/v2/learning/{mid}/notes`|`annotate:513`|
|POST|`/api/v2/learning/{mid}/similar`|`confirm:523`|
|POST|`/api/v2/learning/{mid}/attempts`|`respond:572`|
|GET|`/api/v2/learning/{mid}/practice`|`practice:601`|
|POST|`/api/v2/learning/{mid}/generate`|`generate:651`|

## 传图与设备授权

`api/pair.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/phone`|`phone_page:214`|
|POST|`/api/pair/create`|`create:219`|
|POST|`/api/pair/join`|`join:236`|
|GET|`/api/pair/state`|`state:255`|
|POST|`/api/pair/revoke`|`revoke:261`|
|POST|`/api/pair/upload`|`upload:282`|
|GET|`/api/pair/image/{ident}`|`image:322`|
|POST|`/api/pair/ack`|`ack:331`|
|WEBSOCKET|`/api/pair/ws`|`watch:346`|
|POST|`/api/device/request`|`request_access:439`|
|GET|`/api/device/state`|`device_state:460`|
|GET|`/api/device/list`|`device_list:466`|
|POST|`/api/device/decision`|`decide:474`|

## 求解时限

`api/solve_limits.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/api/admin/solve-limits`|`current_limits:99`|
|PUT|`/api/admin/solve-limits`|`update_limits:110`|

## 语音

`api/speech.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/api/admin/speech`|`admin_settings:126`|
|PUT|`/api/admin/speech`|`save_settings:133`|
|GET|`/api/v2/speech/config`|`speech_settings:154`|
|POST|`/api/admin/speech/preview`|`preview:279`|
|POST|`/api/v2/speech`|`speak:290`|

## 图片资源

`api/v2_assets.py`

|方法|路径|处理函数及行号|
|---|---|---|
|POST|`/api/v2/assets`|`upload_asset:32`|
|GET|`/api/v2/assets/{asset_id}`|`get_asset_bytes:134`|
|DELETE|`/api/v2/assets/{asset_id}`|`delete_asset:191`|

## 考点、图谱与题库

`api/v2_atlas.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/api/v2/atlas/exam-points`|`get_exam_point_starfield:298`|
|GET|`/api/v2/atlas/knowledge-graph`|`get_knowledge_galaxy:532`|
|GET|`/api/v2/atlas/knowledge-nodes/{node_id}/ancestors`|`get_knowledge_node_ancestors:918`|
|GET|`/api/v2/questions`|`list_public_questions:970`|
|GET|`/api/v2/questions/{question_id}`|`get_public_question_detail:1154`|
|GET|`/api/v2/atlas/textbooks`|`list_textbook_catalog:1236`|

## 错题本

`api/v2_mistakes.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/api/v2/mistakes`|`list_mistakes:146`|
|POST|`/api/v2/mistakes`|`create_mistake:171`|
|POST|`/api/v2/mistakes/{mistake_id}/attempts`|`add_mistake_attempt:266`|
|GET|`/api/v2/reviews/today`|`get_today_reviews:311`|

## 解题与反馈

`api/v2_solve.py`

|方法|路径|处理函数及行号|
|---|---|---|
|GET|`/api/options`|`get_public_options:353`|
|GET|`/api/read`|`read_asset_perception:373`|
|POST|`/api/v2/solve/stream`|`solve_stream:1095`|
|POST|`/api/v2/solve/text/stream`|`solve_text_stream:1543`|
|GET|`/api/v2/solves/{sid}`|`get_solve_snapshot:1797`|
|POST|`/api/v2/solves/{sid}/cancel`|`cancel_solve:1843`|
|POST|`/api/v2/solves/{sid}/feedback`|`create_whole_feedback_ticket:1875`|
|POST|`/api/v2/solves/{sid}/client-timing`|`report_client_timing:1928`|

## 单步讲解

`api/v2_step_explain.py`

|方法|路径|处理函数及行号|
|---|---|---|
|POST|`/api/v2/telemetry/step-feedback`|`submit_step_feedback:109`|
|POST|`/api/v2/solve/step-explain/stream`|`step_explain_stream:190`|
