"""
Spending guard. Every paid tool calls require_confirmation() before it touches
a paid endpoint. Unless the caller passes confirmed=True (which the model may
do only after the user said yes), nothing is run: the tool returns the account
balance and the estimated cost so the user can decide first.

The balance comes from the free GET /v1/credits/balance. If that lookup fails
the guard still holds; the reply just says the balance is unknown.
"""

from __future__ import annotations

from typing import Any

from threads_mcp import settings
from threads_mcp.client import get_balance
from threads_mcp.transport import SocialCrawlError

import requests

_LOOKUP_ERRORS = (SocialCrawlError, requests.RequestException, TimeoutError)


def balance_info(api_key: str) -> dict[str, Any]:
    """{"credits_balance", "days_left", "credits_per_day"} or {"credits_balance": None, "balance_error": ...}."""
    try:
        b = get_balance(api_key)
    except _LOOKUP_ERRORS as exc:
        return {"credits_balance": None, "balance_error": f"could not read the balance: {exc}"}
    return {"credits_balance": b.get("balance"), "credits_per_day": b.get("credits_per_day"),
            "days_left": b.get("days_left")}


def with_balance(estimate: dict[str, Any], api_key: str) -> dict[str, Any]:
    """A dry_run estimate plus the current balance, so one reply shows both."""
    return {**estimate, **balance_info(api_key)}


def _question(tool: str, balance: int | None, total: dict[str, int], niche: int | None = None) -> str:
    cost = f"estimated cost about {total['typical']} credits (at most {total['max']})"
    if balance is None:
        return f"{tool}: balance unknown, {cost}." + (f" If the hashtags are niche, about {niche}." if niche else "") + " Run it?"
    msg = f"{tool}: balance {balance} credits, {cost}."
    if balance < total["typical"]:
        msg += " WARNING: the balance does not cover even the typical cost."
    elif balance < total["max"]:
        msg += " Note: the balance may not cover the maximum."
    if niche:
        msg += f" If the hashtags turn out to be niche (fallback_full), expect about {niche} credits instead."
    return msg + " Run it?"


def require_confirmation(api_key: str, tool: str, estimate: dict[str, Any], confirmed: bool) -> dict[str, Any] | None:
    """None = go ahead. Otherwise return this payload to the caller instead of running."""
    if confirmed or not settings.CONFIRM_BEFORE_SPENDING:
        return None
    info = balance_info(api_key)
    total = estimate["total"]
    return {
        "status": "needs_confirmation",
        "tool": tool,
        **info,
        "estimate": {"min": total["min"], "typical": total["typical"], "max": total["max"],
                     "if_hashtags_are_niche_typical": estimate.get("if_hashtags_are_niche_typical"),
                     "breakdown": estimate.get("breakdown")},
        "ask_the_user": _question(tool, info.get("credits_balance"), total,
                                  estimate.get("if_hashtags_are_niche_typical")),
        "instruction": "Nothing was run and nothing was charged. Show the user the balance and the estimated cost, "
                       "and ask whether to run it. Only after an explicit yes call this same tool again with the "
                       "same arguments and confirmed=true. If the user declines or does not answer, do not call it "
                       "again. Never set confirmed=true on your own.",
    }
