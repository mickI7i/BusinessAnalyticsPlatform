import os
from urllib.parse import quote_plus
from uuid import uuid4

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from database.access import TenantSession

load_dotenv()

DB_SERVER = os.getenv("DB_SERVER")
DB_NAME = os.getenv("DB_NAME", "BusinessAnalyticsPlatform")
DB_DRIVER = os.getenv("DB_DRIVER", "ODBC Driver 18 for SQL Server")


def _allows_local_certificate_trust(server, opt_in):
    return (
        server.lower() in {"localhost", "localhost\\sqlexpress"}
        and opt_in.lower() == "yes"
    )


if DB_SERVER:
    # Use SQL Server when DB_SERVER is configured in .env or Streamlit Secrets
    trust_local_certificate = _allows_local_certificate_trust(
        DB_SERVER, os.getenv("DB_TRUST_LOCAL_CERTIFICATE", "")
    )
    connection_string = (
        f"DRIVER={{{DB_DRIVER}}};"
        f"SERVER={DB_SERVER};"
        f"DATABASE={DB_NAME};"
        "Trusted_Connection=yes;"
        "Encrypt=yes;"
        f"TrustServerCertificate={'yes' if trust_local_certificate else 'no'};"
    )
    connection_url = "mssql+pyodbc:///?odbc_connect=" + quote_plus(connection_string)
    engine = create_engine(
        connection_url,
        hide_parameters=True,
        pool_pre_ping=True,
    )
else:
    # Automatically fall back to SQLite when no SQL Server is configured (e.g., Streamlit Cloud)
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DB_PATH = os.path.join(BASE_DIR, "business_analytics.db")
    connection_url = f"sqlite:///{DB_PATH}"
    engine = create_engine(
        connection_url,
        connect_args={"check_same_thread": False},
        hide_parameters=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


# CLI maintenance and identity services only. Pages use TenantSession.
MaintenanceSession = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
SessionLocal = sessionmaker(
    class_=TenantSession,
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False
)

# All application writes use SessionLocal. Include the revision in cache keys
# so a read already in progress at commit cannot repopulate the current cache.
_data_revision = uuid4().hex


def data_revision():
    return _data_revision


@event.listens_for(MaintenanceSession, "after_flush")
@event.listens_for(SessionLocal, "after_flush")
def _mark_write(session, flush_context):
    if any(type(row).__module__ == "database.models"
           for row in session.new.union(session.dirty).union(session.deleted)):
        session.info["data_changed"] = True


@event.listens_for(MaintenanceSession, "after_commit")
@event.listens_for(SessionLocal, "after_commit")
def _publish_write(session):
    global _data_revision
    if not session.in_nested_transaction() and session.info.pop("data_changed", False):
        _data_revision = uuid4().hex


@event.listens_for(MaintenanceSession, "after_rollback")
@event.listens_for(SessionLocal, "after_rollback")
def _discard_write(session):
    if not session.in_nested_transaction():
        session.info.pop("data_changed", None)
