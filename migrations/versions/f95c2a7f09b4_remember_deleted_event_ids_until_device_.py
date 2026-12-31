"""Remember deleted event IDs until device erasure

Revision ID: f95c2a7f09b4
Revises: b0b00bbadaf7
Create Date: 2026-12-31 14:55:48.875925

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f95c2a7f09b4"
down_revision: Union[str, Sequence[str], None] = "b0b00bbadaf7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "removed_sources",
        sa.Column("device_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("device_id", "fingerprint"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("removed_sources")
