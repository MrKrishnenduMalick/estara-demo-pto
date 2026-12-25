"""Runs migrations as the schema owner (MIGRATION_DATABASE_URL), never as the app role."""
import os

from alembic import context
from sqlalchemy import create_engine

raw_url = os.environ.get("MIGRATION_DATABASE_URL", "").strip()
if not raw_url.startswith(("postgresql://", "postgres://")):
    raise RuntimeError(
        "MIGRATION_DATABASE_URL is missing or invalid. Enter only the Supabase "
        "PostgreSQL connection URI; do not include MIGRATION_DATABASE_URL= or quotes."
    )
url = raw_url.replace("postgres://", "postgresql://").replace("postgresql://", "postgresql+psycopg://", 1)
with create_engine(url, connect_args={"prepare_threshold": None}).connect() as conn:
    context.configure(connection=conn, target_metadata=None, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()
