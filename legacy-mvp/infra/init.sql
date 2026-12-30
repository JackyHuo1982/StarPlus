\set ON_ERROR_STOP on
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;
\set app_password `cat /run/app/password`
CREATE ROLE starplus_app LOGIN PASSWORD :'app_password';
GRANT CONNECT ON DATABASE starplus TO starplus_app;
GRANT USAGE, CREATE ON SCHEMA public TO starplus_app;
