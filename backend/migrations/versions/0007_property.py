"""Who owns, lives in and is a member for each flat, with parking and vehicles"""

from alembic import op

from migrations.support import create_dated_table, create_society_table

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA property")
    op.execute("GRANT USAGE ON SCHEMA property TO app")

    create_dated_table(
        "property.ownership_tenure",
        """
        unit_id uuid NOT NULL,
        basis text NOT NULL,
        document text,
        shares_stated boolean NOT NULL,
        primary_party_id uuid NOT NULL,
        CONSTRAINT fk_ownership_tenure_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_ownership_tenure_party FOREIGN KEY (society_id, primary_party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_ownership_tenure_basis
            CHECK (basis IN ('first_sale', 'resale', 'gift', 'inheritance', 'nomination',
                'court_order', 'other', 'unknown')),
        CONSTRAINT ex_ownership_tenure_period EXCLUDE USING gist
            (society_id WITH =, unit_id WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )

    create_society_table(
        "property.ownership_share",
        """
        tenure_id uuid NOT NULL,
        party_id uuid NOT NULL,
        position integer NOT NULL,
        numerator integer,
        denominator integer,
        CONSTRAINT fk_ownership_share_ownership_tenure FOREIGN KEY (society_id, tenure_id)
            REFERENCES property.ownership_tenure (society_id, id),
        CONSTRAINT fk_ownership_share_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_ownership_share_stated CHECK ((numerator IS NULL) = (denominator IS NULL)),
        CONSTRAINT ck_ownership_share_value CHECK (numerator > 0 AND numerator <= denominator),
        CONSTRAINT uq_ownership_share_party UNIQUE (society_id, tenure_id, party_id)
        """,
    )
    op.execute("""
        CREATE INDEX ix_ownership_share_party_id
        ON property.ownership_share (society_id, party_id)
    """)

    create_dated_table(
        "property.member_record",
        """
        unit_id uuid NOT NULL,
        party_id uuid NOT NULL,
        class text NOT NULL,
        register_number text NOT NULL,
        sort_key text COLLATE "C" NOT NULL,
        holder_order integer NOT NULL,
        end_reason text,
        CONSTRAINT fk_member_record_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_member_record_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_member_record_class
            CHECK (class IN ('member', 'joint', 'associate', 'provisional')),
        CONSTRAINT ck_member_record_holder_order CHECK (holder_order > 0),
        CONSTRAINT ex_member_record_period EXCLUDE USING gist
            (society_id WITH =, unit_id WITH =, holder_order WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("""
        CREATE INDEX ix_member_record_sort_key
        ON property.member_record (society_id, sort_key, id)
    """)
    op.execute("""
        CREATE INDEX ix_member_record_party_id
        ON property.member_record (society_id, party_id)
    """)
    op.execute("GRANT UPDATE (end_reason) ON property.member_record TO app")

    create_dated_table(
        "property.share_certificate",
        """
        unit_id uuid NOT NULL,
        number text NOT NULL,
        shares integer NOT NULL,
        first_share integer,
        last_share integer,
        ended_as text,
        end_reason text,
        CONSTRAINT fk_share_certificate_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT ck_share_certificate_shares CHECK (shares > 0),
        CONSTRAINT ck_share_certificate_numbers
            CHECK (num_nulls(first_share,
                last_share) <> 1 AND last_share - first_share + 1 = shares),
        CONSTRAINT ck_share_certificate_ended_as
            CHECK (ended_as IN ('transferred', 'replaced', 'entered_wrongly')),
        CONSTRAINT ex_share_certificate_period EXCLUDE USING gist
            (society_id WITH =, number WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("""
        CREATE INDEX ix_share_certificate_unit_id
        ON property.share_certificate (society_id, unit_id)
    """)
    op.execute("GRANT UPDATE (ended_as, end_reason) ON property.share_certificate TO app")

    create_society_table(
        "property.share_certificate_holder",
        """
        certificate_id uuid NOT NULL,
        position integer NOT NULL,
        party_id uuid NOT NULL,
        CONSTRAINT fk_share_certificate_holder_share_certificate
            FOREIGN KEY (society_id, certificate_id)
            REFERENCES property.share_certificate (society_id, id),
        CONSTRAINT fk_share_certificate_holder_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_share_certificate_holder_position CHECK (position > 0),
        CONSTRAINT uq_share_certificate_holder_position
            UNIQUE (society_id, certificate_id, position),
        CONSTRAINT uq_share_certificate_holder_party UNIQUE (society_id, certificate_id, party_id)
        """,
    )

    create_dated_table(
        "property.occupancy",
        """
        unit_id uuid NOT NULL,
        kind text NOT NULL,
        household integer NOT NULL,
        primary_party_id uuid NOT NULL,
        children_count integer NOT NULL,
        end_reason text,
        CONSTRAINT fk_occupancy_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT fk_occupancy_party FOREIGN KEY (society_id, primary_party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_occupancy_kind CHECK (kind IN ('owner', 'let', 'company', 'caretaker')),
        CONSTRAINT ck_occupancy_household CHECK (household BETWEEN 1 AND 9),
        CONSTRAINT ck_occupancy_children_count CHECK (children_count BETWEEN 0 AND 30),
        CONSTRAINT ex_occupancy_period EXCLUDE USING gist
            (society_id WITH =, unit_id WITH =, household WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("""
        CREATE INDEX ix_occupancy_primary_party_id
        ON property.occupancy (society_id, primary_party_id)
    """)
    op.execute("GRANT UPDATE (children_count, end_reason) ON property.occupancy TO app")

    create_dated_table(
        "property.occupant",
        """
        occupancy_id uuid NOT NULL,
        party_id uuid NOT NULL,
        relationship text NOT NULL,
        CONSTRAINT fk_occupant_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT fk_occupant_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_occupant_relationship
            CHECK (relationship IN ('primary', 'co_owner', 'co_tenant', 'spouse', 'parent',
                'adult_child', 'sibling', 'relative', 'employee', 'other')),
        CONSTRAINT ex_occupant_period EXCLUDE USING gist
            (society_id WITH =, occupancy_id WITH =, party_id WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("""
        CREATE INDEX ix_occupant_party_id
        ON property.occupant (society_id, party_id)
    """)

    create_society_table(
        "property.lease",
        """
        occupancy_id uuid NOT NULL,
        term daterange NOT NULL,
        document text,
        police_check text NOT NULL,
        CONSTRAINT fk_lease_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT ck_lease_police_check
            CHECK (police_check IN ('not_started', 'submitted', 'verified')),
        CONSTRAINT ck_lease_term CHECK (NOT isempty(term)),
        CONSTRAINT uq_lease_occupancy_id UNIQUE (society_id, occupancy_id)
        """,
        edited="term, document, police_check",
    )

    create_dated_table(
        "property.unit_delegation",
        """
        occupancy_id uuid NOT NULL,
        party_id uuid NOT NULL,
        power text NOT NULL,
        CONSTRAINT fk_unit_delegation_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT fk_unit_delegation_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_unit_delegation_power
            CHECK (power IN ('manage_household', 'manage_vehicles')),
        CONSTRAINT ex_unit_delegation_period EXCLUDE USING gist
            (society_id WITH =, occupancy_id WITH =, party_id WITH =, power WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("""
        CREATE INDEX ix_unit_delegation_party_id
        ON property.unit_delegation (society_id, party_id)
    """)

    create_dated_table(
        "property.vehicle",
        """
        occupancy_id uuid NOT NULL,
        kind text NOT NULL,
        registration_number text NOT NULL,
        CONSTRAINT fk_vehicle_occupancy FOREIGN KEY (society_id, occupancy_id)
            REFERENCES property.occupancy (society_id, id),
        CONSTRAINT ck_vehicle_kind CHECK (kind IN ('car', 'two_wheeler', 'bicycle', 'other')),
        CONSTRAINT ex_vehicle_period EXCLUDE USING gist
            (society_id WITH =, registration_number WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("""
        CREATE INDEX ix_vehicle_occupancy_id
        ON property.vehicle (society_id, occupancy_id)
    """)

    create_society_table(
        "property.parking_slot",
        """
        node_id uuid,
        label text NOT NULL,
        sort_key text COLLATE "C" NOT NULL,
        kind text NOT NULL,
        removed_at timestamptz,
        CONSTRAINT fk_parking_slot_structure_node FOREIGN KEY (society_id, node_id)
            REFERENCES society.structure_node (society_id, id),
        CONSTRAINT ck_parking_slot_kind CHECK (kind IN ('covered', 'open', 'stilt', 'basement'))
        """,
        edited="node_id, label, sort_key, kind, removed_at",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_parking_slot_label
        ON property.parking_slot (society_id, sort_key) WHERE removed_at IS NULL
    """)

    create_dated_table(
        "property.parking_allotment",
        """
        slot_id uuid NOT NULL,
        unit_id uuid NOT NULL,
        CONSTRAINT fk_parking_allotment_parking_slot FOREIGN KEY (society_id, slot_id)
            REFERENCES property.parking_slot (society_id, id),
        CONSTRAINT fk_parking_allotment_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT ex_parking_allotment_period EXCLUDE USING gist
            (society_id WITH =, slot_id WITH =, period WITH &&)
            WHERE (superseded_at IS NULL)
        """,
    )
    op.execute("""
        CREATE INDEX ix_parking_allotment_unit_id
        ON property.parking_allotment (society_id, unit_id)
    """)

    create_society_table(
        "property.register_confirmation",
        """
        part text NOT NULL,
        records integer NOT NULL,
        note text,
        confirmed_at timestamptz NOT NULL,
        confirmed_by uuid,
        CONSTRAINT ck_register_confirmation_part
            CHECK (part IN ('owners', 'residents', 'members', 'parking'))
        """,
    )
    op.execute("""
        CREATE INDEX ix_register_confirmation_part
        ON property.register_confirmation (society_id, part, id)
    """)

    # The database itself refuses shares that do not make one whole. It looks at the end of the
    # transaction, when all of them are there.
    op.execute("""
        CREATE FUNCTION property.check_shares() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            tenure uuid := CASE TG_TABLE_NAME
                WHEN 'ownership_tenure' THEN NEW.id
                ELSE (to_jsonb(NEW) ->> 'tenure_id')::uuid END;
            stated boolean;
            top numeric := 0;
            bottom numeric := 1;
            share record;
            found_any boolean := false;
        BEGIN
            SELECT shares_stated INTO stated FROM property.ownership_tenure
            WHERE society_id = NEW.society_id AND id = tenure;
            FOR share IN SELECT numerator, denominator FROM property.ownership_share
                WHERE society_id = NEW.society_id AND tenure_id = tenure
            LOOP
                found_any := true;
                IF (share.numerator IS NOT NULL) <> stated THEN
                    RAISE EXCEPTION 'shares are stated for some owners only'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF stated THEN
                    top := top * share.denominator + share.numerator * bottom;
                    bottom := bottom * share.denominator;
                END IF;
            END LOOP;
            IF NOT found_any OR (stated AND top <> bottom) THEN
                RAISE EXCEPTION 'shares do not make one whole' USING ERRCODE = 'check_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in ("ownership_tenure", "ownership_share"):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER {table}_adds_up AFTER INSERT ON property.{table}
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
            EXECUTE FUNCTION property.check_shares()
        """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
