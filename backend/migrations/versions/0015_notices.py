"""Notices of a society, and whom each one was meant for"""

from alembic import op

from migrations.support import create_society_table

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA announcements")
    op.execute("GRANT USAGE ON SCHEMA announcements TO app")
    create_society_table(
        "announcements.notice",
        """
        kind text NOT NULL,
        title text NOT NULL,
        body text NOT NULL,
        urgent boolean NOT NULL,
        audience jsonb NOT NULL,
        show_until date NOT NULL,
        status text NOT NULL,
        submitted_at timestamptz,
        submitted_by uuid,
        reject_reason text,
        published_at timestamptz,
        published_by uuid,
        send_at timestamptz,
        sent_at timestamptz,
        withdrawn_at timestamptz,
        withdrawn_by uuid,
        withdraw_reason text,
        CONSTRAINT ck_notice_kind
            CHECK (kind IN ('general', 'service', 'meeting', 'event', 'emergency')),
        CONSTRAINT ck_notice_status CHECK (status IN ('draft', 'submitted', 'scheduled', 'sent',
            'failed', 'withdrawn', 'discarded')),
        CONSTRAINT ck_notice_published
            CHECK (status NOT IN ('scheduled', 'sent', 'failed', 'withdrawn')
                OR (send_at IS NOT NULL AND published_by IS NOT NULL)),
        CONSTRAINT ck_notice_sent CHECK (status <> 'sent' OR sent_at IS NOT NULL),
        CONSTRAINT ck_notice_withdrawn
            CHECK ((status = 'withdrawn') = (withdraw_reason IS NOT NULL)),
        CONSTRAINT ck_notice_urgent CHECK (NOT urgent OR kind IN ('service', 'emergency'))
        """,
        edited="kind, title, body, urgent, audience, show_until, status, submitted_at,"
        " submitted_by, reject_reason, published_at, published_by, send_at, sent_at,"
        " withdrawn_at, withdrawn_by, withdraw_reason",
    )
    op.execute("CREATE INDEX ix_notice_status ON announcements.notice (society_id, status, id)")
    create_society_table(
        "announcements.recipient",
        """
        notice_id uuid NOT NULL,
        user_account_id uuid,
        party_id uuid,
        flats text,
        CONSTRAINT fk_recipient_notice FOREIGN KEY (society_id, notice_id)
            REFERENCES announcements.notice (society_id, id),
        CONSTRAINT fk_recipient_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_recipient_who CHECK (num_nonnulls(user_account_id, party_id) = 1),
        CONSTRAINT uq_recipient_who
            UNIQUE NULLS NOT DISTINCT (society_id, notice_id, user_account_id, party_id)
        """,
    )
    op.execute("""
        CREATE INDEX ix_recipient_user_account_id
        ON announcements.recipient (society_id, user_account_id, notice_id)
        WHERE user_account_id IS NOT NULL
    """)
    op.execute("""
        CREATE INDEX ix_recipient_notice_id
        ON announcements.recipient (society_id, notice_id, id)
    """)

    # What people were told stays as it was, also for somebody with direct access to the table.
    op.execute("""
        CREATE FUNCTION announcements.keep_text() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'A notice that was sent never changes'
                USING ERRCODE = 'restrict_violation';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER keeps_its_text BEFORE UPDATE ON announcements.notice
        FOR EACH ROW WHEN (OLD.sent_at IS NOT NULL
            AND (NEW.kind, NEW.title, NEW.body, NEW.audience, NEW.sent_at)
            IS DISTINCT FROM (OLD.kind, OLD.title, OLD.body, OLD.audience, OLD.sent_at))
        EXECUTE FUNCTION announcements.keep_text()
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
