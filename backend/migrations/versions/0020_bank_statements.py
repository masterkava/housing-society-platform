"""Bank statements, what in the books they belong to, and reconciliations"""

from alembic import op

from migrations.support import create_society_table

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def key(table: str, column: str, to: str) -> str:
    """A reference to a row of the same society."""
    name = f"fk_{table}_{to.partition('.')[2]}"
    return f"CONSTRAINT {name} FOREIGN KEY (society_id, {column}) REFERENCES {to} (society_id, id)"


def upgrade() -> None:
    create_society_table(
        "payments.bank_account",
        f"""
        ledger_account_id uuid NOT NULL,
        bank_name text NOT NULL,
        number_end text NOT NULL,
        layout jsonb,
        {key("bank_account", "ledger_account_id", "accounting.account")},
        CONSTRAINT uq_bank_account_ledger UNIQUE (society_id, ledger_account_id),
        CONSTRAINT ck_bank_account_number_end CHECK (number_end ~ '^[0-9A-Z]{{4}}$')
        """,
        edited="bank_name, number_end, layout",
    )
    create_society_table(
        "payments.bank_statement",
        f"""
        bank_account_id uuid NOT NULL,
        file_name text NOT NULL,
        from_on date NOT NULL,
        until_on date NOT NULL,
        opening numeric(18, 2) NOT NULL,
        closing numeric(18, 2) NOT NULL,
        line_count integer NOT NULL,
        added integer NOT NULL,
        created_at timestamptz NOT NULL,
        created_by uuid,
        removed_at timestamptz,
        removed_by uuid,
        {key("bank_statement", "bank_account_id", "payments.bank_account")},
        CONSTRAINT ck_bank_statement_span CHECK (until_on >= from_on),
        CONSTRAINT ck_bank_statement_added CHECK (added > 0 AND added <= line_count)
        """,
    )
    op.execute("GRANT UPDATE (removed_at, removed_by) ON payments.bank_statement TO app")
    create_society_table(
        "payments.statement_line",
        f"""
        bank_account_id uuid NOT NULL,
        statement_id uuid NOT NULL,
        booked_on date NOT NULL,
        amount numeric(18, 2) NOT NULL,
        description text NOT NULL,
        reference text,
        balance numeric(18, 2),
        fingerprint text NOT NULL,
        removed_at timestamptz,
        {key("statement_line", "bank_account_id", "payments.bank_account")},
        {key("statement_line", "statement_id", "payments.bank_statement")},
        CONSTRAINT ck_statement_line_amount CHECK (amount <> 0)
        """,
    )
    op.execute("GRANT UPDATE (removed_at) ON payments.statement_line TO app")
    create_society_table(
        "payments.carried_item",
        f"""
        bank_account_id uuid NOT NULL,
        dated_on date NOT NULL,
        amount numeric(18, 2) NOT NULL,
        description text NOT NULL,
        reference text,
        created_at timestamptz NOT NULL,
        created_by uuid,
        removed_at timestamptz,
        {key("carried_item", "bank_account_id", "payments.bank_account")},
        CONSTRAINT ck_carried_item_amount CHECK (amount <> 0)
        """,
    )
    op.execute("GRANT UPDATE (removed_at) ON payments.carried_item TO app")
    create_society_table(
        "payments.reconciliation",
        f"""
        bank_account_id uuid NOT NULL,
        as_of date NOT NULL,
        book_balance numeric(18, 2) NOT NULL,
        bank_balance numeric(18, 2) NOT NULL,
        figures jsonb NOT NULL,
        note text,
        status text NOT NULL,
        completed_at timestamptz,
        completed_by uuid,
        reason text,
        {key("reconciliation", "bank_account_id", "payments.bank_account")},
        CONSTRAINT ck_reconciliation_status CHECK
            (status IN ('submitted', 'completed', 'returned', 'withdrawn', 'reopened')),
        CONSTRAINT ck_reconciliation_second_person CHECK (status NOT IN ('completed', 'reopened')
            OR (completed_at IS NOT NULL AND completed_by IS DISTINCT FROM created_by))
        """,
        edited="status, completed_at, completed_by, reason",
    )
    create_society_table(
        "payments.reconciliation_match",
        f"""
        bank_account_id uuid NOT NULL,
        how text NOT NULL,
        opening numeric(18, 2),
        reconciliation_id uuid,
        created_at timestamptz NOT NULL,
        created_by uuid,
        undone_at timestamptz,
        undone_by uuid,
        {key("reconciliation_match", "bank_account_id", "payments.bank_account")},
        {key("reconciliation_match", "reconciliation_id", "payments.reconciliation")},
        CONSTRAINT ck_reconciliation_match_how
            CHECK (how IN ('reference', 'voucher', 'recorded', 'person', 'start')),
        CONSTRAINT ck_reconciliation_match_opening
            CHECK ((how = 'start') = (opening IS NOT NULL))
        """,
    )
    op.execute("""
        GRANT UPDATE (reconciliation_id, undone_at, undone_by)
        ON payments.reconciliation_match TO app
    """)
    create_society_table(
        "payments.match_line",
        f"""
        match_id uuid NOT NULL,
        statement_line_id uuid,
        journal_line_id uuid,
        carried_item_id uuid,
        payment_id uuid,
        amount numeric(18, 2) NOT NULL,
        dated_on date NOT NULL,
        undone_at timestamptz,
        {key("match_line", "match_id", "payments.reconciliation_match")},
        {key("match_line", "statement_line_id", "payments.statement_line")},
        {key("match_line", "journal_line_id", "accounting.journal_line")},
        {key("match_line", "carried_item_id", "payments.carried_item")},
        {key("match_line", "payment_id", "payments.incoming_payment")},
        CONSTRAINT ck_match_line_one
            CHECK (num_nonnulls(statement_line_id, journal_line_id, carried_item_id) = 1),
        CONSTRAINT ck_match_line_payment_in_journal
            CHECK (payment_id IS NULL OR journal_line_id IS NOT NULL)
        """,
    )
    op.execute("GRANT UPDATE (undone_at) ON payments.match_line TO app")
    create_society_table(
        "payments.line_voucher",
        f"""
        statement_line_id uuid NOT NULL,
        voucher_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        {key("line_voucher", "statement_line_id", "payments.statement_line")},
        {key("line_voucher", "voucher_id", "accounting.voucher")},
        CONSTRAINT uq_line_voucher_voucher UNIQUE (society_id, voucher_id)
        """,
    )
    for index in (
        "INDEX ix_bank_statement_account ON payments.bank_statement"
        " (society_id, bank_account_id, id)",
        "UNIQUE INDEX uq_statement_line_fingerprint ON payments.statement_line"
        " (society_id, bank_account_id, fingerprint) WHERE removed_at IS NULL",
        "INDEX ix_statement_line_day ON payments.statement_line"
        " (society_id, bank_account_id, booked_on, id)",
        "INDEX ix_carried_item_account ON payments.carried_item (society_id, bank_account_id)",
        "UNIQUE INDEX uq_reconciliation_submitted ON payments.reconciliation"
        " (society_id, bank_account_id) WHERE status = 'submitted'",
        "UNIQUE INDEX uq_reconciliation_completed ON payments.reconciliation"
        " (society_id, bank_account_id, as_of) WHERE status = 'completed'",
        "UNIQUE INDEX uq_reconciliation_match_start ON payments.reconciliation_match"
        " (society_id, bank_account_id) WHERE how = 'start' AND undone_at IS NULL",
        "INDEX ix_reconciliation_match_account ON payments.reconciliation_match"
        " (society_id, bank_account_id)",
        "UNIQUE INDEX uq_match_line_statement_line ON payments.match_line"
        " (society_id, statement_line_id) WHERE undone_at IS NULL",
        "UNIQUE INDEX uq_match_line_journal_line ON payments.match_line"
        " (society_id, journal_line_id) WHERE undone_at IS NULL",
        "UNIQUE INDEX uq_match_line_carried_item ON payments.match_line"
        " (society_id, carried_item_id) WHERE undone_at IS NULL",
        "INDEX ix_match_line_match ON payments.match_line (society_id, match_id)",
        "INDEX ix_match_line_payment ON payments.match_line (society_id, payment_id)",
        "INDEX ix_line_voucher_line ON payments.line_voucher (society_id, statement_line_id)",
    ):
        op.execute(f"CREATE {index}")

    # A match that a completed reconciliation relies on stays as it is.
    op.execute("""
        CREATE FUNCTION payments.keep_reconciled() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.undone_at IS NOT NULL
                OR (NEW.undone_at IS NOT NULL AND NEW.reconciliation_id IS NOT NULL) THEN
                RAISE EXCEPTION 'This match can no longer change'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER keep_reconciled BEFORE UPDATE ON payments.reconciliation_match
        FOR EACH ROW EXECUTE FUNCTION payments.keep_reconciled()
    """)

    # Both sides of a match are the same amount, every line of it says what its source says, and a
    # match and its lines are undone together.
    op.execute("""
        CREATE FUNCTION payments.check_match() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            wanted uuid := to_jsonb(NEW) ->> CASE TG_TABLE_NAME WHEN 'match_line' THEN 'match_id'
                ELSE 'id' END;
            fits boolean;
        BEGIN
            SELECT CASE WHEN m.undone_at IS NOT NULL THEN found.present = 0
                    ELSE found.difference + coalesce(m.opening, 0) = 0 AND found.wrong = 0
                        AND found.undone = 0
                        AND (found.present > 0 OR m.opening IS NOT NULL) END
                INTO fits
                FROM payments.reconciliation_match m, LATERAL (
                    SELECT count(*) FILTER (WHERE l.undone_at IS NULL) AS present,
                        count(*) FILTER (WHERE l.undone_at IS NOT NULL) AS undone,
                        coalesce(sum(CASE WHEN l.statement_line_id IS NULL THEN -l.amount
                            ELSE l.amount END), 0) AS difference,
                        count(*) FILTER (WHERE
                            (l.amount, l.dated_on, m.bank_account_id) IS DISTINCT FROM
                            (coalesce(s.amount, j.debit - j.credit, c.amount),
                             coalesce(s.booked_on, j.entry_date, c.dated_on),
                             coalesce(s.bank_account_id, b.id, c.bank_account_id))) AS wrong
                    FROM payments.match_line l
                    LEFT JOIN payments.statement_line s
                        ON s.society_id = l.society_id AND s.id = l.statement_line_id
                    LEFT JOIN accounting.journal_line j
                        ON j.society_id = l.society_id AND j.id = l.journal_line_id
                    LEFT JOIN payments.bank_account b
                        ON b.society_id = j.society_id AND b.ledger_account_id = j.account_id
                    LEFT JOIN payments.carried_item c
                        ON c.society_id = l.society_id AND c.id = l.carried_item_id
                    WHERE l.society_id = m.society_id AND l.match_id = m.id) found
                WHERE m.society_id = NEW.society_id AND m.id = wanted;
            IF fits IS NOT TRUE THEN
                RAISE EXCEPTION 'The two sides of a match differ'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in ("reconciliation_match", "match_line"):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER adds_up AFTER INSERT OR UPDATE ON payments.{table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION payments.check_match()
        """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
