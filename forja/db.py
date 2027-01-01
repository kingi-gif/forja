"""SQLite local de Forja."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    developer TEXT NOT NULL DEFAULT 'LuisTheKing',
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'utilidad',
    platforms TEXT NOT NULL DEFAULT '["linux"]',
    price_cents INTEGER NOT NULL DEFAULT 0 CHECK (price_cents >= 0),
    version TEXT NOT NULL DEFAULT '0.1.0',
    logo TEXT NOT NULL DEFAULT '',
    package_name TEXT NOT NULL DEFAULT '',
    package_sha256 TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'publicada' CHECK (status IN ('publicada','en_revision','bloqueada')),
    is_official INTEGER NOT NULL DEFAULT 0,
    commission_bps INTEGER NOT NULL DEFAULT 100,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_apps_category ON apps(category);
CREATE INDEX IF NOT EXISTS idx_apps_status ON apps(status);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL DEFAULT '',
    developer TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'utilidad',
    platforms TEXT NOT NULL DEFAULT '["linux"]',
    price_cents INTEGER NOT NULL DEFAULT 0 CHECK (price_cents >= 0),
    version TEXT NOT NULL DEFAULT '0.1.0',
    package_name TEXT NOT NULL DEFAULT '',
    package_size INTEGER NOT NULL DEFAULT 0,
    package_sha256 TEXT NOT NULL DEFAULT '',
    scan_status TEXT NOT NULL DEFAULT 'revisar' CHECK (scan_status IN ('limpio','revisar','bloqueado')),
    scan_json TEXT NOT NULL DEFAULT '{}',
    fee_bps INTEGER NOT NULL DEFAULT 100,
    gross_cents INTEGER NOT NULL DEFAULT 0,
    fee_cents INTEGER NOT NULL DEFAULT 0,
    payout_cents INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'en_revision' CHECK (status IN ('en_revision','publicada','rechazada')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_submissions_status ON submissions(status, id DESC);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT 'Anónimo',
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_app ON reviews(app_id, id DESC);

CREATE TABLE IF NOT EXISTS system_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    app_id TEXT NOT NULL DEFAULT '',
    ok INTEGER NOT NULL DEFAULT 0,
    returncode INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL DEFAULT '',
    token TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL DEFAULT 'user',
    developer_mode INTEGER NOT NULL DEFAULT 0,
    developer_name TEXT NOT NULL DEFAULT '',
    totp_secret TEXT NOT NULL DEFAULT '',
    two_factor_enabled INTEGER NOT NULL DEFAULT 0,
    two_factor_method TEXT NOT NULL DEFAULT 'totp',
    recovery_codes TEXT NOT NULL DEFAULT '[]',
    email_verified INTEGER NOT NULL DEFAULT 0,
    phone TEXT NOT NULL DEFAULT '',
    phone_verified INTEGER NOT NULL DEFAULT 0,
    pending_code_hash TEXT NOT NULL DEFAULT '',
    pending_code_expires TEXT NOT NULL DEFAULT '',
    pending_code_channel TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sms_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    to_phone TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT 'local-demo',
    sent INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS login_challenges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS library (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    app_slug TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'wishlist' CHECK (kind IN ('owned','wishlist')),
    license_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(account_id, app_slug, kind)
);
CREATE INDEX IF NOT EXISTS idx_library_account ON library(account_id);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    app_slug TEXT NOT NULL,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    fee_cents INTEGER NOT NULL DEFAULT 0,
    payout_cents INTEGER NOT NULL DEFAULT 0,
    commission_bps INTEGER NOT NULL DEFAULT 0,
    provider TEXT NOT NULL DEFAULT 'local-demo',
    reference TEXT NOT NULL DEFAULT '',
    license_key TEXT NOT NULL DEFAULT '',
    receipt_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_purchases_account ON purchases(account_id, id DESC);

CREATE TABLE IF NOT EXISTS payment_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference TEXT NOT NULL UNIQUE,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    app_slug TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'app',
    addon_key TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'MXN',
    commission_bps INTEGER NOT NULL DEFAULT 0,
    fee_cents INTEGER NOT NULL DEFAULT 0,
    payout_cents INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    provider_session_id TEXT NOT NULL DEFAULT '',
    provider_payment_id TEXT NOT NULL DEFAULT '',
    checkout_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    paid_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_payment_orders_account ON payment_orders(account_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_payment_orders_status ON payment_orders(status);

CREATE TABLE IF NOT EXISTS payment_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    event_id TEXT NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(provider, event_id)
);

CREATE TABLE IF NOT EXISTS email_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    to_email TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT 'local-demo',
    sent INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS addons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    app_slug TEXT NOT NULL,
    addon_key TEXT NOT NULL DEFAULT 'ai',
    license_key TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(account_id, app_slug, addon_key)
);
CREATE INDEX IF NOT EXISTS idx_addons_account ON addons(account_id);

CREATE TABLE IF NOT EXISTS packs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    app_slugs TEXT NOT NULL DEFAULT '[]',
    price_cents INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


APP_EXTRA_COLUMNS = {
    "banner": "TEXT NOT NULL DEFAULT ''",
    "accent": "TEXT NOT NULL DEFAULT ''",
    "discount_pct": "INTEGER NOT NULL DEFAULT 0",
    "discount_ends_at": "TEXT NOT NULL DEFAULT ''",
    "tags": "TEXT NOT NULL DEFAULT '[]'",
    "screenshots": "TEXT NOT NULL DEFAULT '[]'",
    "trailer_url": "TEXT NOT NULL DEFAULT ''",
    "is_featured": "INTEGER NOT NULL DEFAULT 0",
    "sales_count": "INTEGER NOT NULL DEFAULT 0",
    "addon_name": "TEXT NOT NULL DEFAULT ''",
    "addon_price_cents": "INTEGER NOT NULL DEFAULT 0",
}


def _migrate(conn: sqlite3.Connection) -> None:
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(apps)").fetchall()}
    for name, ddl in APP_EXTRA_COLUMNS.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE apps ADD COLUMN {name} {ddl}")
    acc_cols = {row["name"] for row in conn.execute("PRAGMA table_info(accounts)").fetchall()}
    extra = {
        "password_hash": "TEXT NOT NULL DEFAULT ''",
        "role": "TEXT NOT NULL DEFAULT 'user'",
        "developer_mode": "INTEGER NOT NULL DEFAULT 0",
        "developer_name": "TEXT NOT NULL DEFAULT ''",
        "totp_secret": "TEXT NOT NULL DEFAULT ''",
        "two_factor_enabled": "INTEGER NOT NULL DEFAULT 0",
        "two_factor_method": "TEXT NOT NULL DEFAULT 'totp'",
        "recovery_codes": "TEXT NOT NULL DEFAULT '[]'",
        "email_verified": "INTEGER NOT NULL DEFAULT 0",
        "phone": "TEXT NOT NULL DEFAULT ''",
        "phone_verified": "INTEGER NOT NULL DEFAULT 0",
        "pending_code_hash": "TEXT NOT NULL DEFAULT ''",
        "pending_code_expires": "TEXT NOT NULL DEFAULT ''",
        "pending_code_channel": "TEXT NOT NULL DEFAULT ''",
    }
    for col, ddl in extra.items():
        if col not in acc_cols:
            conn.execute(f"ALTER TABLE accounts ADD COLUMN {col} {ddl}")


def init_db(path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(p)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()
