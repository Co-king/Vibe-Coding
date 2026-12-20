"""Store the active voice appointment models."""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "voice_models",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("stt", sa.String(128), nullable=False),
        sa.Column("llm", sa.String(128), nullable=False),
        sa.Column("tts", sa.String(128), nullable=False),
        sa.Column("voices", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("voice_models")
