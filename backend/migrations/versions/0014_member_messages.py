"""Messages of a society to its members, and what became of them"""

from alembic import op

from migrations.support import create_society_table

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT USAGE ON SCHEMA notifications TO app")
    create_society_table(
        "notifications.message",
        """
        template text NOT NULL,
        category text NOT NULL,
        title text NOT NULL,
        body text NOT NULL,
        source_type text NOT NULL,
        source_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        withdrawn_at timestamptz
        """,
    )
    op.execute("GRANT UPDATE (withdrawn_at) ON notifications.message TO app")
    op.execute("CREATE INDEX ix_message_source_id ON notifications.message (society_id, source_id)")
    create_society_table(
        "notifications.delivery",
        """
        message_id uuid NOT NULL,
        user_account_id uuid NOT NULL,
        channel text NOT NULL,
        status text NOT NULL,
        provider text,
        provider_message_id text,
        claimed_at timestamptz,
        created_at timestamptz NOT NULL,
        finished_at timestamptz,
        read_at timestamptz,
        CONSTRAINT fk_delivery_message FOREIGN KEY (society_id, message_id)
            REFERENCES notifications.message (society_id, id),
        CONSTRAINT uq_delivery_person UNIQUE (society_id, message_id, user_account_id, channel),
        CONSTRAINT ck_delivery_channel CHECK (channel IN ('in_app', 'push')),
        CONSTRAINT ck_delivery_status
            CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'cancelled')),
        CONSTRAINT ck_delivery_in_app CHECK (channel <> 'in_app' OR status = 'sent'),
        CONSTRAINT ck_delivery_read CHECK (read_at IS NULL OR channel = 'in_app')
        """,
    )
    op.execute("""
        GRANT UPDATE (status, provider, provider_message_id, claimed_at, finished_at, read_at)
        ON notifications.delivery TO app
    """)
    op.execute("""
        CREATE INDEX ix_delivery_inbox ON notifications.delivery (society_id, user_account_id, id)
        WHERE channel = 'in_app'
    """)
    create_society_table(
        "notifications.preference",
        """
        user_account_id uuid NOT NULL,
        category text NOT NULL,
        push boolean NOT NULL,
        updated_at timestamptz NOT NULL,
        CONSTRAINT uq_preference_category UNIQUE (society_id, user_account_id, category)
        """,
    )
    op.execute("GRANT UPDATE (push, updated_at) ON notifications.preference TO app")


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
