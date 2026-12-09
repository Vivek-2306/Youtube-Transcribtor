"""notes.transcript_id and playlist batches"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"

Json = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("notes") as batch:  # SQLite cannot add a foreign key in place
        batch.add_column(sa.Column("transcript_id", sa.String(32)))
        batch.create_foreign_key("fk_notes_transcript_id", "transcripts", ["transcript_id"], ["id"])
    op.create_table(
        "batches",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("playlist_id", sa.String(64), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("truncated", sa.Boolean, nullable=False),
        sa.Column("items", Json, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("batches")
    with op.batch_alter_table("notes") as batch:
        batch.drop_constraint("fk_notes_transcript_id", type_="foreignkey")
        batch.drop_column("transcript_id")
