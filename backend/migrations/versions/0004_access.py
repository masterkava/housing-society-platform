"""Memberships, invitations and role assignments, and the first administrator of a society"""

from alembic import op

from migrations.support import protect_bridge_table, protect_society_table

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA access")
    op.execute("GRANT USAGE ON SCHEMA access TO app")

    # Hashes of the phone number and address that the signed-in person has proven.
    op.execute("""
        CREATE FUNCTION core.current_contact_hashes() RETURNS text[]
        LANGUAGE sql STABLE PARALLEL SAFE
        RETURN string_to_array(nullif(current_setting('app.contact_hashes', true), ''), ',')
    """)
    op.execute("GRANT SELECT (phone_hash, email_hash) ON identity.user_account TO app")

    op.execute("""
        CREATE TABLE access.society_membership (
            id uuid CONSTRAINT pk_society_membership PRIMARY KEY,
            society_id uuid NOT NULL,
            user_account_id uuid NOT NULL,
            display_name text NOT NULL,
            started_at timestamptz NOT NULL,
            ended_at timestamptz,
            end_reason text,
            CONSTRAINT uq_society_membership_society_id_id UNIQUE (society_id, id),
            CONSTRAINT uq_society_membership_society_id_user_account_id
                UNIQUE (society_id, user_account_id),
            CONSTRAINT ck_society_membership_ended
                CHECK ((ended_at IS NULL) = (end_reason IS NULL))
        )
    """)
    op.execute("""
        CREATE INDEX ix_society_membership_user_account_id
        ON access.society_membership (user_account_id)
    """)
    protect_bridge_table(
        "access.society_membership",
        app_may="SELECT, INSERT",
        named_person="user_account_id = (SELECT core.current_user_id())",
    )
    op.execute("""
        GRANT UPDATE (display_name, started_at, ended_at, end_reason)
        ON access.society_membership TO app
    """)

    op.execute("""
        CREATE TABLE access.invitation (
            id uuid CONSTRAINT pk_invitation PRIMARY KEY,
            society_id uuid NOT NULL,
            display_name text NOT NULL,
            contact_kind text NOT NULL,
            contact_hash text NOT NULL,
            contact_encrypted text NOT NULL,
            founding boolean NOT NULL,
            status text NOT NULL,
            invited_by uuid,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            closed_at timestamptz,
            CONSTRAINT uq_invitation_society_id_id UNIQUE (society_id, id),
            CONSTRAINT ck_invitation_contact_kind CHECK (contact_kind IN ('phone', 'email')),
            CONSTRAINT ck_invitation_status
                CHECK (status IN ('pending', 'accepted', 'declined', 'cancelled')),
            CONSTRAINT ck_invitation_closed CHECK ((status = 'pending') = (closed_at IS NULL))
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_invitation_pending ON access.invitation (society_id, contact_hash)
        WHERE status = 'pending'
    """)
    op.execute("CREATE INDEX ix_invitation_contact_hash ON access.invitation (contact_hash)")
    protect_bridge_table(
        "access.invitation",
        app_may="SELECT, INSERT",
        named_person="contact_hash = ANY ((SELECT core.current_contact_hashes())::text[])",
    )
    op.execute("GRANT UPDATE (status, closed_at) ON access.invitation TO app")

    op.execute("""
        CREATE TABLE access.role_assignment (
            id uuid CONSTRAINT pk_role_assignment PRIMARY KEY,
            society_id uuid NOT NULL,
            membership_id uuid NOT NULL,
            role text NOT NULL,
            status text NOT NULL,
            reason text NOT NULL,
            proposed_by uuid,
            proposed_at timestamptz NOT NULL,
            decided_by uuid,
            decided_at timestamptz,
            valid_until timestamptz,
            ended_at timestamptz,
            CONSTRAINT uq_role_assignment_society_id_id UNIQUE (society_id, id),
            CONSTRAINT fk_role_assignment_society_membership
                FOREIGN KEY (society_id, membership_id)
                REFERENCES access.society_membership (society_id, id),
            CONSTRAINT ck_role_assignment_status
                CHECK (status IN ('proposed', 'active', 'rejected', 'ended')),
            CONSTRAINT ck_role_assignment_second_person
                CHECK (decided_by IS NULL OR decided_by IS DISTINCT FROM proposed_by),
            CONSTRAINT ck_role_assignment_ended
                CHECK ((status = 'ended') = (ended_at IS NOT NULL))
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_role_assignment_open
        ON access.role_assignment (society_id, membership_id, role)
        WHERE status IN ('proposed', 'active')
    """)
    protect_society_table("access.role_assignment", app_may="SELECT, INSERT")
    op.execute("""
        GRANT UPDATE (status, decided_by, decided_at, ended_at) ON access.role_assignment TO app
    """)

    # People see the names of the societies they belong or are invited to. The inner queries are
    # themselves limited by the policies above.
    op.execute("""
        CREATE POLICY own_memberships ON platform.society_registry FOR SELECT TO app
        USING (society_id IN (
            SELECT m.society_id FROM access.society_membership m
            WHERE m.user_account_id = (SELECT core.current_user_id()) AND m.ended_at IS NULL
        ))
    """)
    op.execute("""
        CREATE POLICY own_invitations ON platform.society_registry FOR SELECT TO app
        USING (society_id IN (
            SELECT i.society_id FROM access.invitation i
            WHERE i.contact_hash = ANY ((SELECT core.current_contact_hashes())::text[])
        ))
    """)

    # The person whom the platform invites to set the society up.
    for column in ("name", "contact_kind", "contact_hash", "contact_encrypted"):
        op.execute(f"ALTER TABLE platform.society_registry ADD COLUMN administrator_{column} text")
    op.execute("""
        ALTER TABLE platform.society_registry ADD CONSTRAINT
        ck_society_registry_administrator_contact_kind
        CHECK (administrator_contact_kind IN ('phone', 'email'))
    """)
    op.execute("""
        ALTER TABLE platform.society_registry ADD CONSTRAINT ck_society_registry_administrator
        CHECK (num_nonnulls(administrator_name, administrator_contact_kind,
            administrator_contact_hash, administrator_contact_encrypted) IN (0, 4))
    """)
    columns = (
        "administrator_name, administrator_contact_kind, administrator_contact_hash,"
        " administrator_contact_encrypted"
    )
    op.execute(f"GRANT SELECT ({columns}) ON platform.society_registry TO app")
    op.execute(f"GRANT UPDATE ({columns}) ON platform.society_registry TO platform")

    # The platform tells a society something by writing an event it cannot read back.
    op.execute("GRANT INSERT ON core.outbox_event TO platform")
    op.execute("""
        CREATE POLICY one_society ON core.outbox_dispatch FOR INSERT TO platform
        WITH CHECK (society_id = (SELECT core.current_society_id()))
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
