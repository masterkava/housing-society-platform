"""Society registry, our own staff and their audit records"""

from alembic import op

from migrations.support import force_row_security, protect_platform_table

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA platform")
    op.execute("GRANT USAGE ON SCHEMA platform TO platform, app")
    op.execute("GRANT USAGE ON SCHEMA audit TO platform")

    op.execute("""
        CREATE TABLE platform.staff_member (
            id uuid CONSTRAINT pk_staff_member PRIMARY KEY,
            subject text NOT NULL CONSTRAINT uq_staff_member_subject UNIQUE,
            display_name text NOT NULL,
            role text NOT NULL,
            created_at timestamptz NOT NULL,
            ended_at timestamptz,
            CONSTRAINT ck_staff_member_role CHECK (role IN ('super_admin', 'operations'))
        )
    """)
    protect_platform_table("platform.staff_member", platform_may="SELECT, INSERT")

    op.execute("""
        CREATE TABLE platform.society_registry (
            society_id uuid CONSTRAINT pk_society_registry PRIMARY KEY,
            name text NOT NULL,
            organisation_type text NOT NULL,
            state_code text NOT NULL,
            status text NOT NULL,
            creation_key text NOT NULL CONSTRAINT uq_society_registry_creation_key UNIQUE,
            version integer NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            activated_at timestamptz,
            CONSTRAINT ck_society_registry_status
                CHECK (status IN ('onboarding', 'active', 'suspended', 'closed')),
            CONSTRAINT ck_society_registry_organisation_type
                CHECK (organisation_type IN ('cooperative_housing_society',
                    'apartment_association', 'gated_community', 'township'))
        )
    """)
    force_row_security("platform.society_registry")
    op.execute("""
        CREATE POLICY platform_all ON platform.society_registry TO platform
        USING (true) WITH CHECK (true)
    """)
    op.execute("""
        CREATE POLICY own_society ON platform.society_registry FOR SELECT TO app
        USING (society_id = (SELECT core.current_society_id()))
    """)
    op.execute("GRANT SELECT, INSERT ON platform.society_registry TO platform")
    op.execute("""
        GRANT UPDATE (status, version, updated_at, activated_at)
        ON platform.society_registry TO platform
    """)
    op.execute("""
        GRANT SELECT (society_id, name, organisation_type, state_code, status)
        ON platform.society_registry TO app
    """)

    op.execute("""
        CREATE TABLE audit.platform_audit_record (
            id uuid CONSTRAINT pk_platform_audit_record PRIMARY KEY,
            occurred_at timestamptz NOT NULL,
            staff_id uuid NOT NULL,
            action text NOT NULL,
            object_type text NOT NULL,
            object_id uuid NOT NULL,
            changes jsonb NOT NULL,
            reason text,
            request_id text NOT NULL,
            digest text NOT NULL
        )
    """)
    # Append only, like the other two.
    protect_platform_table("audit.platform_audit_record", platform_may="SELECT, INSERT")


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
