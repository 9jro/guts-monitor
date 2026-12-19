"""
Guts Monitor V2 - Formatting helpers
"""
import config


def fmt_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d:
        return f"{d}d {h}h {m}m {s}s"
    return f"{h}h {m}m {s}s"


def status_icon(active: bool) -> str:
    return "🔴" if active else "🟢"


def status_label(active: bool) -> str:
    return "Disabled" if active else "Unbanned"


def unban_notice_text(username: str, gm_id: str, tat_text: str, ban_type: str) -> str:
    """
    Final agreed format — no 'UNBANNED' title line, no blank lines between fields.
    Real newlines only (never literal \\n).
    """
    return (
        f"🟢 You can use @{username} again.\n"
        f"GM ID: {gm_id}\n"
        f"TAT: {tat_text}\n"
        f"Type: {ban_type}\n"
        f"By: {config.SIGNED_BY}"
    )


def not_authorized_text() -> str:
    return "🚫 This bot is private. You are not authorized to use it."


def invalid_command_format_text(word: str) -> str:
    return (
        "⚠️ Invalid command format.\n"
        "Please use \"/\" before commands.\n"
        f"Example: \"/{word}\""
    )
