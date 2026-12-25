"""platform"""
import os
from pathlib import Path

from alembic import op
from psycopg import sql

revision, down_revision = "0001", None
SQL = Path(__file__).parents[1] / "sql" / "0001_platform.sql"


def upgrade() -> None:
    cur = op.get_bind().connection.driver_connection.cursor()
    # The API connects as voiceos_app: it owns nothing and cannot bypass row-level security.
    password = os.environ["APP_DB_PASSWORD"]
    exists = cur.execute("select 1 from pg_roles where rolname = 'voiceos_app'").fetchone()
    verb = "alter" if exists else "create"
    cur.execute(sql.SQL(verb + " role voiceos_app login nobypassrls password {}").format(sql.Literal(password)))
    cur.execute("grant usage on schema public to voiceos_app")
    # Supabase keeps pgvector and pg_trgm in a schema called "extensions".
    cur.execute("alter role voiceos_app set search_path = public, extensions")
    if cur.execute("select 1 from pg_namespace where nspname = 'extensions'").fetchone():
        cur.execute("grant usage on schema extensions to voiceos_app")
    cur.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("Restore a backup to go back past this version; tenant data would be lost.")
