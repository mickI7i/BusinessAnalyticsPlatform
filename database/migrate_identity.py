"""Explicit local migration only. Never invoked from Streamlit."""
from sqlalchemy import inspect, select
from database.identity import Identity


def migrate(engine, *, rollback=False):
    with engine.begin() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        inspector = inspect(conn)
        if not inspector.has_table("Businesses"):
            raise RuntimeError("Initialize the business schema first.")
        tables = Identity.metadata.sorted_tables
        existing = [t for t in tables if inspector.has_table(t.name)]
        if existing and len(existing) != len(tables):
            raise RuntimeError("Incomplete identity schema. Review before continuing.")
        if existing:
            for table in tables:
                if set(table.c.keys()) != {c["name"] for c in inspector.get_columns(table.name)}:
                    raise RuntimeError("Unexpected identity schema.")
            if rollback:
                if any(conn.execute(select(t).limit(1)).first() for t in tables):
                    raise RuntimeError("Rollback refused. Identity tables contain records.")
                Identity.metadata.drop_all(conn)
        elif not rollback:
            Identity.metadata.create_all(conn)


if __name__ == "__main__":
    import argparse
    from database.connection import engine

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["apply", "rollback-empty"])
    migrate(engine, rollback=parser.parse_args().action == "rollback-empty")
