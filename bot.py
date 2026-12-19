import os
import sqlite3
import time
from datetime import timedelta
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

TOKEN = os.getenv("BOT_TOKEN")
DB = "guts_monitor.db"

def conn():
    return sqlite3.connect(DB)

def init_db():
    with conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            ban_type TEXT NOT NULL,
            started_at INTEGER NOT NULL,
            photo_id TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            finished_at INTEGER
        )""")

def fmt(seconds):
    d, rem = divmod(max(0, seconds), 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}d {h}h {m}m {s}s"
    return f"{h}h {m}m {s}s"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Guts Monitor\\n\\n"
        "الأوامر:\\n"
        "/add - إضافة حساب للمراقبة\\n"
        "/list - الحسابات النشطة\\n"
        "/status - حالة البوت\\n"
        "/history - الحسابات المكتملة\\n"
        "/test - تجربة الإشعار\\n"
        "/unban - تأكيد عودة حساب\\n"
        "/help - المساعدة\\n\\n"
        "تنبيه: تأكيد فك الحظر يدوي في هذه النسخة."
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)

async def add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["adding"] = "username"
    await update.message.reply_text("أرسل اسم المستخدم بدون @.")

async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    state = context.user_data.get("adding")
    if not state:
        return
    value = update.message.text.strip()
    if state == "username":
        context.user_data["new_username"] = value.lstrip("@")
        context.user_data["adding"] = "type"
        await update.message.reply_text("أرسل نوع الحظر، مثال: Disabled")
    elif state == "type":
        context.user_data["new_type"] = value
        context.user_data["adding"] = "photo"
        await update.message.reply_text("أرسل صورة للحساب، أو اكتب skip لتجاوز الصورة.")
    elif state == "photo":
        if value.lower() == "skip":
            photo_id = None
        else:
            await update.message.reply_text("لم أستلم صورة. أرسل صورة أو اكتب skip.")
            return
        with conn() as c:
            c.execute("INSERT INTO accounts(username,ban_type,started_at,photo_id) VALUES(?,?,?,?)",
                      (context.user_data["new_username"], context.user_data["new_type"], int(time.time()), photo_id))
        context.user_data.clear()
        await update.message.reply_text("تمت إضافة الحساب وبدأ عداد الانتظار.")

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("adding") != "photo":
        return
    photo_id = update.message.photo[-1].file_id
    with conn() as c:
        c.execute("INSERT INTO accounts(username,ban_type,started_at,photo_id) VALUES(?,?,?,?)",
                  (context.user_data["new_username"], context.user_data["new_type"], int(time.time()), photo_id))
    context.user_data.clear()
    await update.message.reply_text("تمت إضافة الحساب وبدأ عداد الانتظار.")

async def list_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with conn() as c:
        rows = c.execute("SELECT id,username,ban_type,started_at FROM accounts WHERE active=1 ORDER BY id DESC").fetchall()
    if not rows:
        await update.message.reply_text("لا توجد حسابات نشطة.")
        return
    lines = ["الحسابات النشطة:"]
    for i, u, t, started in rows:
        lines.append(f"{i}. @{u} | {t} | {fmt(int(time.time())-started)}")
    await update.message.reply_text("\\n".join(lines))

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with conn() as c:
        active = c.execute("SELECT COUNT(*) FROM accounts WHERE active=1").fetchone()[0]
        done = c.execute("SELECT COUNT(*) FROM accounts WHERE active=0").fetchone()[0]
    await update.message.reply_text(f"حالة البوت: يعمل\\nالحسابات النشطة: {active}\\nالمكتملة: {done}")

async def history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with conn() as c:
        rows = c.execute("SELECT username,ban_type,started_at,finished_at FROM accounts WHERE active=0 ORDER BY finished_at DESC LIMIT 30").fetchall()
    if not rows:
        await update.message.reply_text("لا يوجد سجل مكتمل حتى الآن.")
        return
    lines = ["سجل الحسابات المكتملة:"]
    for u, t, started, finished in rows:
        lines.append(f"@{u} | {t} | TAT: {fmt(finished-started)}")
    await update.message.reply_text("\\n".join(lines))

async def send_unban_notice(message, username, ban_type, tat, photo_id=None):
    caption = (f"🟢 UNBANNED\\n\\n"
               f"you can use @{username} again\\n\\n"
               f"TAT: {tat}\\n"
               f"Type: {ban_type}\\n\\n"
               f"By: z1.sv")
    if photo_id:
        await message.reply_photo(photo_id, caption=caption)
    else:
        await message.reply_text(caption)

async def test(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with conn() as c:
        row = c.execute("SELECT username,ban_type,started_at,photo_id FROM accounts WHERE active=1 ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        await update.message.reply_text("أضف حسابًا أولًا باستخدام /add.")
        return
    u, t, started, photo = row
    await send_unban_notice(update.message, u, t, fmt(int(time.time())-started), photo)

async def unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدم الأمر هكذا: /unban اسم_المستخدم")
        return
    username = context.args[0].lstrip("@")
    with conn() as c:
        row = c.execute("SELECT id,ban_type,started_at,photo_id FROM accounts WHERE username=? AND active=1 ORDER BY id DESC LIMIT 1", (username,)).fetchone()
        if not row:
            await update.message.reply_text("لم أجد حسابًا نشطًا بهذا الاسم.")
            return
        account_id, ban_type, started, photo = row
        finished = int(time.time())
        c.execute("UPDATE accounts SET active=0,finished_at=? WHERE id=?", (finished, account_id))
    await send_unban_notice(update.message, username, ban_type, fmt(finished-started), photo)

def main():
    if not TOKEN:
        raise RuntimeError("ضع BOT_TOKEN في متغيرات الاستضافة، ولا تشاركه في المحادثات.")
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("add", add))
    app.add_handler(CommandHandler("list", list_cmd))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("history", history))
    app.add_handler(CommandHandler("test", test))
    app.add_handler(CommandHandler("unban", unban))
    app.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    app.run_polling()

if __name__ == "__main__":
    main()
