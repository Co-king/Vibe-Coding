"""Add veterinary consultations and preventive care to the booking catalog."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, price, minutes in [
        ("全科门诊问诊", 80, 30),
        ("年度基础体格检查", 120, 40),
        ("疫苗接种前健康评估", 60, 20),
        ("皮肤科门诊问诊", 100, 30),
        ("口腔健康检查", 80, 25),
        ("术后复诊评估", 60, 20),
    ]:
        op.execute(
            sa.text(
                "INSERT INTO services (name, price, duration_minutes) "
                "SELECT :name, :price, :minutes FROM DUAL "
                "WHERE NOT EXISTS (SELECT 1 FROM services WHERE name = :name)"
            ).bindparams(name=name, price=price, minutes=minutes)
        )


def downgrade() -> None:
    # Existing bookings and independently maintained catalog entries retain their IDs.
    pass
