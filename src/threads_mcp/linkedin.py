"""LinkedIn posts: what is being discussed (top posts of a topic) and who is hiring (hiring posts into Excel).

Both flows use ONE endpoint, search/posts: it returns full post text, author, likes / comments / shares and the exact
publish time. The API has no "most popular" sort, so the top is ranked here (likes + comments, as for Threads).
Price: 1 credit per 5 posts returned, a first page with no matches is free."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from threads_mcp import leads_store
from threads_mcp.client import search_linkedin_posts
from threads_mcp.posts import engagement, num
from threads_mcp.scenarios import resolve_window

__all__ = ["flatten", "estimate_linkedin", "top_posts", "hiring_posts"]

POSTS_PER_CREDIT = 5          # 1 credit for every 5 posts returned
MAX_LIMIT = 200               # API maximum posts per call
DEFAULT_CANDIDATES = 50       # posts read to find the top (10 credits)
DEFAULT_HIRING_LIMIT = 50
RELEVANCE_FLOOR = 0.5         # free relevance score: below it the post only shares words with the query
TEXT_PREVIEW = 600            # characters of post text echoed in a reply (the Excel keeps all of it)
_BUCKETS = ((1, "past_24h"), (7, "past_week"), (31, "past_month"))   # API date_posted values by window size


def _bucket(days: int) -> str:
    """The narrowest API date bucket that still covers the window ("" for longer windows: since/until do the work)."""
    return next((name for size, name in _BUCKETS if days <= size), "")


def _urls(links: Any) -> list[str]:
    """ext.outbound_links as plain URLs, whatever shape the API sent (strings or {url: ...})."""
    out = []
    for link in links if isinstance(links, list) else []:
        url = link.get("url") if isinstance(link, dict) else link
        if isinstance(url, str) and url.startswith("http"):
            out.append(url)
    return out


def flatten(item: dict[str, Any]) -> dict[str, Any]:
    """One search/posts row ({post, computed}) as a flat dict; every field may be missing."""
    post = item.get("post") or item
    computed = item.get("computed") or {}
    eng, author, ext = post.get("engagement") or {}, post.get("author") or {}, post.get("ext") or {}
    return {
        "url": post.get("url"),
        "author_name": author.get("display_name") or author.get("username"),
        "author_headline": ext.get("author_headline"),
        "author_followers": ext.get("author_followers"),
        "text": (post.get("content") or {}).get("text") or "",
        "likes": eng.get("likes"), "comments": eng.get("comments"), "shares": eng.get("shares"),
        "engagement": engagement(post),
        "published_at": post.get("published_at"),
        "language": computed.get("language"),
        "relevance": (computed.get("relevance") or {}).get("p"),
        "apply_links": _urls(ext.get("outbound_links")),
        "is_job_post": bool(ext.get("job")),
    }


def _clip(text: str, n: int = TEXT_PREVIEW) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def estimate_linkedin(limit: int, *, what: str, writes_to: Path | None = None) -> dict[str, Any]:
    """Credit estimate (no API call). The price is per post RETURNED, so the real run can only be cheaper."""
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be 1-{MAX_LIMIT}")
    top = math.ceil(limit / POSTS_PER_CREDIT)
    est: dict[str, Any] = {
        "dry_run": True,
        "total": {"min": 0, "typical": top, "max": top},
        "breakdown": [{"item": what, "min": 0, "typical": top, "max": top,
                       "note": f"1 credit per {POSTS_PER_CREDIT} posts returned (up to {limit}); fewer posts found = cheaper; a search with no matches is free"}],
        "disclaimer": "Estimate from the SocialCrawl price list; the real run reports credits_used. Nothing was fetched and nothing was charged.",
    }
    if writes_to:
        est["writes_to"] = str(writes_to)
    return est


def _window_args(days: int, end_date: str) -> tuple[dict[str, str], dict[str, Any] | None]:
    """(API date parameters, the window echoed back to the user)."""
    if days < 1:
        raise ValueError("days is required: ask the user for the window (e.g. 1, 3 or 7 days)")
    start, end, window = resolve_window(days, "", end_date)
    return {"since": start, "until": end, "date_posted": "" if end_date else _bucket(days)}, window


def _search(api_key: str, query: str, limit: int, days: int, end_date: str, *, sort_by: str, content_type: str = "") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run the search; returns (flat posts without duplicates, a small report)."""
    if not (query or "").strip():
        raise ValueError("query is required: the words to search (AND / OR / NOT are allowed, e.g. 'hiring OR zapošljavamo')")
    dates, window = _window_args(days, end_date)
    if query.lstrip().startswith("#"):
        sort_by = ""          # the API refuses a #hashtag query sorted by date
    body = search_linkedin_posts(api_key, query.strip(), limit=limit, sort_by=sort_by, content_type=content_type, **dates)
    data = body.get("data") or {}
    seen, posts = set(), []
    for item in data.get("items") or []:
        flat = flatten(item)
        key = flat["url"] or flat["text"][:80]
        if key not in seen:
            seen.add(key)
            posts.append(flat)
    return posts, {"date_window": window, "credits_used": body.get("credits_used"), "credits_remaining": body.get("credits_remaining"),
                   "posts_returned": len(posts), "empty_reason": data.get("empty_reason")}


def _languages(value: str) -> set[str]:
    return {x.strip().lower() for x in (value or "").replace(";", ",").split(",") if x.strip()}


def top_posts(api_key: str, query: str, days: int, *, posts_limit: int = 10, candidates: int = DEFAULT_CANDIDATES, languages: str = "",
              end_date: str = "") -> dict[str, Any]:
    """The most engaging posts of a topic in a window: read `candidates` posts, drop the off-topic ones, rank by likes + comments."""
    posts, report = _search(api_key, query, candidates, days, end_date, sort_by="relevance")
    langs = _languages(languages)
    on_topic = [p for p in posts if (p["relevance"] is None or p["relevance"] >= RELEVANCE_FLOOR) and (not langs or (p["language"] or "").lower() in langs)]
    on_topic.sort(key=lambda p: (p["engagement"], num(p["shares"])), reverse=True)
    top = on_topic[: max(posts_limit, 1)]
    return {
        "query": query, **report, "posts_considered": len(on_topic), "dropped_off_topic_or_language": len(posts) - len(on_topic),
        "ranked_by": "likes + comments (shares as the tie-break)",
        "top_posts": [{**{k: v for k, v in p.items() if k not in ("text", "apply_links", "is_job_post", "relevance")}, "text": _clip(p["text"])} for p in top],
        "note": "The API cannot sort by popularity: the top is picked from the candidates read, so a bigger candidates value finds more. Search covers LinkedIn's public post index, not every post.",
    }


def _hiring_row(p: dict[str, Any], campaign: str, now: str) -> dict[str, Any]:
    return {
        "campaign": campaign, "author_name": p["author_name"], "author_headline": p["author_headline"],
        "author_followers": p["author_followers"], "post_text": p["text"], "post_url": p["url"],
        "apply_links": "\n".join(p["apply_links"]) or None, "language": p["language"], "likes": p["likes"],
        "comments": p["comments"], "published_at": p["published_at"], "collected_at": now,
    }


def hiring_posts(api_key: str, path: Path, campaign: str, query: str, days: int, *, limit: int = DEFAULT_HIRING_LIMIT,
                 languages: str = "", jobs_only: bool = False, end_date: str = "") -> dict[str, Any]:
    """Find posts where people are hiring and APPEND them to the Excel sheet "Hiring" (newest first, duplicates skipped)."""
    if not (campaign or "").strip():
        raise ValueError("campaign is required: a short label for this search, written to the 'campaign' column (e.g. 'marketing Serbia')")
    posts, report = _search(api_key, query, limit, days, end_date, sort_by="date_posted", content_type="jobs" if jobs_only else "")
    langs = _languages(languages)
    kept = [p for p in posts if not langs or (p["language"] or "").lower() in langs]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = [_hiring_row(p, campaign.strip(), now) for p in kept]
    stored = leads_store.append_rows(path, rows, sheet=leads_store.HIRING_SHEET)
    out = {
        "campaign": campaign.strip(), "query": query, **report, "dropped_by_language": len(posts) - len(kept), **stored,
        "preview": [{"author": r["author_name"], "headline": r["author_headline"], "text": _clip(r["post_text"], 200), "url": r["post_url"], "published_at": r["published_at"]} for r in rows[:5]],
    }
    if stored.get("wrote_fallback_file"):
        out["rows"] = rows       # last line of defence: the paid data is in the reply too
    return out
