"""Money that comes in outside the app, and the receipts for it"""

from alembic import op

from migrations.support import create_society_table

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def key(table: str, column: str, to: str) -> str:
    """A reference to a row of the same society."""
    name = f"fk_{table}_{to.partition('.')[2]}"
    return f"CONSTRAINT {name} FOREIGN KEY (society_id, {column}) REFERENCES {to} (society_id, id)"


def upgrade() -> None:
    op.execute("CREATE SCHEMA payments")
    op.execute("GRANT USAGE ON SCHEMA payments TO app")
    create_society_table(
        "payments.incoming_payment",
        f"""
        method text NOT NULL,
        amount numeric(18, 2) NOT NULL,
        payer text,
        reference text,
        reference_key text,
        bank_name text,
        cheque_date date,
        note text,
        money_account_id uuid,
        funds jsonb NOT NULL,
        paid_on date NOT NULL,
        received_on date NOT NULL,
        entered_on date NOT NULL,
        entry_id uuid NOT NULL,
        status text NOT NULL,
        cleared_on date,
        cleared_by uuid,
        bounced_on date,
        bounce_reason text,
        cancel_asked_at timestamptz,
        cancel_asked_by uuid,
        cancel_reason text,
        cancelled_on date,
        cancelled_by uuid,
        {key("incoming_payment", "money_account_id", "accounting.account")},
        {key("incoming_payment", "entry_id", "accounting.journal_entry")},
        CONSTRAINT ck_incoming_payment_method
            CHECK (method IN ('cash', 'cheque', 'bank_transfer')),
        CONSTRAINT ck_incoming_payment_amount CHECK (amount > 0),
        CONSTRAINT ck_incoming_payment_status CHECK (status IN
            ('received', 'unidentified', 'in_hand', 'cleared', 'bounced', 'cancelled')),
        CONSTRAINT ck_incoming_payment_reference CHECK (method = 'cash' OR reference IS NOT NULL),
        CONSTRAINT ck_incoming_payment_cheque_date
            CHECK ((method = 'cheque') = (cheque_date IS NOT NULL)),
        CONSTRAINT ck_incoming_payment_money_account CHECK
            ((money_account_id IS NULL) = (method = 'cheque' AND cleared_on IS NULL)),
        CONSTRAINT ck_incoming_payment_days
            CHECK (paid_on <= received_on AND entered_on >= paid_on),
        CONSTRAINT ck_incoming_payment_second_person_clears CHECK (cleared_on IS NULL
            OR cleared_by IS NULL OR cleared_by IS DISTINCT FROM created_by),
        CONSTRAINT ck_incoming_payment_second_person_cancels CHECK (status <> 'cancelled'
            OR (cancel_reason IS NOT NULL AND cancelled_by IS DISTINCT FROM cancel_asked_by))
        """,
        edited="status, money_account_id, cleared_on, cleared_by, bounced_on, bounce_reason,"
        " cancel_asked_at, cancel_asked_by, cancel_reason, cancelled_on, cancelled_by",
    )
    op.execute("""
        CREATE INDEX ix_incoming_payment_status
        ON payments.incoming_payment (society_id, status, id)
    """)
    op.execute("""
        CREATE INDEX ix_incoming_payment_reference_key
        ON payments.incoming_payment (society_id, reference_key)
    """)
    create_society_table(
        "payments.receipt",
        f"""
        payment_id uuid NOT NULL,
        account_id uuid NOT NULL,
        year_id uuid NOT NULL,
        serial integer NOT NULL,
        number text NOT NULL,
        receipt_date date NOT NULL,
        amount numeric(18, 2) NOT NULL,
        advance numeric(18, 2) NOT NULL,
        flat text,
        member text NOT NULL,
        entry_id uuid NOT NULL,
        created_at timestamptz NOT NULL,
        {key("receipt", "payment_id", "payments.incoming_payment")},
        {key("receipt", "account_id", "billing.receivable_account")},
        {key("receipt", "year_id", "accounting.financial_year")},
        {key("receipt", "entry_id", "accounting.journal_entry")},
        CONSTRAINT uq_receipt_number UNIQUE (society_id, number),
        CONSTRAINT uq_receipt_serial UNIQUE (society_id, year_id, serial),
        CONSTRAINT uq_receipt_account UNIQUE (society_id, payment_id, account_id),
        CONSTRAINT ck_receipt_amount CHECK (amount > 0)
        """,
    )
    op.execute("""
        CREATE INDEX ix_receipt_account_id ON payments.receipt (society_id, account_id, id)
    """)

    op.execute("""
        CREATE FUNCTION payments.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'A receipt never changes' USING ERRCODE = 'restrict_violation';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER never_changes BEFORE UPDATE OR DELETE ON payments.receipt
        FOR EACH ROW EXECUTE FUNCTION payments.refuse_change()
    """)

    # The receipts of a payment add up to it, unless nobody knows yet whose it is (invariant 13).
    op.execute("""
        CREATE FUNCTION payments.check_receipts() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            wanted uuid := to_jsonb(NEW) ->> CASE TG_TABLE_NAME WHEN 'receipt' THEN 'payment_id'
                ELSE 'id' END;
            fits boolean;
        BEGIN
            SELECT CASE p.status
                    WHEN 'unidentified' THEN given.amount IS NULL
                    WHEN 'cancelled' THEN coalesce(given.amount, p.amount) = p.amount
                    ELSE given.amount IS NOT DISTINCT FROM p.amount END
                INTO fits
                FROM payments.incoming_payment p, LATERAL (
                    SELECT sum(r.amount) AS amount FROM payments.receipt r
                    WHERE r.society_id = p.society_id AND r.payment_id = p.id) given
                WHERE p.society_id = NEW.society_id AND p.id = wanted;
            IF fits IS NOT TRUE THEN
                RAISE EXCEPTION 'The receipts do not add up to the payment'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NULL;
        END $$
    """)
    for table in ("incoming_payment", "receipt"):
        op.execute(f"""
            CREATE CONSTRAINT TRIGGER adds_up AFTER INSERT OR UPDATE ON payments.{table}
            DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION payments.check_receipts()
        """)


def downgrade() -> None:
    raise NotImplementedError("Databases roll forward. Restore a backup or add a migration.")
