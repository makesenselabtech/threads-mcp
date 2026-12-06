"""
Thin client for the SocialCrawl Threads (Meta) API: one function per
endpoint, each a near 1:1 mirror of the HTTP call (params in, parsed JSON or
SocialCrawlError out). No ranking, date-window or filtering logic lives here
— see scenarios.py for that layer, built on top of these functions.

Docs: https://www.socialcrawl.dev/docs/threads

HTTP details (429 retries, background jobs, timeouts) live in transport.py and
settings.py.

Import this module from any script:
    from threads_mcp.client import search_posts, get_post_comments, search_users, SocialCrawlError
"""

from __future__ import annotations

from typing import Any

import requests

from threads_mcp.transport import SocialCrawlError, get_json
from threads_mcp.settings import BALANCE_URL, POST_COMMENTS_URL, POST_URL, USER_POSTS_URL, SEARCH_URL, SEARCH_USERS_URL

__all__ = ["search_posts", "get_post_comments", "get_post", "get_user_posts", "search_users", "get_balance", "SocialCrawlError"]


def search_posts(
    api_key: str,
    query: str,
    *,
    limit: int = 20,
    start_date: str = "",
    end_date: str = "",
    cursor: str = "",
    expand: str = "",
    coverage: str = "",
    include: str = "",
    label: str = "",
    relevance: str = "",
    judgments: str = "",
) -> dict[str, Any]:
    """Search public Threads posts matching a keyword or phrase.

    GET /v1/threads/search. Returns one sampled window of 15-20 posts (up to
    `limit`, 1-100); send the response's pagination.next_cursor back as
    `cursor` for the next, older window. coverage="full" additionally searches
    Threads' Top tab for names and phrases with no topic tag (costs more
    credits). include="engagement" adds view count and pinned flag to the
    first 20 results.

    Threads search is a sampled window and varies from run to run; a
    different set of posts on a repeat run is not data loss.
    """
    if not query:
        raise ValueError("query is required")

    params = {
        "query": query,
        "limit": str(limit),
        "start_date": start_date,
        "end_date": end_date,
        "cursor": cursor,
        "expand": expand,
        "coverage": coverage,
        "include": include,
        "label": label,
        "relevance": relevance,
        "judgments": judgments,
    }

    with requests.Session() as session:
        body = get_json(session, api_key, SEARCH_URL, params)

    if not body.get("success"):
        raise SocialCrawlError(body.get("error", {}))

    return body


def get_post_comments(
    api_key: str,
    url: str,
    *,
    limit: int = 20,
    trim: bool = False,
) -> dict[str, Any]:
    """Fetch the replies on one Threads post.

    GET /v1/threads/post/comments. `url` is the full post URL, e.g.
    https://www.threads.com/@zuck/post/DZpPDXbCeTt (threads.com and
    threads.net both accepted). There is one reply window and no cursor;
    raise `limit` (up to 50) to collect more replies in the same call.
    comment.parent_id is always null: Threads does not expose which comment a
    nested reply answers.
    """
    if not url:
        raise ValueError("url is required")

    params = {
        "url": url,
        "limit": str(limit),
        "trim": "true" if trim else "",
    }

    with requests.Session() as session:
        body = get_json(session, api_key, POST_COMMENTS_URL, params)

    if not body.get("success"):
        raise SocialCrawlError(body.get("error", {}))

    return body


def get_post(api_key: str, url: str) -> dict[str, Any]:
    """Fetch one post (a reply is a post too): text, author, likes, ext.in_reply_to_url.

    GET /v1/threads/post. 1 credit.
    """
    if not url:
        raise ValueError("url is required")
    with requests.Session() as session:
        body = get_json(session, api_key, POST_URL, {"url": url})
    if not body.get("success"):
        raise SocialCrawlError(body.get("error", {}))
    return body


def get_user_posts(api_key: str, handle: str) -> dict[str, Any]:
    """A profile's recent own posts (about 15, no cursor, no replies).

    GET /v1/threads/user/posts. 1 credit. `handle` without the @.
    """
    handle = (handle or "").strip().lstrip("@")
    if not handle:
        raise ValueError("handle is required")
    with requests.Session() as session:
        body = get_json(session, api_key, USER_POSTS_URL, {"handle": handle})
    if not body.get("success"):
        raise SocialCrawlError(body.get("error", {}))
    return body


def search_users(
    api_key: str,
    query: str,
    *,
    include: str = "",
    limit: int = 12,
) -> dict[str, Any]:
    """Search Threads accounts matching a term.

    GET /v1/threads/search/users. include="profile" adds follower count,
    bio, private flag and bio link to each match, for extra credits.
    """
    if not query:
        raise ValueError("query is required")

    params = {
        "query": query,
        "include": include,
        "limit": str(limit),
    }

    with requests.Session() as session:
        body = get_json(session, api_key, SEARCH_USERS_URL, params)

    if not body.get("success"):
        raise SocialCrawlError(body.get("error", {}))

    return body


def get_balance(api_key: str) -> dict[str, Any]:
    """Credit balance of the account.

    GET /v1/credits/balance: free (0 credits). Returns only what is useful to
    show: balance, credits_per_day and days_left (burn over the last 14 days).
    The response's top-up / checkout links are deliberately dropped.
    """
    with requests.Session() as session:
        body = get_json(session, api_key, BALANCE_URL, {})
    if not body.get("success"):
        raise SocialCrawlError(body.get("error", {}))
    data = body.get("data") or {}
    runway = data.get("runway") or {}
    return {
        "balance": data.get("balance"),
        "credits_per_day": runway.get("credits_per_day"),
        "days_left": runway.get("days_left"),
    }
