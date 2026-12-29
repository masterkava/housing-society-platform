"""Accounts, funds, years and periods, vouchers, and a journal that nobody can change"""

from alembic import op

from migrations.support import create_society_table

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

ENTRY_TYPES = """CHECK (entry_type IN ('ordinary', 'opening', 'audit_adjustment', 'appropriation',
                'closing', 'reversal'))"""


def upgrade() -> None:
    op.execute("CREATE SCHEMA accounting")
    op.execute("GRANT USAGE ON SCHEMA accounting TO app")

    create_society_table(
        "accounting.financial_year",
        """
        label text NOT NULL,
        starts_on date NOT NULL,
        ends_on date NOT NULL,
        status text NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        closed_at timestamptz,
        closed_by uuid,
        CONSTRAINT ck_financial_year_status CHECK (status IN ('open', 'closed')),
        CONSTRAINT ck_financial_year_closed CHECK ((status = 'closed') = (closed_at IS NOT NULL)),
        CONSTRAINT ck_financial_year_span CHECK (ends_on > starts_on),
        CONSTRAINT ex_financial_year_span EXCLUDE USING gist
            (society_id WITH =, daterange(starts_on, ends_on, '[]') WITH &&)
        """,
    )
    op.execute("GRANT UPDATE (status, closed_at, closed_by) ON accounting.financial_year TO app")

    create_society_table(
        "accounting.period",
        """
        year_id uuid NOT NULL,
        number integer NOT NULL,
        kind text NOT NULL,
        starts_on date NOT NULL,
        ends_on date NOT NULL,
        status text NOT NULL,
        CONSTRAINT fk_period_financial_year FOREIGN KEY (society_id, year_id)
            REFERENCES accounting.financial_year (society_id, id),
        CONSTRAINT uq_period_number UNIQUE (society_id, year_id, number),
        CONSTRAINT ck_period_number CHECK (number BETWEEN 1 AND 13),
        CONSTRAINT ck_period_kind CHECK ((kind = 'month' AND number < 13)
            OR (kind = 'adjustment' AND number = 13 AND starts_on = ends_on)),
        CONSTRAINT ck_period_span CHECK (ends_on >= starts_on),
        CONSTRAINT ck_period_status
            CHECK (status IN ('future', 'open', 'soft_closed', 'closed')),
        CONSTRAINT ex_period_span EXCLUDE USING gist
            (society_id WITH =, daterange(starts_on, ends_on, '[]') WITH &&)
            WHERE (kind = 'month')
        """,
    )
    op.execute("GRANT UPDATE (status) ON accounting.period TO app")

    create_society_table(
        "accounting.account",
        """
        code text NOT NULL,
        name text NOT NULL,
        type text NOT NULL,
        parent_id uuid,
        heading boolean NOT NULL,
        control text,
        money text,
        system_key text,
        active boolean NOT NULL,
        CONSTRAINT fk_account_account FOREIGN KEY (society_id, parent_id)
            REFERENCES accounting.account (society_id, id),
        CONSTRAINT uq_account_code UNIQUE (society_id, code),
        CONSTRAINT uq_account_system_key UNIQUE (society_id, system_key),
        CONSTRAINT ck_account_type
            CHECK (type IN ('asset', 'liability', 'equity', 'income', 'expense')),
        CONSTRAINT ck_account_control
            CHECK (control IN ('receivable_account', 'party', 'investment')),
        CONSTRAINT ck_account_money CHECK (money IN ('cash', 'bank')),
        CONSTRAINT ck_account_heading CHECK (NOT heading
            OR (parent_id IS NULL AND control IS NULL AND money IS NULL AND system_key IS NULL))
        """,
        edited="name, parent_id, active",
    )

    create_society_table(
        "accounting.fund",
        """
        name text NOT NULL,
        purpose text NOT NULL,
        general boolean NOT NULL,
        restricted boolean NOT NULL,
        treatment text NOT NULL,
        balance_account_id uuid NOT NULL,
        active boolean NOT NULL,
        CONSTRAINT fk_fund_account FOREIGN KEY (society_id, balance_account_id)
            REFERENCES accounting.account (society_id, id),
        CONSTRAINT uq_fund_balance_account UNIQUE (society_id, balance_account_id),
        CONSTRAINT ck_fund_treatment CHECK (treatment IN ('direct', 'through_statement')),
        CONSTRAINT ck_fund_general
            CHECK (NOT general OR (active AND treatment = 'through_statement'))
        """,
        edited="name, purpose, restricted, treatment, active",
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_fund_general ON accounting.fund (society_id) WHERE general
    """)

    create_society_table(
        "accounting.investment",
        """
        fund_id uuid NOT NULL,
        account_id uuid NOT NULL,
        bank text NOT NULL,
        reference text NOT NULL,
        principal numeric(18, 2) NOT NULL,
        rate numeric(18, 6) NOT NULL,
        starts_on date NOT NULL,
        matures_on date NOT NULL,
        interest text NOT NULL,
        CONSTRAINT fk_investment_fund FOREIGN KEY (society_id, fund_id)
            REFERENCES accounting.fund (society_id, id),
        CONSTRAINT fk_investment_account FOREIGN KEY (society_id, account_id)
            REFERENCES accounting.account (society_id, id),
        CONSTRAINT uq_investment_reference UNIQUE (society_id, bank, reference),
        CONSTRAINT ck_investment_principal CHECK (principal > 0),
        CONSTRAINT ck_investment_rate CHECK (rate >= 0),
        CONSTRAINT ck_investment_span CHECK (matures_on > starts_on),
        CONSTRAINT ck_investment_interest CHECK (interest IN ('paid_out', 'cumulative'))
        """,
        edited="bank, reference, principal, rate, starts_on, matures_on, interest",
    )

    create_society_table(
        "accounting.number_series",
        """
        year_id uuid NOT NULL,
        kind text NOT NULL,
        last_number integer NOT NULL,
        CONSTRAINT fk_number_series_financial_year FOREIGN KEY (society_id, year_id)
            REFERENCES accounting.financial_year (society_id, id),
        CONSTRAINT uq_number_series_kind UNIQUE (society_id, year_id, kind)
        """,
    )
    op.execute("GRANT UPDATE (last_number) ON accounting.number_series TO app")

    # The journal. The application may add to it, and nobody may change it.

    create_society_table(
        "accounting.journal_entry",
        f"""
        year_id uuid NOT NULL,
        period_id uuid NOT NULL,
        serial integer NOT NULL,
        number text NOT NULL,
        entry_type text NOT NULL,
        entry_date date NOT NULL,
        narration text NOT NULL,
        reference text,
        reason text,
        source_type text NOT NULL,
        source_id uuid NOT NULL,
        posting_key text NOT NULL,
        fingerprint text NOT NULL,
        reverses_id uuid,
        line_count integer NOT NULL,
        total numeric(18, 2) NOT NULL,
        prepared_by uuid,
        posted_by uuid,
        posted_at timestamptz NOT NULL,
        CONSTRAINT uq_journal_entry_date UNIQUE (society_id, id, entry_date),
        CONSTRAINT fk_journal_entry_financial_year FOREIGN KEY (society_id, year_id)
            REFERENCES accounting.financial_year (society_id, id),
        CONSTRAINT fk_journal_entry_period FOREIGN KEY (society_id, period_id)
            REFERENCES accounting.period (society_id, id),
        CONSTRAINT fk_journal_entry_journal_entry FOREIGN KEY (society_id, reverses_id)
            REFERENCES accounting.journal_entry (society_id, id),
        CONSTRAINT uq_journal_entry_serial UNIQUE (society_id, year_id, serial),
        CONSTRAINT uq_journal_entry_number UNIQUE (society_id, number),
        CONSTRAINT uq_journal_entry_posting_key UNIQUE (society_id, posting_key),
        CONSTRAINT uq_journal_entry_reverses UNIQUE (society_id, reverses_id),
        CONSTRAINT ck_journal_entry_type {ENTRY_TYPES},
        CONSTRAINT ck_journal_entry_reverses
            CHECK ((entry_type = 'reversal') = (reverses_id IS NOT NULL)),
        CONSTRAINT ck_journal_entry_resolution
            CHECK (entry_type <> 'appropriation' OR reference IS NOT NULL),
        CONSTRAINT ck_journal_entry_line_count CHECK (line_count >= 2),
        CONSTRAINT ck_journal_entry_total CHECK (total > 0),
        CONSTRAINT ck_journal_entry_second_person
            CHECK (posted_by IS NULL OR posted_by IS DISTINCT FROM prepared_by)
        """,
    )
    op.execute("""
        CREATE UNIQUE INDEX uq_journal_entry_opening ON accounting.journal_entry (society_id)
        WHERE entry_type = 'opening'
    """)
    op.execute("""
        CREATE INDEX ix_journal_entry_date ON accounting.journal_entry (society_id, entry_date, id)
    """)
    op.execute("""
        CREATE INDEX ix_journal_entry_period ON accounting.journal_entry (society_id, period_id)
    """)

    create_society_table(
        "accounting.journal_line",
        """
        entry_id uuid NOT NULL,
        entry_date date NOT NULL,
        position integer NOT NULL,
        account_id uuid NOT NULL,
        fund_id uuid NOT NULL,
        debit numeric(18, 2) NOT NULL,
        credit numeric(18, 2) NOT NULL,
        sub_ledger_kind text,
        sub_ledger_id uuid,
        cost_centre_id uuid,
        CONSTRAINT fk_journal_line_journal_entry FOREIGN KEY (society_id, entry_id, entry_date)
            REFERENCES accounting.journal_entry (society_id, id, entry_date),
        CONSTRAINT fk_journal_line_account FOREIGN KEY (society_id, account_id)
            REFERENCES accounting.account (society_id, id),
        CONSTRAINT fk_journal_line_fund FOREIGN KEY (society_id, fund_id)
            REFERENCES accounting.fund (society_id, id),
        CONSTRAINT fk_journal_line_structure_node FOREIGN KEY (society_id, cost_centre_id)
            REFERENCES society.structure_node (society_id, id),
        CONSTRAINT uq_journal_line_position UNIQUE (society_id, entry_id, position),
        CONSTRAINT ck_journal_line_one_side
            CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)),
        CONSTRAINT ck_journal_line_sub_ledger
            CHECK ((sub_ledger_kind IS NULL) = (sub_ledger_id IS NULL))
        """,
    )
    op.execute("""
        CREATE INDEX ix_journal_line_account
        ON accounting.journal_line (society_id, account_id, entry_date, id)
    """)
    op.execute("""
        CREATE INDEX ix_journal_line_sub_ledger
        ON accounting.journal_line (society_id, sub_ledger_kind, sub_ledger_id, entry_date)
        WHERE sub_ledger_id IS NOT NULL
    """)

    create_society_table(
        "accounting.voucher",
        f"""
        entry_type text NOT NULL,
        status text NOT NULL,
        entry_date date NOT NULL,
        narration text NOT NULL,
        reference text,
        reason text,
        lines jsonb NOT NULL,
        reverses_id uuid,
        submitted_at timestamptz,
        submitted_by uuid,
        decided_at timestamptz,
        decided_by uuid,
        decision_reason text,
        entry_id uuid,
        CONSTRAINT fk_voucher_reversed FOREIGN KEY (society_id, reverses_id)
            REFERENCES accounting.journal_entry (society_id, id),
        CONSTRAINT fk_voucher_entry FOREIGN KEY (society_id, entry_id)
            REFERENCES accounting.journal_entry (society_id, id),
        CONSTRAINT ck_voucher_type {
            ENTRY_TYPES.replace("'opening', ", "").replace("'closing', ", "")
        },
        CONSTRAINT ck_voucher_reverses
            CHECK ((entry_type = 'reversal') = (reverses_id IS NOT NULL)),
        CONSTRAINT ck_voucher_status
            CHECK (status IN ('draft', 'submitted', 'posted', 'withdrawn')),
        CONSTRAINT ck_voucher_posted CHECK ((status = 'posted') = (entry_id IS NOT NULL)),
        CONSTRAINT ck_voucher_second_person CHECK (status <> 'posted'
            OR (decided_by IS DISTINCT FROM submitted_by
                AND decided_by IS DISTINCT FROM created_by))
        """,
        edited="entry_type, status, entry_date, narration, reference, reason, lines, submitted_at,"
        " submitted_by, decided_at, decided_by, decision_reason, entry_id",
    )
    op.execute("""
        CREATE INDEX ix_voucher_status ON accounting.voucher (society_id, status, id)
    """)

    create_society_table(
        "accounting.close_request",
        """
        kind text NOT NULL,
        year_id uuid NOT NULL,
        period_id uuid NOT NULL,
        status text NOT NULL,
        reason text NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        decided_at timestamptz,
        decided_by uuid,
        decision_reason text,
        CONSTRAINT fk_close_request_financial_year FOREIGN KEY (society_id, year_id)
            REFERENCES accounting.financial_year (society_id, id),
        CONSTRAINT fk_close_request_period FOREIGN KEY (society_id, period_id)
            REFERENCES accounting.period (society_id, id),
        CONSTRAINT ck_close_request_kind
            CHECK (kind IN ('close_period', 'reopen_period', 'close_year')),
        CONSTRAINT ck_close_request_status
            CHECK (status IN ('proposed', 'approved', 'rejected', 'withdrawn')),
        CONSTRAINT ck_close_request_second_person
            CHECK (status <> 'approved' OR decided_by IS DISTINCT FROM created_by)
        """,
    )
    op.execute("""
        GRANT UPDATE (status, decided_at, decided_by, decision_reason)
        ON accounting.close_request TO app
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_close_request_open ON accounting.close_request
        (society_id, period_id) WHERE status = 'proposed'
    """)

    create_society_table(
        "accounting.period_snapshot",
        """
        period_id uuid NOT NULL,
        entry_count integer NOT NULL,
        digest text NOT NULL,
        closed_at timestamptz NOT NULL,
        closed_by uuid,
        superseded_at timestamptz,
        CONSTRAINT fk_period_snapshot_period FOREIGN KEY (society_id, period_id)
            REFERENCES accounting.period (society_id, id)
        """,
    )
    op.execute("GRANT UPDATE (superseded_at) ON accounting.period_snapshot TO app")
    op.execute("""
        CREATE UNIQUE INDEX uq_period_snapshot_current ON accounting.period_snapshot
        (society_id, period_id) WHERE superseded_at IS NULL
    """)
    create_society_table(
        "accounting.period_snapshot_balance",
        """
        snapshot_id uuid NOT NULL,
        account_id uuid NOT NULL,
        fund_id uuid NOT NULL,
        debit numeric(18, 2) NOT NULL,
        credit numeric(18, 2) NOT NULL,
        CONSTRAINT fk_period_snapshot_balance_period_snapshot FOREIGN KEY (society_id, snapshot_id)
            REFERENCES accounting.period_snapshot (society_id, id),
        CONSTRAINT fk_period_snapshot_balance_account FOREIGN KEY (society_id, account_id)
            REFERENCES accounting.account (society_id, id),
        CONSTRAINT fk_period_snapshot_balance_fund FOREIGN KEY (society_id, fund_id)
            REFERENCES accounting.fund (society_id, id),
        CONSTRAINT uq_period_snapshot_balance_account
            UNIQUE (society_id, snapshot_id, account_id, fund_id)
        """,
    )

    _guards()


def _guards() -> None:
    """Hold for every role and every program. Each runs with the caller's own rights."""
    op.execute("""
        CREATE FUNCTION accounting.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'A posted entry never changes' USING ERRCODE = 'restrict_violation';
        END $$
    """)
    for table in ("journal_entry", "journal_line"):
        op.execute(f"""
            CREATE TRIGGER never_changes BEFORE UPDATE OR DELETE ON accounting.{table}
            FOR EACH ROW EXECUTE FUNCTION accounting.refuse_change()
        """)

    # A row that is not found belongs to another society or does not exist. The policy or the
    # foreign key then refuses it.
    op.execute("""
        CREATE FUNCTION accounting.check_entry_period() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE found_period record;
        BEGIN
            SELECT * INTO found_period FROM accounting.period
            WHERE society_id = NEW.society_id AND id = NEW.period_id FOR SHARE;
            IF NOT FOUND THEN RETURN NEW; END IF;
            IF found_period.status NOT IN ('open', 'soft_closed') THEN
                RAISE EXCEPTION 'The period is %', found_period.status
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF found_period.status = 'soft_closed' AND NEW.reason IS NULL THEN
                RAISE EXCEPTION 'A soft closed period needs a reason'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.year_id <> found_period.year_id
                OR NEW.entry_date NOT BETWEEN found_period.starts_on AND found_period.ends_on THEN
                RAISE EXCEPTION 'The date is not in the period'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF (NEW.entry_type IN ('audit_adjustment', 'closing'))
                <> (found_period.kind = 'adjustment') THEN
                RAISE EXCEPTION 'This type of entry does not belong in this period'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER period_is_open BEFORE INSERT ON accounting.journal_entry
        FOR EACH ROW EXECUTE FUNCTION accounting.check_entry_period()
    """)

    op.execute("""
        CREATE FUNCTION accounting.check_line() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE found_account record;
        BEGIN
            SELECT * INTO found_account FROM accounting.account
            WHERE society_id = NEW.society_id AND id = NEW.account_id;
            IF NOT FOUND THEN RETURN NEW; END IF;
            IF found_account.heading THEN
                RAISE EXCEPTION 'Nothing is posted to a heading'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF found_account.control IS DISTINCT FROM NEW.sub_ledger_kind THEN
                RAISE EXCEPTION 'The sub-ledger does not fit the account'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM accounting.fund
                WHERE society_id = NEW.society_id AND balance_account_id = NEW.account_id
                    AND id <> NEW.fund_id) THEN
                RAISE EXCEPTION 'This account belongs to another fund'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER fits_account BEFORE INSERT ON accounting.journal_line
        FOR EACH ROW EXECUTE FUNCTION accounting.check_line()
    """)

    # The entry states how many lines it has and what they add up to. A line that comes later, even
    # as part of a balanced pair, no longer agrees with that.
    op.execute("""
        CREATE FUNCTION accounting.check_balance() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            entry uuid := CASE TG_TABLE_NAME WHEN 'journal_entry' THEN to_jsonb(NEW) ->> 'id'
                ELSE to_jsonb(NEW) ->> 'entry_id' END;
            stated record;
            counted record;
        BEGIN
            SELECT line_count, total INTO stated FROM accounting.journal_entry
            WHERE society_id = NEW.society_id AND id = entry;
            SELECT count(*) AS lines, sum(debit) AS debit, sum(credit) AS credit INTO counted
            FROM accounting.journal_line WHERE society_id = NEW.society_id AND entry_id = entry;
            IF counted.lines IS DISTINCT FROM stated.line_count
                OR counted.debit IS DISTINCT FROM stated.total
                OR counted.credit IS DISTINCT FROM stated.total THEN
                RAISE EXCEPTION 'The entry does not balance or is sealed'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF EXISTS (SELECT 1 FROM accounting.journal_line
                WHERE society_id = NEW.society_id AND entry_id = entry
                GROUP BY fund_id HAVING sum(debit) <> sum(credit)) THEN
                RAISE EXCEPTION 'The entry does not balance within each fund'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF (SELECT sum(l.debit - l.credit) FROM accounting.journal_line l
                JOIN accounting.account a ON a.society_id = l.society_id AND a.id = l.account_id
                WHERE l.society_id = NEW.society_id AND l.entry_id = entry
                    AND a.system_key = 'inter_fund') <> 0 THEN
                RAISE EXCEPTION 'What funds owe each other does not add up to nothing'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in ("journal_entry", "journal_line"):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER balances AFTER INSERT ON accounting.{table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION accounting.check_balance()
        """)

    op.execute("""
        CREATE FUNCTION accounting.check_period_status() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF (SELECT status FROM accounting.financial_year
                WHERE society_id = NEW.society_id AND id = NEW.year_id) = 'closed' THEN
                RAISE EXCEPTION 'The year is closed for good'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF (OLD.status, NEW.status) NOT IN (('future', 'open'), ('open', 'soft_closed'),
                ('soft_closed', 'open'), ('open', 'closed'), ('soft_closed', 'closed'),
                ('closed', 'soft_closed')) THEN
                RAISE EXCEPTION 'A period cannot go from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER allowed_step BEFORE UPDATE ON accounting.period
        FOR EACH ROW EXECUTE FUNCTION accounting.check_period_status()
    """)
    op.execute("""
        CREATE FUNCTION accounting.check_year_status() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.status = 'closed' THEN
                RAISE EXCEPTION 'The year is closed for good'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.status = 'closed' AND EXISTS (SELECT 1 FROM accounting.period
                WHERE society_id = NEW.society_id AND year_id = NEW.id AND status <> 'closed') THEN
                RAISE EXCEPTION 'The year still has a period that is not closed'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER allowed_step BEFORE UPDATE ON accounting.financial_year
        FOR EACH ROW EXECUTE FUNCTION accounting.check_year_status()
    """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
