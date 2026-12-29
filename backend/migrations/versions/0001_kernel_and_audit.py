"""Kernel tables, audit records and their protection"""

from alembic import op

from migrations.support import force_row_security, protect_platform_table, protect_society_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA core")
    op.execute("CREATE SCHEMA audit")
    op.execute("GRANT USAGE ON SCHEMA core TO app, relay, platform")
    op.execute("GRANT USAGE ON SCHEMA audit TO app")

    # An empty setting is what a pooled connection has after an earlier transaction set it.
    op.execute("""
        CREATE FUNCTION core.current_society_id() RETURNS uuid
        LANGUAGE sql STABLE PARALLEL SAFE
        RETURN nullif(current_setting('app.society_id', true), '')::uuid
    """)

    op.execute("""
        CREATE TABLE core.outbox_event (
            id uuid CONSTRAINT pk_outbox_event PRIMARY KEY,
            society_id uuid NOT NULL,
            type text NOT NULL,
            payload jsonb NOT NULL,
            actor_user_id uuid,
            request_id text NOT NULL,
            created_at timestamptz NOT NULL,
            CONSTRAINT uq_outbox_event_society_id_id UNIQUE (society_id, id)
        )
    """)
    protect_society_table("core.outbox_event", app_may="SELECT, INSERT")

    op.execute("""
        CREATE TABLE core.platform_outbox_event (
            id uuid CONSTRAINT pk_platform_outbox_event PRIMARY KEY,
            type text NOT NULL,
            payload jsonb NOT NULL,
            actor_user_id uuid,
            request_id text NOT NULL,
            created_at timestamptz NOT NULL
        )
    """)
    protect_platform_table("core.platform_outbox_event", platform_may="SELECT, INSERT")

    op.execute("""
        CREATE TABLE core.outbox_dispatch (
            event_id uuid CONSTRAINT pk_outbox_dispatch PRIMARY KEY,
            society_id uuid,
            event_type text NOT NULL,
            queue text NOT NULL,
            created_at timestamptz NOT NULL,
            next_attempt_at timestamptz NOT NULL,
            attempts integer NOT NULL DEFAULT 0,
            published_at timestamptz,
            acknowledged_at timestamptz,
            abandoned_at timestamptz,
            CONSTRAINT ck_outbox_dispatch_queue
                CHECK (queue IN ('critical', 'default', 'bulk', 'platform')),
            CONSTRAINT ck_outbox_dispatch_platform_queue
                CHECK ((society_id IS NULL) = (queue = 'platform'))
        )
    """)
    op.execute("CREATE INDEX ix_outbox_dispatch_society_id ON core.outbox_dispatch (society_id)")
    op.execute("""
        CREATE INDEX ix_outbox_dispatch_due ON core.outbox_dispatch (next_attempt_at)
        WHERE acknowledged_at IS NULL AND abandoned_at IS NULL
    """)
    force_row_security("core.outbox_dispatch")
    op.execute("""
        CREATE POLICY own_society ON core.outbox_dispatch TO app
        USING (society_id = (SELECT core.current_society_id()))
        WITH CHECK (society_id = (SELECT core.current_society_id()))
    """)
    op.execute("""
        CREATE POLICY no_society ON core.outbox_dispatch TO platform
        USING (society_id IS NULL) WITH CHECK (society_id IS NULL)
    """)
    op.execute("""
        CREATE POLICY relay_all ON core.outbox_dispatch TO relay USING (true) WITH CHECK (true)
    """)
    op.execute("GRANT SELECT, INSERT ON core.outbox_dispatch TO app, platform")
    op.execute("GRANT UPDATE (acknowledged_at, abandoned_at) ON core.outbox_dispatch TO app")
    op.execute("GRANT UPDATE (acknowledged_at) ON core.outbox_dispatch TO platform")
    op.execute("GRANT SELECT ON core.outbox_dispatch TO relay")
    op.execute("""
        GRANT UPDATE (attempts, next_attempt_at, published_at, abandoned_at)
        ON core.outbox_dispatch TO relay
    """)

    op.execute("""
        CREATE TABLE core.processed_event (
            society_id uuid NOT NULL,
            event_id uuid NOT NULL,
            consumer text NOT NULL,
            processed_at timestamptz NOT NULL,
            CONSTRAINT pk_processed_event PRIMARY KEY (society_id, event_id, consumer),
            CONSTRAINT fk_processed_event_outbox_event
                FOREIGN KEY (society_id, event_id) REFERENCES core.outbox_event (society_id, id)
        )
    """)
    protect_society_table("core.processed_event", app_may="SELECT, INSERT")

    op.execute("""
        CREATE TABLE core.platform_processed_event (
            event_id uuid NOT NULL CONSTRAINT fk_platform_processed_event_platform_outbox_event
                REFERENCES core.platform_outbox_event (id),
            consumer text NOT NULL,
            processed_at timestamptz NOT NULL,
            CONSTRAINT pk_platform_processed_event PRIMARY KEY (event_id, consumer)
        )
    """)
    protect_platform_table("core.platform_processed_event", platform_may="SELECT, INSERT")

    op.execute("""
        CREATE TABLE core.idempotency_key (
            id uuid CONSTRAINT pk_idempotency_key PRIMARY KEY,
            society_id uuid NOT NULL,
            actor_user_id uuid NOT NULL,
            key text NOT NULL,
            request_fingerprint text NOT NULL,
            response jsonb,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            CONSTRAINT uq_idempotency_key_society_id_id UNIQUE (society_id, id),
            CONSTRAINT uq_idempotency_key_society_id_actor_user_id_key
                UNIQUE (society_id, actor_user_id, key)
        )
    """)
    protect_society_table("core.idempotency_key", app_may="SELECT, INSERT, UPDATE")

    op.execute("""
        CREATE TABLE core.job (
            id uuid CONSTRAINT pk_job PRIMARY KEY,
            society_id uuid NOT NULL,
            type text NOT NULL,
            parameters jsonb NOT NULL,
            status text NOT NULL,
            result jsonb,
            error_code text,
            created_by uuid,
            created_at timestamptz NOT NULL,
            finished_at timestamptz,
            CONSTRAINT uq_job_society_id_id UNIQUE (society_id, id),
            CONSTRAINT ck_job_status CHECK (status IN ('queued', 'succeeded', 'failed')),
            CONSTRAINT ck_job_finished CHECK ((status = 'queued') = (finished_at IS NULL))
        )
    """)
    protect_society_table("core.job", app_may="SELECT, INSERT")
    op.execute("GRANT UPDATE (status, result, error_code, finished_at) ON core.job TO app")

    op.execute("""
        CREATE TABLE audit.audit_record (
            id uuid CONSTRAINT pk_audit_record PRIMARY KEY,
            society_id uuid NOT NULL,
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
            CONSTRAINT uq_audit_record_society_id_id UNIQUE (society_id, id),
            CONSTRAINT ck_audit_record_actor
                CHECK ((actor_kind = 'user') = (actor_user_id IS NOT NULL)),
            CONSTRAINT ck_audit_record_actor_kind CHECK (actor_kind IN ('user', 'system'))
        )
    """)
    op.execute("""
        CREATE INDEX ix_audit_record_object
        ON audit.audit_record (society_id, object_type, object_id, id)
    """)
    # Append only: no UPDATE or DELETE for anybody (DATABASE_DESIGN.md section 5, rule 12).
    protect_society_table("audit.audit_record", app_may="SELECT, INSERT")


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
