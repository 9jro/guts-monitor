"""
Guts Monitor V2 - Database layer (SQLite)

Schema:
  accounts(id, username, ban_type, photo_id, started_at, finished_at, active)
    - id is the sequential GM ID source: GM-0001 == id 1 (zero-padded to 4 digits).
    - A username can appear multiple times (re-added after being closed) — each row
      gets its own id/GM ID and the previous row is left untouched in history.
  activity(id, event_type, account_id, username, created_at)
    - event_type: 'added' | 'unbanned'
  settings(key, value)
    - key/value store for owner_id, periodic-check bookkeeping, etc.
"""
import sqlite3
import time
from contextlib import contextmanager

import config


def gm_id(account_id: int) -> str:
    return f"GM-{account_id:04d}"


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
            "INSERT INTO settings(key,value) VALUES(?,?) "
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


# ---------- accounts: add / duplicate check ----------

def username_exists(username: str) -> bool:
    with get_conn() as c:
        row = c.execute("SELECT 1 FROM accounts WHERE username=? LIMIT 1", (username,)).fetchone()
        return row is not None


def add_account(username: str, ban_type: str, photo_id: str | None) -> int:
    started_at = int(time.time())
    with get_conn() as c:
        cur = c.execute(
            "INSERT INTO accounts(username, ban_type, photo_id, started_at, active) "
            "VALUES(?,?,?,?,1)",
            (username, ban_type, photo_id, started_at),
        )
        account_id = cur.lastrowid
        c.execute(
            "INSERT INTO activity(event_type, account_id, username, created_at) VALUES(?,?,?,?)",
            ("added", account_id, username, started_at),
        )
    return account_id


# ---------- listing / filtering ----------

def list_active(ban_type: str | None = None):
    query = "SELECT * FROM accounts WHERE active=1"
    params = []
    if ban_type:
        query += " AND ban_type=?"
        params.append(ban_type)
    query += " ORDER BY id DESC"
    with get_conn() as c:
        return c.execute(query, params).fetchall()


def list_history(ban_type: str | None = None, since_ts: int | None = None, limit: int = 30):
    query = "SELECT * FROM accounts WHERE active=0"
    params = []
    if ban_type:
        query += " AND ban_type=?"
        params.append(ban_type)
    if since_ts:
        query += " AND finished_at>=?"
        params.append(since_ts)
    query += " ORDER BY finished_at DESC LIMIT ?"
    params.append(limit)
    with get_conn() as c:
        return c.execute(query, params).fetchall()


# ---------- unban ----------

def get_active_by_username(username: str):
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM accounts WHERE username=? AND active=1 ORDER BY id DESC LIMIT 1",
            (username,),
        ).fetchone()


def unban_account(account_id: int) -> int:
    finished_at = int(time.time())
    with get_conn() as c:
        c.execute("UPDATE accounts SET active=0, finished_at=? WHERE id=?", (finished_at, account_id))
        row = c.execute("SELECT username FROM accounts WHERE id=?", (account_id,)).fetchone()
        c.execute(
            "INSERT INTO activity(event_type, account_id, username, created_at) VALUES(?,?,?,?)",
            ("unbanned", account_id, row["username"], finished_at),
        )
    return finished_at


# ---------- search ----------

def search_accounts(query: str):
    query = query.strip()
    with get_conn() as c:
        if query.upper().startswith("GM-"):
            try:
                target_id = int(query.upper().replace("GM-", "").lstrip("0") or "0")
            except ValueError:
                return []
            return c.execute("SELECT * FROM accounts WHERE id=?", (target_id,)).fetchall()
        username = query.lstrip("@")
        return c.execute(
            "SELECT * FROM accounts WHERE username=? ORDER BY id DESC", (username,)
        ).fetchall()


# ---------- stats ----------

def get_stats():
    with get_conn() as c:
        active = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE active=1").fetchone()["n"]
        unbanned = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE active=0").fetchone()["n"]
        total = c.execute("SELECT COUNT(*) AS n FROM accounts").fetchone()["n"]
        avg_row = c.execute(
            "SELECT AVG(finished_at - started_at) AS avg_tat FROM accounts WHERE active=0"
        ).fetchone()
        avg_tat = int(avg_row["avg_tat"]) if avg_row["avg_tat"] is not None else 0
    return {
        "active": active,
        "unbanned": unbanned,
        "total": total,
        "avg_tat_seconds": avg_tat,
    }


# ---------- recent activity ----------

def get_recent_activity(limit: int = 15):
    with get_conn() as c:
        return c.execute(
            "SELECT * FROM activity ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()


# ---------- periodic check bookkeeping ----------

def all_active_accounts():
    with get_conn() as c:
        return c.execute("SELECT * FROM accounts WHERE active=1").fetchall()


def record_check_result(success: bool):
    failures = int(get_setting("check_consecutive_failures") or "0")
    if success:
        failures = 0
    else:
        failures += 1
    set_setting("check_consecutive_failures", str(failures))
    set_setting("check_last_run", str(int(time.time())))
    return failures
