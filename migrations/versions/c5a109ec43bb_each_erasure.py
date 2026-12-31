"""Allow multiple audit entries per owner without adding any new content."""

from alembic import op

revision = "c5a109ec43bb"
down_revision = "9c31a7871fa2"


def upgrade():
    op.drop_constraint("erase_audit_pkey", "erase_audit", type_="primary")
    op.create_primary_key("erase_audit_pkey", "erase_audit", ["user_id", "erased_at"])


def downgrade():
    # PostgreSQL will refuse this downgrade if preserving the records requires both keys.
    op.drop_constraint("erase_audit_pkey", "erase_audit", type_="primary")
    op.create_primary_key("erase_audit_pkey", "erase_audit", ["user_id"])
