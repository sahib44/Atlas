"""Track campaigns created from the scoped first-wave workflow."""

import sqlalchemy as sa
from alembic import op

revision = "49dcfcde832b"
down_revision = "2e89ae277e91"
branch_labels = None
depends_on = None


def upgrade():
    # Existing campaigns have no reliable type. Never infer one from editable copy.
    op.add_column("campaigns", sa.Column("first_wave", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("campaigns", "first_wave")
