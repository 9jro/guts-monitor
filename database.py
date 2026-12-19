"""
Guts Monitor V2 - Database layer (SQLite).

accounts(id, username, ban_type, photo_id, started_at, finished_at, active, check_hits)
  - id is the internal row id (not shown to the user).
  - check_hits counts consecutive "reachable" checks for an active account.
activity(id, event_type, account_id, username, created_at)
  - event_type: 'added' | 'unbanned'
settings(key, value)
  - owner_id, maintenance, maintenance_eta, check bookkeeping, backup bookkeeping.
"""
import sqlite3
import time
from contextlib import contextmanager

import config


@contextmanager
def get_conn():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            ban_type TEXT NOT NULL,
            photo_id TEXT,
            started_at INTEGER NOT NULL,
            finished_at INTEGER,
            active INTEGER NOT NULL DEFAULT 1
        )""")
        try:
            c.execute("ALTER TABLE accounts ADD COLUMN check_hits INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            pass  # column already exists
        c.execute("""CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            account_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            created_at INTEGER NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_accounts_username ON accounts(username)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_accounts_active ON accounts(active)")


# ---------- settings / owner ----------

def get_setting(key: str):
    with get_conn() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None


def set_setting(key: str, value: str):
    with get_conn() as c:
        c.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def get_owner_id():
    if config.OWNER_ID is not None:
        return config.OWNER_ID
    stored = get_setting("owner_id")
    return int(stored) if stored else None


def claim_owner(user_id: int):
    set_setting("owner_id", str(user_id))


# ---------- accounts ----------

def username_exists(username: str) -> bool:
    with get_conn() as c:
        row = c.execute("SELECT 1 FROM accounts WHERE username=? LIMIT 1", (username,)).fetchone()
        return row is not None


def get_account(account_id: int):
    with get_conn() as c:
        return c.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()


def add_account(username: str, ban_type: str, photo_id):
    started_at = int(time.time())
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO accounts(username, ban_type, photo_id, started_at, active, check_hits) "
            "VALUES(?, ?, ?, ?, 1, 0)",
            (username, ban_type, photo_id, started_at),
        )
        account_id = cur.lastrowid
        c.execute(
            "INSERT INTO activity(event_type, account_id, username, created_at) VALUES(?, ?, ?, ?)",
            ("added", account_id, username, started_at),
        )
    return account_id


def list_active(ban_type=None):
    query = "SELECT * FROM accounts WHERE active=1"
    params = []
    if ban_type:
        query += " AND ban_type=?"
        params.append(ban_type)
    query += " ORDER BY id DESC"
    with get_conn() as c:
        return c.execute(query, params).fetchall()


def list_history(ban_type=None, limit: int = 30):
    query = "SELECT * FROM accounts WHERE active=0"
    params = []
    if ban_type:
        query += " AND ban_type=?"
        params.append(ban_type)
    query += " ORDER BY finished_at DESC LIMIT ?"
    params.append(limit)
    with get_conn() as c:
        return c.execute(query, params).fetchall()


def get_active_by_username(username: str):
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM accounts WHERE username=? AND active=1 ORDER BY id DESC LIMIT 1",
            (username,),
        ).fetchone()


def unban_account(account_id: int) -> int:
    finished_at = int(time.time())
    with get_conn() as c:
        c.execute(
            "UPDATE accounts SET active=0, finished_at=?, check_hits=0 WHERE id=?",
            (finished_at, account_id),
        )
        row = c.execute("SELECT username FROM accounts WHERE id=?", (account_id,)).fetchone()
        c.execute(
            "INSERT INTO activity(event_type, account_id, username, created_at) VALUES(?, ?, ?, ?)",
            ("unbanned", account_id, row["username"], finished_at),
        )
    return finished_at


def search_accounts(username: str):
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM accounts WHERE username=? ORDER BY id DESC", (username,)
        ).fetchall()


def get_stats():
    with get_conn() as c:
        active = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE active=1").fetchone()["n"]
        unbanned = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE active=0").fetchone()["n"]
        total = c.execute("SELECT COUNT(*) AS n FROM accounts").fetchone()["n"]
        avg_row = c.execute(
            "SELECT AVG(finished_at - started_at) AS avg_tat FROM accounts WHERE active=0"
        ).fetchone()
    avg_tat = int(avg_row["avg_tat"]) if avg_row["avg_tat"] is not None else 0
    return {"active": active, "unbanned": unbanned, "total": total, "avg_tat_seconds": avg_tat}


def get_recent_activity(limit: int = 15):
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM activity ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()


# ---------- periodic check bookkeeping ----------

def all_active_accounts():
    with get_conn() as c:
        return c.execute("SELECT * FROM accounts WHERE active=1").fetchall()


def increment_check_hits(account_id: int) -> int:
    with get_conn() as c:
        c.execute("UPDATE accounts SET check_hits = check_hits + 1 WHERE id=?", (account_id,))
        row = c.execute("SELECT check_hits FROM accounts WHERE id=?", (account_id,)).fetchone()
        return row["check_hits"]


def reset_check_hits(account_id: int):
    with get_conn() as c:
        c.execute("UPDATE accounts SET check_hits = 0 WHERE id=?", (account_id,))


def record_check_result(success: bool) -> int:
    failures = int(get_setting("check_consecutive_failures") or "0")
    failures = 0 if success else failures + 1
    set_setting("check_consecutive_failures", str(failures))
    set_setting("check_last_run", str(int(time.time())))
    return failures
