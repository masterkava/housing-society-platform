"""Complaints with their timeline and photos, and what each society decided about their times"""

from alembic import op

from migrations.support import create_society_table

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

CATEGORIES = """
    CHECK (category IN ('plumbing', 'electrical', 'lift', 'water', 'building', 'cleaning',
        'security', 'parking', 'neighbours', 'other'))
"""


def upgrade() -> None:
    op.execute("CREATE SCHEMA complaints")
    op.execute("GRANT USAGE ON SCHEMA complaints TO app")

    create_society_table(
        "complaints.category_rule",
        f"""
        category text NOT NULL,
        normal_hours integer NOT NULL,
        urgent_hours integer NOT NULL,
        assignee_id uuid,
        CONSTRAINT uq_category_rule_category UNIQUE (society_id, category),
        CONSTRAINT ck_category_rule_category {CATEGORIES},
        CONSTRAINT ck_category_rule_hours
            CHECK (urgent_hours > 0 AND normal_hours >= urgent_hours)
        """,
        edited="normal_hours, urgent_hours, assignee_id",
    )

    create_society_table(
        "complaints.complaint",
        f"""
        year integer NOT NULL,
        serial integer NOT NULL,
        title text NOT NULL,
        details text,
        category text NOT NULL,
        priority text NOT NULL,
        place text NOT NULL,
        location text,
        unit_id uuid,
        node_id uuid,
        occupancy_id uuid,
        tenure_id uuid,
        by_office boolean NOT NULL,
        status text NOT NULL,
        assignee_id uuid,
        helper text,
        counted_from timestamptz NOT NULL,
        due_at timestamptz NOT NULL,
        escalated_at timestamptz,
        resolved_at timestamptz,
        closed_at timestamptz,
        outcome text,
        rating integer,
        CONSTRAINT uq_complaint_serial UNIQUE (society_id, year, serial),
        CONSTRAINT fk_complaint_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_complaint_structure_node FOREIGN KEY (society_id, node_id)
            REFERENCES society.structure_node (society_id, id),
        CONSTRAINT fk_complaint_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT fk_complaint_ownership_tenure FOREIGN KEY (society_id, tenure_id)
            REFERENCES property.ownership_tenure (society_id, id),
        CONSTRAINT ck_complaint_category {CATEGORIES},
        CONSTRAINT ck_complaint_priority CHECK (priority IN ('normal', 'urgent')),
        CONSTRAINT ck_complaint_place CHECK (place = 'society'
            OR (place = 'home' AND unit_id IS NOT NULL)
            OR (place = 'building' AND node_id IS NOT NULL)),
        CONSTRAINT ck_complaint_status CHECK (status IN ('open', 'assigned', 'in_progress',
            'on_hold', 'resolved', 'closed', 'reopened')),
        CONSTRAINT ck_complaint_assignee
            CHECK (status NOT IN ('assigned', 'in_progress') OR assignee_id IS NOT NULL),
        CONSTRAINT ck_complaint_resolved
            CHECK (status <> 'resolved' OR resolved_at IS NOT NULL),
        CONSTRAINT ck_complaint_closed CHECK (
            (status = 'closed') = (closed_at IS NOT NULL)
            AND (status = 'closed') = (outcome IS NOT NULL)),
        CONSTRAINT ck_complaint_outcome
            CHECK (outcome IN ('done', 'declined', 'withdrawn')),
        CONSTRAINT ck_complaint_rating
            CHECK (rating IS NULL OR (rating BETWEEN 1 AND 5 AND outcome = 'done')),
        CONSTRAINT ck_complaint_serial CHECK (serial > 0)
        """,
        edited="category, priority, tenure_id, status, assignee_id, helper, counted_from, due_at,"
        " escalated_at, resolved_at, closed_at, outcome, rating",
    )
    op.execute("""
        CREATE INDEX ix_complaint_active ON complaints.complaint (society_id, due_at, id)
        WHERE status NOT IN ('resolved', 'closed')
    """)
    for columns in ("created_by, id", "occupancy_id", "unit_id", "assignee_id"):
        name = columns.partition(",")[0]
        op.execute(
            f"CREATE INDEX ix_complaint_{name} ON complaints.complaint (society_id, {columns})"
        )

    create_society_table(
        "complaints.complaint_event",
        """
        complaint_id uuid NOT NULL,
        kind text NOT NULL,
        note text,
        internal boolean NOT NULL,
        assignee_id uuid,
        helper text,
        until date,
        rating integer,
        created_at timestamptz NOT NULL,
        created_by uuid,
        CONSTRAINT fk_complaint_event_complaint FOREIGN KEY (society_id, complaint_id)
            REFERENCES complaints.complaint (society_id, id),
        CONSTRAINT ck_complaint_event_kind CHECK (kind IN ('raised', 'assigned', 'started',
            'held', 'resolved', 'confirmed', 'closed', 'lapsed', 'reopened', 'withdrawn',
            'escalated', 'changed', 'shared', 'comment')),
        CONSTRAINT ck_complaint_event_internal CHECK (NOT internal OR kind = 'comment'),
        CONSTRAINT ck_complaint_event_rating CHECK (rating BETWEEN 1 AND 5)
        """,
    )
    op.execute("""
        CREATE INDEX ix_complaint_event_complaint_id
        ON complaints.complaint_event (society_id, complaint_id, id)
    """)

    create_society_table(
        "complaints.complaint_photo",
        """
        event_id uuid NOT NULL,
        file_id uuid NOT NULL,
        CONSTRAINT fk_complaint_photo_complaint_event FOREIGN KEY (society_id, event_id)
            REFERENCES complaints.complaint_event (society_id, id),
        CONSTRAINT fk_complaint_photo_stored_file FOREIGN KEY (society_id, file_id)
            REFERENCES documents.stored_file (society_id, id),
        CONSTRAINT uq_complaint_photo_file_id UNIQUE (society_id, file_id)
        """,
    )
    op.execute("""
        CREATE INDEX ix_complaint_photo_event_id
        ON complaints.complaint_photo (society_id, event_id)
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
