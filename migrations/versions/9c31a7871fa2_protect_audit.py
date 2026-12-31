"""Protect the audit from normal mutation and truncation."""

from alembic import op

revision = "9c31a7871fa2"
down_revision = "f95c2a7f09b4"


def upgrade():
    op.execute("""
        CREATE FUNCTION protect_erase_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'The audit is append only';
        END
        $$;
    """)
    op.execute("""
        CREATE TRIGGER immutable_audit BEFORE UPDATE OR DELETE OR TRUNCATE
        ON erase_audit FOR EACH STATEMENT EXECUTE FUNCTION protect_erase_audit()
    """)


def downgrade():
    op.execute("DROP TRIGGER immutable_audit ON erase_audit")
    op.execute("DROP FUNCTION protect_erase_audit()")
