"""What flats owe according to the list that a society brings in"""

from migrations.support import create_society_table

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_society_table(
        "billing.brought_due",
        """
        unit_id uuid NOT NULL,
        principal numeric(18, 2) NOT NULL,
        interest numeric(18, 2) NOT NULL,
        advance numeric(18, 2) NOT NULL,
        since date,
        CONSTRAINT fk_brought_due_unit FOREIGN KEY (society_id, unit_id)
            REFERENCES society.unit (society_id, id),
        CONSTRAINT uq_brought_due_unit UNIQUE (society_id, unit_id),
        CONSTRAINT ck_brought_due_amounts
            CHECK (principal >= 0 AND interest >= 0 AND advance >= 0)
        """,
        edited="principal, interest, advance, since",
    )
