from telegram import InlineKeyboardButton, InlineKeyboardMarkup
import config


def ban_type_keyboard():
    rows = [[InlineKeyboardButton(t, callback_data=f"bantype:{t}")] for t in config.BAN_TYPES]
    return InlineKeyboardMarkup(rows)


def confirm_cancel_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Confirm & Save", callback_data="confirm:save"),
        InlineKeyboardButton("❌ Cancel", callback_data="confirm:cancel"),
    ]])
