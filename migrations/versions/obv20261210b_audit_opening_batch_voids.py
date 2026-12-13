"""Audit controlled voids of opening balance batches.

Schema inspection keeps this migration safe for databases where an earlier
deployment already applied part of the intended schema.
"""
from alembic import op
import sqlalchemy as sa

revision = "obv20261210b"
down_revision = "fxv20261210a"
branch_labels = None
depends_on = None

# The original table contains legacy inline foreign keys without names.
# Batch mode needs deterministic names when it reflects/recreates SQLite tables.
BATCH_NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

_TABLE = "opening_balance_batches"
_TARGET_COLUMNS = ["company_id", "opening_date", "currency"]
_OLD_NAME = "uq_opening_batch_company_date_currency"
_ACTIVE_NAME = "uq_opening_batch_company_date_currency_active"


def _state():
    inspector = sa.inspect(op.get_bind())
    columns = {item["name"] for item in inspector.get_columns(_TABLE)}
    uniques = inspector.get_unique_constraints(_TABLE)
    indexes = inspector.get_indexes(_TABLE)
    return columns, uniques, indexes


def _index_predicate(index):
    options = index.get("dialect_options") or {}
    for key in ("postgresql_where", "sqlite_where"):
        if options.get(key) is not None:
            return str(options[key])
    return None


def _is_correct_active_index(index):
    if not index.get("unique") or index.get("column_names") != _TARGET_COLUMNS:
        return False
    predicate = _index_predicate(index)
    if predicate is None:
        return False
    normalized = "".join(predicate.lower().split()).strip("()")
    return normalized in ("status<>'void'", 'status<>"void"', "status!='void'")


def _is_standalone_unconditional_unique(index):
    return bool(
        index.get("unique")
        and index.get("column_names") == _TARGET_COLUMNS
        and not index.get("duplicates_constraint")
        and _index_predicate(index) is None
    )


def upgrade():
    columns, uniques, indexes = _state()
    old_unique_names = {item.get("name") for item in uniques}

    # A previous deployment may have represented the old unconditional
    # uniqueness as a standalone unique index rather than (or as well as) a
    # table constraint. Drop that representation too, but never the partial
    # active index or any other partial index.
    for item in indexes:
        if (
            item.get("name")
            and item.get("name") != _ACTIVE_NAME
            and _is_standalone_unconditional_unique(item)
        ):
            op.drop_index(item["name"], table_name=_TABLE)

    # Keep a correct active partial index from a partial earlier run;
    # replace a same-named index that does not enforce the intended rule.
    active_indexes = [item for item in indexes if item.get("name") == _ACTIVE_NAME]
    active_index_ok = any(_is_correct_active_index(item) for item in active_indexes)
    if active_indexes and not active_index_ok:
        op.drop_index(_ACTIVE_NAME, table_name=_TABLE)

    with op.batch_alter_table(
        _TABLE,
        naming_convention=BATCH_NAMING_CONVENTION,
    ) as batch_op:
        if _OLD_NAME in old_unique_names:
            batch_op.drop_constraint(_OLD_NAME, type_="unique")
        for name, column in (
            (
                "voided_by",
                sa.Column(
                    "voided_by",
                    sa.Integer(),
                    sa.ForeignKey(
                        "users.id",
                        name="fk_opening_balance_batches_voided_by_users",
                    ),
                    nullable=True,
                ),
            ),
            ("voided_at", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True)),
            ("void_reason", sa.Column("void_reason", sa.Text(), nullable=True)),
        ):
            if name not in columns:
                batch_op.add_column(column)

    if not active_index_ok:
        op.create_index(
            _ACTIVE_NAME,
            _TABLE,
            _TARGET_COLUMNS,
            unique=True,
            postgresql_where=sa.text("status <> 'void'"),
            sqlite_where=sa.text("status <> 'void'"),
        )


def downgrade():
    bind = op.get_bind()
    columns, uniques, indexes = _state()
    duplicate = bind.execute(sa.text(
        "SELECT company_id, opening_date, currency FROM opening_balance_batches "
        "GROUP BY company_id, opening_date, currency HAVING count(*) > 1 LIMIT 1"
    )).first()
    if duplicate:
        raise RuntimeError(
            "Cannot restore the unconditional opening-batch unique constraint "
            "while voided replacement batches share a date and currency."
        )

    if any(item.get("name") == _ACTIVE_NAME for item in indexes):
        op.drop_index(_ACTIVE_NAME, table_name=_TABLE)

    already_unique = any(
        item.get("column_names") == _TARGET_COLUMNS for item in uniques
    ) or any(
        item.get("name") != _ACTIVE_NAME
        and _is_standalone_unconditional_unique(item)
        for item in indexes
    )
    with op.batch_alter_table(
        _TABLE,
        naming_convention=BATCH_NAMING_CONVENTION,
    ) as batch_op:
        for name in ("void_reason", "voided_at", "voided_by"):
            if name in columns:
                batch_op.drop_column(name)
        if not already_unique:
            batch_op.create_unique_constraint(_OLD_NAME, _TARGET_COLUMNS)
