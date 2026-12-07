"""The ONLY module that reads database credentials.

Rules (see docs/DASHBOARD_PLAN.md section 1.2):
- Credentials come from the git-ignored .env. Prefer a read-only role via
  DASH_PGUSER / DASH_PGPASSWORD; falls back to PGUSER / PGPASSWORD.
- Every session is forced read-only (default_transaction_read_only=on).
- Always pass values as bound parameters (text(":name")), never by string formatting.
- Never return connection details or raw DB errors to the browser.
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Engine

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
log = logging.getLogger(__name__)


class DataUnavailable(RuntimeError):
    """Raised instead of DB errors so callers can show a generic message."""


@lru_cache(maxsize=1)
def engine() -> Engine:
    user = os.getenv("DASH_PGUSER") or os.getenv("PGUSER")
    password = os.getenv("DASH_PGPASSWORD") or os.getenv("PGPASSWORD")
    host = os.getenv("PGHOST")
    if not (user and password and host):
        raise DataUnavailable("Database settings missing: copy .env.example to .env and fill it in.")
    url = URL.create(
        "postgresql+psycopg2",
        username=user, password=password, host=host,
        port=int(os.getenv("PGPORT", "5432")), database=os.getenv("PGDATABASE", "postgres"),
    )
    return create_engine(
        url,
        pool_size=3, max_overflow=2, pool_pre_ping=True, pool_recycle=1800,
        connect_args={
            "sslmode": os.getenv("PGSSLMODE", "require"),
            "connect_timeout": 15,
            "application_name": "pgh-food-safety-dashboard",
            "options": "-c default_transaction_read_only=on -c statement_timeout=60000",
        },
    )


def query(sql: str, params: dict | None = None) -> pd.DataFrame:
    """Run a read-only query and return a DataFrame. DB errors are logged server-side only."""
    try:
        with engine().connect() as conn:
            return pd.read_sql(text(sql), conn, params=params or {})
    except DataUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - deliberately opaque to the client
        log.error("query failed: %s", type(exc).__name__)
        log.debug("query failure detail", exc_info=True)
        raise DataUnavailable("Data is temporarily unavailable.") from None
