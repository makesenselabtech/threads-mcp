"""
Material for writing NEW posts: the most engaging posts of a topic inside a date window the user chooses, plus the
voice of a style account. The model writes the drafts; the server calls no LLM and posts nothing.

Two operations:
* `style_profile`: the recent posts of the style account and measured style (1 credit, cached 24 hours);
* `post_brief`: search criteria + window -> top posts by likes + comments (no comparison with the author's usual
  numbers: if a post took off, that is what counts) + the style account's voice, all in one priced call.
"""

from __future__ import annotations

import re
from typing import Any

from threads_mcp.costs import add_cost_line, estimate_cost
from threads_mcp.plan import apply_mode
from threads_mcp.posts import num
from threads_mcp.scenarios import resolve_window
from threads_mcp.search import API_ERRORS, deep_search
from threads_mcp.style import feed_is_cached, normalize_handle, style_feed, style_stats

__all__ = ["estimate_post_brief", "post_brief", "estimate_style_profile", "style_profile", "pattern_stats", "HOW_TO_WRITE"]

DEFAULT_POSTS = 10
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
_LIST_LINE = re.compile(r"^\s*(?:[-•*–—]|\d+[.)])\s+")

HOW_TO_WRITE = (
    "1) Before writing, show the user a SHORT analysis of source_posts: the themes, how the strongest posts open (hooks), "
    "length and format that repeat, what the replies/likes suggest people react to. 2) Then write 3-5 drafts that differ in "
    "ANGLE (opinion, question, short story, list, respectful contrarian) as well as tone, in the voice of the style account "
    "(use style_posts and style_stats); label each draft and say in one line how it differs. 3) Do NOT reproduce or closely "
    "paraphrase any source post: they show what works, not what to copy. 4) Do NOT invent facts, numbers, clients or cases "
    "about the user's business; put [placeholders] where a detail is needed. 5) Ask which language to write in if it is not "
    "clear. 6) If fewer posts were found than requested, say so with the numbers and offer a wider window or softer criteria. "
    "7) Offer to rewrite (shorter, longer, other angle, other tone, other language). Nothing is posted: the user publishes it."
)


def pattern_stats(texts: list[str]) -> dict[str, Any]:
    """Measured shape of a set of posts: length, lines, questions, emoji, list formatting and the opening lines (hooks)."""
    posts = [t.strip() for t in texts if t and t.strip()]
    if not posts:
        return {}
    n = len(posts)
    firsts = [p.splitlines()[0].strip() for p in posts]
    lines = [[ln for ln in p.splitlines() if ln.strip()] for p in posts]
    return {
        "posts_measured": n,
        "avg_chars": round(sum(len(p) for p in posts) / n),
        "avg_lines": round(sum(len(ln) for ln in lines) / n, 1),
        "share_with_question": round(sum("?" in p for p in posts) / n, 2),
        "share_with_emoji": round(sum(bool(_EMOJI.search(p)) for p in posts) / n, 2),
        "share_list_formatted": round(sum(any(_LIST_LINE.match(x) for x in ln) for ln in lines) / n, 2),
        "avg_first_line_chars": round(sum(len(f) for f in firsts) / n),
        "hooks": [f[:140] for f in firsts],
    }


def _target(query: str, hashtags: str, topic_tag: str) -> tuple[dict[str, str], str]:
    given = {k: v.strip() for k, v in (("query", query), ("hashtags", hashtags), ("topic_tag", topic_tag)) if (v or "").strip()}
    if len(given) != 1:
        raise ValueError("give exactly one of query (words), hashtags or topic_tag")
    return given, ("full" if "query" in given else "")      # words need Threads' real keyword search


def _validate(style_handle: str, posts_limit: int, days: int, start_date: str, end_date: str):
    if not normalize_handle(style_handle):
        raise ValueError("style_handle is required: ask the user whose voice to use (their own account or another one)")
    if posts_limit < 1:
        raise ValueError("posts_limit must be at least 1")
    start, end, window = resolve_window(days, start_date, end_date)
    if window is None:
        raise ValueError("the date window is required: ask the user (days=2, days=5, or start_date/end_date)")
    return start, end, window


def estimate_post_brief(*, style_handle: str, query: str = "", hashtags: str = "", topic_tag: str = "", topic_match: str = "exact",
                        days: int = 0, start_date: str = "", end_date: str = "", mode: str = "quick", min_engagement: int = 0,
                        posts_limit: int = DEFAULT_POSTS, max_credits: int = 0) -> dict[str, Any]:
    """Search estimate for the mode and window, plus 1 credit for the style account's posts unless cached."""
    start, end, window = _validate(style_handle, posts_limit, days, start_date, end_date)
    target, coverage = _target(query, hashtags, topic_tag)
    depth = apply_mode(mode, 0, max_credits)
    est = estimate_cost(**target, topic_match=topic_match, limit=depth["limit"], start_date=start, end_date=end, coverage=coverage,
                        max_pages=depth["max_pages"], target_matches=depth["target_matches"], max_credits=depth["max_credits"])
    cached = feed_is_cached(style_handle)
    add_cost_line(est, f"posts of the style account @{normalize_handle(style_handle)}", 0 if cached else 1, 0 if cached else 1,
                  0 if cached else 1, "free: loaded in the last 24 hours" if cached else "1 credit, then cached for 24 hours")
    est["date_window"] = window
    return est


def post_brief(api_key: str, *, style_handle: str, query: str = "", hashtags: str = "", topic_tag: str = "", topic_match: str = "exact",
               days: int = 0, start_date: str = "", end_date: str = "", mode: str = "quick", min_engagement: int = 0,
               posts_limit: int = DEFAULT_POSTS, max_credits: int = 0) -> dict[str, Any]:
    start, end, window = _validate(style_handle, posts_limit, days, start_date, end_date)
    target, coverage = _target(query, hashtags, topic_tag)
    depth = apply_mode(mode, 0, max_credits)

    search = deep_search(api_key, **target, topic_match=topic_match, limit=depth["limit"], start_date=start, end_date=end,
                         coverage=coverage, max_pages=depth["max_pages"], target_matches=depth["target_matches"],
                         max_credits=depth["max_credits"], min_engagement=min_engagement, top_authors=0)
    summary = search["summary"]
    credits = summary["credits_used"] or 0
    found = sorted(search["posts"], key=lambda p: num(p.get("engagement")), reverse=True)  # compact posts carry likes + comments as one number
    top = found[:posts_limit]

    style_posts: list[dict[str, Any]] = []
    style_error = None
    try:
        style_posts, spent, cached = style_feed(api_key, style_handle)
        credits += spent
    except (*API_ERRORS, ValueError) as exc:
        style_error, cached = str(exc), False

    source = [{"rank": i, "url": p["url"], "author": p["author"], "text": p["text"], "published_at": p["published_at"],
               "likes": p["likes"], "comments": p["comments"], "engagement": p["engagement"]}
              for i, p in enumerate(top, start=1)]
    out: dict[str, Any] = {
        "date_window": window,
        "criteria": {**target, "mode": mode, "min_engagement": min_engagement, "ranked_by": "likes + comments"},
        "posts_requested": posts_limit,
        "posts_found_in_window": len(found),
        "source_posts": source,
        "source_patterns": pattern_stats([p["text"] or "" for p in source]),
        "style_account": normalize_handle(style_handle),
        "style_from_cache": cached,
        "style_posts": [p["text"] for p in style_posts],
        "style_stats": style_stats([p["text"] for p in style_posts]),
        "style_patterns": pattern_stats([p["text"] for p in style_posts]),
        "style_error": style_error,
        "search": {k: summary.get(k) for k in ("pages_fetched", "posts_found", "stopped_because", "credits_remaining", "error", "notes")},
        "credits_used": credits,
        "how_to_write": HOW_TO_WRITE,
    }
    if len(source) < posts_limit:
        out["shortfall"] = (f"Only {len(source)} of the requested {posts_limit} posts matched in this window"
                            f"{' with min_engagement=' + str(min_engagement) if min_engagement else ''}. Say so, with these numbers, and offer a "
                            "wider window, a deeper mode or softer criteria; do not pad the analysis.")
    return out


def estimate_style_profile(style_handle: str) -> dict[str, Any]:
    if not normalize_handle(style_handle):
        raise ValueError("style_handle is required: ask the user whose voice to analyse")
    cached = feed_is_cached(style_handle)
    n = 0 if cached else 1
    return {"dry_run": True, "total": {"min": n, "typical": n, "max": n},
            "breakdown": [{"item": f"recent posts of @{normalize_handle(style_handle)}", "credits_min": n, "credits_typical": n,
                           "credits_max": n, "note": "free: loaded in the last 24 hours" if cached else "1 credit, then cached for 24 hours"}]}


def style_profile(api_key: str, style_handle: str) -> dict[str, Any]:
    posts, spent, cached = style_feed(api_key, style_handle)
    texts = [p["text"] for p in posts]
    return {
        "style_account": normalize_handle(style_handle),
        "posts_loaded": len(posts),
        "from_cache": cached,
        "style_posts": texts,
        "style_stats": style_stats(texts),
        "style_patterns": pattern_stats(texts),
        "credits_used": spent,
        "how_to_use": "Describe the voice back to the user in 4-6 plain points (length, openings, tone, structure, vocabulary, emoji, "
                      "punctuation habits) and check it feels right before drafting anything with it.",
    }
