"""Tenant applications, from the owner's wish to the move-in"""

from alembic import op

from migrations.support import create_society_table

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA residency")
    op.execute("GRANT USAGE ON SCHEMA residency TO app")

    create_society_table(
        "residency.application",
        """
        unit_id uuid NOT NULL,
        tenure_id uuid NOT NULL,
        kind text NOT NULL,
        status text NOT NULL,
        starts_on date NOT NULL,
        ends_on date NOT NULL,
        agreement text,
        children_count integer NOT NULL,
        people jsonb NOT NULL,
        confirmed_at timestamptz,
        confirmation_document text,
        occupancy_id uuid,
        moved_in_on date,
        CONSTRAINT fk_application_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_application_ownership_tenure FOREIGN KEY (society_id, tenure_id)
            REFERENCES property.ownership_tenure (society_id, id),
        CONSTRAINT fk_application_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT ck_application_kind CHECK (kind IN ('let', 'company')),
        CONSTRAINT ck_application_status
            CHECK (status IN ('draft', 'submitted', 'under_verification', 'info_requested',
                'approved', 'rejected', 'moved_in', 'lapsed', 'withdrawn')),
        CONSTRAINT ck_application_term CHECK (ends_on > starts_on),
        CONSTRAINT ck_application_children_count CHECK (children_count BETWEEN 0 AND 30),
        CONSTRAINT ck_application_people CHECK (jsonb_array_length(people) > 0),
        CONSTRAINT ck_application_confirmed
            CHECK (confirmed_at IS NOT NULL OR status IN ('draft', 'submitted', 'withdrawn')),
        CONSTRAINT ck_application_occupancy
            CHECK ((occupancy_id IS NOT NULL) = (status IN ('approved', 'moved_in', 'lapsed')))
        """,
        edited="tenure_id, kind, status, starts_on, ends_on, agreement, children_count, people,"
        " confirmed_at, confirmation_document, occupancy_id, moved_in_on",
    )
    op.execute("CREATE INDEX ix_application_unit_id ON residency.application (society_id, unit_id)")
    op.execute("""
        CREATE INDEX ix_application_status ON residency.application (society_id, status, id)
    """)

    create_society_table(
        "residency.verification_check",
        """
        application_id uuid NOT NULL,
        kind text NOT NULL,
        state text NOT NULL,
        note text,
        updated_at timestamptz NOT NULL,
        updated_by uuid,
        CONSTRAINT fk_verification_check_application FOREIGN KEY (society_id, application_id)
            REFERENCES residency.application (society_id, id),
        CONSTRAINT uq_verification_check_kind UNIQUE (society_id, application_id, kind),
        CONSTRAINT ck_verification_check_kind CHECK (kind IN ('identity', 'agreement', 'police')),
        CONSTRAINT ck_verification_check_state CHECK (state IN ('pending', 'done', 'waived')),
        CONSTRAINT ck_verification_check_waived CHECK (state <> 'waived' OR note IS NOT NULL)
        """,
    )
    op.execute("""
        GRANT UPDATE (state, note, updated_at, updated_by) ON residency.verification_check TO app
    """)

    create_society_table(
        "residency.application_step",
        """
        application_id uuid NOT NULL,
        status text NOT NULL,
        reason text,
        at timestamptz NOT NULL,
        by uuid,
        CONSTRAINT fk_application_step_application FOREIGN KEY (society_id, application_id)
            REFERENCES residency.application (society_id, id)
        """,
    )
    op.execute("""
        CREATE INDEX ix_application_step_application_id
        ON residency.application_step (society_id, application_id)
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
