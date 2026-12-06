"""
Higher-level Threads "scenarios" for the MCP server, built on the deep search
(threads_search.deep_search) and the thin per-endpoint functions in
client.py: an explicit UTC date window ("today" means exactly what you
think it means), popularity ranking, and fetching each result's own replies.

Both scenarios share the search stack's conventions: several topic tags
(topic_tag="A, B") with topic_match "exact" / "contains", a credit budget
(max_credits), dry_run cost estimates, and failures that return what was
collected instead of losing it. Views are not used anywhere; engagement is
likes + comments.

Import this module from any script:
    from threads_mcp.scenarios import browse_posts, get_top_posts_with_comments
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from threads_mcp.client import get_post_comments
from threads_mcp.costs import estimate_cost, estimate_top_posts_cost
from threads_mcp.plan import COMMENTS_WINDOW, DEFAULT_MAX_CREDITS
from threads_mcp.posts import num
from threads_mcp.search import API_ERRORS, deep_search

__all__ = ["browse_posts", "get_top_posts_with_comments", "resolve_window", "RANK_BY_OPTIONS"]

# How each rank_by option scores a post, from its likes / comments / shares.
RANK_BY_OPTIONS: dict[str, Any] = {
    "likes": lambda p: num(p.get("likes")),
    "likes_comments": lambda p: num(p.get("likes")) + num(p.get("comments")),
    "likes_comments_shares": lambda p: num(p.get("likes")) + num(p.get("comments")) + num(p.get("shares")),
}

# post/comments has one fixed reply window (no cursor): always pull the largest one so ranking by likes picks the true
# top replies, not just whichever ones Threads happened to return first.

_DATE_WINDOW_NOTE = (
    '"Today" is the current calendar date in UTC, not the caller\'s local '
    "timezone. start_date/end_date above are the actual inclusive UTC "
    "calendar days sent to the Threads search, matched against each post's "
    "published_at."
)


def _resolve_date_window(days: int, end_date: str) -> tuple[date, date]:
    """Turn "today" / "last N days" into an explicit, unambiguous UTC date range.

    "Today" always means the current calendar date in UTC, never the caller's
    local timezone, since Threads' published_at timestamps are UTC. end_date
    (YYYY-MM-DD) overrides "today" when given. days=1 means just that one day;
    days=N means that day and the (N-1) days before it, both ends inclusive.
    """
    if days < 1:
        raise ValueError("days must be at least 1")
    try:
        end = date.fromisoformat(end_date) if end_date else datetime.now(timezone.utc).date()
    except ValueError:
        raise ValueError(f"end_date must be an ISO date YYYY-MM-DD, got {end_date!r}") from None
    return end - timedelta(days=days - 1), end


def resolve_window(days: int, start_date: str, end_date: str) -> tuple[str, str, dict[str, Any] | None]:
    """(start_date, end_date, date_window echo) from either `days` or raw dates; no dates -> no window."""
    if days and start_date:
        raise ValueError("pass either days (optionally with end_date as its last day) or start_date/end_date, not both")
    if days:
        start, end = _resolve_date_window(days, end_date)
        start_date, end_date = start.isoformat(), end.isoformat()
    if not (start_date or end_date):
        return "", "", None
    return start_date, end_date, {
        "start_date": start_date or None,
        "end_date": end_date or None,
        "timezone": "UTC",
        "note": _DATE_WINDOW_NOTE,
    }


def browse_posts(
    api_key: str,
    query: str = "",
    *,
    days: int = 0,
    end_date: str = "",
    start_date: str = "",
    topic_tag: str = "",
    topic_match: str = "exact",
    limit: int = 20,
    cursor: str = "",
    coverage: str = "",
    max_pages: int = 0,
    target_matches: int = 0,
    max_credits: int = DEFAULT_MAX_CREDITS,
    min_engagement: int = 0,
    save_csv: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Show Threads posts for a topic/keyword over a clear date window, in
    Threads' own search order: no popularity ranking and no replies lookup.
    Use get_top_posts_with_comments to rank by engagement and add top replies.

    Date window: pass `days` for the "today is the current UTC calendar date"
    window (days=1 = just today, days=N = today and the N-1 days before it;
    end_date moves the last day away from today), or raw start_date/end_date.
    With none of them there is no date restriction. The window actually used is echoed under date_window.

    Pass `query` (keyword search) and/or `topic_tag` (one or several topics,
    comma separated; topic_match "exact" or "contains"). Threads has no
    server-side "every post under this tag" mode, so the topic filter runs on
    the fetched pages: it can miss untagged posts, and max_pages / target_matches
    scroll deeper. Everything else (max_credits, min_engagement, save_csv,
    cursor, dry_run) behaves as in deep_search; the result is deep_search's
    plus date_window. dry_run returns the credit estimate without searching.
    """
    start, end, date_window = resolve_window(days, start_date, end_date)
    if dry_run:
        est = estimate_cost(query=query, topic_tag=topic_tag, limit=limit, coverage=coverage,
                            max_pages=max_pages, target_matches=target_matches, max_credits=max_credits)
        est["date_window"] = date_window
        return est

    result = deep_search(
        api_key, query=query, topic_tag=topic_tag, topic_match=topic_match, limit=limit,
        start_date=start, end_date=end, cursor=cursor, coverage=coverage, max_pages=max_pages,
        target_matches=target_matches, max_credits=max_credits, min_engagement=min_engagement,
        save_csv=save_csv, top_authors=0,
    )
    result["date_window"] = date_window
    return result


def get_top_posts_with_comments(
    api_key: str,
    query: str = "",
    *,
    days: int = 1,
    end_date: str = "",
    rank_by: str = "likes_comments",
    posts_limit: int = 5,
    comments_per_post: int = 5,
    search_limit: int = 30,
    search_pages: int = 1,
    coverage: str = "",
    topic_tag: str = "",
    topic_match: str = "exact",
    max_credits: int = DEFAULT_MAX_CREDITS,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Find the most popular Threads posts for a topic in a date window, each
    with its own most popular replies, in one call.

    "Popular" is `rank_by`: "likes_comments" (default), "likes" or
    "likes_comments_shares". Views are not used.

    Candidates: the search fetches `search_pages` pages of up to `search_limit`
    posts (1-100) inside the date window (see `_resolve_date_window`, echoed
    under date_window), keeps the ones matching `query` and/or `topic_tag`
    (comma separated, topic_match "exact" / "contains"), then ranks them. More
    pages find more candidates and cost more credits; max_credits caps the
    search (not the replies, 1 credit per top post).

    Replies are fetched only for the final top posts, with the endpoint's
    largest window (50), and re-ranked locally by likes. A failed replies call
    is reported on that post (comments_error) and the rest still return.

    Threads search is a sampled window: the same query can return different
    posts; fewer than `posts_limit` posts is expected, not a failure.
    dry_run returns the credit estimate (search + replies) without any call.
    """
    if rank_by not in RANK_BY_OPTIONS:
        raise ValueError(f"rank_by must be one of {sorted(RANK_BY_OPTIONS)}, got {rank_by!r}")
    if posts_limit < 1:
        raise ValueError("posts_limit must be at least 1")
    if not 0 <= comments_per_post <= COMMENTS_WINDOW:
        raise ValueError(f"comments_per_post must be between 0 and {COMMENTS_WINDOW}")
    if search_pages < 1:
        raise ValueError("search_pages must be at least 1")

    start, end = _resolve_date_window(days, end_date)
    date_window = {"start_date": start.isoformat(), "end_date": end.isoformat(),
                   "timezone": "UTC", "note": _DATE_WINDOW_NOTE}

    if dry_run:
        est = estimate_top_posts_cost(posts_limit=posts_limit, comments_per_post=comments_per_post, query=query, topic_tag=topic_tag,
                                      limit=search_limit, coverage=coverage, max_pages=search_pages,
                                      max_credits=max_credits)
        est["date_window"] = date_window
        return est

    search = deep_search(
        api_key, query=query, topic_tag=topic_tag, topic_match=topic_match, limit=search_limit,
        start_date=start.isoformat(), end_date=end.isoformat(), coverage=coverage,
        max_pages=search_pages, max_credits=max_credits, top_authors=0,
    )
    summary = search["summary"]
    credits_used = summary["credits_used"]

    score = RANK_BY_OPTIONS[rank_by]
    ranked = sorted(search["posts"], key=score, reverse=True)[:posts_limit]

    results = []
    for rank, post in enumerate(ranked, start=1):
        entry: dict[str, Any] = {
            "rank": rank,
            "url": post["url"],
            "author": post["author"],
            "text": post["text"],
            "published_at": post["published_at"],
            "topic_tag": post["topic_tag"],
            "likes": post["likes"],
            "comments": post["comments"],
            "shares": post["shares"],
            "engagement": post["engagement"],
        }
        results.append(entry)
        if not post["url"]:
            entry["top_comments"], entry["comments_error"] = [], "Post has no url, cannot fetch its replies."
            continue
        if comments_per_post == 0:
            entry["top_comments"] = []
            continue
        try:
            body = get_post_comments(api_key, post["url"], limit=COMMENTS_WINDOW)
        except (*API_ERRORS, ValueError) as exc:
            entry["top_comments"], entry["comments_error"] = [], str(exc)
            continue
        credits_used += num(body.get("credits_used"))
        pairs = [(it.get("comment") or it, it.get("computed") or {}) for it in (body.get("data") or {}).get("items") or []]
        pairs.sort(key=lambda pair: num((pair[0].get("engagement") or {}).get("likes")), reverse=True)
        entry["top_comments"] = [
            {
                "rank": c_rank,
                "author": (c.get("author") or {}).get("username"),
                "text": c.get("text"),
                "url": c.get("url"),
                "published_at": c.get("published_at"),
                "engagement": c.get("engagement") or {},
                "language": computed.get("language"),
                "purchase_intent": ((computed.get("labels") or {}).get("purchase_intent") or {}).get("p"),
            }
            for c_rank, (c, computed) in enumerate(pairs[:comments_per_post], start=1)
        ]

    return {
        "query": query or None,
        "rank_by": rank_by,
        "topic_tag": summary["topic_tag"],
        "topic_match": summary["topic_match"],
        "date_window": date_window,
        "posts_found_in_window": summary["posts_found"],
        "posts_matching": summary["posts_matched"],
        "search": {k: summary[k] for k in ("pages_fetched", "stopped_because", "notes", "error")},
        "top_posts": results,
        "credits_used_total": credits_used,
    }
