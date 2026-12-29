"""Society profile, structure, units and measurements, and appointments for one building"""

from alembic import op

from migrations.support import create_society_table

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Lets a rule against overlapping periods also compare ids and texts.
    op.execute("CREATE EXTENSION btree_gist SCHEMA core")
    op.execute("CREATE SCHEMA society")
    op.execute("GRANT USAGE ON SCHEMA society TO app")

    create_society_table(
        "society.society",
        """
        legal_name text NOT NULL,
        registration_number text,
        address text,
        pin_code text,
        pan text,
        gstin text,
        financial_year_start_month integer NOT NULL,
        jurisdiction_key text NOT NULL,
        jurisdiction_version integer NOT NULL,
        CONSTRAINT uq_society_society_id UNIQUE (society_id),
        CONSTRAINT ck_society_financial_year
            CHECK (financial_year_start_month BETWEEN 1 AND 12)
        """,
        edited="legal_name, registration_number, address, pin_code, pan, gstin,"
        " financial_year_start_month, jurisdiction_key, jurisdiction_version",
    )

    create_society_table(
        "society.structure_node",
        """
        parent_id uuid,
        kind text NOT NULL,
        name text NOT NULL,
        sort_key text COLLATE "C" NOT NULL,
        has_lift boolean NOT NULL,
        removed_at timestamptz,
        CONSTRAINT ck_structure_node_kind
            CHECK (kind IN ('phase', 'tower', 'building', 'wing')),
        CONSTRAINT ck_structure_node_parent CHECK (parent_id IS DISTINCT FROM id)
        """,
        edited="parent_id, name, sort_key, has_lift, removed_at",
    )
    op.execute("""
        ALTER TABLE society.structure_node ADD CONSTRAINT fk_structure_node_structure_node
        FOREIGN KEY (society_id, parent_id) REFERENCES society.structure_node (society_id, id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_structure_node_name
        ON society.structure_node (society_id, parent_id, sort_key) NULLS NOT DISTINCT
        WHERE removed_at IS NULL
    """)

    create_society_table(
        "society.unit",
        """
        node_id uuid,
        kind text NOT NULL,
        label text NOT NULL,
        sort_key text COLLATE "C" NOT NULL,
        floor_label text,
        construction_cost numeric(18, 2),
        started_on date,
        ended_on date,
        CONSTRAINT fk_unit_structure_node FOREIGN KEY (society_id, node_id)
            REFERENCES society.structure_node (society_id, id),
        CONSTRAINT ck_unit_kind
            CHECK (kind IN ('flat', 'villa', 'row_house', 'shop', 'office')),
        CONSTRAINT ck_unit_period CHECK (ended_on >= started_on),
        CONSTRAINT ck_unit_construction_cost CHECK (construction_cost >= 0)
        """,
        edited="node_id, kind, label, sort_key, floor_label, construction_cost, started_on,"
        " ended_on",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_unit_label ON society.unit (society_id, sort_key)
        WHERE ended_on IS NULL
    """)
    op.execute("CREATE INDEX ix_unit_node ON society.unit (society_id, node_id, sort_key)")

    create_society_table(
        "society.unit_measurement",
        """
        unit_id uuid NOT NULL,
        kind text NOT NULL,
        value numeric(18, 6) NOT NULL,
        source text NOT NULL,
        period daterange NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        superseded_at timestamptz,
        CONSTRAINT fk_unit_measurement_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT ck_unit_measurement_kind
            CHECK (kind IN ('carpet', 'built_up', 'super_built_up', 'private',
                'undivided_share', 'water_inlets_15_mm', 'water_inlets_20_mm',
                'water_inlets_25_mm')),
        CONSTRAINT ck_unit_measurement_value CHECK (value > 0),
        CONSTRAINT ex_unit_measurement_period EXCLUDE USING gist
            (society_id WITH =, unit_id WITH =, kind WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("GRANT UPDATE (period, superseded_at) ON society.unit_measurement TO app")

    # An appointment may cover one building instead of the whole society.
    op.execute("ALTER TABLE access.role_assignment ADD COLUMN node_id uuid")
    op.execute("""
        ALTER TABLE access.role_assignment ADD CONSTRAINT fk_role_assignment_structure_node
        FOREIGN KEY (society_id, node_id) REFERENCES society.structure_node (society_id, id)
    """)
    op.execute("DROP INDEX access.uq_role_assignment_open")
    op.execute("""
        CREATE UNIQUE INDEX uq_role_assignment_open
        ON access.role_assignment (society_id, membership_id, role, node_id) NULLS NOT DISTINCT
        WHERE status IN ('proposed', 'active')
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
