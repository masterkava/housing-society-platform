"""Vendors, their bills, payments to them, tax deducted, and budgets"""

from alembic import op

from migrations.support import create_society_table

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA expenses")
    op.execute("GRANT USAGE ON SCHEMA expenses TO app")
    create_society_table(
        "expenses.expense_policy",
        """
        second_above numeric(18, 2),
        alone_up_to numeric(18, 2),
        restricted_second boolean NOT NULL,
        over_budget text NOT NULL,
        decision text NOT NULL,
        status text NOT NULL,
        decided_at timestamptz,
        decided_by uuid,
        decision_reason text,
        CONSTRAINT ck_expense_policy_status
            CHECK (status IN ('proposed', 'approved', 'refused')),
        CONSTRAINT ck_expense_policy_over_budget CHECK (over_budget IN ('warn', 'second')),
        CONSTRAINT ck_expense_policy_limits CHECK (second_above >= 0 AND alone_up_to >= 0),
        CONSTRAINT ck_expense_policy_second_person
            CHECK (decided_by IS NULL OR decided_by IS DISTINCT FROM created_by)
        """,
        edited="status, decided_at, decided_by, decision_reason",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_expense_policy_proposed
        ON expenses.expense_policy (society_id)
        WHERE status = 'proposed'
    """)
    create_society_table(
        "expenses.vendor",
        """
        party_id uuid NOT NULL,
        kind text NOT NULL,
        individual boolean NOT NULL,
        gstin text,
        pan_encrypted text,
        tds_rule text,
        payment_days integer NOT NULL,
        active boolean NOT NULL,
        CONSTRAINT fk_vendor_party
            FOREIGN KEY(society_id, party_id) REFERENCES people.party (society_id, id),
        CONSTRAINT uq_vendor_party UNIQUE (society_id, party_id),
        CONSTRAINT ck_vendor_kind CHECK (kind IN ('business', 'claimant')),
        CONSTRAINT ck_vendor_payment_days CHECK (payment_days BETWEEN 0 AND 365)
        """,
        edited="kind, individual, gstin, pan_encrypted, tds_rule, payment_days, active",
    )
    create_society_table(
        "expenses.vendor_bank",
        """
        vendor_id uuid NOT NULL,
        holder text NOT NULL,
        account_encrypted text NOT NULL,
        ifsc text NOT NULL,
        status text NOT NULL,
        confirmed_how text,
        decided_at timestamptz,
        decided_by uuid,
        CONSTRAINT fk_vendor_bank_vendor
            FOREIGN KEY(society_id, vendor_id) REFERENCES expenses.vendor (society_id, id),
        CONSTRAINT ck_vendor_bank_status
            CHECK (status IN ('proposed', 'approved', 'refused')),
        CONSTRAINT ck_vendor_bank_second_person
            CHECK (status <> 'approved' OR (confirmed_how IS NOT NULL AND decided_by IS
                DISTINCT FROM created_by))
        """,
        edited="status, confirmed_how, decided_at, decided_by",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_vendor_bank_proposed
        ON expenses.vendor_bank (society_id, vendor_id)
        WHERE status = 'proposed'
    """)
    create_society_table(
        "expenses.vendor_invoice",
        """
        kind text NOT NULL,
        vendor_id uuid NOT NULL,
        their_number text NOT NULL,
        number_key text NOT NULL,
        invoice_date date NOT NULL,
        fiscal_year integer NOT NULL,
        due_on date NOT NULL,
        narration text NOT NULL,
        lines jsonb NOT NULL,
        total numeric(18, 2) NOT NULL,
        reverse_charge boolean NOT NULL,
        between_states boolean NOT NULL,
        tds_rule text,
        tds_earlier numeric(18, 2) NOT NULL,
        retention numeric(18, 2) NOT NULL,
        retention_due_on date,
        resolution text,
        against_id uuid,
        file_id uuid,
        status text NOT NULL,
        taxable numeric(18, 2),
        gst numeric(18, 2),
        tds numeric(18, 2),
        advance_used numeric(18, 2),
        payable numeric(18, 2),
        submitted_at timestamptz,
        submitted_by uuid,
        approved_at timestamptz,
        approved_by uuid,
        seconded_at timestamptz,
        seconded_by uuid,
        second_reasons jsonb NOT NULL,
        alone boolean NOT NULL,
        decision_reason text,
        year_id uuid,
        serial integer,
        number text,
        entered_on date,
        entry_id uuid,
        cancel_asked_at timestamptz,
        cancel_asked_by uuid,
        cancel_reason text,
        cancel_on date,
        cancelled_by uuid,
        CONSTRAINT ck_vendor_invoice_second_person
            CHECK (approved_by IS NULL OR alone OR approved_by IS DISTINCT FROM
                submitted_by),
        CONSTRAINT ck_vendor_invoice_second_office
            CHECK (seconded_by IS NULL OR (seconded_by IS DISTINCT FROM submitted_by AND
                seconded_by IS DISTINCT FROM approved_by)),
        CONSTRAINT ck_vendor_invoice_second_person_cancels
            CHECK (status <> 'cancelled' OR (cancel_reason IS NOT NULL AND cancel_on IS
                NOT NULL AND cancelled_by IS DISTINCT FROM cancel_asked_by)),
        CONSTRAINT fk_vendor_invoice_vendor
            FOREIGN KEY(society_id, vendor_id) REFERENCES expenses.vendor (society_id, id),
        CONSTRAINT fk_vendor_invoice_vendor_invoice
            FOREIGN KEY(society_id, against_id) REFERENCES expenses.vendor_invoice
                (society_id, id),
        CONSTRAINT fk_vendor_invoice_financial_year
            FOREIGN KEY(society_id, year_id) REFERENCES accounting.financial_year
                (society_id, id),
        CONSTRAINT fk_vendor_invoice_stored_file
            FOREIGN KEY(society_id, file_id) REFERENCES documents.stored_file
                (society_id, id),
        CONSTRAINT fk_vendor_invoice_journal_entry
            FOREIGN KEY(society_id, entry_id) REFERENCES accounting.journal_entry
                (society_id, id),
        CONSTRAINT uq_vendor_invoice_number UNIQUE (society_id, number),
        CONSTRAINT uq_vendor_invoice_serial UNIQUE (society_id, kind, year_id, serial),
        CONSTRAINT ck_vendor_invoice_kind CHECK (kind IN ('invoice', 'credit_note')),
        CONSTRAINT ck_vendor_invoice_status
            CHECK (status IN ('draft', 'submitted', 'seconding', 'posted', 'withdrawn',
                'cancelled')),
        CONSTRAINT ck_vendor_invoice_amounts
            CHECK (total > 0 AND retention >= 0 AND tds_earlier >= 0),
        CONSTRAINT ck_vendor_invoice_against
            CHECK ((kind = 'credit_note') = (against_id IS NOT NULL)),
        CONSTRAINT ck_vendor_invoice_entry
            CHECK ((status IN ('posted', 'cancelled')) = (entry_id IS NOT NULL)),
        CONSTRAINT ck_vendor_invoice_seconded
            CHECK (status <> 'posted' OR second_reasons = '[]' OR seconded_by IS NOT NULL),
        CONSTRAINT ck_vendor_invoice_adds_up
            CHECK (status NOT IN ('submitted', 'seconding', 'posted') OR payable + tds +
                advance_used + retention = total)
        """,
        edited="their_number, number_key, invoice_date, fiscal_year, due_on, narration, "
        "lines, total, reverse_charge, between_states, tds_rule, tds_earlier, "
        "retention, retention_due_on, resolution, file_id, status, taxable, gst, "
        "tds, advance_used, payable, submitted_at, submitted_by, approved_at, "
        "approved_by, seconded_at, seconded_by, second_reasons, alone, "
        "decision_reason, year_id, serial, number, entered_on, entry_id, "
        "cancel_asked_at, cancel_asked_by, cancel_reason, cancel_on, "
        "cancelled_by",
    )
    op.execute("""
        CREATE INDEX ix_vendor_invoice_status
        ON expenses.vendor_invoice (society_id, status, id)
    """)
    op.execute("""
        CREATE INDEX ix_vendor_invoice_vendor_id
        ON expenses.vendor_invoice (society_id, vendor_id, id)
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_vendor_invoice_their_number
        ON expenses.vendor_invoice (society_id, vendor_id, kind, fiscal_year, number_key)
        WHERE status NOT IN ('withdrawn', 'cancelled')
    """)
    create_society_table(
        "expenses.payment_voucher",
        """
        kind text NOT NULL,
        vendor_id uuid,
        method text NOT NULL,
        money_account_id uuid NOT NULL,
        items jsonb NOT NULL,
        fund_id uuid,
        tds_rule text,
        amount numeric(18, 2) NOT NULL,
        tds numeric(18, 2) NOT NULL,
        net numeric(18, 2) NOT NULL,
        purpose text NOT NULL,
        status text NOT NULL,
        paid_on date,
        paid_by uuid,
        reference text,
        submitted_at timestamptz,
        submitted_by uuid,
        approved_at timestamptz,
        approved_by uuid,
        seconded_at timestamptz,
        seconded_by uuid,
        second_reasons jsonb NOT NULL,
        alone boolean NOT NULL,
        decision_reason text,
        year_id uuid,
        serial integer,
        number text,
        entered_on date,
        entry_id uuid,
        cancel_asked_at timestamptz,
        cancel_asked_by uuid,
        cancel_reason text,
        cancel_on date,
        cancelled_by uuid,
        CONSTRAINT ck_vendor_invoice_second_person
            CHECK (approved_by IS NULL OR alone OR approved_by IS DISTINCT FROM
                submitted_by),
        CONSTRAINT ck_vendor_invoice_second_office
            CHECK (seconded_by IS NULL OR (seconded_by IS DISTINCT FROM submitted_by AND
                seconded_by IS DISTINCT FROM approved_by)),
        CONSTRAINT ck_vendor_invoice_second_person_cancels
            CHECK (status <> 'cancelled' OR (cancel_reason IS NOT NULL AND cancel_on IS
                NOT NULL AND cancelled_by IS DISTINCT FROM cancel_asked_by)),
        CONSTRAINT fk_payment_voucher_vendor
            FOREIGN KEY(society_id, vendor_id) REFERENCES expenses.vendor (society_id, id),
        CONSTRAINT fk_payment_voucher_account
            FOREIGN KEY(society_id, money_account_id) REFERENCES accounting.account
                (society_id, id),
        CONSTRAINT fk_payment_voucher_fund
            FOREIGN KEY(society_id, fund_id) REFERENCES accounting.fund (society_id, id),
        CONSTRAINT fk_payment_voucher_financial_year
            FOREIGN KEY(society_id, year_id) REFERENCES accounting.financial_year
                (society_id, id),
        CONSTRAINT fk_payment_voucher_journal_entry
            FOREIGN KEY(society_id, entry_id) REFERENCES accounting.journal_entry
                (society_id, id),
        CONSTRAINT uq_payment_voucher_number UNIQUE (society_id, number),
        CONSTRAINT uq_payment_voucher_serial UNIQUE (society_id, year_id, serial),
        CONSTRAINT ck_payment_voucher_kind CHECK (kind IN ('bills', 'advance', 'tax')),
        CONSTRAINT ck_payment_voucher_vendor CHECK ((kind = 'tax') = (vendor_id IS NULL)),
        CONSTRAINT ck_payment_voucher_fund
            CHECK ((kind = 'advance') = (fund_id IS NOT NULL)),
        CONSTRAINT ck_payment_voucher_method
            CHECK (method IN ('cash', 'cheque', 'bank_transfer')),
        CONSTRAINT ck_payment_voucher_net
            CHECK (amount > 0 AND tds >= 0 AND net = amount - tds AND net > 0),
        CONSTRAINT ck_payment_voucher_tds CHECK (tds = 0 OR kind = 'advance'),
        CONSTRAINT ck_payment_voucher_status
            CHECK (status IN ('submitted', 'seconding', 'approved', 'paid', 'refused',
                'withdrawn', 'cancelled')),
        CONSTRAINT ck_payment_voucher_entry
            CHECK ((status IN ('paid', 'cancelled')) = (entry_id IS NOT NULL) AND
                (entry_id IS NULL) = (paid_on IS NULL)),
        CONSTRAINT ck_payment_voucher_seconded
            CHECK (status NOT IN ('approved', 'paid') OR second_reasons = '[]' OR
                seconded_by IS NOT NULL),
        CONSTRAINT ck_payment_voucher_paid
            CHECK (paid_on IS NULL OR method = 'cash' OR reference IS NOT NULL)
        """,
        edited="status, paid_on, paid_by, reference, submitted_at, submitted_by, "
        "approved_at, approved_by, seconded_at, seconded_by, second_reasons, "
        "alone, decision_reason, year_id, serial, number, entered_on, entry_id, "
        "cancel_asked_at, cancel_asked_by, cancel_reason, cancel_on, "
        "cancelled_by",
    )
    op.execute("""
        CREATE INDEX ix_payment_voucher_status
        ON expenses.payment_voucher (society_id, status, id)
    """)
    op.execute("""
        CREATE INDEX ix_payment_voucher_vendor_id
        ON expenses.payment_voucher (society_id, vendor_id, id)
    """)
    create_society_table(
        "expenses.vendor_item",
        """
        vendor_id uuid NOT NULL,
        side text NOT NULL,
        fund_id uuid NOT NULL,
        amount numeric(18, 2) NOT NULL,
        taxed boolean NOT NULL,
        due_on date NOT NULL,
        entered_on date NOT NULL,
        document_kind text NOT NULL,
        document_id uuid NOT NULL,
        reference text,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        CONSTRAINT fk_vendor_item_vendor
            FOREIGN KEY(society_id, vendor_id) REFERENCES expenses.vendor (society_id, id),
        CONSTRAINT fk_vendor_item_fund
            FOREIGN KEY(society_id, fund_id) REFERENCES accounting.fund (society_id, id),
        CONSTRAINT fk_vendor_item_journal_entry
            FOREIGN KEY(society_id, entry_id) REFERENCES accounting.journal_entry
                (society_id, id),
        CONSTRAINT ck_vendor_item_side CHECK (side IN ('payable', 'retention', 'advance')),
        CONSTRAINT ck_vendor_item_document_kind
            CHECK (document_kind IN ('opening', 'invoice', 'payment')),
        CONSTRAINT ck_vendor_item_amount CHECK (amount > 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_vendor_item_document_id
        ON expenses.vendor_item (society_id, document_id)
    """)
    op.execute("""
        CREATE INDEX ix_vendor_item_vendor_id
        ON expenses.vendor_item (society_id, vendor_id, id)
    """)
    create_society_table(
        "expenses.vendor_settlement",
        """
        item_id uuid NOT NULL,
        amount numeric(18, 2) NOT NULL,
        entered_on date NOT NULL,
        document_kind text NOT NULL,
        document_id uuid NOT NULL,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        CONSTRAINT fk_vendor_settlement_vendor_item
            FOREIGN KEY(society_id, item_id) REFERENCES expenses.vendor_item (society_id,
                id),
        CONSTRAINT fk_vendor_settlement_journal_entry
            FOREIGN KEY(society_id, entry_id) REFERENCES accounting.journal_entry
                (society_id, id),
        CONSTRAINT ck_vendor_settlement_amount CHECK (amount <> 0),
        CONSTRAINT ck_vendor_settlement_document_kind
            CHECK (document_kind IN ('invoice', 'payment'))
        """,
    )
    op.execute("""
        CREATE INDEX ix_vendor_settlement_document_id
        ON expenses.vendor_settlement (society_id, document_id)
    """)
    op.execute("""
        CREATE INDEX ix_vendor_settlement_item_id
        ON expenses.vendor_settlement (society_id, item_id)
    """)
    create_society_table(
        "expenses.withholding",
        """
        vendor_id uuid NOT NULL,
        document_kind text NOT NULL,
        document_id uuid NOT NULL,
        rule text NOT NULL,
        section text NOT NULL,
        base numeric(18, 2) NOT NULL,
        rate numeric(5, 2) NOT NULL,
        amount numeric(18, 2) NOT NULL,
        funds jsonb NOT NULL,
        withheld_on date NOT NULL,
        payment_id uuid,
        deposited_on date,
        cancelled_on date,
        CONSTRAINT fk_withholding_vendor
            FOREIGN KEY(society_id, vendor_id) REFERENCES expenses.vendor (society_id, id),
        CONSTRAINT fk_withholding_payment_voucher
            FOREIGN KEY(society_id, payment_id) REFERENCES expenses.payment_voucher
                (society_id, id),
        CONSTRAINT uq_withholding_document UNIQUE (society_id, document_id),
        CONSTRAINT ck_withholding_amounts CHECK (amount > 0 AND base > 0 AND rate > 0),
        CONSTRAINT ck_withholding_deposited
            CHECK (deposited_on IS NULL OR payment_id IS NOT NULL),
        CONSTRAINT ck_withholding_cancelled
            CHECK (cancelled_on IS NULL OR deposited_on IS NULL)
        """,
        edited="payment_id, deposited_on, cancelled_on",
    )
    op.execute("""
        CREATE INDEX ix_withholding_withheld_on
        ON expenses.withholding (society_id, withheld_on)
    """)
    create_society_table(
        "expenses.budget",
        """
        year_id uuid NOT NULL,
        lines jsonb NOT NULL,
        decision text,
        status text NOT NULL,
        submitted_at timestamptz,
        submitted_by uuid,
        decided_at timestamptz,
        decided_by uuid,
        decision_reason text,
        CONSTRAINT fk_budget_financial_year
            FOREIGN KEY(society_id, year_id) REFERENCES accounting.financial_year
                (society_id, id),
        CONSTRAINT ck_budget_status
            CHECK (status IN ('draft', 'submitted', 'approved', 'replaced', 'withdrawn')),
        CONSTRAINT ck_budget_second_person
            CHECK (decided_by IS NULL OR decided_by IS DISTINCT FROM submitted_by)
        """,
        edited="lines, decision, status, submitted_at, submitted_by, decided_at, "
        "decided_by, decision_reason",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_budget_approved
        ON expenses.budget (society_id, year_id)
        WHERE status = 'approved'
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_budget_open
        ON expenses.budget (society_id, year_id)
        WHERE status IN ('draft', 'submitted')
    """)

    # Nobody can settle more than there is, or give back more than was settled.
    op.execute("""
        CREATE FUNCTION expenses.check_settled() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            fits boolean;
        BEGIN
            SELECT coalesce(sum(s.amount), 0) BETWEEN 0 AND i.amount INTO fits
                FROM expenses.vendor_item i LEFT JOIN expenses.vendor_settlement s
                    ON s.society_id = i.society_id AND s.item_id = i.id
                WHERE i.society_id = NEW.society_id AND i.id = NEW.item_id
                GROUP BY i.id, i.amount;
            IF fits IS NOT TRUE THEN
                RAISE EXCEPTION 'More is settled than is owed'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER within_item AFTER INSERT ON expenses.vendor_settlement
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION expenses.check_settled()
    """)

    # What is in the ledger stays as it was approved. Only a cancellation is added to it.
    op.execute("""
        CREATE FUNCTION expenses.keep_posted() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            may_change text[] := ARRAY['version', 'updated_at', 'updated_by', 'status',
                'cancel_asked_at', 'cancel_asked_by', 'cancel_reason', 'cancel_on',
                'cancelled_by'];
        BEGIN
            IF OLD.entry_id IS NOT NULL AND (to_jsonb(NEW) - may_change
                    IS DISTINCT FROM to_jsonb(OLD) - may_change
                    OR (NEW.status <> OLD.status
                        AND (NEW.status <> 'cancelled' OR OLD.status = 'cancelled'))) THEN
                RAISE EXCEPTION 'A posted document never changes'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    for table in ("vendor_invoice", "payment_voucher"):
        op.execute(f"""
            CREATE TRIGGER keep_posted BEFORE UPDATE ON expenses.{table}
            FOR EACH ROW EXECUTE FUNCTION expenses.keep_posted()
        """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
