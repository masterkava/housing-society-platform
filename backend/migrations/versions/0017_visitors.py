"""Visitors at the gate: gates, passes, entries and incidents"""

from alembic import op

from migrations.support import create_society_table

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA visitors")
    op.execute("GRANT USAGE ON SCHEMA visitors TO app")

    create_society_table(
        "visitors.gate",
        """
        name text NOT NULL,
        sort_key text COLLATE "C" NOT NULL,
        closed_at timestamptz
        """,
        edited="name, sort_key, closed_at",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_gate_name ON visitors.gate (society_id, sort_key)
        WHERE closed_at IS NULL
    """)

    create_society_table(
        "visitors.gate_rule",
        """
        no_answer text NOT NULL,
        answer_minutes integer NOT NULL,
        CONSTRAINT uq_gate_rule_society_id UNIQUE (society_id),
        CONSTRAINT ck_gate_rule_no_answer CHECK (no_answer IN ('call', 'supervisor', 'refuse')),
        CONSTRAINT ck_gate_rule_answer_minutes CHECK (answer_minutes BETWEEN 1 AND 15)
        """,
        edited="no_answer, answer_minutes",
    )

    create_society_table(
        "visitors.delivery_preference",
        """
        occupancy_id uuid NOT NULL,
        choice text NOT NULL,
        CONSTRAINT fk_delivery_preference_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT uq_delivery_preference_occupancy_id UNIQUE (society_id, occupancy_id),
        CONSTRAINT ck_delivery_preference_choice
            CHECK (choice IN ('ask', 'let_in', 'leave_at_gate'))
        """,
        edited="choice",
    )

    create_society_table(
        "visitors.pass",
        """
        unit_id uuid NOT NULL,
        occupancy_id uuid NOT NULL,
        kind text NOT NULL,
        visitor_name text NOT NULL,
        vehicle_number text,
        people_count integer NOT NULL,
        admitted integer NOT NULL,
        valid_from timestamptz NOT NULL,
        valid_until timestamptz NOT NULL,
        code text NOT NULL,
        status text NOT NULL,
        CONSTRAINT fk_pass_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_pass_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT ck_pass_kind CHECK (kind IN ('guest', 'delivery', 'cab', 'service')),
        CONSTRAINT ck_pass_status CHECK (status IN ('issued', 'used', 'cancelled')),
        CONSTRAINT ck_pass_people_count CHECK (people_count BETWEEN 1 AND 50),
        CONSTRAINT ck_pass_admitted CHECK (admitted BETWEEN 0 AND people_count),
        CONSTRAINT ck_pass_time
            CHECK (valid_until > valid_from AND valid_until - valid_from <= interval '24 hours'),
        CONSTRAINT ck_pass_code CHECK (code ~ '^[0-9]{6}$')
        """,
        edited="admitted, status",
    )
    op.execute("CREATE INDEX ix_pass_occupancy_id ON visitors.pass (society_id, occupancy_id, id)")
    op.execute("""
        CREATE INDEX ix_pass_expected ON visitors.pass (society_id, valid_until)
        WHERE status = 'issued'
    """)

    create_society_table(
        "visitors.gate_entry",
        """
        gate_id uuid,
        unit_id uuid,
        occupancy_id uuid,
        pass_id uuid,
        kind text NOT NULL,
        status text NOT NULL,
        visitor_name text,
        company text,
        people_count integer NOT NULL,
        vehicle_number text,
        answer_by timestamptz,
        basis text,
        reason text,
        answered_by uuid,
        answered_at timestamptz,
        entered_at timestamptz,
        ended_at timestamptz,
        CONSTRAINT fk_gate_entry_gate FOREIGN KEY (society_id, gate_id)
            REFERENCES visitors.gate (society_id, id),
        CONSTRAINT fk_gate_entry_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_gate_entry_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT fk_gate_entry_pass FOREIGN KEY (society_id, pass_id)
            REFERENCES visitors.pass (society_id, id),
        CONSTRAINT ck_gate_entry_kind
            CHECK (kind IN ('guest', 'delivery', 'cab', 'service', 'emergency')),
        CONSTRAINT ck_gate_entry_status
            CHECK (status IN ('waiting', 'unanswered', 'approved', 'keep_parcel', 'refused',
                'at_gate', 'inside', 'left', 'collected', 'gone')),
        CONSTRAINT ck_gate_entry_basis
            CHECK (basis IN ('resident', 'pass', 'choice', 'called', 'supervisor', 'guard',
                'society', 'emergency')),
        CONSTRAINT ck_gate_entry_people_count CHECK (people_count BETWEEN 1 AND 50),
        CONSTRAINT ck_gate_entry_occupancy CHECK (occupancy_id IS NULL OR unit_id IS NOT NULL),
        CONSTRAINT ck_gate_entry_entered
            CHECK ((status IN ('inside', 'left')) = (entered_at IS NOT NULL)),
        CONSTRAINT ck_gate_entry_ground
            CHECK (basis IS NOT NULL OR status IN ('waiting', 'unanswered', 'gone')),
        CONSTRAINT ck_gate_entry_ended
            CHECK ((status IN ('left', 'collected', 'gone')) = (ended_at IS NOT NULL)),
        CONSTRAINT ck_gate_entry_reason
            CHECK (basis IS NULL OR basis NOT IN ('called', 'supervisor') OR reason IS NOT NULL)
        """,
        edited="status, basis, reason, answered_by, answered_at, entered_at, ended_at",
    )
    op.execute("""
        CREATE INDEX ix_gate_entry_open ON visitors.gate_entry (society_id, id)
        WHERE ended_at IS NULL
    """)
    for column in ("occupancy_id", "unit_id"):
        op.execute(f"""
            CREATE INDEX ix_gate_entry_{column} ON visitors.gate_entry (society_id, {column}, id)
        """)
    op.execute("CREATE INDEX ix_gate_entry_ended_at ON visitors.gate_entry (society_id, ended_at)")

    create_society_table(
        "visitors.incident",
        """
        gate_id uuid,
        kind text NOT NULL,
        description text NOT NULL,
        outcome text,
        closed_at timestamptz,
        closed_by uuid,
        CONSTRAINT fk_incident_gate FOREIGN KEY (society_id, gate_id)
            REFERENCES visitors.gate (society_id, id),
        CONSTRAINT ck_incident_kind
            CHECK (kind IN ('stranger', 'theft', 'damage', 'quarrel', 'accident', 'fire_or_gas',
                'other')),
        CONSTRAINT ck_incident_closed CHECK ((closed_at IS NULL) = (outcome IS NULL))
        """,
        edited="outcome, closed_at, closed_by",
    )


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
