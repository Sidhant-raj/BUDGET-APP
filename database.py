import hashlib
import os
import sqlite3
from pathlib import Path
from datetime import date
from contextlib import contextmanager

DB_PATH = Path(__file__).parent / "budget.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT '💸',
    color TEXT NOT NULL DEFAULT '#6C5CE7',
    kind TEXT NOT NULL DEFAULT 'expense',   -- 'expense' or 'income'
    monthly_limit REAL,
    is_predefined INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(user_id, name)
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    description TEXT DEFAULT '',
    date TEXT NOT NULL,                     -- YYYY-MM-DD
    type TEXT NOT NULL DEFAULT 'expense',   -- 'expense' or 'income'
    is_recurring INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(category_id) REFERENCES categories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS budgets (
    user_id INTEGER NOT NULL,
    month TEXT NOT NULL,                    -- YYYY-MM
    amount REAL NOT NULL,
    PRIMARY KEY (user_id, month),
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT,
    PRIMARY KEY (user_id, key),
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

-- Records a user explicitly undoing a recurring payment for a given month,
-- identified by the template's content (not its row id, to match the
-- content-based dedup used everywhere else recurring copies are matched).
-- apply_recurring checks this before (re)materialising a copy, so an undo
-- sticks instead of being silently recreated on the next page load.
CREATE TABLE IF NOT EXISTS recurring_skips (
    user_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    amount REAL NOT NULL,
    month TEXT NOT NULL,
    PRIMARY KEY (user_id, category_id, description, amount, month),
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
"""

DEFAULT_CATEGORIES = [
    ("Housing Rent",  "🏠", "#A8E063", "expense", 1),
    ("Investment",    "📈", "#00C896", "expense", 1),
    ("Food",          "🍔", "#FF6B6B", "expense", 1),
    ("Transport",     "🚗", "#3AB0FF", "expense", 1),
    ("Health",        "🏥", "#00D9A3", "expense", 1),
    ("Shopping",      "🛍️", "#FF6FA5", "expense", 1),
    ("Movies",         "🎬", "#FFB020", "expense", 1),
    ("Bills",         "💡", "#5C6AC4", "expense", 1),
    ("Other",         "📦", "#6B6B7B", "expense", 1),
    ("Income",        "💰", "#00D9A3", "income", 1),
]

DEFAULT_SETTINGS = {
    "currency": "₹",
    "theme": "light",
    "savings_goal": "0",
}


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def _set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        # Versioned migrations. v1: mark every user that already existed before
        # the onboarding feature as onboarded, so they are not forced through it.
        version = int(_get_meta(conn, "schema_version", "0") or 0)
        if version < 1:
            conn.execute(
                "INSERT OR IGNORE INTO settings (user_id, key, value) "
                "SELECT id, 'onboarded', '1' FROM users"
            )
            _set_meta(conn, "schema_version", "1")
        if version < 2:
            # v2: per-month setup tracking. Seed setup_month for users who
            # were already onboarded before this feature shipped, using the
            # current month, so they are not immediately forced through a
            # setup screen for a month they have already been using. New
            # users get setup_month set during onboarding instead.
            this_month = date.today().strftime("%Y-%m")
            conn.execute(
                "INSERT OR IGNORE INTO settings (user_id, key, value) "
                "SELECT user_id, 'setup_month', ? FROM settings "
                "WHERE key='onboarded' AND value='1'",
                (this_month,),
            )
            _set_meta(conn, "schema_version", "2")


# ---------------------------------------------------------------------------
# Password hashing (stdlib pbkdf2 - no extra dependency needed)
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$")
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()
    return check == digest


def seed_defaults_for_user(conn, user_id: int):
    conn.executemany(
        "INSERT INTO categories (user_id, name, icon, color, kind, is_predefined) VALUES (?,?,?,?,?,?)",
        [(user_id, *row) for row in DEFAULT_CATEGORIES],
    )
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings (user_id, key, value) VALUES (?, ?, ?)", (user_id, k, v)
        )
    # NOTE: no default budget is inserted — new users are guided through the
    # onboarding flow, where they set their monthly budget, recurring spends
    # and savings goal. The onboarding completion flips the `onboarded` flag.
