"""
Guts Monitor V2 - Periodic Instagram availability check (BEST EFFORT, semi-automatic)

IMPORTANT / HONEST LIMITATION:
Instagram has no official API that reports a public account's "disabled" status,
and unauthenticated scraping of profile pages is against Instagram's Terms of
Service and can be rate-limited or blocked at any time. This check is therefore
a heuristic ALERT ONLY — it never auto-confirms an unban. The owner still
confirms manually with /unban. Treat every alert from this feature as "go check
manually", not as ground truth.

Approach: periodically request each active account's public profile URL and
look for signals that the account might be reachable again. If the check
mechanism itself fails repeatedly (network errors, blocks), the owner is
alerted that the periodic check is degraded — so it is never silently broken.
"""
import logging

import httpx

import config
import database

logger = logging.getLogger(__name__)

PROFILE_URL = "https://www.instagram.com/{username}/"
UNAVAILABLE_MARKERS = ("Sorry, this page isn't available", "page not found")


async def _check_one(client: httpx.AsyncClient, username: str) -> tuple[bool, bool]:
    """
    Returns (request_succeeded, looks_available).
    looks_available is only meaningful when request_succeeded is True.
    """
    try:
        resp = await client.get(
            PROFILE_URL.format(username=username),
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
            follow_redirects=True,
        )
        if resp.status_code == 404:
            return True, False
        body = resp.text[:20000] if resp.status_code == 200 else ""
        looks_available = resp.status_code == 200 and not any(m in body for m in UNAVAILABLE_MARKERS)
        return True, looks_available
    except Exception:
        return False, False


async def run_periodic_check_job(context):
    if not config.PERIODIC_CHECK_ENABLED:
        return

    accounts = database.all_active_accounts()
    owner_id = database.get_owner_id()
    if not accounts or not owner_id:
        return

    any_request_succeeded = False
    async with httpx.AsyncClient() as client:
        for acc in accounts:
            ok, looks_available = await _check_one(client, acc["username"])
            if ok:
                any_request_succeeded = True
                if looks_available:
                    gm = database.gm_id(acc["id"])
                    try:
                        await context.bot.send_message(
                            chat_id=owner_id,
                            text=(
                                f"👀 Possible change detected for @{acc['username']} ({gm}).\n"
                                f"This is NOT confirmed — please verify manually, then run "
                                f"/unban {acc['username']} if it's really back."
                            ),
                        )
                    except Exception:
                        logger.exception("Failed to send periodic-check alert")

    failures = database.record_check_result(any_request_succeeded or not accounts)
    if failures == config.CHECK_FAILURE_ALERT_THRESHOLD:
        try:
            await context.bot.send_message(
                chat_id=owner_id,
                text=(
                    "⚠️ The periodic Instagram check has failed repeatedly and may be "
                    "blocked or broken. Automatic alerts are unreliable until this is "
                    "resolved — please rely on manual checks for now."
                ),
            )
        except Exception:
            logger.exception("Failed to send check-degraded alert")
