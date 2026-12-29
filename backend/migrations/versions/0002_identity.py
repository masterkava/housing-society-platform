"""Sign-in: accounts, credentials, sessions, codes, account messages and account audit"""

from alembic import op

from migrations.support import protect_user_table

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA identity")
    op.execute("CREATE SCHEMA notifications")
    op.execute("GRANT USAGE ON SCHEMA identity TO identity, app")
    op.execute("GRANT USAGE ON SCHEMA notifications, audit TO identity")

    op.execute("""
        CREATE FUNCTION core.current_user_id() RETURNS uuid
        LANGUAGE sql STABLE PARALLEL SAFE
        RETURN nullif(current_setting('app.user_id', true), '')::uuid
    """)

    op.execute("""
        CREATE TABLE identity.user_account (
            id uuid CONSTRAINT pk_user_account PRIMARY KEY,
            phone_hash text,
            phone_encrypted text,
            email_hash text,
            email_encrypted text,
            status text NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL,
            CONSTRAINT ck_user_account_status CHECK (status IN ('active', 'disabled', 'closed')),
            CONSTRAINT ck_user_account_has_contact
                CHECK (phone_hash IS NOT NULL OR email_hash IS NOT NULL),
            CONSTRAINT ck_user_account_phone
                CHECK ((phone_hash IS NULL) = (phone_encrypted IS NULL)),
            CONSTRAINT ck_user_account_email
                CHECK ((email_hash IS NULL) = (email_encrypted IS NULL))
        )
    """)
    for contact in ("phone", "email"):
        op.execute(f"""
            CREATE UNIQUE INDEX uq_user_account_{contact}_hash
            ON identity.user_account ({contact}_hash) WHERE status <> 'closed'
        """)
    protect_user_table(
        "identity.user_account",
        identity_may="SELECT, INSERT",
        app_may="SELECT (id, status)",
        key="id",
    )
    op.execute("""
        GRANT UPDATE (phone_hash, phone_encrypted, email_hash, email_encrypted, status, updated_at)
        ON identity.user_account TO identity
    """)

    op.execute("""
        CREATE TABLE identity.credential (
            id uuid CONSTRAINT pk_credential PRIMARY KEY,
            user_account_id uuid NOT NULL CONSTRAINT fk_credential_user_account
                REFERENCES identity.user_account (id),
            kind text NOT NULL,
            secret text,
            confirmed_at timestamptz,
            last_used_step bigint,
            created_at timestamptz NOT NULL,
            ended_at timestamptz,
            CONSTRAINT ck_credential_kind CHECK (kind IN ('password', 'totp', 'recovery_code')),
            CONSTRAINT ck_credential_ended CHECK ((ended_at IS NULL) = (secret IS NOT NULL))
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_credential_current ON identity.credential (user_account_id, kind)
        WHERE ended_at IS NULL AND kind <> 'recovery_code'
    """)
    op.execute(
        "CREATE INDEX ix_credential_user_account_id ON identity.credential (user_account_id)"
    )
    protect_user_table("identity.credential", identity_may="SELECT, INSERT")
    op.execute("""
        GRANT UPDATE (secret, confirmed_at, last_used_step, ended_at)
        ON identity.credential TO identity
    """)

    op.execute("""
        CREATE TABLE identity.session (
            id uuid CONSTRAINT pk_session PRIMARY KEY,
            user_account_id uuid NOT NULL CONSTRAINT fk_session_user_account
                REFERENCES identity.user_account (id),
            client text NOT NULL,
            device_label text,
            created_at timestamptz NOT NULL,
            second_factor_at timestamptz,
            last_used_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            ended_at timestamptz,
            end_reason text,
            CONSTRAINT ck_session_client CHECK (client IN ('mobile', 'web')),
            CONSTRAINT ck_session_ended CHECK ((ended_at IS NULL) = (end_reason IS NULL))
        )
    """)
    op.execute("CREATE INDEX ix_session_user_account_id ON identity.session (user_account_id, id)")
    protect_user_table(
        "identity.session",
        identity_may="SELECT, INSERT",
        app_may="SELECT (id, user_account_id, created_at, second_factor_at, expires_at, ended_at)",
    )
    op.execute("""
        GRANT UPDATE (second_factor_at, last_used_at, expires_at, ended_at, end_reason)
        ON identity.session TO identity
    """)

    op.execute("""
        CREATE TABLE identity.refresh_token (
            id uuid CONSTRAINT pk_refresh_token PRIMARY KEY,
            user_account_id uuid NOT NULL,
            session_id uuid NOT NULL CONSTRAINT fk_refresh_token_session
                REFERENCES identity.session (id),
            token_hash text NOT NULL CONSTRAINT uq_refresh_token_token_hash UNIQUE,
            previous_id uuid,
            created_at timestamptz NOT NULL,
            used_at timestamptz
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_refresh_token_current ON identity.refresh_token (session_id)
        WHERE used_at IS NULL
    """)
    protect_user_table("identity.refresh_token", identity_may="SELECT, INSERT")
    op.execute("GRANT UPDATE (used_at) ON identity.refresh_token TO identity")

    op.execute("""
        CREATE TABLE identity.otp_challenge (
            id uuid CONSTRAINT pk_otp_challenge PRIMARY KEY,
            user_account_id uuid CONSTRAINT fk_otp_challenge_user_account
                REFERENCES identity.user_account (id),
            purpose text NOT NULL,
            contact_kind text NOT NULL,
            contact_encrypted text NOT NULL,
            code_hash text NOT NULL,
            attempts integer NOT NULL,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            consumed_at timestamptz,
            CONSTRAINT ck_otp_challenge_purpose CHECK (purpose IN ('sign_in', 'contact_change')),
            CONSTRAINT ck_otp_challenge_account
                CHECK ((purpose = 'contact_change') = (user_account_id IS NOT NULL)),
            CONSTRAINT ck_otp_challenge_contact_kind CHECK (contact_kind IN ('phone', 'email'))
        )
    """)
    protect_user_table("identity.otp_challenge", identity_may="SELECT, INSERT")
    op.execute("GRANT UPDATE (attempts, consumed_at) ON identity.otp_challenge TO identity")

    op.execute("""
        CREATE TABLE identity.attempt (
            id uuid CONSTRAINT pk_attempt PRIMARY KEY,
            user_account_id uuid,
            kind text NOT NULL,
            subject_hash text NOT NULL,
            address_hash text NOT NULL,
            succeeded boolean NOT NULL,
            created_at timestamptz NOT NULL,
            CONSTRAINT ck_attempt_kind
                CHECK (kind IN ('code_request', 'password', 'second_factor'))
        )
    """)
    op.execute(
        "CREATE INDEX ix_attempt_subject ON identity.attempt (kind, subject_hash, created_at)"
    )
    op.execute(
        "CREATE INDEX ix_attempt_address ON identity.attempt (kind, address_hash, created_at)"
    )
    op.execute("CREATE INDEX ix_attempt_created_at ON identity.attempt (kind, created_at)")
    protect_user_table("identity.attempt", identity_may="SELECT, INSERT")
    op.execute("GRANT UPDATE (succeeded) ON identity.attempt TO identity")

    op.execute("""
        CREATE TABLE notifications.account_delivery (
            id uuid CONSTRAINT pk_account_delivery PRIMARY KEY,
            user_account_id uuid,
            channel text NOT NULL,
            template text NOT NULL,
            status text NOT NULL,
            provider text,
            provider_message_id text,
            created_at timestamptz NOT NULL,
            finished_at timestamptz,
            CONSTRAINT ck_account_delivery_channel CHECK (channel IN ('sms', 'email')),
            CONSTRAINT ck_account_delivery_status CHECK (status IN ('pending', 'sent', 'failed')),
            CONSTRAINT ck_account_delivery_finished
                CHECK ((status = 'pending') = (finished_at IS NULL))
        )
    """)
    op.execute("""
        CREATE INDEX ix_account_delivery_user_account_id
        ON notifications.account_delivery (user_account_id, id)
    """)
    protect_user_table("notifications.account_delivery", identity_may="SELECT, INSERT")
    op.execute("""
        GRANT UPDATE (status, provider, provider_message_id, finished_at)
        ON notifications.account_delivery TO identity
    """)

    op.execute("""
        CREATE TABLE audit.account_audit_record (
            id uuid CONSTRAINT pk_account_audit_record PRIMARY KEY,
            user_account_id uuid NOT NULL,
            occurred_at timestamptz NOT NULL,
            actor_kind text NOT NULL,
            actor_user_id uuid,
            action text NOT NULL,
            object_type text NOT NULL,
            object_id uuid NOT NULL,
            changes jsonb NOT NULL,
            reason text,
            request_id text NOT NULL,
            digest text NOT NULL,
            CONSTRAINT ck_account_audit_record_actor
                CHECK ((actor_kind = 'user') = (actor_user_id IS NOT NULL)),
            CONSTRAINT ck_account_audit_record_actor_kind CHECK (actor_kind IN ('user', 'system'))
        )
    """)
    op.execute("""
        CREATE INDEX ix_account_audit_record_user
        ON audit.account_audit_record (user_account_id, id)
    """)
    # Append only, like the record of a society.
    protect_user_table("audit.account_audit_record", identity_may="SELECT, INSERT")


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
