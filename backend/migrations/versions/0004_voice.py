"""voice"""
from pathlib import Path

from alembic import op

revision, down_revision = "0004", '0003'
SQL = Path(__file__).parents[1] / "sql" / "0004_voice.sql"


def upgrade() -> None:
    cur = op.get_bind().connection.driver_connection.cursor()
    cur.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("Restore a backup to go back past this version; tenant data would be lost.")
