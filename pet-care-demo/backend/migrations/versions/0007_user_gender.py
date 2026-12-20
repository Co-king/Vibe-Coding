"""Collect gender during registration."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("gender", sa.Enum("男", "女"), nullable=False))


def downgrade() -> None:
    op.drop_column("users", "gender")
