"""Scheduled tasks"""

import sqlalchemy as sa
from alembic import op

from hosted_agent.db import UtcDateTime

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "schedules",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("model_id", sa.String(length=100), nullable=False),
        sa.Column("timing", sa.JSON(), nullable=False),
        sa.Column("time_zone", sa.String(length=64), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("paused_until", UtcDateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", UtcDateTime(timezone=True), nullable=True),
        sa.Column("created_at", UtcDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_schedules_next_run_at", "schedules", ["next_run_at"])
    op.create_index("ix_schedules_user_id", "schedules", ["user_id"])
    # Without batch mode, which could rebuild the table on SQLite and take the messages with it.
    op.add_column(
        "conversations",
        sa.Column(
            "schedule_id",
            sa.String(length=32),
            sa.ForeignKey("schedules.id", name="conversations_schedule_id_fkey", ondelete="CASCADE"),
            nullable=True,
        ),
        inline_references=True,
    )
    op.add_column(
        "conversations", sa.Column("unread", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.create_index("ix_conversations_schedule_id", "conversations", ["schedule_id"])


def downgrade() -> None:
    op.drop_index("ix_conversations_schedule_id", "conversations")
    op.drop_column("conversations", "unread")
    op.drop_column("conversations", "schedule_id")
    op.drop_table("schedules")
