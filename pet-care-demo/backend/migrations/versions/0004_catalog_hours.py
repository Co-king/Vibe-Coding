"""Initialize the care catalog and weekly opening hours."""

from datetime import time

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    hours = op.create_table(
        "working_hours",
        sa.Column("weekday", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("opens_at", sa.Time, nullable=False),
        sa.Column("closes_at", sa.Time, nullable=False),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_working_hours_weekday"),
        sa.CheckConstraint("opens_at < closes_at", name="ck_working_hours_interval"),
    )
    op.bulk_insert(
        hours, [{"weekday": day, "opens_at": time(9), "closes_at": time(18)} for day in range(7)]
    )
    for name, price, minutes in [
        ("基础洗护", 88, 60),
        ("毛发修剪造型", 168, 90),
        ("换毛期梳理", 98, 45),
        ("爪垫与指甲护理", 38, 20),
        ("耳部清洁护理", 48, 20),
        ("深层被毛护理", 138, 75),
    ]:
        op.execute(
            sa.text(
                "INSERT INTO services (name, price, duration_minutes) "
                "SELECT :name, :price, :minutes FROM DUAL "
                "WHERE NOT EXISTS (SELECT 1 FROM services WHERE name = :name)"
            ).bindparams(name=name, price=price, minutes=minutes)
        )


def downgrade() -> None:
    # Catalog entries may already be referenced by bookings.
    op.drop_table("working_hours")
