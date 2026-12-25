"""estara_scope"""
import os
from pathlib import Path

from alembic import op
from psycopg import sql

revision, down_revision = "0006", "0005"
SQL = Path(__file__).parents[1] / "sql" / "0006_estara_scope.sql"


def upgrade() -> None:
    cur = op.get_bind().connection.driver_connection.cursor()
    # ESTARA connects as estara_app: it owns nothing and cannot bypass row-level security. The role that earlier
    # versions used loses its rights in 0006_estara_scope.sql.
    verb = "alter" if cur.execute("select 1 from pg_roles where rolname = 'estara_app'").fetchone() else "create"
    cur.execute(sql.SQL(verb + " role estara_app login nobypassrls password {}").format(sql.Literal(os.environ["APP_DB_PASSWORD"])))
    cur.execute("grant usage on schema public to estara_app")
    cur.execute("alter role estara_app set search_path = public, extensions")
    if cur.execute("select 1 from pg_namespace where nspname = 'extensions'").fetchone():
        cur.execute("grant usage on schema extensions to estara_app")
    cur.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("Restore a backup to go back past this version; tenant data would be lost.")
