from __future__ import annotations

import json

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import DATABASE_PATH, DATABASE_URL


class Base(DeclarativeBase):
    pass


engine = create_engine(DATABASE_URL, future=True, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Columns added after the first release. create_all() does not alter existing tables, so they are
# added here to keep databases from earlier versions usable.
_ADDED_COLUMNS = {
    "sessions": {
        "platform": "VARCHAR(16) NOT NULL DEFAULT 'android'",
        "scenario": "TEXT",
        "app_version": "VARCHAR(64)",
        "os_version": "VARCHAR(64)",
        "device_model": "VARCHAR(128)",
        "is_demo": "BOOLEAN NOT NULL DEFAULT 0",
    },
    "flows": {
        "flow_id": "VARCHAR(128)",
        "request_size_bytes": "INTEGER",
        "response_size_bytes": "INTEGER",
        "request_body_truncated": "BOOLEAN NOT NULL DEFAULT 0",
        "response_body_truncated": "BOOLEAN NOT NULL DEFAULT 0",
        "query_params": "JSON",
        "request_content_type": "VARCHAR(255)",
        "body_note": "TEXT",
        "capture_category": "VARCHAR(32)",
        "http_version": "VARCHAR(16)",
        "tls_info": "JSON",
        "client_address": "VARCHAR(64)",
        "validation_status": "VARCHAR(16)",
        "user_agent": "TEXT",
        "client_app": "VARCHAR(255)",
        "client_platform": "VARCHAR(16)",
        "action_id": "INTEGER",
    },
}


def init_db() -> None:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Import models so every table is registered on Base before create_all().
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table, columns in _ADDED_COLUMNS.items():
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, column_type in columns.items():
                if name not in existing:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {column_type}"))
        connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_flows_flow_id ON flows (flow_id)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_flows_action_id ON flows (action_id)"))
        # Records captured before categories existed: derive the category from what was stored.
        connection.execute(
            text(
                "UPDATE flows SET capture_category = CASE "
                "WHEN error IS NOT NULL AND status_code IS NULL THEN 'network_error' "
                "WHEN is_https = 1 THEN 'https_decrypted' ELSE 'http' END "
                "WHERE capture_category IS NULL"
            )
        )
    _backfill_clients()


def _backfill_clients() -> None:
    """Derives user_agent/client_app for flows stored before those columns existed."""
    from app.services.clients import classify

    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT id, request_headers FROM flows WHERE user_agent IS NULL AND method IS NOT NULL")
        ).all()
        for flow_id, headers in rows:
            try:
                data = json.loads(headers) if isinstance(headers, str) else (headers or {})
            except ValueError:
                data = {}
            agent = next((value for key, value in data.items() if key.lower() == "user-agent"), "")
            app, platform = classify(agent)
            connection.execute(
                text("UPDATE flows SET user_agent = :agent, client_app = :app, client_platform = :platform WHERE id = :id"),
                {"agent": agent, "app": app, "platform": platform, "id": flow_id},
            )
