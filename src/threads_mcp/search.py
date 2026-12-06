"""
Deep ("scrolling") Threads search by hashtag, topic tag or keyword, plus tag
discovery and author enrichment. Built on client.py (1:1 API wrappers).

Module map:
  plan.py   argument validation, constants, SearchPlan
  posts.py  tag matching, filters, compact posts, authors, CSV export
  costs.py  dry-run cost estimate and price table
  search.py (this file) the paging loop and the public entry points

How Threads search actually behaves (verified against the live API):
  * The DEFAULT search matches the topic tags Threads already knows
    ("#motorcycle" works, a niche "#motogymkhana" returns nothing).
  * coverage="full" runs Threads' own keyword search (Top tab): it finds niche
    hashtags in post text, but costs 3 credits per returned post.
  * Each page is a window of ~15-35 posts; pagination.next_cursor / has_more
    walk to older windows and pagination.next_page_credits is the next price.
Tag filtering is therefore client-side (post.ext.hashtags, post text, ext.topic_tag).
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import requests

from threads_mcp.client import SocialCrawlError, search_posts, search_users
from threads_mcp.plan import (
    DEFAULT_MAX_CREDITS, ENRICH_CAP, ENRICH_LOOKUP_LIMIT, FULL_CREDITS_PER_POST, PREVIEW_ROWS,
    SearchPlan, make_plan,
)
from threads_mcp.posts import (
    AUTHOR_COLUMNS, POST_COLUMNS, PostFilter, aggregate_authors, compact_post, export_paths,
    num, post_key, topic_of, unwrap, write_csv,
)

API_ERRORS = (SocialCrawlError, requests.RequestException, TimeoutError)

# why a scan stopped; the first three end the whole call, the rest only the current term
_GLOBAL_STOPS = ("target_matches", "max_credits", "max_seconds", "error")


def error_dict(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, SocialCrawlError):
        return exc.error
    return {"type": type(exc).__name__, "message": str(exc)}


def _next_cursor(body: dict[str, Any]) -> str:
    pg = body.get("pagination") or {}
    if pg.get("has_more") is False:
        return ""
    return pg.get("next_cursor") or ""


def _next_price(body: dict[str, Any]) -> int:
    return num((body.get("pagination") or {}).get("next_page_credits"))


# ---------------------------------------------------------------------------
# paging loop
# ---------------------------------------------------------------------------

@dataclass
class _Run:
    """Mutable state of one deep_search call."""

    api_key: str
    plan: SearchPlan
    post_filter: PostFilter
    coverage: str
    cursor: str
    fallback_full: bool
    deadline: float | None
    kept: list[dict[str, Any]] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)
    found: int = 0
    pages: int = 0
    credits: int = 0
    credits_remaining: int | None = None
    notes: list[str] = field(default_factory=list)
    next_cursors: dict[str, str] = field(default_factory=dict)
    stops: dict[str, str] = field(default_factory=dict)
    error: dict[str, Any] | None = None

    def record_page(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        self.pages += 1
        self.credits += num(body.get("credits_used"))
        self.credits_remaining = body.get("credits_remaining", self.credits_remaining)
        items = (body.get("data") or {}).get("items") or []
        self.found += len(items)
        return items

    def accept(self, items: list[dict[str, Any]]) -> None:
        for item in items:
            post = unwrap(item)
            if not self.post_filter.passes(post):
                continue
            key = post_key(post)
            if key and key in self.seen:
                continue
            self.seen.add(key)
            self.kept.append(item)

    def target_reached(self) -> bool:
        return bool(self.plan.target_matches) and len(self.kept) >= self.plan.target_matches

    def would_exceed_budget(self, price: int) -> bool:
        return bool(self.plan.max_credits and price and self.credits + price > self.plan.max_credits)

    def out_of_time(self) -> bool:
        return self.deadline is not None and time.monotonic() >= self.deadline


def _scan_term(run: _Run, term: str) -> str:
    """Page through one search term; returns why it stopped."""
    plan = run.plan
    coverage, cursor = run.coverage, run.cursor
    pages_done = 0
    price = FULL_CREDITS_PER_POST * plan.page_limit("full") if coverage == "full" else 0
    found_here = 0

    while True:
        if pages_done >= plan.max_pages:
            return "max_pages"
        if run.out_of_time():
            return "max_seconds"
        if run.would_exceed_budget(price):
            return "max_credits"
        try:
            body = search_posts(
                run.api_key, term,
                limit=plan.page_limit(coverage),
                start_date=plan.start_date, end_date=plan.end_date,
                cursor=cursor, coverage=coverage,
            )
        except API_ERRORS as exc:
            if run.pages == 0:
                raise
            run.error = error_dict(exc)
            return "error"
        pages_done += 1
        items = run.record_page(body)
        found_here += len(items)

        # A niche hashtag: the default search only knows Threads topic tags, so retry once as real keyword search.
        if (not items and pages_done == 1 and term.startswith("#")
                and run.fallback_full and coverage != "full"):
            run.notes.append(f"{term}: default search empty, retried with coverage=full "
                             f"({FULL_CREDITS_PER_POST} credits per post)")
            coverage, cursor, pages_done = "full", run.cursor, 0
            price = FULL_CREDITS_PER_POST * plan.page_limit("full")
            continue

        run.accept(items)
        cursor = _next_cursor(body)
        run.next_cursors[term] = cursor
        if run.target_reached():
            return "target_matches"
        if not cursor:
            if found_here == 0 and term.startswith("#") and coverage != "full":
                run.notes.append(
                    f"{term}: no results. The default search only matches topic tags Threads already knows; "
                    f"for niche hashtags set fallback_full=true (or coverage=full), {FULL_CREDITS_PER_POST} credits per post.")
            return "no_more_results"
        price = _next_price(body)


# ---------------------------------------------------------------------------
# public: deep search
# ---------------------------------------------------------------------------

def deep_search(
    api_key: str,
    *,
    hashtags: str = "",
    topic_tag: str = "",
    topic_match: str = "exact",
    query: str = "",
    limit: int = 20,
    start_date: str = "",
    end_date: str = "",
    cursor: str = "",
    coverage: str = "",
    max_pages: int = 0,
    target_matches: int = 0,
    max_credits: int = DEFAULT_MAX_CREDITS,
    max_seconds: int = 0,
    fallback_full: bool = False,
    min_likes: int = 0,
    min_comments: int = 0,
    min_engagement: int = 0,
    compact: bool = True,
    save_csv: str = "",
    top_authors: int = 20,
    enrich_top_authors: int = 0,
) -> dict[str, Any]:
    """Search Threads by hashtag(s), topic tag(s) or keyword, scrolling many pages.

    Terms: each hashtag is its own "#tag" search (results merged, de-duplicated;
    a post matches if it carries ANY of them in ext.hashtags or its text).
    Without hashtags the term is `query`, else each topic in `topic_tag`
    (comma separated); topics keep posts whose ext.topic_tag equals one of them
    (topic_match="exact") or contains it ("contains"). A bare `query` applies
    no tag filter.

    Depth: max_pages pages per term (0 = auto: 1, or 20 with target_matches;
    capped at 50). A term stops on target_matches (the result is trimmed to
    exactly that many), no more results, max_credits (0 = unlimited; the next
    page's advertised price is checked first), max_seconds (0 = off) or an API
    error. After at least one good page an error returns what was collected,
    with stopped_because="error", instead of losing it.

    fallback_full retries a hashtag whose default search is empty as
    coverage="full". Engagement = likes + comments; min_likes / min_comments /
    min_engagement filter on it. cursor resumes a single-term search.
    """
    if not api_key:
        raise ValueError("SOCIALCRAWL_API_KEY is not set (put it in the MCP client's env block or a .env file; run `threads-mcp --check`)")
    if max_seconds < 0:
        raise ValueError("max_seconds cannot be negative")
    plan = make_plan(hashtags=hashtags, topic_tag=topic_tag, topic_match=topic_match, query=query,
                     limit=limit, max_pages=max_pages, target_matches=target_matches,
                     max_credits=max_credits, start_date=start_date, end_date=end_date)
    post_filter = PostFilter(
        hashtags=frozenset(h.lower() for h in plan.hashtags),
        topics=plan.topics,
        topic_match=plan.topic_match,
        min_likes=min_likes, min_comments=min_comments, min_engagement=min_engagement,
    )
    run = _Run(
        api_key=api_key, plan=plan, post_filter=post_filter, coverage=coverage,
        cursor=cursor if plan.single_term else "", fallback_full=fallback_full,
        deadline=time.monotonic() + max_seconds if max_seconds else None,
    )

    global_stop = ""
    for term in plan.terms:
        reason = _scan_term(run, term)
        run.stops[term] = reason
        if reason in _GLOBAL_STOPS:
            global_stop = reason
            break
    stopped = global_stop or ("max_pages" if "max_pages" in run.stops.values() else "no_more_results")

    dropped = 0
    if plan.target_matches and len(run.kept) > plan.target_matches:
        dropped = len(run.kept) - plan.target_matches
        run.kept = run.kept[: plan.target_matches]
    if plan.target_matches and len(run.kept) < plan.target_matches and stopped != "error":
        run.notes.append(_shortfall_hint(plan, len(run.kept), stopped))

    posts = [compact_post(unwrap(i)) for i in run.kept]
    authors = aggregate_authors(posts)
    credits, enrich_errors = run.credits, []
    if enrich_top_authors > 0 and authors:
        profiles, spent, enrich_errors = enrich_authors(api_key, [a["username"] for a in authors[:enrich_top_authors]])
        credits += spent
        for a in authors:
            prof = profiles.get(a["username"].lower())
            if prof:
                a.update({k: prof[k] for k in ("display_name", "followers", "bio", "verified", "private")})

    csv_info = None
    if save_csv:
        posts_path, authors_path = export_paths(save_csv)
        write_csv(posts_path, posts, POST_COLUMNS)
        write_csv(authors_path, authors, AUTHOR_COLUMNS)
        csv_info = {"posts_csv": str(posts_path), "authors_csv": str(authors_path),
                    "posts_saved": len(posts), "authors_saved": len(authors)}

    cut = PREVIEW_ROWS if csv_info else None
    shown = posts[:cut] if compact else run.kept[:cut]
    return {
        "summary": {
            "search_terms": list(plan.terms),
            "hashtags": list(plan.hashtags) or None,
            "topic_tag": list(plan.topics) or None,
            "topic_match": plan.topic_match if plan.topics else None,
            "pages_fetched": run.pages,
            "posts_found": run.found,
            "posts_matched": len(run.kept),
            "extra_posts_dropped": dropped or None,
            "stopped_because": stopped,
            "stopped_by_term": run.stops if not plan.single_term else None,
            "credits_used": credits,
            "credits_remaining": run.credits_remaining,
            "notes": run.notes or None,
            "error": run.error,
            "enrich_errors": enrich_errors or None,
        },
        "csv": csv_info,
        "posts_returned": len(shown),
        "posts": shown,
        "top_authors": authors[: max(top_authors, 0)],
        "next_cursor": run.next_cursors.get(plan.terms[0]) if plan.single_term else None,
        "next_cursors": run.next_cursors if not plan.single_term else None,
    }


def _shortfall_hint(plan: SearchPlan, matched: int, stopped: str) -> str:
    hint = f"Only {matched} of the {plan.target_matches} requested posts matched (stopped: {stopped}). "
    if plan.topics and plan.topic_match == "exact":
        hint += 'Try topic_match="contains", more topics, or threads_discover_tags to find real tag names. '
    elif plan.hashtags:
        hint += "Try more hashtags (threads_discover_tags suggests real ones) or fallback_full=true. "
    return hint + "threads_search_keyword returns more posts but without a tag filter."


# ---------------------------------------------------------------------------
# public: author enrichment
# ---------------------------------------------------------------------------

def enrich_authors(api_key: str, usernames: list[str]) -> tuple[dict[str, dict[str, Any]], int, list[str]]:
    """Follower count / bio for exact usernames via user search (include="profile").

    Returns ({username_lower: profile}, credits_used, errors). At most ENRICH_CAP names.
    """
    profiles: dict[str, dict[str, Any]] = {}
    credits = 0
    errors: list[str] = []
    for name in usernames[:ENRICH_CAP]:
        try:
            body = search_users(api_key, name, include="profile", limit=ENRICH_LOOKUP_LIMIT)
        except (*API_ERRORS, ValueError) as exc:
            errors.append(f"{name}: {exc}")
            continue
        credits += num(body.get("credits_used"))
        for item in (body.get("data") or {}).get("items") or []:
            a = item.get("author") or item
            if (a.get("username") or "").lower() == name.lower():
                profiles[name.lower()] = {
                    "username": a.get("username"), "display_name": a.get("display_name"),
                    "followers": a.get("followers"), "bio": a.get("bio"),
                    "verified": a.get("verified"), "private": a.get("private"),
                    "profile_url": a.get("url"),
                }
                break
        else:
            errors.append(f"{name}: exact username not found in user search")
    return profiles, credits, errors


# ---------------------------------------------------------------------------
# public: tag discovery
# ---------------------------------------------------------------------------

def discover_tags(
    api_key: str,
    query: str,
    *,
    pages: int = 2,
    limit: int = 50,
    coverage: str = "",
    top: int = 15,
) -> dict[str, Any]:
    """Real tags around a theme: search `query`, count the topic tags and
    hashtags that actually occur on the returned posts. Expands a broad theme
    ("business") into concrete tags before a tag search. After one good page an
    error returns what was sampled so far.
    """
    query = (query or "").strip()
    if not api_key:
        raise ValueError("SOCIALCRAWL_API_KEY is not set (put it in the MCP client's env block or a .env file; run `threads-mcp --check`)")
    if not query:
        raise ValueError("query is required")
    pages = max(1, min(pages, 5))
    limit = max(1, min(limit, 50 if coverage == "full" else 100))

    topics: Counter[str] = Counter()
    hashtags: Counter[str] = Counter()
    seen: set[str] = set()
    credits = fetched = 0
    cursor = ""
    error = None
    for _ in range(pages):
        try:
            body = search_posts(api_key, query, limit=limit, cursor=cursor, coverage=coverage)
        except API_ERRORS as exc:
            if fetched == 0:
                raise
            error = error_dict(exc)
            break
        fetched += 1
        credits += num(body.get("credits_used"))
        for item in (body.get("data") or {}).get("items") or []:
            post = unwrap(item)
            key = post_key(post)
            if key in seen:
                continue
            seen.add(key)
            if topic_of(post):
                topics[topic_of(post)] += 1
            for h in (post.get("ext") or {}).get("hashtags") or []:
                hashtags[str(h).lower().lstrip("#")] += 1
        cursor = _next_cursor(body)
        if not cursor:
            break

    def ranked(counter: Counter[str]) -> list[dict[str, Any]]:
        return [{"tag": tag, "posts": n} for tag, n in counter.most_common(top)]

    return {
        "query": query,
        "posts_scanned": len(seen),
        "topic_tags": ranked(topics),
        "hashtags": ranked(hashtags),
        "credits_used": credits,
        "error": error,
        "note": "Counts come from a sample of posts, not totals. Pick relevant tags and pass them to "
                "threads_search_topic (topic_tag, comma separated) or threads_search_hashtag (hashtags).",
    }
