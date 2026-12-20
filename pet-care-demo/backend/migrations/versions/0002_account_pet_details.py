"""Add login credentials and pet registration details."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email", sa.String(254), nullable=True))
    op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
    op.create_unique_constraint("uq_users_email", "users", ["email"])
    op.add_column("pets", sa.Column("species", sa.String(40), nullable=True))
    op.add_column("pets", sa.Column("breed", sa.String(80), nullable=True))
    op.add_column("pets", sa.Column("age_years", sa.Numeric(4, 1), nullable=True))


def downgrade() -> None:
    op.drop_column("pets", "age_years")
    op.drop_column("pets", "breed")
    op.drop_column("pets", "species")
    op.drop_constraint("uq_users_email", "users", type_="unique")
    op.drop_column("users", "password_hash")
    op.drop_column("users", "email")
