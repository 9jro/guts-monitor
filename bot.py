"""
Guts Monitor V2 - Telegram bot entry point.
Private, owner-only account monitor. See README_V2_AR.md for setup.
"""
import datetime
import logging
import random
import re
import time

from telegram import BotCommand, Update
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

# Instagram's own rules: letters, digits, '.' and '_' only, 1-30 chars,
# no leading/trailing dot, no consecutive dots.
USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")


def valid_username(username: str) -> bool:
    if not USERNAME_RE.fullmatch(username):
        return False
    if username.startswith(".") or username.endswith(".") or ".." in username:
        return False
    return True


# ---------------- access control & maintenance ----------------

def maintenance_on() -> bool:
    return database.get_setting("maintenance") == "on"


def maintenance_reply() -> str:
    return utils.maintenance_text(database.get_setting("maintenance_eta") or "soon")


def owner_only(handler):
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        owner_id = database.get_owner_id()
        if owner_id is None:
            database.claim_owner(user_id)
            owner_id = user_id
            await update.effective_message.reply_text(
                "✅ You are now the owner of this bot. Only you can use it."
            )
        if user_id != owner_id:
            await update.effective_message.reply_text(utils.not_authorized_text())
            return
        if maintenance_on() and handler.__name__ != "maintenance_cmd":
            await update.effective_message.reply_text(maintenance_reply())
            return
        return await handler(update, context)

    wrapped.__name__ = handler.__name__
    return wrapped


def parse_type_filter(args):
    """Returns (ban_type_or_None, ok). Case-insensitive match against BAN_TYPES."""
    if not args:
        return None, True
    wanted = " ".join(args).lower()
    for t in config.BAN_TYPES:
        if t.lower() == wanted:
            return t, True
    return None, False


async def edit_result(query, text: str):
    if query.message.photo:
        await query.edit_message_caption(caption=text)
    else:
        await query.edit_message_text(text)


# ---------------- basic commands ----------------

@owner_only
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Hi, I'm Guts. Here are the commands:\n\n"
        "/add - add an account\n"
        "/list [type] - active accounts\n"
        "/history [type] - completed accounts\n"
        "/search <username> - find an account\n"
        "/stats - dashboard\n"
        "/recent - latest activity\n"
        "/unban <username> - confirm an account is back\n"
        "/test - sample notification\n"
        "/settings - bot status\n"
        "/help - this list"
    )


@owner_only
async def settings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    last_backup = database.get_setting("last_backup_at")
    last_backup_text = (
        time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(int(last_backup))) if last_backup else "never"
    )
    failures = database.get_setting("check_consecutive_failures") or "0"
    await update.message.reply_text(
        "⚙️ Settings\n"
        f"Owner ID: {database.get_owner_id()}\n"
        f"Database: {config.DB_PATH}\n"
        f"Periodic check: {'on' if config.PERIODIC_CHECK_ENABLED else 'off'}, "
        f"every {config.CHECK_INTERVAL_MINUTES} min ({failures} recent failures)\n"
        f"Last backup: {last_backup_text}\n"
        f"Maintenance: {'on' if maintenance_on() else 'off'}"
    )


@owner_only
async def maintenance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            f"Maintenance is {'on' if maintenance_on() else 'off'}.\n"
            "Use /maintenance on <time> or /maintenance off."
        )
        return
    action = context.args[0].lower()
    if action == "on":
        eta = " ".join(context.args[1:]) or "soon"
        database.set_setting("maintenance", "on")
        database.set_setting("maintenance_eta", eta)
        await update.message.reply_text(f"🛠 Maintenance mode is on. Expected back: {eta}")
    elif action == "off":
        database.set_setting("maintenance", "off")
        await update.message.reply_text("✅ Maintenance mode is off.")
    else:
        await update.message.reply_text("Use /maintenance on <time> or /maintenance off.")


@owner_only
async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.text.strip() == "/":
        await update.message.reply_text("Where's the command? Type / followed by a command name.")
    else:
        await update.message.reply_text("Unknown command. Send /help to see the list.")


# ---------------- /add flow ----------------

@owner_only
async def add_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    context.user_data["step"] = "username"
    await update.message.reply_text("Send the username, without @.")


async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != database.get_owner_id():
        return
    if context.user_data.get("step") != "photo":
        return
    context.user_data["photo_id"] = update.message.photo[-1].file_id
    context.user_data["step"] = "confirm"
    await send_preview(update.message, context)


async def send_preview(message, context: ContextTypes.DEFAULT_TYPE):
    d = context.user_data
    await message.reply_photo(
        d["photo_id"],
        caption=f"Preview\nUsername: @{d['username']}\nType: {d['ban_type']}",
        reply_markup=confirm_cancel_keyboard(),
    )


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    if update.effective_user.id != database.get_owner_id():
        return  # non-owners get no free-text replies

    raw = update.message.text.strip()
    step = context.user_data.get("step")

    if maintenance_on():
        await update.message.reply_text(maintenance_reply())
        return

    if not step:
        if raw == "/":
            await update.message.reply_text("Where's the command? Type / followed by a command name.")
            return
        first_word = raw.split()[0].lower()
        if first_word in config.KNOWN_COMMANDS:
            await update.message.reply_text(utils.invalid_command_format_text())
            return
        await update.message.reply_text("I didn't understand that. Send /help to see the list.")
        return

    if step == "username":
        username = raw.lstrip("@")
        if not valid_username(username):
            await update.message.reply_text(
                "⚠️ Invalid username. Only letters, numbers, '.' and '_' are allowed "
                "(1-30 characters, no leading/trailing dot, no double dots). Send it again."
            )
            return
        if database.username_exists(username):
            await update.message.reply_text("⚠️ This username was added before.")
        context.user_data["username"] = username
        context.user_data["step"] = "ban_type"
        await update.message.reply_text("Choose the ban type:", reply_markup=ban_type_keyboard())

    elif step == "custom_type":
        context.user_data["ban_type"] = raw
        context.user_data["step"] = "photo"
        await update.message.reply_text("Send a photo for this account.")

    elif step == "ban_type":
        await update.message.reply_text("Please choose a ban type from the buttons.")

    elif step == "photo":
        await update.message.reply_text("Please send a photo for this account.")

    elif step == "confirm":
        await update.message.reply_text("Please confirm or cancel using the buttons.")


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    owner_id = database.get_owner_id()
    if owner_id is None or query.from_user.id != owner_id:
        await query.answer(utils.not_authorized_text(), show_alert=True)
        return
    if maintenance_on():
        await query.answer(maintenance_reply(), show_alert=True)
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
            await edit_result(query, "Something went missing. Please run /add again.")
            context.user_data.clear()
            return
        account_id = database.add_account(d["username"], d["ban_type"], d["photo_id"])
        context.user_data.clear()
        await edit_result(query, "✅ Saved.")

        # Immediate check; if reachable, a second check decides the auto-unban.
        await instagram_check.verify_account(context.bot, account_id, owner_id)
        acc = database.get_account(account_id)
        if acc and acc["active"] and acc["check_hits"] == 1:
            instagram_check.schedule_confirmation(context.job_queue, account_id)

    elif data == "confirm:cancel":
        context.user_data.clear()
        await edit_result(query, "❌ Cancelled. Nothing was saved.")


# ---------------- /unban & /test ----------------

@owner_only
async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Where's the username? Use: /unban <username>")
        return
    username = context.args[0].lstrip("@")
    account = database.get_active_by_username(username)

    if account is None:
        if database.username_exists(username):
            text = f"@{username} is already unbanned."
        else:
            reachable = await instagram_check.is_reachable(username)
            if reachable:
                text = (
                    f"@{username} looks reachable right now and doesn't need unbanning. "
                    "It isn't in the watch list."
                )
            else:
                text = f"@{username} is not in the watch list."
        await update.message.reply_text(text)
        return

    finished_at = database.unban_account(account["id"])
    await instagram_check.send_unban_notice(context.bot, update.effective_chat.id, account, finished_at)


@owner_only
async def test_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Fully automatic sample. Never touches the real database or stats."""
    ban_type = random.choice([t for t in config.BAN_TYPES if t != "Other"])
    tat_text = utils.fmt_duration(random.randint(120, 172800))
    text = utils.unban_notice_text(config.TEST_PLACEHOLDER_USERNAME, tat_text, ban_type)
    try:
        with open(config.TEST_PLACEHOLDER_IMAGE, "rb") as f:
            await update.message.reply_photo(f, caption=text)
    except FileNotFoundError:
        await update.message.reply_text(text)


# ---------------- listing / search / stats / recent ----------------

@owner_only
async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ban_type, ok = parse_type_filter(context.args)
    if not ok:
        await update.message.reply_text("Unknown type.\n" + ", ".join(config.BAN_TYPES))
        return
    rows = database.list_active(ban_type)
    if not rows:
        await update.message.reply_text("No active accounts.")
        return
    now = int(time.time())
    lines = ["Active accounts:"]
    for r in rows:
        lines.append(
            f"{utils.status_icon(True)} @{r['username']} | {r['ban_type']} | "
            f"{utils.fmt_duration(now - r['started_at'])}"
        )
    await update.message.reply_text("\n".join(lines))


@owner_only
async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ban_type, ok = parse_type_filter(context.args)
    if not ok:
        await update.message.reply_text("Unknown type.\n" + ", ".join(config.BAN_TYPES))
        return
    rows = database.list_history(ban_type)
    if not rows:
        await update.message.reply_text("No completed accounts yet.")
        return
    lines = ["Completed accounts:"]
    for r in rows:
        lines.append(
            f"{utils.status_icon(False)} @{r['username']} | {r['ban_type']} | "
            f"TAT: {utils.fmt_duration(r['finished_at'] - r['started_at'])}"
        )
    await update.message.reply_text("\n".join(lines))


@owner_only
async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Where's the username? Use: /search <username>")
        return
    rows = database.search_accounts(context.args[0].lstrip("@"))
    if not rows:
        await update.message.reply_text("No matching records.")
        return
    now = int(time.time())
    lines = []
    for r in rows:
        active = bool(r["active"])
        end = now if active else r["finished_at"]
        lines.append(
            f"{utils.status_icon(active)} @{r['username']} | {r['ban_type']} | "
            f"{utils.status_label(active)} | TAT: {utils.fmt_duration(end - r['started_at'])}"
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
        lines.append(f"{when} | @{r['username']} | {action}")
    await update.message.reply_text("\n".join(lines))


# ---------------- startup ----------------

async def post_init(application: Application):
    await application.bot.set_my_commands([
        BotCommand("add", "Add an account"),
        BotCommand("list", "Active accounts"),
        BotCommand("history", "Completed accounts"),
        BotCommand("search", "Find an account"),
        BotCommand("stats", "Dashboard"),
        BotCommand("recent", "Latest activity"),
        BotCommand("unban", "Confirm an account is back"),
        BotCommand("test", "Sample notification"),
        BotCommand("settings", "Bot status"),
        BotCommand("help", "Show commands"),
    ])

    # Confirms every restart (including one triggered by a fresh deploy) in
    # Telegram, so an owner knows a code update actually took effect without
    # having to check Railway's dashboard.
    owner_id = database.get_owner_id()
    if owner_id:
        when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(int(time.time())))
        try:
            await application.bot.send_message(
                chat_id=owner_id,
                text=f"🔄 Guts Monitor restarted and is running.\n{when}",
            )
        except Exception:
            logger.exception("Failed to send startup notice")


def main():
    if not config.BOT_TOKEN:
        raise RuntimeError("Set BOT_TOKEN as an environment variable. Never hardcode it.")

    database.init_db()

    app = Application.builder().token(config.BOT_TOKEN).post_init(post_init).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("settings", settings_cmd))
    app.add_handler(CommandHandler("maintenance", maintenance_cmd))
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
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command))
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
            'JobQueue not available. Install with: pip install "python-telegram-bot[job-queue]". '
            "Periodic checks and auto-backup are disabled."
        )

    logger.info("Guts Monitor V2 starting")
    app.run_polling()


if __name__ == "__main__":
    main()
