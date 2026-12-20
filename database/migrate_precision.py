"""Explicit additive migration. Never invoked by startup or database initialization."""
from sqlalchemy import Numeric, inspect


COLUMNS = (("SaleItems", "line_cost"), ("InventoryCostLayers", "remaining_value"))


def _add_columns(connection, columns):
    inspector = inspect(connection)
    quote = connection.dialect.identifier_preparer.quote
    pending = []
    for table, name in columns:
        fields = {field["name"]: field for field in inspector.get_columns(table)}
        if name not in fields:
            pending.append((table, name))
            continue
        field = fields[name]
        kind = field["type"]
        if not (isinstance(kind, Numeric) and kind.precision == 22
                and kind.scale == 2 and field["nullable"]):
            raise ValueError(f"Unexpected definition of {table}.{name}")

    for table, name in pending:
        connection.exec_driver_sql(
            f"ALTER TABLE {quote(table)} ADD {quote(name)} NUMERIC(22,2) NULL"
        )
    return pending


def migrate(engine):
    """Validate both tables before applying either change, without backfilling."""
    with engine.begin() as connection:
        if connection.dialect.name == "sqlite":
            # SQLite legacy transaction mode does not start a transaction for DDL.
            connection.exec_driver_sql("BEGIN")
        return _add_columns(connection, COLUMNS)
