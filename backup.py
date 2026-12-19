"""
Guts Monitor V2 - Auto backup

Takes a daily copy of the SQLite database. Two layers of protection:
  1. A local dated copy kept under BACKUP_DIR (last BACKUP_KEEP days).
  2. (optional) The backup file is also sent as a Telegram document to the
     owner, so a copy survives even if the whole Railway volume is lost.

This does NOT replace a real persistent volume / external database — it's a
safety net on top of it, per the project's "no data loss" requirement.
"""
import glob
import os
import shutil
import time
from datetime import datetime, timezone

import config
import database
import logging

logger = logging.getLogger(__name__)


def _ensure_backup_dir():
    os.makedirs(config.BACKUP_DIR, exist_ok=True)


def make_backup_file() -> str | None:
    """Copies the live DB to a dated file and prunes old ones. Returns the new file path."""
    if not os.path.exists(config.DB_PATH):
        logger.warning("Backup skipped: database file not found at %s", config.DB_PATH)
        return None

    _ensure_backup_dir()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    dest = os.path.join(config.BACKUP_DIR, f"guts_monitor_{stamp}.db")
    shutil.copy2(config.DB_PATH, dest)

    # prune: keep only the most recent BACKUP_KEEP files
    files = sorted(glob.glob(os.path.join(config.BACKUP_DIR, "guts_monitor_*.db")))
    for old_file in files[: max(0, len(files) - config.BACKUP_KEEP)]:
        try:
            os.remove(old_file)
        except OSError:
            pass

    database.set_setting("last_backup_at", str(int(time.time())))
    database.set_setting("last_backup_file", dest)
    return dest


async def run_daily_backup_job(context):
    """JobQueue callback: makes a backup and, if configured, sends it to the owner."""
    dest = make_backup_file()
    if not dest:
        return
    if config.BACKUP_SEND_TO_OWNER:
        owner_id = database.get_owner_id()
        if owner_id:
            try:
                with open(dest, "rb") as f:
                    await context.bot.send_document(
                        chat_id=owner_id,
                        document=f,
                        filename=os.path.basename(dest),
                        caption="📦 Daily Guts Monitor backup",
                    )
            except Exception:
                logger.exception("Failed to send backup document to owner")
