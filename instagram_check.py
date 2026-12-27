"""
Guts Monitor V2 - Instagram reachability checks (BEST EFFORT).

Honest limitation: Instagram has no official API for a public account's
disabled status, and profile pages can show login walls to bots. A reachable
page is therefore a signal, not proof. To reduce false positives, an account
is only auto-marked as unbanned after CONFIRM_HITS consecutive reachable checks.

Flow:
  - Periodic job: checks every active account. Consecutive reachable checks
    count up; once they reach CONFIRM_HITS the account is marked unbanned and
    the unban notice is sent. Any unreachable check resets the counter.
  - On add: one immediate check, then a second check after CONFIRM_DELAY_SECONDS.
  - If the check mechanism fails repeatedly, the owner is alerted once.
"""
import logging
from urllib.parse import quote

import httpx

import config
import database
import utils

logger = logging.getLogger(__name__)

PROFILE_URL = "https://www.instagram.com/{username}/"
UNAVAILABLE_MARKERS = ("Sorry, this page isn't available", "page not found")

# A page is only counted as "reachable" when it carries one of these -- actual
# evidence of a live profile (follower/post data in the page's own metadata
# or embedded JSON). A 200 response alone proves nothing: Instagram serves
# generic login-wall / app-shell pages for unauthenticated requests that look
# identical whether the account is active, disabled, or doesn't exist.
REACHABLE_MARKERS = (
    'property="og:description"',
    '"edge_followed_by"',
    '"graphql":{"user"',
)


async def check_profile(username: str) -> tuple[bool, bool]:
    """Returns (request_succeeded, looks_reachable)."""
    try:
        # quote() prevents characters like '#', '?' or '/' in the username
        # from being treated as part of the URL's structure (e.g. a fragment
        # that gets silently dropped, turning the request into a request for
        # instagram.com's homepage instead of a 404).
        safe_username = quote(username, safe="")
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                PROFILE_URL.format(username=safe_username),
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=10,
                follow_redirects=True,
            )
        if resp.status_code == 404:
            return True, False
        if resp.status_code != 200:
            # Anything other than a clean 200 (rate limit, redirect loop,
            # server error) is not a confirmed result either way.
            return True, False
        if str(resp.url).rstrip("/").endswith("accounts/login"):
            # Redirected to the login wall -- content below is generic and
            # proves nothing about this specific username.
            return True, False

        body = resp.text[:40000]
        if any(m in body for m in UNAVAILABLE_MARKERS):
            return True, False

        reachable = any(m in body for m in REACHABLE_MARKERS)
        return True, reachable
    except Exception:
        logger.exception("Profile check failed for %s", username)
        return False, False


async def is_reachable(username: str):
    """True / False, or None if the check itself failed."""
    ok, reachable = await check_profile(username)
    return reachable if ok else None


async def send_unban_notice(bot, chat_id: int, account, finished_at: int):
    tat_text = utils.fmt_duration(finished_at - account["started_at"])
    text = utils.unban_notice_text(account["username"], tat_text, account["ban_type"])
    try:
        if account["photo_id"]:
            await bot.send_photo(chat_id=chat_id, photo=account["photo_id"], caption=text)
        else:
            await bot.send_message(chat_id=chat_id, text=text)
    except Exception:
        logger.exception("Failed to send unban notice")


async def verify_account(bot, account_id: int, owner_id: int) -> bool:
    """
    Runs one check for an active account and applies the two-hit rule.
    Returns False only if the check itself failed (network/block).
    """
    account = database.get_account(account_id)
    if not account or not account["active"]:
        return True

    ok, reachable = await check_profile(account["username"])
    if not ok:
        return False

    if not reachable:
        database.reset_check_hits(account_id)
        return True

    hits = database.increment_check_hits(account_id)
    if hits >= config.CONFIRM_HITS:
        finished_at = database.unban_account(account_id)
        await send_unban_notice(bot, owner_id, account, finished_at)
    return True


async def run_periodic_check_job(context):
    if not config.PERIODIC_CHECK_ENABLED:
        return
    owner_id = database.get_owner_id()
    accounts = database.all_active_accounts()
    if not owner_id or not accounts:
        return

    any_ok = False
    for acc in accounts:
        if await verify_account(context.bot, acc["id"], owner_id):
            any_ok = True

    failures = database.record_check_result(any_ok)
    if failures == config.CHECK_FAILURE_ALERT_THRESHOLD:
        try:
            await context.bot.send_message(
                chat_id=owner_id,
                text=(
                    "⚠️ The periodic check keeps failing and may be blocked. "
                    "Automatic detection is unreliable until it recovers."
                ),
            )
        except Exception:
            logger.exception("Failed to send check-degraded alert")


async def verify_job(context):
    """One-off confirmation check scheduled after an account is added."""
    owner_id = database.get_owner_id()
    if owner_id:
        await verify_account(context.bot, context.job.data, owner_id)


def schedule_confirmation(job_queue, account_id: int):
    if job_queue is None:
        return
    job_queue.run_once(verify_job, when=config.CONFIRM_DELAY_SECONDS, data=account_id)
