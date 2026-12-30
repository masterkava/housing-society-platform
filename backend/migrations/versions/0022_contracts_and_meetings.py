"""Maintenance contracts, and the day and kind of a meeting in its notice"""

from alembic import op

from migrations.support import create_society_table

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA assets")
    op.execute("GRANT USAGE ON SCHEMA assets TO app")
    create_society_table(
        "assets.maintenance_contract",
        """
        kind text NOT NULL,
        covers text NOT NULL,
        vendor_id uuid,
        company text,
        starts_on date NOT NULL,
        ends_on date NOT NULL,
        amount numeric(18, 2),
        note text,
        file_id uuid,
        renews_id uuid,
        reminded_for date,
        closed_at timestamptz,
        closed_by uuid,
        close_reason text,
        CONSTRAINT fk_maintenance_contract_vendor FOREIGN KEY (society_id, vendor_id)
            REFERENCES expenses.vendor (society_id, id),
        CONSTRAINT fk_maintenance_contract_file FOREIGN KEY (society_id, file_id)
            REFERENCES documents.stored_file (society_id, id),
        CONSTRAINT ck_maintenance_contract_kind CHECK (kind IN ('lift', 'water_tank',
            'pest_control', 'fire_safety', 'generator', 'pumps', 'cctv', 'other')),
        CONSTRAINT ck_maintenance_contract_company CHECK (num_nonnulls(vendor_id, company) = 1),
        CONSTRAINT ck_maintenance_contract_term CHECK (ends_on >= starts_on),
        CONSTRAINT ck_maintenance_contract_amount CHECK (amount >= 0),
        CONSTRAINT ck_maintenance_contract_renews CHECK (renews_id <> id),
        CONSTRAINT ck_maintenance_contract_closed
            CHECK ((closed_at IS NULL) = (close_reason IS NULL))
        """,
        edited="kind, covers, vendor_id, company, starts_on, ends_on, amount, note, file_id,"
        " reminded_for, closed_at, closed_by, close_reason",
    )
    op.execute("""
        ALTER TABLE assets.maintenance_contract
        ADD CONSTRAINT fk_maintenance_contract_renews FOREIGN KEY (society_id, renews_id)
            REFERENCES assets.maintenance_contract (society_id, id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_maintenance_contract_renews
        ON assets.maintenance_contract (society_id, renews_id) WHERE closed_at IS NULL
    """)
    op.execute("""
        CREATE INDEX ix_maintenance_contract_ends_on
        ON assets.maintenance_contract (society_id, ends_on, id)
    """)

    # Notices from before this change have neither.
    op.execute("""
        ALTER TABLE announcements.notice
        ADD COLUMN meeting_kind text,
        ADD COLUMN meeting_on date,
        ADD CONSTRAINT ck_notice_meeting_kind
            CHECK (meeting_kind IN ('annual', 'special', 'redevelopment', 'other')),
        ADD CONSTRAINT ck_notice_meeting
            CHECK ((meeting_kind IS NULL) = (meeting_on IS NULL)
                AND (meeting_kind IS NULL OR kind = 'meeting'))
    """)
    op.execute("GRANT UPDATE (meeting_kind, meeting_on) ON announcements.notice TO app")
    op.execute("DROP TRIGGER keeps_its_text ON announcements.notice")
    op.execute("""
        CREATE TRIGGER keeps_its_text BEFORE UPDATE ON announcements.notice
        FOR EACH ROW WHEN (OLD.sent_at IS NOT NULL
            AND (NEW.kind, NEW.title, NEW.body, NEW.audience, NEW.sent_at, NEW.meeting_kind,
                NEW.meeting_on)
            IS DISTINCT FROM (OLD.kind, OLD.title, OLD.body, OLD.audience, OLD.sent_at,
                OLD.meeting_kind, OLD.meeting_on))
        EXECUTE FUNCTION announcements.keep_text()
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
