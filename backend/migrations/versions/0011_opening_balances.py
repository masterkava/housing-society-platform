"""Accounts of members, what they owe, and the balances a society brings from its old books"""

from alembic import op

from migrations.support import create_society_table

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA billing")
    op.execute("GRANT USAGE ON SCHEMA billing TO app")

    create_society_table(
        "billing.opening_balance",
        """
        status text NOT NULL,
        interest_known boolean NOT NULL,
        lines jsonb NOT NULL,
        dues jsonb NOT NULL,
        advances jsonb NOT NULL,
        submitted_at timestamptz,
        submitted_by uuid,
        decided_at timestamptz,
        decided_by uuid,
        decision_reason text,
        entry_id uuid,
        CONSTRAINT fk_opening_balance_journal_entry FOREIGN KEY (society_id, entry_id)
            REFERENCES accounting.journal_entry (society_id, id),
        CONSTRAINT uq_opening_balance_society_id UNIQUE (society_id),
        CONSTRAINT ck_opening_balance_status CHECK (status IN ('draft', 'submitted', 'posted')),
        CONSTRAINT ck_opening_balance_posted
            CHECK ((status = 'posted') = (entry_id IS NOT NULL)),
        CONSTRAINT ck_opening_balance_second_person CHECK (status <> 'posted'
            OR (decided_by IS DISTINCT FROM submitted_by
                AND decided_by IS DISTINCT FROM updated_by))
        """,
        edited="status, interest_known, lines, dues, advances, submitted_at, submitted_by,"
        " decided_at, decided_by, decision_reason, entry_id",
    )

    create_society_table(
        "billing.receivable_account",
        """
        kind text NOT NULL,
        party_id uuid NOT NULL,
        unit_id uuid,
        opened_on date NOT NULL,
        closed_to_bills_on date,
        created_at timestamptz NOT NULL,
        created_by uuid,
        CONSTRAINT fk_receivable_account_party FOREIGN KEY (society_id, party_id)
            REFERENCES people.party (society_id, id),
        CONSTRAINT fk_receivable_account_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT ck_receivable_account_kind CHECK (kind IN ('member', 'occupant', 'customer')),
        CONSTRAINT ck_receivable_account_unit CHECK (kind = 'customer' OR unit_id IS NOT NULL)
        """,
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_receivable_account_member
        ON billing.receivable_account (society_id, unit_id)
        WHERE kind = 'member' AND closed_to_bills_on IS NULL
    """)

    create_society_table(
        "billing.open_item",
        """
        account_id uuid NOT NULL,
        source_type text NOT NULL,
        source_id uuid NOT NULL,
        reference text,
        due_on date NOT NULL,
        original_due_on date NOT NULL,
        interest_known boolean NOT NULL,
        component_count integer NOT NULL,
        total numeric(18, 2) NOT NULL,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        CONSTRAINT fk_open_item_receivable_account FOREIGN KEY (society_id, account_id)
            REFERENCES billing.receivable_account (society_id, id),
        CONSTRAINT fk_open_item_journal_entry FOREIGN KEY (society_id, entry_id)
            REFERENCES accounting.journal_entry (society_id, id),
        CONSTRAINT ck_open_item_source CHECK (source_type IN ('opening')),
        CONSTRAINT ck_open_item_total CHECK (total > 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_open_item_account_id ON billing.open_item (society_id, account_id, due_on)
    """)
    create_society_table(
        "billing.open_item_component",
        """
        item_id uuid NOT NULL,
        kind text NOT NULL,
        fund_id uuid NOT NULL,
        amount numeric(18, 2) NOT NULL,
        CONSTRAINT fk_open_item_component_open_item FOREIGN KEY (society_id, item_id)
            REFERENCES billing.open_item (society_id, id),
        CONSTRAINT fk_open_item_component_fund FOREIGN KEY (society_id, fund_id)
            REFERENCES accounting.fund (society_id, id),
        CONSTRAINT ck_open_item_component_kind CHECK (kind IN ('principal', 'interest', 'tax')),
        CONSTRAINT ck_open_item_component_amount CHECK (amount > 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_open_item_component_item_id
        ON billing.open_item_component (society_id, item_id)
    """)
    create_society_table(
        "billing.advance",
        """
        account_id uuid NOT NULL,
        source_type text NOT NULL,
        source_id uuid NOT NULL,
        reference text,
        fund_id uuid NOT NULL,
        amount numeric(18, 2) NOT NULL,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        CONSTRAINT fk_advance_receivable_account FOREIGN KEY (society_id, account_id)
            REFERENCES billing.receivable_account (society_id, id),
        CONSTRAINT fk_advance_fund FOREIGN KEY (society_id, fund_id)
            REFERENCES accounting.fund (society_id, id),
        CONSTRAINT fk_advance_journal_entry FOREIGN KEY (society_id, entry_id)
            REFERENCES accounting.journal_entry (society_id, id),
        CONSTRAINT ck_advance_source CHECK (source_type IN ('opening')),
        CONSTRAINT ck_advance_amount CHECK (amount > 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_advance_account_id ON billing.advance (society_id, account_id)
    """)

    # What somebody owed is a fact. Payments and credits are recorded beside it.
    op.execute("""
        CREATE FUNCTION billing.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'What was owed never changes' USING ERRCODE = 'restrict_violation';
        END $$
    """)
    for table in ("open_item", "open_item_component", "advance"):
        op.execute(f"""
            CREATE TRIGGER never_changes BEFORE UPDATE OR DELETE ON billing.{table}
            FOR EACH ROW EXECUTE FUNCTION billing.refuse_change()
        """)
    op.execute("""
        CREATE FUNCTION billing.check_components() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            item uuid := CASE TG_TABLE_NAME WHEN 'open_item' THEN to_jsonb(NEW) ->> 'id'
                ELSE to_jsonb(NEW) ->> 'item_id' END;
        BEGIN
            IF (SELECT ROW(component_count::bigint, total) FROM billing.open_item
                    WHERE society_id = NEW.society_id AND id = item)
                IS DISTINCT FROM (SELECT ROW(count(*), sum(amount)) FROM billing.open_item_component
                    WHERE society_id = NEW.society_id AND item_id = item) THEN
                RAISE EXCEPTION 'The components do not add up or the item is sealed'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in ("open_item", "open_item_component"):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER adds_up AFTER INSERT ON billing.{table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION billing.check_components()
        """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
