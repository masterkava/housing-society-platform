"""Uploaded files, and the documents of a society with their versions"""

from alembic import op

from migrations.support import create_society_table

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA documents")
    op.execute("GRANT USAGE ON SCHEMA documents TO app")

    create_society_table(
        "documents.stored_file",
        """
        file_name text NOT NULL,
        content_type text NOT NULL,
        size integer NOT NULL,
        status text NOT NULL,
        refusal text,
        checksum text,
        created_at timestamptz NOT NULL,
        created_by uuid,
        checked_at timestamptz,
        used_for text,
        CONSTRAINT ck_stored_file_status CHECK (status IN ('pending', 'ready', 'refused')),
        CONSTRAINT ck_stored_file_size CHECK (size > 0),
        CONSTRAINT ck_stored_file_checksum
            CHECK ((status = 'ready') = (checksum IS NOT NULL)),
        CONSTRAINT ck_stored_file_refusal
            CHECK ((status = 'refused') = (refusal IS NOT NULL)),
        CONSTRAINT ck_stored_file_used CHECK (used_for IS NULL OR status = 'ready')
        """,
    )
    op.execute("""
        GRANT UPDATE (status, refusal, checksum, checked_at, used_for)
        ON documents.stored_file TO app
    """)
    op.execute("""
        CREATE INDEX ix_stored_file_created_by
        ON documents.stored_file (society_id, created_by, created_at)
    """)

    create_society_table(
        "documents.document",
        """
        title text NOT NULL,
        category text NOT NULL,
        audience text NOT NULL,
        dated_on date,
        note text,
        unit_id uuid,
        tenure_id uuid,
        occupancy_id uuid,
        latest integer NOT NULL,
        withdrawn_at timestamptz,
        withdrawn_reason text,
        CONSTRAINT fk_document_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_document_ownership_tenure FOREIGN KEY (society_id, tenure_id)
            REFERENCES property.ownership_tenure (society_id, id),
        CONSTRAINT fk_document_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT ck_document_category CHECK (category IN ('bye_laws', 'minutes', 'circular',
            'report', 'legal', 'form', 'flat_paper', 'other')),
        CONSTRAINT ck_document_audience CHECK (audience IN ('everyone', 'owners', 'committee',
            'flat_owners', 'flat_home')),
        CONSTRAINT ck_document_unit CHECK (
            (category = 'flat_paper') = (unit_id IS NOT NULL)
            AND (audience IN ('flat_owners', 'flat_home')) = (unit_id IS NOT NULL)),
        CONSTRAINT ck_document_readers CHECK (
            (audience <> 'flat_owners' OR tenure_id IS NOT NULL)
            AND (audience = 'flat_home') = (occupancy_id IS NOT NULL)
            AND (unit_id IS NOT NULL OR tenure_id IS NULL)),
        CONSTRAINT ck_document_latest CHECK (latest > 0),
        CONSTRAINT ck_document_withdrawn
            CHECK ((withdrawn_at IS NULL) = (withdrawn_reason IS NULL))
        """,
        edited="title, category, audience, dated_on, note, latest, withdrawn_at, withdrawn_reason",
    )
    op.execute("CREATE INDEX ix_document_unit_id ON documents.document (society_id, unit_id)")

    create_society_table(
        "documents.document_version",
        """
        document_id uuid NOT NULL,
        number integer NOT NULL,
        file_id uuid NOT NULL,
        change text,
        created_at timestamptz NOT NULL,
        created_by uuid,
        CONSTRAINT fk_document_version_document FOREIGN KEY (society_id, document_id)
            REFERENCES documents.document (society_id, id),
        CONSTRAINT fk_document_version_stored_file FOREIGN KEY (society_id, file_id)
            REFERENCES documents.stored_file (society_id, id),
        CONSTRAINT uq_document_version_number UNIQUE (society_id, document_id, number),
        CONSTRAINT uq_document_version_file_id UNIQUE (society_id, file_id),
        CONSTRAINT ck_document_version_number CHECK (number > 0)
        """,
    )


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
