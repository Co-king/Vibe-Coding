"""Collect optional call review reasons and comments."""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("call_ratings", sa.Column("tags", sa.JSON(), nullable=True))
    op.add_column("call_ratings", sa.Column("comment", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("call_ratings", "comment")
    op.drop_column("call_ratings", "tags")
