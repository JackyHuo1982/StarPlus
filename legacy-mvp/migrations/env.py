"""StarPlus programmatic PostgreSQL migration environment."""
from alembic import context

connection = context.config.attributes["connection"]
context.configure(connection=connection, transactional_ddl=True, version_table="starplus_alembic_version")
with context.begin_transaction():
    context.run_migrations()
