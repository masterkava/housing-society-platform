"""Committees, and who holds which office"""

from alembic import op

from migrations.support import create_dated_table, create_society_table

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA committee")
    op.execute("GRANT USAGE ON SCHEMA committee TO app")

    create_society_table(
        "committee.term",
        """
        starts_on date NOT NULL,
        planned_end date,
        basis text NOT NULL,
        document text,
        CONSTRAINT ck_term_basis
            CHECK (basis IN ('first_committee', 'election', 'authority_order')),
        CONSTRAINT ck_term_planned_end CHECK (planned_end > starts_on),
        CONSTRAINT uq_term_starts_on UNIQUE (society_id, starts_on)
        """,
        edited="starts_on, planned_end, basis, document",
    )

    create_dated_table(
        "committee.office_holding",
        """
        term_id uuid NOT NULL,
        party_id uuid NOT NULL,
        office text NOT NULL,
        kind text NOT NULL,
        status text NOT NULL,
        reason text NOT NULL,
        decided_by uuid,
        decided_at timestamptz,
        end_reason text,
        CONSTRAINT fk_office_holding_term FOREIGN KEY (society_id, term_id)
            REFERENCES committee.term (society_id, id),
        CONSTRAINT fk_office_holding_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_office_holding_office
            CHECK (office IN ('chairman', 'secretary', 'treasurer', 'committee_member')),
        CONSTRAINT ck_office_holding_kind CHECK (kind IN ('elected', 'co_opted', 'acting')),
        CONSTRAINT ck_office_holding_acting CHECK (kind <> 'acting' OR NOT upper_inf(period)),
        CONSTRAINT ck_office_holding_status
            CHECK (status IN ('proposed', 'approved', 'rejected', 'withdrawn')),
        CONSTRAINT ck_office_holding_second_person
            CHECK (decided_by IS NULL OR decided_by IS DISTINCT FROM created_by),
        CONSTRAINT ex_office_holding_seat EXCLUDE USING gist
            (society_id WITH =, office WITH =, period WITH &&)
            WHERE (superseded_at IS NULL AND status = 'approved' AND office <> 'committee_member'),
        CONSTRAINT ex_office_holding_person EXCLUDE USING gist
            (society_id WITH =, office WITH =, party_id WITH =, period WITH &&)
            WHERE (superseded_at IS NULL AND status IN ('proposed', 'approved'))
        """,
    )
    op.execute("""
        GRANT UPDATE (status, decided_by, decided_at, end_reason) ON committee.office_holding TO app
    """)
    op.execute("""
        CREATE INDEX ix_office_holding_party_id ON committee.office_holding (society_id, party_id)
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
