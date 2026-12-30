"""Consent records, and the deletion of old personal data by a role of its own"""

from alembic import op

from migrations.support import create_society_table

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

# What the role may delete: kind, the column that says how old a row is, and the columns that it
# may read to find it. No name, number or text is among them.
DELETABLE = {
    "visitors.gate_entry": ("visitors", "updated_at", "pass_id, updated_at"),
    "visitors.pass": ("visitors", "updated_at", "valid_until, updated_at"),
    "visitors.helper": ("helpers", "updated_at", "ended_at, updated_at"),
    "visitors.helper_flat": ("helpers", "updated_at", "helper_id, ended_at, updated_at"),
    "visitors.helper_stay": (
        "helpers",
        "updated_at",
        "helper_id, left_at, exit_missed, updated_at",
    ),
    "visitors.incident": ("incidents", "updated_at", "closed_at, updated_at"),
    "residency.application": ("applications", "updated_at", "status, updated_at"),
    "residency.application_step": ("applications", "at", "application_id, at"),
    "residency.verification_check": ("applications", "updated_at", "application_id, updated_at"),
    "notifications.message": ("messages", "created_at", "source_type, created_at"),
    "notifications.delivery": ("messages", "created_at", "message_id, created_at"),
    "core.idempotency_key": ("technical", "expires_at", "expires_at"),
}
# What stays however old it is.
KEPT = {
    "visitors.helper": "OLD.ended_at IS NOT NULL",
    "visitors.helper_flat": "OLD.ended_at IS NULL",
    "visitors.helper_stay": "OLD.left_at IS NULL AND NOT OLD.exit_missed",
    "visitors.incident": "OLD.closed_at IS NULL",
    "residency.application": "OLD.status NOT IN ('draft', 'rejected', 'withdrawn')",
    "notifications.message": "OLD.source_type = 'announcements.notice'",
}


def upgrade() -> None:
    create_society_table(
        "people.consent_record",
        """
        user_account_id uuid NOT NULL,
        purpose text NOT NULL,
        decision text NOT NULL,
        wording_version integer NOT NULL,
        contact_point_id uuid,
        at timestamptz NOT NULL,
        CONSTRAINT fk_consent_record_contact_point FOREIGN KEY (society_id, contact_point_id)
            REFERENCES people.contact_point (society_id, id),
        CONSTRAINT ck_consent_record_purpose
            CHECK (purpose IN ('privacy_notice', 'contact_sharing')),
        CONSTRAINT ck_consent_record_decision
            CHECK (decision IN ('seen', 'given', 'withdrawn')),
        CONSTRAINT ck_consent_record_seen
            CHECK ((purpose = 'privacy_notice') = (decision = 'seen')),
        CONSTRAINT ck_consent_record_contact
            CHECK ((purpose = 'contact_sharing') = (contact_point_id IS NOT NULL)),
        CONSTRAINT ck_consent_record_wording_version CHECK (wording_version > 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_consent_record_user_account_id
        ON people.consent_record (society_id, user_account_id, id)
    """)

    op.execute("CREATE SCHEMA privacy")
    op.execute("GRANT USAGE ON SCHEMA privacy TO app, retention")
    create_society_table(
        "privacy.deletion_rule",
        """
        kind text NOT NULL,
        days integer NOT NULL,
        advice text NOT NULL,
        status text NOT NULL,
        proposed_at timestamptz NOT NULL,
        proposed_by uuid NOT NULL,
        decided_at timestamptz,
        decided_by uuid,
        ended_at timestamptz,
        ended_by uuid,
        end_reason text,
        next_round_at timestamptz,
        CONSTRAINT ck_deletion_rule_kind CHECK (
            kind IN ('visitors', 'helpers', 'incidents', 'applications', 'messages', 'technical')),
        CONSTRAINT ck_deletion_rule_days CHECK (days BETWEEN 365 AND 3650),
        CONSTRAINT ck_deletion_rule_status CHECK (
            status IN ('proposed', 'active', 'refused', 'stopped', 'replaced')),
        CONSTRAINT ck_deletion_rule_second_person
            CHECK (decided_by IS NULL OR decided_by IS DISTINCT FROM proposed_by),
        CONSTRAINT ck_deletion_rule_decided
            CHECK (status IN ('proposed', 'refused', 'stopped') OR decided_by IS NOT NULL)
        """,
    )
    # Neither the period nor the person who proposed it can be changed afterwards.
    op.execute("""
        GRANT UPDATE (status, decided_at, decided_by, ended_at, ended_by, end_reason,
            next_round_at) ON privacy.deletion_rule TO app
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_deletion_rule_open ON privacy.deletion_rule
        (society_id, kind, status) WHERE status IN ('proposed', 'active')
    """)
    create_society_table(
        "privacy.deletion_run",
        """
        rule_id uuid NOT NULL,
        kind text NOT NULL,
        on_day date NOT NULL,
        older_than timestamptz NOT NULL,
        removed integer NOT NULL,
        finished_at timestamptz NOT NULL,
        CONSTRAINT fk_deletion_run_deletion_rule FOREIGN KEY (society_id, rule_id)
            REFERENCES privacy.deletion_rule (society_id, id),
        CONSTRAINT uq_deletion_run_day UNIQUE (society_id, rule_id, on_day),
        CONSTRAINT ck_deletion_run_removed CHECK (removed >= 0)
        """,
    )

    op.execute("GRANT USAGE ON SCHEMA core, visitors, residency, notifications TO retention")
    op.execute(
        "GRANT SELECT (id, society_id, kind, days, status) ON privacy.deletion_rule TO retention"
    )
    op.execute("GRANT SELECT, INSERT ON privacy.deletion_run TO retention")
    op.execute("GRANT UPDATE (removed, finished_at) ON privacy.deletion_run TO retention")

    # The database looks at the decision and at its own clock, whatever the program asks for.
    op.execute("""
        CREATE FUNCTION privacy.require_old() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            period integer;
        BEGIN
            SELECT days INTO period FROM privacy.deletion_rule
            WHERE society_id = OLD.society_id AND kind = TG_ARGV[0] AND status = 'active';
            IF period IS NULL THEN
                RAISE EXCEPTION 'No active decision to delete %', TG_ARGV[0]
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            IF (to_jsonb(OLD) ->> TG_ARGV[1])::timestamptz >= now() - make_interval(days => period)
            THEN
                RAISE EXCEPTION 'A row of % is not old enough', TG_TABLE_NAME
                    USING ERRCODE = 'insufficient_privilege';
            END IF;
            RETURN OLD;
        END $$
    """)
    op.execute("""
        CREATE FUNCTION privacy.refuse_deletion() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'This row of % is kept', TG_TABLE_NAME
                USING ERRCODE = 'insufficient_privilege';
        END $$
    """)
    for table, (kind, column, readable) in DELETABLE.items():
        op.execute(f"GRANT SELECT (id, society_id, {readable}), DELETE ON {table} TO retention")
        op.execute(f"""
            CREATE TRIGGER require_old BEFORE DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION privacy.require_old('{kind}', '{column}')
        """)
    for table, condition in KEPT.items():
        op.execute(f"""
            CREATE TRIGGER keep BEFORE DELETE ON {table}
            FOR EACH ROW WHEN ({condition}) EXECUTE FUNCTION privacy.refuse_deletion()
        """)

    op.execute("CREATE INDEX ix_gate_entry_pass_id ON visitors.gate_entry (society_id, pass_id)")
    op.execute("CREATE INDEX ix_gate_entry_old ON visitors.gate_entry (society_id, updated_at)")
    op.execute("""
        CREATE INDEX ix_message_created_at ON notifications.message (society_id, created_at)
    """)
    op.execute("""
        CREATE INDEX ix_idempotency_key_expires_at ON core.idempotency_key (society_id, expires_at)
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
