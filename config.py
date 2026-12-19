"""
Guts Monitor V2 - Configuration.
All sensitive or environment-specific values come from environment variables.
"""
import os

# --- Telegram ---
BOT_TOKEN = os.getenv("BOT_TOKEN")  # REQUIRED. Set in Railway variables, never in code.

# --- Owner / access control ---
# If OWNER_ID is set, only that user can use the bot.
# If empty, the first user to send /start becomes the permanent owner.
OWNER_ID_ENV = os.getenv("OWNER_ID", "").strip()
OWNER_ID = int(OWNER_ID_ENV) if OWNER_ID_ENV.isdigit() else None

# --- Database ---
# On Railway, mount a persistent Volume (e.g. /data) and set DB_PATH=/data/guts_monitor.db.
DB_PATH = os.getenv("DB_PATH", "guts_monitor.db")

# --- Backups ---
BACKUP_DIR = os.getenv("BACKUP_DIR", "backups")
BACKUP_HOUR_UTC = int(os.getenv("BACKUP_HOUR_UTC", "3"))
BACKUP_KEEP = int(os.getenv("BACKUP_KEEP", "7"))
BACKUP_SEND_TO_OWNER = os.getenv("BACKUP_SEND_TO_OWNER", "true").lower() == "true"

# --- Periodic Instagram check (best effort) ---
PERIODIC_CHECK_ENABLED = os.getenv("PERIODIC_CHECK_ENABLED", "true").lower() == "true"
CHECK_INTERVAL_MINUTES = int(os.getenv("CHECK_INTERVAL_MINUTES", "10"))
CHECK_FAILURE_ALERT_THRESHOLD = int(os.getenv("CHECK_FAILURE_ALERT_THRESHOLD", "3"))
# An account is auto-marked as unbanned only after this many consecutive "reachable" checks.
CONFIRM_HITS = int(os.getenv("CONFIRM_HITS", "2"))
# Delay between the add-time check and the confirmation check.
CONFIRM_DELAY_SECONDS = int(os.getenv("CONFIRM_DELAY_SECONDS", "30"))

# --- Business rules ---
BAN_TYPES = ["Log Fake", "Log New", "Log Fraud", "Log harm", "Log Sexual", "Other"]
SIGNED_BY = os.getenv("SIGNED_BY", "@i9rol")
TEST_PLACEHOLDER_USERNAME = "username"

# --- Visual identity (reference for a future Mini App) ---
COLORS = {
    "background": "#171313",
    "card": "#29201D",
    "copper": "#D18B65",
    "copper_light": "#E6B18F",
}

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
TEST_PLACEHOLDER_IMAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_placeholder.png")

KNOWN_COMMANDS = {
    "start", "help", "add", "list", "history", "search", "stats", "recent",
    "unban", "test", "settings", "maintenance",
}
