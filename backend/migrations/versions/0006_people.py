"""People and organisations of a society, how to reach them, and who acts for whom"""

from alembic import op

from migrations.support import create_society_table

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA people")
    op.execute("GRANT USAGE ON SCHEMA people TO app")

    create_society_table(
        "people.party",
        """
        kind text NOT NULL,
        display_name text NOT NULL,
        sort_key text COLLATE "C" NOT NULL,
        membership_id uuid,
        invitation_id uuid,
        merged_into uuid,
        CONSTRAINT uq_party_society_id_membership_id UNIQUE (society_id, membership_id),
        CONSTRAINT fk_party_society_membership FOREIGN KEY (society_id, membership_id)
            REFERENCES access.society_membership (society_id, id),
        CONSTRAINT fk_party_invitation FOREIGN KEY (society_id, invitation_id)
            REFERENCES access.invitation (society_id, id),
        CONSTRAINT ck_party_kind CHECK (kind IN ('person', 'organisation')),
        CONSTRAINT ck_party_merged_into CHECK (merged_into IS DISTINCT FROM id),
        CONSTRAINT ck_party_merged_login CHECK (merged_into IS NULL OR membership_id IS NULL)
        """,
        edited="kind, display_name, sort_key, membership_id, invitation_id, merged_into",
    )
    op.execute("""
        ALTER TABLE people.party ADD CONSTRAINT fk_party_party
        FOREIGN KEY (society_id, merged_into) REFERENCES people.party (society_id, id)
    """)
    op.execute("CREATE INDEX ix_party_sort_key ON people.party (society_id, sort_key, id)")
    op.execute("CREATE INDEX ix_party_merged_into ON people.party (society_id, merged_into)")
    op.execute("CREATE INDEX ix_party_invitation_id ON people.party (society_id, invitation_id)")

    create_society_table(
        "people.contact_point",
        """
        party_id uuid NOT NULL,
        kind text NOT NULL,
        value_hash text NOT NULL,
        value_encrypted text NOT NULL,
        visibility text NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        removed_at timestamptz,
        CONSTRAINT fk_contact_point_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_contact_point_kind CHECK (kind IN ('phone', 'email')),
        CONSTRAINT ck_contact_point_visibility CHECK (visibility IN ('private', 'committee'))
        """,
    )
    op.execute("GRANT UPDATE (party_id, visibility, removed_at) ON people.contact_point TO app")
    op.execute("""
        CREATE UNIQUE INDEX uq_contact_point_current
        ON people.contact_point (society_id, party_id, value_hash) WHERE removed_at IS NULL
    """)
    op.execute("""
        CREATE INDEX ix_contact_point_value_hash ON people.contact_point (society_id, value_hash)
    """)

    create_society_table(
        "people.representation",
        """
        representative_id uuid NOT NULL,
        represented_id uuid NOT NULL,
        basis text NOT NULL,
        powers text[] NOT NULL,
        document text NOT NULL,
        period daterange NOT NULL,
        status text NOT NULL,
        proposed_by uuid,
        proposed_at timestamptz NOT NULL,
        decided_by uuid,
        decided_at timestamptz,
        ended_at timestamptz,
        CONSTRAINT fk_representation_representative FOREIGN KEY (society_id, representative_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT fk_representation_represented FOREIGN KEY (society_id, represented_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_representation_basis
            CHECK (basis IN ('company_signatory', 'power_of_attorney', 'guardian')),
        CONSTRAINT ck_representation_status
            CHECK (status IN ('proposed', 'active', 'rejected', 'ended')),
        CONSTRAINT ck_representation_two_parties CHECK (representative_id <> represented_id),
        CONSTRAINT ck_representation_powers CHECK (cardinality(powers) > 0),
        CONSTRAINT ck_representation_second_person
            CHECK (decided_by IS NULL OR decided_by IS DISTINCT FROM proposed_by)
        """,
    )
    op.execute("""
        GRANT UPDATE (status, decided_by, decided_at, ended_at) ON people.representation TO app
    """)
    for column in ("representative_id", "represented_id"):
        op.execute(
            f"CREATE INDEX ix_representation_{column}"
            f" ON people.representation (society_id, {column})"
        )

    create_society_table(
        "people.identity_document_ref",
        """
        party_id uuid NOT NULL,
        kind text NOT NULL,
        last_four text NOT NULL,
        verified_at timestamptz NOT NULL,
        verified_by uuid,
        CONSTRAINT fk_identity_document_ref_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT ck_identity_document_ref_kind
            CHECK (kind IN ('pan', 'passport', 'driving_licence', 'voter_id')),
        CONSTRAINT ck_identity_document_ref_last_four CHECK (last_four ~ '^[0-9A-Z]{4}$')
        """,
    )
    op.execute("""
        CREATE INDEX ix_identity_document_ref_party_id
        ON people.identity_document_ref (society_id, party_id)
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
