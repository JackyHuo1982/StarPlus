-- StarPlus 1.0 PostgreSQL 16 + pgvector 初始化脚本（强制 LF 换行）
-- 仅在数据库首次初始化时由管理员账号执行，应用运行账号严禁拥有 CREATE EXTENSION 权限

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";
