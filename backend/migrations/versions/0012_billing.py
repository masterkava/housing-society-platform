"""Charges, bill runs, bills, notes, and what settles them"""

from alembic import op

from migrations.support import create_society_table

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

DECIDED = """
        submitted_at timestamptz,
        submitted_by uuid,
        decided_at timestamptz,
        decided_by uuid,
        decision_reason text"""
DECIDED_COLUMNS = "submitted_at, submitted_by, decided_at, decided_by, decision_reason"


def key(table: str, column: str, to: str, name: str | None = None) -> str:
    """A reference to a row of the same society."""
    name = name or f"fk_{table}_{to.partition('.')[2]}"
    return f"CONSTRAINT {name} FOREIGN KEY (society_id, {column}) REFERENCES {to} (society_id, id)"


def upgrade() -> None:
    _rules()
    _runs()
    _bills()
    _what_is_owed()
    _notes()
    _settling()
    _guards()


def _rules() -> None:
    create_society_table(
        "billing.policy",
        """
        number integer NOT NULL,
        starts_on date NOT NULL,
        months integer NOT NULL,
        due_days integer NOT NULL,
        grace_days integer NOT NULL,
        interest_percent numeric(9, 6) NOT NULL,
        settling_order text NOT NULL,
        round_to_rupee boolean NOT NULL,
        gst_method text,
        bounce_charge numeric(18, 2) NOT NULL,
        payment_note text,
        decision text NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        CONSTRAINT uq_policy_number UNIQUE (society_id, number),
        CONSTRAINT ck_policy_months CHECK (months IN (1, 2, 3, 6, 12)),
        CONSTRAINT ck_policy_days
            CHECK (due_days BETWEEN 0 AND 120 AND grace_days BETWEEN 0 AND 120),
        CONSTRAINT ck_policy_interest CHECK (interest_percent BETWEEN 0 AND 100),
        CONSTRAINT ck_policy_settling_order
            CHECK (settling_order IN ('principal_first', 'interest_first')),
        CONSTRAINT ck_policy_gst_method CHECK (gst_method IN ('whole', 'excess')),
        CONSTRAINT ck_policy_bounce_charge CHECK (bounce_charge >= 0)
        """,
    )
    create_society_table(
        "billing.charge_head",
        f"""
        name text NOT NULL,
        purpose text NOT NULL,
        fund_id uuid NOT NULL,
        income_account_id uuid,
        bears_interest boolean NOT NULL,
        counts_for_gst boolean NOT NULL,
        position integer NOT NULL,
        active boolean NOT NULL,
        {key("charge_head", "fund_id", "accounting.fund")},
        {key("charge_head", "income_account_id", "accounting.account")},
        CONSTRAINT uq_charge_head_name UNIQUE (society_id, name),
        CONSTRAINT ck_charge_head_purpose CHECK (purpose IN ('service', 'water', 'parking',
            'sinking_fund', 'repair_fund', 'major_repair', 'non_occupancy', 'other'))
        """,
        edited="name, purpose, fund_id, income_account_id, bears_interest, counts_for_gst,"
        " position, active",
    )
    create_society_table(
        "billing.charge_policy",
        f"""
        head_id uuid NOT NULL,
        starts_on date NOT NULL,
        ends_on date,
        per text NOT NULL,
        rule jsonb NOT NULL,
        applies_to jsonb NOT NULL,
        decision text NOT NULL,
        accepted jsonb NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        {key("charge_policy", "head_id", "billing.charge_head")},
        CONSTRAINT ck_charge_policy_per CHECK (per IN ('month', 'year', 'bill')),
        CONSTRAINT ck_charge_policy_span CHECK (ends_on >= starts_on)
        """,
    )
    op.execute("""
        CREATE INDEX ix_charge_policy_head_id
        ON billing.charge_policy (society_id, head_id, starts_on)
    """)
    create_society_table(
        "billing.reading",
        f"""
        head_id uuid NOT NULL,
        unit_id uuid NOT NULL,
        starts_on date NOT NULL,
        quantity numeric(14, 3) NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        superseded_at timestamptz,
        {key("reading", "head_id", "billing.charge_head")},
        {key("reading", "unit_id", "society.unit")},
        CONSTRAINT ck_reading_quantity CHECK (quantity >= 0)
        """,
    )
    op.execute("GRANT UPDATE (superseded_at) ON billing.reading TO app")
    op.execute("""
        CREATE UNIQUE INDEX uq_reading_current
        ON billing.reading (society_id, head_id, starts_on, unit_id) WHERE superseded_at IS NULL
    """)
    create_society_table(
        "billing.account_tenure",
        f"""
        account_id uuid NOT NULL,
        tenure_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        {key("account_tenure", "account_id", "billing.receivable_account")},
        CONSTRAINT uq_account_tenure_tenure_id UNIQUE (society_id, tenure_id)
        """,
    )
    op.execute("""
        CREATE INDEX ix_account_tenure_account_id
        ON billing.account_tenure (society_id, account_id)
    """)
    op.execute("GRANT UPDATE (party_id, closed_to_bills_on) ON billing.receivable_account TO app")


def _runs() -> None:
    create_society_table(
        "billing.bill_run",
        f"""
        kind text NOT NULL,
        starts_on date NOT NULL,
        months integer NOT NULL,
        bill_date date NOT NULL,
        due_on date NOT NULL,
        policy_id uuid NOT NULL,
        head_ids jsonb NOT NULL,
        left_out jsonb NOT NULL,
        reason text,
        status text NOT NULL,
        attempt integer NOT NULL,
        issued_up_to integer NOT NULL,
        problem text,
        finished_at timestamptz,
        {DECIDED},
        {key("bill_run", "policy_id", "billing.policy")},
        CONSTRAINT ck_bill_run_kind CHECK (kind IN ('regular', 'supplementary')),
        CONSTRAINT ck_bill_run_reason CHECK (kind = 'regular' OR reason IS NOT NULL),
        CONSTRAINT ck_bill_run_months CHECK (months BETWEEN 1 AND 12),
        CONSTRAINT ck_bill_run_due_on CHECK (due_on >= bill_date),
        CONSTRAINT ck_bill_run_status
            CHECK (status IN ('draft', 'submitted', 'issuing', 'issued', 'withdrawn')),
        CONSTRAINT ck_bill_run_second_person CHECK (status NOT IN ('issuing', 'issued')
            OR (decided_by IS DISTINCT FROM submitted_by
                AND decided_by IS DISTINCT FROM created_by
                AND decided_by IS DISTINCT FROM updated_by))
        """,
        edited="bill_date, due_on, head_ids, left_out, reason, policy_id, status, attempt,"
        f" issued_up_to, problem, finished_at, {DECIDED_COLUMNS}",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_bill_run_open ON billing.bill_run (society_id)
        WHERE status IN ('draft', 'submitted', 'issuing')
    """)
    create_society_table(
        "billing.bill_run_item",
        f"""
        run_id uuid NOT NULL,
        attempt integer NOT NULL,
        position integer NOT NULL,
        unit_id uuid NOT NULL,
        account_id uuid,
        lines jsonb NOT NULL,
        charges numeric(18, 2) NOT NULL,
        interest numeric(18, 2) NOT NULL,
        tax numeric(18, 2) NOT NULL,
        total numeric(18, 2) NOT NULL,
        previous numeric(18, 2),
        problems jsonb NOT NULL,
        created_at timestamptz NOT NULL,
        {key("bill_run_item", "run_id", "billing.bill_run")},
        {key("bill_run_item", "unit_id", "society.unit")},
        {key("bill_run_item", "account_id", "billing.receivable_account")},
        CONSTRAINT uq_bill_run_item_unit UNIQUE (society_id, run_id, attempt, unit_id)
        """,
    )


def _bills() -> None:
    create_society_table(
        "billing.invoice",
        f"""
        year_id uuid NOT NULL,
        serial integer NOT NULL,
        number text NOT NULL,
        kind text NOT NULL,
        replaces_id uuid,
        run_id uuid NOT NULL,
        account_id uuid NOT NULL,
        unit_id uuid NOT NULL,
        flat text NOT NULL,
        billed_to text NOT NULL,
        starts_on date NOT NULL,
        ends_on date NOT NULL,
        bill_date date NOT NULL,
        due_on date NOT NULL,
        line_count integer NOT NULL,
        total numeric(18, 2) NOT NULL,
        brought_forward numeric(18, 2) NOT NULL,
        payment_note text,
        policy_id uuid NOT NULL,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        {key("invoice", "year_id", "accounting.financial_year")},
        {key("invoice", "replaces_id", "billing.invoice")},
        {key("invoice", "run_id", "billing.bill_run")},
        {key("invoice", "account_id", "billing.receivable_account")},
        {key("invoice", "unit_id", "society.unit")},
        {key("invoice", "policy_id", "billing.policy")},
        {key("invoice", "entry_id", "accounting.journal_entry")},
        CONSTRAINT uq_invoice_number UNIQUE (society_id, number),
        CONSTRAINT uq_invoice_serial UNIQUE (society_id, year_id, serial),
        CONSTRAINT uq_invoice_run_unit UNIQUE (society_id, run_id, unit_id),
        CONSTRAINT uq_invoice_replaces_id UNIQUE (society_id, replaces_id),
        CONSTRAINT ck_invoice_kind CHECK (kind IN ('regular', 'supplementary', 'replacement')),
        CONSTRAINT ck_invoice_replaces
            CHECK ((kind = 'replacement') = (replaces_id IS NOT NULL)),
        CONSTRAINT ck_invoice_total CHECK (total > 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_invoice_account_id ON billing.invoice (society_id, account_id, bill_date)
    """)
    create_society_table(
        "billing.billed_period",
        f"""
        unit_id uuid NOT NULL,
        head_id uuid NOT NULL,
        invoice_id uuid NOT NULL,
        period daterange NOT NULL,
        released_at timestamptz,
        {key("billed_period", "unit_id", "society.unit")},
        {key("billed_period", "head_id", "billing.charge_head")},
        {key("billed_period", "invoice_id", "billing.invoice")},
        CONSTRAINT ex_billed_period_period EXCLUDE USING gist
            (society_id WITH =, unit_id WITH =, head_id WITH =, period WITH &&)
            WHERE (released_at IS NULL)
        """,
    )
    op.execute("GRANT UPDATE (released_at) ON billing.billed_period TO app")
    op.execute("""
        CREATE INDEX ix_billed_period_invoice_id
        ON billing.billed_period (society_id, invoice_id)
    """)


def _what_is_owed() -> None:
    op.execute("ALTER TABLE billing.open_item DROP CONSTRAINT ck_open_item_source")
    op.execute("""
        ALTER TABLE billing.open_item ADD CONSTRAINT ck_open_item_source
        CHECK (source_type IN ('opening', 'invoice', 'debit_note', 'transfer'))
    """)
    op.execute("ALTER TABLE billing.open_item ADD COLUMN interest_from date")
    # Rows from before are opening balances, which begin with their account.
    op.execute("ALTER TABLE billing.open_item ADD COLUMN entered_on date")
    op.execute("CREATE INDEX ix_open_item_source_id ON billing.open_item (society_id, source_id)")
    # Filled by the statement itself for the rows that exist, so no society has to be entered.
    op.execute(f"""
        ALTER TABLE billing.open_item_component
        ADD COLUMN head_id uuid,
        ADD COLUMN account_id uuid,
        ADD COLUMN bears_interest boolean NOT NULL DEFAULT true,
        ADD {key("open_item_component", "head_id", "billing.charge_head")},
        ADD {key("open_item_component", "account_id", "accounting.account")}
    """)
    op.execute("ALTER TABLE billing.open_item_component ALTER COLUMN bears_interest DROP DEFAULT")
    create_society_table(
        "billing.invoice_line",
        f"""
        invoice_id uuid NOT NULL,
        position integer NOT NULL,
        kind text NOT NULL,
        name text NOT NULL,
        head_id uuid,
        charge_policy_id uuid,
        component_id uuid NOT NULL,
        fund_id uuid NOT NULL,
        account_id uuid NOT NULL,
        amount numeric(18, 2) NOT NULL,
        inputs jsonb NOT NULL,
        {key("invoice_line", "invoice_id", "billing.invoice")},
        {key("invoice_line", "head_id", "billing.charge_head")},
        {key("invoice_line", "charge_policy_id", "billing.charge_policy")},
        {key("invoice_line", "component_id", "billing.open_item_component")},
        {key("invoice_line", "fund_id", "accounting.fund")},
        {key("invoice_line", "account_id", "accounting.account")},
        CONSTRAINT uq_invoice_line_position UNIQUE (society_id, invoice_id, position),
        CONSTRAINT ck_invoice_line_kind
            CHECK (kind IN ('charge', 'interest', 'tax', 'rounding')),
        CONSTRAINT ck_invoice_line_amount
            CHECK (amount > 0 OR (kind = 'rounding' AND amount <> 0))
        """,
    )
    op.execute("""
        CREATE INDEX ix_invoice_line_component_id
        ON billing.invoice_line (society_id, component_id)
    """)
    create_society_table(
        "billing.interest_charge",
        f"""
        component_id uuid NOT NULL,
        days daterange NOT NULL,
        principal numeric(18, 2) NOT NULL,
        percent numeric(9, 6) NOT NULL,
        amount numeric(18, 2) NOT NULL,
        charged_as uuid NOT NULL,
        created_at timestamptz NOT NULL,
        released_at timestamptz,
        {
            key(
                "interest_charge",
                "component_id",
                "billing.open_item_component",
                "fk_interest_charge_component",
            )
        },
        {
            key(
                "interest_charge",
                "charged_as",
                "billing.open_item_component",
                "fk_interest_charge_charged_as",
            )
        },
        CONSTRAINT ck_interest_charge_days CHECK (NOT isempty(days)),
        CONSTRAINT ck_interest_charge_amount CHECK (amount >= 0 AND principal > 0),
        CONSTRAINT ex_interest_charge_days EXCLUDE USING gist
            (society_id WITH =, component_id WITH =, days WITH &&) WHERE (released_at IS NULL)
        """,
    )
    op.execute("GRANT UPDATE (released_at) ON billing.interest_charge TO app")
    op.execute("""
        CREATE INDEX ix_interest_charge_charged_as
        ON billing.interest_charge (society_id, charged_as)
    """)


def _notes() -> None:
    create_society_table(
        "billing.adjustment",
        f"""
        kind text NOT NULL,
        account_id uuid NOT NULL,
        on_date date NOT NULL,
        details jsonb NOT NULL,
        total numeric(18, 2) NOT NULL,
        reason text NOT NULL,
        status text NOT NULL,
        seconded_at timestamptz,
        seconded_by uuid,
        entry_id uuid,
        note_id uuid,
        {DECIDED},
        {key("adjustment", "account_id", "billing.receivable_account")},
        {key("adjustment", "entry_id", "accounting.journal_entry")},
        CONSTRAINT ck_adjustment_kind
            CHECK (kind IN ('credit_note', 'debit_note', 'write_off', 'transfer')),
        CONSTRAINT ck_adjustment_total CHECK (total > 0),
        CONSTRAINT ck_adjustment_status
            CHECK (status IN ('submitted', 'approved', 'posted', 'rejected', 'withdrawn')),
        CONSTRAINT ck_adjustment_posted CHECK ((status = 'posted') = (entry_id IS NOT NULL)),
        CONSTRAINT ck_adjustment_second_person CHECK (status NOT IN ('approved', 'posted')
            OR decided_by IS DISTINCT FROM created_by),
        CONSTRAINT ck_adjustment_two_offices CHECK (status <> 'posted'
            OR kind NOT IN ('write_off', 'transfer')
            OR (seconded_by IS NOT NULL AND seconded_by IS DISTINCT FROM decided_by
                AND seconded_by IS DISTINCT FROM created_by))
        """,
        edited="status, seconded_at, seconded_by, entry_id, note_id, " + DECIDED_COLUMNS,
    )
    op.execute("""
        CREATE INDEX ix_adjustment_status ON billing.adjustment (society_id, status, id)
    """)
    create_society_table(
        "billing.note",
        f"""
        year_id uuid NOT NULL,
        serial integer NOT NULL,
        number text NOT NULL,
        kind text NOT NULL,
        cause text NOT NULL,
        reason text NOT NULL,
        account_id uuid NOT NULL,
        item_id uuid,
        note_date date NOT NULL,
        line_count integer NOT NULL,
        total numeric(18, 2) NOT NULL,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        {key("note", "year_id", "accounting.financial_year")},
        {key("note", "account_id", "billing.receivable_account")},
        {key("note", "item_id", "billing.open_item")},
        {key("note", "entry_id", "accounting.journal_entry")},
        CONSTRAINT uq_note_number UNIQUE (society_id, number),
        CONSTRAINT uq_note_serial UNIQUE (society_id, kind, year_id, serial),
        CONSTRAINT ck_note_kind CHECK (kind IN ('credit_note', 'debit_note')),
        CONSTRAINT ck_note_cause CHECK (cause IN ('waiver', 'correction', 'cancellation',
            'late_information', 'charge', 'bounce', 'tax')),
        CONSTRAINT ck_note_total CHECK (total > 0)
        """,
    )
    op.execute("CREATE INDEX ix_note_account_id ON billing.note (society_id, account_id)")
    op.execute(f"ALTER TABLE billing.adjustment ADD {key('adjustment', 'note_id', 'billing.note')}")
    create_society_table(
        "billing.note_line",
        f"""
        note_id uuid NOT NULL,
        position integer NOT NULL,
        kind text NOT NULL,
        name text NOT NULL,
        component_id uuid NOT NULL,
        fund_id uuid NOT NULL,
        account_id uuid NOT NULL,
        amount numeric(18, 2) NOT NULL,
        {key("note_line", "note_id", "billing.note")},
        {key("note_line", "component_id", "billing.open_item_component")},
        {key("note_line", "fund_id", "accounting.fund")},
        {key("note_line", "account_id", "accounting.account")},
        CONSTRAINT uq_note_line_position UNIQUE (society_id, note_id, position),
        CONSTRAINT ck_note_line_kind CHECK (kind IN ('charge', 'interest', 'tax', 'rounding')),
        CONSTRAINT ck_note_line_amount CHECK (amount > 0 OR (kind = 'rounding' AND amount <> 0))
        """,
    )
    op.execute("""
        CREATE INDEX ix_note_line_component_id ON billing.note_line (society_id, component_id)
    """)
    create_society_table(
        "billing.tax_line",
        """
        document_type text NOT NULL,
        document_id uuid NOT NULL,
        service_code text NOT NULL,
        treatment text NOT NULL,
        method text NOT NULL,
        rule_version text NOT NULL,
        taxable numeric(18, 2) NOT NULL,
        rate numeric(9, 6) NOT NULL,
        central numeric(18, 2) NOT NULL,
        state numeric(18, 2) NOT NULL,
        integrated numeric(18, 2) NOT NULL,
        CONSTRAINT ck_tax_line_document_type
            CHECK (document_type IN ('invoice', 'debit_note', 'credit_note')),
        CONSTRAINT ck_tax_line_treatment CHECK (treatment IN ('taxed', 'exempt'))
        """,
    )
    op.execute("""
        CREATE INDEX ix_tax_line_document_id ON billing.tax_line (society_id, document_id)
    """)
    create_society_table(
        "billing.tax_month",
        f"""
        unit_id uuid NOT NULL,
        month date NOT NULL,
        document_id uuid NOT NULL,
        counted numeric(18, 2) NOT NULL,
        taxed numeric(18, 2) NOT NULL,
        {key("tax_month", "unit_id", "society.unit")},
        CONSTRAINT ck_tax_month_month CHECK (extract(day FROM month) = 1)
        """,
    )
    op.execute("""
        CREATE INDEX ix_tax_month_unit_id ON billing.tax_month (society_id, unit_id, month)
    """)


def _settling() -> None:
    create_society_table(
        "billing.credit",
        f"""
        account_id uuid NOT NULL,
        source_type text NOT NULL,
        source_id uuid NOT NULL,
        reference text,
        amount numeric(18, 2) NOT NULL,
        effective_on date NOT NULL,
        entered_on date NOT NULL,
        reverses_id uuid,
        policy_id uuid,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        {key("credit", "account_id", "billing.receivable_account")},
        {key("credit", "reverses_id", "billing.credit")},
        {key("credit", "policy_id", "billing.policy")},
        {key("credit", "entry_id", "accounting.journal_entry")},
        CONSTRAINT uq_credit_reverses_id UNIQUE (society_id, reverses_id),
        CONSTRAINT ck_credit_source CHECK (source_type IN
            ('receipt', 'advance', 'credit_note', 'write_off', 'transfer')),
        CONSTRAINT ck_credit_amount CHECK (amount <> 0 AND (amount < 0) = (reverses_id IS NOT NULL))
        """,
    )
    op.execute("""
        CREATE INDEX ix_credit_account_id ON billing.credit (society_id, account_id, entered_on)
    """)
    op.execute("CREATE INDEX ix_credit_source_id ON billing.credit (society_id, source_id)")
    create_society_table(
        "billing.allocation",
        f"""
        credit_id uuid NOT NULL,
        component_id uuid NOT NULL,
        amount numeric(18, 2) NOT NULL,
        {key("allocation", "credit_id", "billing.credit")},
        {key("allocation", "component_id", "billing.open_item_component")},
        CONSTRAINT uq_allocation_component UNIQUE (society_id, credit_id, component_id),
        CONSTRAINT ck_allocation_amount CHECK (amount <> 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_allocation_component_id ON billing.allocation (society_id, component_id)
    """)
    op.execute("ALTER TABLE billing.advance DROP CONSTRAINT ck_advance_source")
    op.execute(f"""
        ALTER TABLE billing.advance
        ADD COLUMN credit_id uuid,
        ADD COLUMN entered_on date,
        ADD {key("advance", "credit_id", "billing.credit")},
        ADD CONSTRAINT uq_advance_credit_id UNIQUE (society_id, credit_id),
        ADD CONSTRAINT ck_advance_source
            CHECK (source_type IN ('opening', 'receipt', 'credit_note')),
        ADD CONSTRAINT ck_advance_credit CHECK ((source_type = 'opening') = (credit_id IS NULL))
    """)
    create_society_table(
        "billing.advance_use",
        f"""
        advance_id uuid NOT NULL,
        kind text NOT NULL,
        amount numeric(18, 2) NOT NULL,
        credit_id uuid NOT NULL,
        {key("advance_use", "advance_id", "billing.advance")},
        {key("advance_use", "credit_id", "billing.credit")},
        CONSTRAINT uq_advance_use_credit_id UNIQUE (society_id, credit_id),
        CONSTRAINT ck_advance_use_kind CHECK (kind IN ('applied', 'taken_back')),
        CONSTRAINT ck_advance_use_amount CHECK (amount <> 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_advance_use_advance_id ON billing.advance_use (society_id, advance_id)
    """)


def _guards() -> None:
    for table in (
        "invoice",
        "invoice_line",
        "note",
        "note_line",
        "credit",
        "allocation",
        "advance_use",
        "tax_line",
        "tax_month",
    ):
        op.execute(f"""
            CREATE TRIGGER never_changes BEFORE UPDATE OR DELETE ON billing.{table}
            FOR EACH ROW EXECUTE FUNCTION billing.refuse_change()
        """)

    # Bills and notes: the lines add up, and none is added later.
    op.execute("""
        CREATE FUNCTION billing.check_lines() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            document text := replace(TG_TABLE_NAME, '_line', '');
            wanted uuid := to_jsonb(NEW) ->> CASE WHEN document = TG_TABLE_NAME THEN 'id'
                ELSE document || '_id' END;
            fits boolean;
        BEGIN
            EXECUTE format('SELECT (d.line_count::bigint, d.total) IS NOT DISTINCT FROM
                    (SELECT ROW(count(*), sum(l.amount)) FROM billing.%I l
                        WHERE l.society_id = d.society_id AND l.%I = d.id)
                FROM billing.%I d WHERE d.society_id = $1 AND d.id = $2',
                document || '_line', document || '_id', document)
                INTO fits USING NEW.society_id, wanted;
            IF fits IS NOT TRUE THEN
                RAISE EXCEPTION 'The lines do not add up or the document is sealed'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in ("invoice", "invoice_line", "note", "note_line"):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER adds_up AFTER INSERT ON billing.{table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION billing.check_lines()
        """)

    # Nothing is settled twice, and no credit does more than its amount (invariant 7).
    op.execute("""
        CREATE FUNCTION billing.check_component_settled() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM 1 FROM billing.open_item_component c
                WHERE c.society_id = NEW.society_id AND c.id = NEW.component_id
                AND (SELECT sum(a.amount) FROM billing.allocation a
                    WHERE a.society_id = c.society_id AND a.component_id = c.id)
                    BETWEEN 0 AND c.amount;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'More is settled than was owed'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER within_component AFTER INSERT ON billing.allocation
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION billing.check_component_settled()
    """)
    op.execute("""
        CREATE FUNCTION billing.check_credit() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            wanted uuid := CASE TG_TABLE_NAME WHEN 'credit' THEN to_jsonb(NEW) ->> 'id'
                ELSE to_jsonb(NEW) ->> 'credit_id' END;
            given record;
            allocated numeric;
            kept numeric;
            used numeric;
        BEGIN
            IF wanted IS NULL THEN
                RETURN NULL;
            END IF;
            SELECT * INTO given FROM billing.credit
                WHERE society_id = NEW.society_id AND id = wanted;
            SELECT coalesce(sum(amount), 0) INTO allocated FROM billing.allocation
                WHERE society_id = NEW.society_id AND credit_id = wanted;
            SELECT coalesce(sum(amount), 0) INTO kept FROM billing.advance
                WHERE society_id = NEW.society_id AND credit_id = wanted;
            SELECT coalesce(sum(amount), 0) INTO used FROM billing.advance_use
                WHERE society_id = NEW.society_id AND credit_id = wanted;
            IF (CASE WHEN given.source_type = 'advance'
                    THEN allocated <> given.amount OR used <> given.amount OR kept <> 0
                    ELSE allocated + kept - used <> given.amount END) THEN
                RAISE EXCEPTION 'The credit is not the sum of what it does'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in ("credit", "allocation", "advance", "advance_use"):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER credit_adds_up AFTER INSERT ON billing.{table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION billing.check_credit()
        """)
    op.execute("""
        CREATE FUNCTION billing.check_advance_used() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM 1 FROM billing.advance v
                WHERE v.society_id = NEW.society_id AND v.id = NEW.advance_id
                AND (SELECT sum(u.amount) FROM billing.advance_use u
                    WHERE u.society_id = v.society_id AND u.advance_id = v.id)
                    BETWEEN 0 AND v.amount;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'More of the advance is used than there was'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER within_advance AFTER INSERT ON billing.advance_use
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION billing.check_advance_used()
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
