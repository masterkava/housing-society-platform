"""Daily help: maids, cooks and drivers, the flats they work for, and when they came"""

from alembic import op

from migrations.support import create_society_table

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_society_table(
        "visitors.helper",
        """
        number text NOT NULL,
        name text NOT NULL,
        sort_key text COLLATE "C" NOT NULL,
        kind text NOT NULL,
        ended_at timestamptz,
        ended_reason text,
        CONSTRAINT uq_helper_number UNIQUE (society_id, number),
        CONSTRAINT ck_helper_number CHECK (number ~ '^[0-9]{5}$'),
        CONSTRAINT ck_helper_kind
            CHECK (kind IN ('maid', 'cook', 'driver', 'nanny', 'carer', 'car_cleaner', 'other')),
        CONSTRAINT ck_helper_ended CHECK ((ended_at IS NULL) = (ended_reason IS NULL))
        """,
        edited="name, sort_key, kind, ended_at, ended_reason",
    )
    op.execute("CREATE INDEX ix_helper_sort_key ON visitors.helper (society_id, sort_key, id)")

    create_society_table(
        "visitors.helper_flat",
        """
        helper_id uuid NOT NULL,
        unit_id uuid NOT NULL,
        occupancy_id uuid NOT NULL,
        status text NOT NULL,
        tell boolean NOT NULL,
        started_at timestamptz,
        ended_at timestamptz,
        CONSTRAINT fk_helper_flat_helper FOREIGN KEY (society_id, helper_id)
            REFERENCES visitors.helper (society_id, id),
        CONSTRAINT fk_helper_flat_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_helper_flat_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT ck_helper_flat_status
            CHECK (status IN ('proposed', 'active', 'declined', 'ended')),
        CONSTRAINT ck_helper_flat_started
            CHECK ((status IN ('active', 'ended')) = (started_at IS NOT NULL)),
        CONSTRAINT ck_helper_flat_ended
            CHECK ((status IN ('declined', 'ended')) = (ended_at IS NOT NULL))
        """,
        edited="status, tell, started_at, ended_at",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_helper_flat_open
        ON visitors.helper_flat (society_id, helper_id, occupancy_id) WHERE ended_at IS NULL
    """)
    op.execute("""
        CREATE INDEX ix_helper_flat_occupancy_id ON visitors.helper_flat (society_id, occupancy_id)
    """)

    create_society_table(
        "visitors.helper_stay",
        """
        helper_id uuid NOT NULL,
        gate_id uuid,
        entered_at timestamptz NOT NULL,
        left_at timestamptz,
        exit_missed boolean NOT NULL,
        CONSTRAINT fk_helper_stay_helper FOREIGN KEY (society_id, helper_id)
            REFERENCES visitors.helper (society_id, id),
        CONSTRAINT fk_helper_stay_gate FOREIGN KEY (society_id, gate_id)
            REFERENCES visitors.gate (society_id, id),
        CONSTRAINT ck_helper_stay_left CHECK (left_at >= entered_at),
        CONSTRAINT ck_helper_stay_exit_missed CHECK (NOT (exit_missed AND left_at IS NOT NULL))
        """,
        edited="left_at, exit_missed",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_helper_stay_inside ON visitors.helper_stay (society_id, helper_id)
        WHERE left_at IS NULL AND NOT exit_missed
    """)
    op.execute("""
        CREATE INDEX ix_helper_stay_helper_id
        ON visitors.helper_stay (society_id, helper_id, entered_at)
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
