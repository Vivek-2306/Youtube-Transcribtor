"""initial schema"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None

Json = sa.JSON().with_variant(JSONB(), "postgresql")


def _id():
    return sa.Column("id", sa.String(32), primary_key=True)


def _video():
    return sa.Column("video_id", sa.String(32), sa.ForeignKey("videos.id"), nullable=False, index=True)


def upgrade() -> None:
    op.create_table(
        "videos",
        _id(),
        sa.Column("youtube_id", sa.String(11), nullable=False, unique=True),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("channel", sa.Text, nullable=False),
        sa.Column("duration_sec", sa.Integer, nullable=False),
    )
    op.create_table(
        "transcripts",
        _id(),
        _video(),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("language", sa.String(20), nullable=False),
        sa.Column("is_auto_generated", sa.Boolean, nullable=False),
        sa.Column("has_timestamps", sa.Boolean, nullable=False),
        sa.Column("segments", Json, nullable=False),
    )
    op.create_table(
        "jobs",
        _id(),
        _video(),
        sa.Column("transcript_id", sa.String(32), sa.ForeignKey("transcripts.id")),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("error_code", sa.String(40)),
        sa.Column("error_message", sa.Text),
        sa.Column("notes_id", sa.String(32)),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "notes",
        _id(),
        _video(),
        sa.Column("content", Json, nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("language", sa.String(20), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("prompt_version", sa.String(20), nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    for table in ("notes", "jobs", "transcripts", "videos"):
        op.drop_table(table)
