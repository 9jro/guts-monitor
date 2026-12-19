"""
Guts Monitor V2 - Telegram bot entry point.
Private, owner-only account-tracking bot. See README_V2_AR.md for setup.
"""
import datetime
import logging
import time

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import backup
import config
import database
import instagram_check
import utils
from keyboards import ban_type_keyboard, confirm_cancel_keyboard

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("guts_monitor")


# ---------------- access control ----------------

def owner_only(handler):
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        owner_id = database.get_owner_id()
        if owner_id is None:
            database.claim_owner(user_id)
            owner_id = user_id
            await update.effective_message.reply_text(
                "✅ You have been set as the owner of this bot. Only you can use it from now on."
            )
        if user_id != owner_id:
            await update.effective_message.reply_text(utils.not_authorized_text())
            return
        return await handler(update, context)
    return wrapped


# ---------------- basic commands ----------------

@owner_only
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Guts Monitor V2\n\n"
        "Commands:\n"
        "/add - add an account to monitor\n"
        "/list [type] - active accounts\n"
        "/history [type] - completed accounts\n"
        "/stats - dashboard\n"
        "/search <username|GM-ID> - search\n"
        "/recent - recent activity\n"
        "/unban <username> - confirm an account is back\n"
        "/test - send a sample notification\n"
        "/settings - bot settings\n"
        "/help - this message"
    )


@owner_only
async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)


@owner_only
async def settings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = database.get_owner_id()
    last_backup = database.get_setting("last_backup_at")
    last_backup_text = (
        time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(int(last_backup))) if last_backup else "never yet"
    )
    failures = database.get_setting("check_consecutive_failures") or "0"
    await update.message.reply_text(
        "⚙️ Settings\n"
        f"Owner ID: {owner_id}\n"
        f"Database path: {config.DB_PATH}\n"
        f"Periodic check: {'on' if config.PERIODIC_CHECK_ENABLED else 'off'} "
        f"(every {config.CHECK_INTERVAL_MINUTES}m, {failures} consecutive failures)\n"
        f"Last backup: {last_backup_text}"
    )


# ---------------- /add flow ----------------

@owner_only
async def add_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    context.user_data["step"] = "username"
    await update.message.reply_text("Send the username, without @.")


@owner_only
async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /unban username")
        return
    username = context.args[0].lstrip("@")
    account = database.get_active_by_username(username)
    if not account:
        await update.message.reply_text(f"No active account found for @{username}.")
        return
    finished_at = database.unban_account(account["id"])
    tat_text = utils.fmt_duration(finished_at - account["started_at"])
    text = utils.unban_notice_text(username, database.gm_id(account["id"]), tat_text, account["ban_type"])
    if account["photo_id"]:
        await update.message.reply_photo(account["photo_id"], caption=text)
    else:
        await update.message.reply_text(text)


@owner_only
async def test_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Fully automatic sample notification. Never touches the real database or stats."""
    sample_tat = utils.fmt_duration(8129)  # fixed, readable sample duration
    text = utils.unban_notice_text(
        config.TEST_PLACEHOLDER_USERNAME, config.TEST_GM_ID, sample_tat, config.BAN_TYPES[1]
    )
    try:
        with open(config.TEST_PLACEHOLDER_IMAGE, "rb") as f:
            await update.message.reply_photo(f, caption=text)
    except FileNotFoundError:
        await update.message.reply_text(text)


async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = database.get_owner_id()
    if owner_id is None or update.effective_user.id != owner_id:
        return
    if context.user_data.get("step") != "photo":
        return
    photo_id = update.message.photo[-1].file_id
    context.user_data["photo_id"] = photo_id
    context.user_data["step"] = "confirm"
    await send_preview(update.message, context)


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    owner_id = database.get_owner_id()
    user_id = update.effective_user.id

    raw = update.message.text.strip()

    # command-format validation: a known command word sent without a leading "/"
    first_word = raw.split()[0].lower() if raw else ""
    if first_word in config.KNOWN_COMMANDS and not context.user_data.get("step"):
        await update.message.reply_text(utils.invalid_command_format_text(first_word))
        return

    if owner_id is None or user_id != owner_id:
        return  # silently ignore free text from non-owners; commands already gate access

    step = context.user_data.get("step")
    if not step:
        return

    if step == "username":
        username = raw.lstrip("@")
        if database.username_exists(username):
            await update.message.reply_text("⚠️ This username was previously added.")
        context.user_data["username"] = username
        context.user_data["step"] = "ban_type"
        await update.message.reply_text("Choose the ban type:", reply_markup=ban_type_keyboard())

    elif step == "custom_type":
        context.user_data["ban_type"] = raw
        context.user_data["step"] = "photo"
        await update.message.reply_text("Send a photo for this account.")

    else:
        return  # waiting on a button press (ban_type / confirm) or a photo — ignore stray text


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    owner_id = database.get_owner_id()
    if owner_id is None or query.from_user.id != owner_id:
        await query.answer(utils.not_authorized_text(), show_alert=True)
        return
    await query.answer()

    data = query.data
    if data.startswith("bantype:"):
        chosen = data.split(":", 1)[1]
        if chosen == "Other":
            context.user_data["step"] = "custom_type"
            await query.edit_message_text("Send the custom ban type.")
        else:
            context.user_data["ban_type"] = chosen
            context.user_data["step"] = "photo"
            await query.edit_message_text(f"Ban type: {chosen}\n\nNow send a photo for this account.")

    elif data == "confirm:save":
        d = context.user_data
        if not all(k in d for k in ("username", "ban_type", "photo_id")):
            await query.edit_message_text("Something went missing — please run /add again.")
            context.user_data.clear()
            return
        account_id = database.add_account(d["username"], d["ban_type"], d["photo_id"])
        context.user_data.clear()
        await query.edit_message_caption(
            caption=f"✅ Saved as {database.gm_id(account_id)}."
        ) if query.message.photo else await query.edit_message_text(
            f"✅ Saved as {database.gm_id(account_id)}."
        )

    elif data == "confirm:cancel":
        context.user_data.clear()
        if query.message.photo:
            await query.edit_message_caption(caption="❌ Cancelled. Nothing was saved.")
        else:
            await query.edit_message_text("❌ Cancelled. Nothing was saved.")


async def send_preview(message, context: ContextTypes.DEFAULT_TYPE):
    d = context.user_data
    caption = (
        f"Preview\n"
        f"Username: @{d['username']}\n"
        f"Type: {d['ban_type']}"
    )
    await message.reply_photo(d["photo_id"], caption=caption, reply_markup=confirm_cancel_keyboard())


# ---------------- listing / history / search / stats / recent ----------------

@owner_only
async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ban_type = " ".join(context.args) if context.args else None
    rows = database.list_active(ban_type)
    if not rows:
        await update.message.reply_text("No active accounts.")
        return
    now = int(time.time())
    lines = ["Active accounts:"]
    for r in rows:
        lines.append(
            f"{utils.status_icon(True)} {database.gm_id(r['id'])} | @{r['username']} | "
            f"{r['ban_type']} | {utils.fmt_duration(now - r['started_at'])}"
        )
    await update.message.reply_text("\n".join(lines))


@owner_only
async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ban_type = " ".join(context.args) if context.args else None
    rows = database.list_history(ban_type)
    if not rows:
        await update.message.reply_text("No completed accounts yet.")
        return
    lines = ["Completed accounts:"]
    for r in rows:
        lines.append(
            f"{utils.status_icon(False)} {database.gm_id(r['id'])} | @{r['username']} | "
            f"{r['ban_type']} | TAT: {utils.fmt_duration(r['finished_at'] - r['started_at'])}"
        )
    await update.message.reply_text("\n".join(lines))


@owner_only
async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Usage: /search username  or  /search GM-0007")
        return
    rows = database.search_accounts(" ".join(context.args))
    if not rows:
        await update.message.reply_text("No matching records.")
        return
    now = int(time.time())
    lines = []
    for r in rows:
        active = bool(r["active"])
        tat = utils.fmt_duration((r["finished_at"] - r["started_at"]) if not active else (now - r["started_at"]))
        lines.append(
            f"{utils.status_icon(active)} {database.gm_id(r['id'])} | @{r['username']} | "
            f"{r['ban_type']} | {utils.status_label(active)} | TAT: {tat}"
        )
    await update.message.reply_text("\n".join(lines))


@owner_only
async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    s = database.get_stats()
    await update.message.reply_text(
        "📊 Stats\n"
        f"Active Accounts: {s['active']}\n"
        f"Total Unbanned: {s['unbanned']}\n"
        f"Average TAT: {utils.fmt_duration(s['avg_tat_seconds'])}\n"
        f"Total Monitored: {s['total']}"
    )


@owner_only
async def recent_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = database.get_recent_activity()
    if not rows:
        await update.message.reply_text("No activity yet.")
        return
    lines = ["🕒 Recent activity:"]
    for r in rows:
        when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created_at"]))
        action = "Account Added" if r["event_type"] == "added" else "Account Unbanned"
        lines.append(f"{when} | {database.gm_id(r['account_id'])} | @{r['username']} | {action}")
    await update.message.reply_text("\n".join(lines))


# ---------------- startup ----------------

def main():
    if not config.BOT_TOKEN:
        raise RuntimeError("Set BOT_TOKEN as an environment variable — never hardcode it.")

    database.init_db()

    app = Application.builder().token(config.BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("settings", settings_cmd))
    app.add_handler(CommandHandler("add", add_cmd))
    app.add_handler(CommandHandler("list", list_cmd))
    app.add_handler(CommandHandler("history", history_cmd))
    app.add_handler(CommandHandler("search", search_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("recent", recent_cmd))
    app.add_handler(CommandHandler("unban", unban_cmd))
    app.add_handler(CommandHandler("test", test_cmd))

    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))

    if app.job_queue is not None:
        if config.PERIODIC_CHECK_ENABLED:
            app.job_queue.run_repeating(
                instagram_check.run_periodic_check_job,
                interval=config.CHECK_INTERVAL_MINUTES * 60,
                first=60,
            )
        app.job_queue.run_daily(
            backup.run_daily_backup_job,
            time=datetime.time(hour=config.BACKUP_HOUR_UTC, tzinfo=datetime.timezone.utc),
        )
    else:
        logger.warning(
            "JobQueue not available — install with: pip install \"python-telegram-bot[job-queue]\". "
            "Periodic checks and auto-backup are disabled."
        )

    logger.info("Guts Monitor V2 starting...")
    app.run_polling()


if __name__ == "__main__":
    main()
