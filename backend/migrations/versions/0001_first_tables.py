"""The first tables, and the triggers that make three of them append-only."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

APPEND_ONLY = ("transitions", "corrections", "overrides")
RECORDS = ("parsed_documents", "extractions", "scores", "decisions")


def _signed() -> list[sa.Column]:
    return [
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    ]


def _application_id() -> sa.Column:
    return sa.Column("application_id", sa.Text, sa.ForeignKey("applications.id"), primary_key=True)


def upgrade() -> None:
    op.create_table(
        "applications",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("number", sa.BigInteger, sa.Identity(always=True), nullable=False, unique=True),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "transitions",
        _application_id(),
        sa.Column("position", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("from_state", sa.Text, nullable=False),
        sa.Column("to_state", sa.Text, nullable=False),
        *_signed(),
    )
    op.create_table(
        "corrections",
        _application_id(),
        sa.Column("number", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("field", sa.Text, nullable=False),
        sa.Column("value", sa.Text),
        sa.Column("currency", sa.Text),
        *_signed(),
    )
    op.create_table(
        "overrides",
        _application_id(),
        sa.Column("outcome", sa.Text, nullable=False),
        *_signed(),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("number", sa.BigInteger, sa.Identity(always=True), nullable=False, unique=True),
        sa.Column("application_id", sa.Text, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("leased_until", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "files",
        sa.Column("application_id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("data", sa.LargeBinary, nullable=False),
    )
    for name in RECORDS:
        op.create_table(
            name,
            sa.Column("application_id", sa.Text, primary_key=True),
            sa.Column("record", sa.JSON, nullable=False),
        )

    op.execute(
        """
        CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $$
        """
    )
    for name in APPEND_ONLY:
        op.execute(
            f"""
            CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()
            """
        )


def downgrade() -> None:
    raise NotImplementedError("nothing comes before the first tables: drop the database instead")
