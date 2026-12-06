"""
Credit estimation and price table. No API calls, nothing is charged.

Prices, measured on the live API and cross-checked with the SocialCrawl docs:
  search page, default       1 credit for a ~20-post page, 2 for ~35 (about ceil(rows / 20));
                             the API often returns more rows than `limit` after page 1
  search page, coverage=full 3 credits per returned post (empty page free; limit capped at 50)
  user search                1 credit, +1 per returned account with include=profile
  post comments              1 credit
  labels / relevance         free (included by default)
Views (include=engagement) are not requested anywhere in this module's flows.
"""

from __future__ import annotations

from typing import Any

from threads_mcp.plan import (
    DEFAULT_MAX_CREDITS, ENRICH_CAP, ENRICH_LOOKUP_LIMIT, FULL_CREDITS_PER_POST, make_plan,
)

_TARGET_MATCHES_PER_PAGE = 4   # measured 3-5 matching posts per page with a tag filter
_DEFAULT_PAGE_MAX = 3          # highest default page price seen (~35-60 rows)


def _line(item: str, lo: int, typ: int, hi: int, note: str) -> dict[str, Any]:
    return {"item": item, "min": lo, "typical": typ, "max": hi, "note": note}


def estimate_cost(
    *,
    hashtags: str = "",
    topic_tag: str = "",
    topic_match: str = "exact",
    query: str = "",
    limit: int = 20,
    start_date: str = "",
    end_date: str = "",
    coverage: str = "",
    max_pages: int = 0,
    target_matches: int = 0,
    max_credits: int = DEFAULT_MAX_CREDITS,
    fallback_full: bool = False,
    enrich_top_authors: int = 0,
) -> dict[str, Any]:
    """Credit estimate for a deep_search call with the same arguments (also validates them, like the real run)."""
    plan = make_plan(hashtags=hashtags, topic_tag=topic_tag, topic_match=topic_match, query=query, limit=limit,
                     max_pages=max_pages, target_matches=target_matches, max_credits=max_credits,
                     start_date=start_date, end_date=end_date)
    terms = len(plan.terms)
    full = coverage == "full"
    max_pages_total = terms * plan.max_pages
    min_pages = min(terms, max_pages_total)
    if plan.target_matches:
        # stops early at the target; at least one page per term unless the target comes sooner
        typ_pages = min(max_pages_total, max(1, -(-plan.target_matches // _TARGET_MATCHES_PER_PAGE)))
    else:
        typ_pages = max_pages_total

    lines: list[dict[str, Any]] = []
    if full:
        rows_cap = plan.page_limit("full")
        rows_typ = min(rows_cap, 20)
        lines.append(_line(
            f"{terms} search term(s), coverage=full", FULL_CREDITS_PER_POST * min_pages,
            FULL_CREDITS_PER_POST * rows_typ * typ_pages, FULL_CREDITS_PER_POST * rows_cap * max_pages_total,
            f"{FULL_CREDITS_PER_POST} credits per returned post; pages: min {min_pages}, typical {typ_pages}, max {max_pages_total}"))
    else:
        # the first page of a term is ~1 credit, later windows are bigger and ~2
        typ_credits = min(typ_pages, terms) + 2 * max(typ_pages - terms, 0)
        lines.append(_line(
            f"{terms} search term(s), default search", min_pages,
            typ_credits, _DEFAULT_PAGE_MAX * max_pages_total,
            f"about 1-2 credits per page; pages: min {min_pages}, typical {typ_pages}, max {max_pages_total}"))

    niche_typ = None
    if plan.hashtags and fallback_full and not full:
        rows_cap = plan.page_limit("full")
        rows_typ = min(rows_cap, 20)
        niche_typ = FULL_CREDITS_PER_POST * rows_typ * typ_pages
        lines.append(_line(
            "fallback_full (only for hashtags where the default search finds nothing)", 0, 0,
            FULL_CREDITS_PER_POST * rows_cap * max_pages_total,
            f"niche hashtags trigger it: then every page is coverage=full, about {niche_typ} credits in total"))

    search_lines = list(lines)
    s_lo = sum(ln["min"] for ln in search_lines)
    s_typ = sum(ln["typical"] for ln in search_lines)
    s_hi = sum(ln["max"] for ln in search_lines)
    cap_note = None
    if plan.max_credits:
        if s_hi > plan.max_credits:
            s_hi = plan.max_credits
            cap_note = f"search part is capped by max_credits={plan.max_credits} (checked before each page)"
        s_typ = min(s_typ, plan.max_credits)

    e_lo = e_typ = e_hi = 0
    if enrich_top_authors > 0:
        n = min(enrich_top_authors, ENRICH_CAP)
        e_lo, e_typ, e_hi = 2 * n, 3 * n, 3 * n
        lines.append(_line(f"enrich_top_authors={n} (bio, followers)", e_lo, e_typ, e_hi,
                           "1 credit per lookup + 1 per returned profile, about 3 per author; not covered by max_credits"))

    result: dict[str, Any] = {
        "dry_run": True,
        "total": {"min": s_lo + e_lo, "typical": s_typ + e_typ, "max": s_hi + e_hi},
        "breakdown": lines,
        "max_credits_guard": plan.max_credits or "unlimited",
        "note": cap_note,
        "disclaimer": "Estimate from measured prices; the real run reports credits_used and stops on max_credits. "
                      "Nothing was fetched and nothing was charged.",
    }
    if niche_typ is not None:
        result["if_hashtags_are_niche_typical"] = min(niche_typ, plan.max_credits) if plan.max_credits else niche_typ
    return result


def price_list() -> dict[str, Any]:
    """Static price table for the Threads endpoints used here."""
    return {
        "measured": "live API, December 2026",
        "prices": [
            {"action": "search page, default (hashtag/topic/keyword)", "credits": "1 per ~20 posts (about 1-2 per page)"},
            {"action": "search page, coverage=full (real keyword search)", "credits": "3 per returned post (60 for 20 posts); empty page free"},
            {"action": "labels / relevance score on search results", "credits": "0 (included)"},
            {"action": "user search (threads_search_users)", "credits": "1"},
            {"action": "user search with include=profile (bio, followers)", "credits": "1 + 1 per returned account"},
            {"action": "author enrichment (threads_enrich_authors / enrich_top_authors)", "credits": f"about 3 per author (limit={ENRICH_LOOKUP_LIMIT})"},
            {"action": "post replies (threads_post_comments)", "credits": "1"},
            {"action": "threads_discover_tags", "credits": "about 1-2 per page sampled"},
        ],
        "tips": [
            "Biggest cost driver: coverage=full / fallback_full (3 credits per post). Views are not requested; engagement = likes + comments, free in every search.",
            "Use dry_run=true on a search to see the estimate for exact arguments before paying.",
        ],
    }


def add_cost_line(est: dict[str, Any], item: str, lo: int, typ: int, hi: int, note: str) -> None:
    """Append one priced line to an estimate from estimate_cost and add it to its totals."""
    est["breakdown"].append(_line(item, lo, typ, hi, note))
    for key, value in (("min", lo), ("typical", typ), ("max", hi)):
        est["total"][key] += value


def estimate_top_posts_cost(*, posts_limit: int = 5, comments_per_post: int = 5, **search_args: Any) -> dict[str, Any]:
    """Estimate for get_top_posts_with_comments: the candidate search plus one replies call (1 credit) per top post
    (none at all when comments_per_post is 0)."""
    est = estimate_cost(**search_args)
    n = max(posts_limit, 0) if comments_per_post > 0 else 0
    est["breakdown"].append(_line(f"replies for the top {n} post(s)", 0, n, n,
                                  "1 credit per post; fewer if the search finds fewer posts; not covered by max_credits"))
    for key, value in (("min", 0), ("typical", n), ("max", n)):
        est["total"][key] += value
    return est


def _simple(item: str, lo: int, typ: int, hi: int, note: str) -> dict[str, Any]:
    return {"dry_run": True, "total": {"min": lo, "typical": typ, "max": hi},
            "breakdown": [_line(item, lo, typ, hi, note)]}


def estimate_discover(*, pages: int = 2, limit: int = 50, coverage: str = "") -> dict[str, Any]:
    """threads_discover_tags: `pages` pages of up to `limit` posts."""
    pages = max(1, min(pages, 5))
    if coverage == "full":
        rows = min(limit, 50)
        return _simple(f"tag discovery, {pages} page(s), coverage=full", FULL_CREDITS_PER_POST * pages,
                       FULL_CREDITS_PER_POST * min(rows, 20) * pages, FULL_CREDITS_PER_POST * rows * pages,
                       f"{FULL_CREDITS_PER_POST} credits per returned post")
    per = -(-min(limit, 100) // 20)
    return _simple(f"tag discovery, {pages} page(s)", pages, per * pages, (per + 1) * pages,
                   "about 1 credit per 20 posts on a page (measured: 2 pages of 50 posts = 6 credits)")


def estimate_enrich(names: int) -> dict[str, Any]:
    """threads_enrich_authors for `names` usernames."""
    n = max(0, min(names, ENRICH_CAP))
    return _simple(f"profiles for {n} author(s)", 2 * n, 3 * n, 3 * n, "about 3 credits per author (lookup + profile)")


def estimate_comments() -> dict[str, Any]:
    """threads_post_comments: one replies call."""
    return _simple("replies of one post", 1, 1, 1, "1 credit per post")


def estimate_users(*, limit: int = 12, profile: bool = False) -> dict[str, Any]:
    """threads_search_users: 1 credit, +1 per returned account with include=profile."""
    hi = 1 + (max(1, min(limit, 12)) if profile else 0)
    return _simple("account search" + (" with profiles" if profile else ""), 1, hi, hi,
                   "1 credit" + ("; +1 per returned account with include=profile" if profile else ""))
