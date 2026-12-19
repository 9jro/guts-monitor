"""
Guts Monitor V2 - Configuration
All values come from environment variables so no secrets ever live in the code.
"""
import os

# --- Telegram ---
BOT_TOKEN = os.getenv("BOT_TOKEN")  # REQUIRED. Set this in Railway variables, never in code.

# --- Owner / access control ---
# If OWNER_ID is set, only that Telegram user id can use the bot.
# If it's left empty, the FIRST person to send /start becomes the permanent owner
# (claimed once, stored in the database settings table).
OWNER_ID_ENV = os.getenv("OWNER_ID", "").strip()
OWNER_ID = int(OWNER_ID_ENV) if OWNER_ID_ENV.isdigit() else None

# --- Database ---
# IMPORTANT: on Railway, mount a persistent Volume (e.g. at /data) and set
# DB_PATH=/data/guts_monitor.db — otherwise the database resets on every deploy/restart.
DB_PATH = os.getenv("DB_PATH", "guts_monitor.db")

# --- Backups ---
BACKUP_DIR = os.getenv("BACKUP_DIR", "backups")
BACKUP_HOUR_UTC = int(os.getenv("BACKUP_HOUR_UTC", "3"))  # daily backup time, 24h UTC
BACKUP_KEEP = int(os.getenv("BACKUP_KEEP", "7"))  # how many daily backups to keep locally
BACKUP_SEND_TO_OWNER = os.getenv("BACKUP_SEND_TO_OWNER", "true").lower() == "true"

# --- Periodic Instagram check (best-effort, semi-automatic) ---
PERIODIC_CHECK_ENABLED = os.getenv("PERIODIC_CHECK_ENABLED", "true").lower() == "true"
CHECK_INTERVAL_MINUTES = int(os.getenv("CHECK_INTERVAL_MINUTES", "20"))
CHECK_FAILURE_ALERT_THRESHOLD = int(os.getenv("CHECK_FAILURE_ALERT_THRESHOLD", "3"))

# --- Business rules ---
BAN_TYPES = ["Log Fake", "Log New", "Log Fraud", "Log harm", "Log Sexual", "Other"]
SIGNED_BY = os.getenv("SIGNED_BY", "z1.sv")
TEST_PLACEHOLDER_USERNAME = "username"
TEST_GM_ID = "GM-TEST"

# --- Visual identity (reference for any future Mini App front-end) ---
COLORS = {
    "background": "#171313",
    "card": "#29201D",
    "copper": "#D18B65",
    "copper_light": "#E6B18F",
}

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
TEST_PLACEHOLDER_IMAGE = os.path.join(ASSETS_DIR, "test_placeholder.png")

KNOWN_COMMANDS = {
    "start", "help", "add", "list", "status", "history", "stats",
    "search", "recent", "settings", "test", "unban",
}
