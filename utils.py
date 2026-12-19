"""
Guts Monitor V2 - Formatting helpers and user-facing texts (English).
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


def unban_notice_text(username: str, tat_text: str, ban_type: str) -> str:
    """Final agreed format: no title line, no blank lines, no internal IDs."""
    return (
        f"🟢 You can use @{username} again.\n"
        f"TAT: {tat_text}\n"
        f"Type: {ban_type}\n"
        f"By: {config.SIGNED_BY}"
    )


def not_authorized_text() -> str:
    return "🚫 This bot is private."


def maintenance_text(eta: str) -> str:
    return f"🛠 Guts is under maintenance.\nExpected back: {eta}"


def invalid_command_format_text() -> str:
    return "⚠️ Commands start with a slash (/). Add it before the command name."
