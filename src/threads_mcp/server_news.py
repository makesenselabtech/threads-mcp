"""
Threads NEWS server: news feeds as raw material for posts. Free (RSS, no credits, no key).
Two default blocks: `ai` (English sources) and `serbia` (Serbian outlets; strength = how many outlets wrote about it),
plus a separate Google Trends snapshot (`threads_trends_now`) for light, attention-grabbing posts.
Run: `threads-mcp-news`.
"""

from __future__ import annotations

import logging
from typing import Any

from threads_mcp import mcp_common, news
from threads_mcp.mcp_common import TOOL_ERRORS, Toolset, error_payload
from threads_mcp.next_steps import next_steps

logger = logging.getLogger(__name__)
TOOLSET = Toolset("news")


@TOOLSET.free_remote
def threads_news_fetch(block: str, days: int, keywords: str = "", min_outlets: int = 0, limit: int = 15, end_date: str = "") -> dict[str, Any]:
    """Read the news feeds of a block and return the strongest stories of a date window, as raw material for a post.
    Free: no credits, no API key. Reads public RSS/Atom feeds only.

    Blocks: "ai" = English sources on AI (lab blogs, tech press, arXiv research, Hacker News with points); "serbia" =
    Serbian outlets (N1, B92, Blic, Danas, Politika, Telegraf, Nova.rs, Kurir, RTS), where a story's strength is how many
    different outlets wrote about it (min_outlets default 2 there; 1 for ai). Headlines come in the original language:
    translate for the user. Every story carries its source links: cite them, and take facts only from the items.

    Args:
        block: "ai" or "serbia" (or a block the user added with threads_news_sources). Ask the user which.
        days: Window size ending today (UTC) or at end_date, inclusive. Required: ask the user (e.g. 1, 2 or 7).
        keywords: Optional comma separated words; keep only stories mentioning one of them (any script).
        min_outlets: Keep stories covered by at least this many outlets (0 = the block's default).
        limit: Max stories returned (default 15).
        end_date: Optional ISO date (YYYY-MM-DD) to end the window on instead of today.
    """
    try:
        result = news.fetch_news(block, days, keywords=keywords, min_outlets=min_outlets, limit=limit, end_date=end_date)
    except (*TOOL_ERRORS, OSError) as exc:
        logger.warning("threads_news_fetch failed: %s", exc)
        return error_payload(exc)
    result["next_steps"] = next_steps("threads_news_fetch", result, mcp_common.AVAILABLE)
    return result


@TOOLSET.free_remote
def threads_trends_now(geo: str, limit: int = 10) -> dict[str, Any]:
    """What people search for on Google right now in a country (Google Trends "trending now"). Free: no credits, no key.
    A SEPARATE source: not compared with the news feeds or anything else. Use it as context for light, non-expert,
    attention-grabbing posts (what everyone is talking about today). It is a snapshot of now (about 10 queries), not a date window.

    Each trend has the query, Google's rounded search count and up to 3 articles explaining it (cite them; take facts only from them).
    Queries come in the local language and script: translate for the user.

    Args:
        geo: Two-letter country code, e.g. RS (Serbia), US, DE, GB. Required: ask the user.
        limit: Max trends returned (default 10, which is all Google gives).
    """
    try:
        result = news.fetch_trends(geo, limit=limit)
    except (*TOOL_ERRORS, OSError) as exc:
        logger.warning("threads_trends_now failed: %s", exc)
        return error_payload(exc)
    result["next_steps"] = next_steps("threads_trends_now", result, mcp_common.AVAILABLE)
    return result


@TOOLSET.free
def threads_news_sources(add_block: str = "", add_name: str = "", add_url: str = "", remove_block: str = "", remove_name: str = "") -> dict[str, Any]:
    """List the news sources per block (free, local). Optionally add one source (add_block + add_name + add_url) or
    remove one (remove_block + remove_name); the change is stored in the user's own news_sources.json and affects only
    this user. Only public http(s) feed URLs are accepted. Change sources only when the user asks.

    Args:
        add_block: Block to add the source to ("ai", "serbia" or a new block name).
        add_name: Display name of the new source.
        add_url: RSS/Atom feed URL.
        remove_block: Block to remove a source from.
        remove_name: Name of the source to remove (defaults can be switched off, user additions deleted).
    """
    try:
        changed = news.edit_sources(add_block=add_block, add_name=add_name, add_url=add_url,
                                    remove_block=remove_block, remove_name=remove_name)
        blocks = news.load_sources()
    except (*TOOL_ERRORS, OSError) as exc:
        return error_payload(exc)
    return {"changed": changed or None, "file": str(news.sources_file()),
            "blocks": {b: [{"name": s["name"], "url": s["url"]} for s in lst] for b, lst in blocks.items()}}
