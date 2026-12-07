"""Application configuration."""

from __future__ import annotations

import os
import re
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent

load_dotenv(ROOT_DIR / ".env")

APP_PORT = int(os.getenv("APP_PORT", "8000"))
DEMO_PAYMENT_SIGNATURE = os.getenv("DEMO_PAYMENT_SIGNATURE", "mock-payment-signature")
ENABLE_DEMO_CHECKOUT = os.getenv("ENABLE_DEMO_CHECKOUT", "true").lower() == "true"

DB_SCHEMA = os.getenv("DB_SCHEMA", "audio")
if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", DB_SCHEMA):
    raise ValueError("DB_SCHEMA 必须为小写字母、数字或下划线组成的 PostgreSQL 模式名")

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "user": os.getenv("DB_USER", "customer_service"),
    "password": os.getenv("DB_PASSWORD", ""),
    "dbname": os.getenv("DB_NAME", "customer_service"),
    "autocommit": False,
    "connect_timeout": int(os.getenv("DB_CONNECT_TIMEOUT", "5")),
    "sslmode": os.getenv("DB_SSLMODE", "prefer"),
    "options": (
        f"-c search_path={DB_SCHEMA} -c timezone=Asia/Shanghai "
        f"-c statement_timeout={int(os.getenv('DB_STATEMENT_TIMEOUT_MS', '15000'))} "
        f"-c lock_timeout={int(os.getenv('DB_LOCK_TIMEOUT_MS', '5000'))}"
    ),
}
