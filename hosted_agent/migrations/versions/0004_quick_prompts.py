"""Quick prompts"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Without batch mode, which could rebuild the table on SQLite and take the messages with it.
    op.add_column(
        "conversations", sa.Column("quick", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.add_column("conversations", sa.Column("outcome", sa.String(length=16), nullable=True))
    op.add_column("conversations", sa.Column("note", sa.Text(), server_default="", nullable=False))


def downgrade() -> None:
    op.drop_column("conversations", "note")
    op.drop_column("conversations", "outcome")
    op.drop_column("conversations", "quick")
