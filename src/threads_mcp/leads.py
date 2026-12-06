"""Lead base from comments: find the top posts of a topic, take everyone who commented, write them to Excel.

A "lead" is any commenter (the user's choice for now); the post's own author is skipped. `purchase_intent` is the
SocialCrawl text-analysis probability that the comment shows intent to buy: a column to sort by, not a filter."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from threads_mcp import leads_store
from threads_mcp.posts import profile_url
from threads_mcp.scenarios import get_top_posts_with_comments

__all__ = ["rows_from_top_posts", "collect_args", "estimate_leads", "collect_leads"]


def rows_from_top_posts(result: dict[str, Any], campaign: str, collected_at: str) -> list[dict[str, Any]]:
    """Flatten get_top_posts_with_comments() into lead rows (one per comment, post author's own replies skipped)."""
    rows = []
    for post in result.get("top_posts") or []:
        post_author = str(post.get("author") or "").lstrip("@").lower()
        for c in post.get("top_comments") or []:
            user = str(c.get("author") or "").lstrip("@")
            if not user or user.lower() == post_author:
                continue
            rows.append({
                "campaign": campaign, "username": user, "profile_url": profile_url(user),
                "comment_text": c.get("text"), "comment_url": c.get("url"),
                "comment_likes": (c.get("engagement") or {}).get("likes"), "purchase_intent": c.get("purchase_intent"),
                "language": c.get("language"), "post_url": post.get("url"), "post_author": post.get("author"),
                "post_published_at": post.get("published_at"), "comment_published_at": c.get("published_at"),
                "collected_at": collected_at,
            })
    return rows


def collect_args(campaign: str, query: str, topic_tag: str, days: int, **rest: Any) -> dict[str, Any]:
    """Validate and normalise the arguments shared by the estimate and the real run."""
    if not (campaign or "").strip():
        raise ValueError("campaign is required: a short label for this search, written to the 'campaign' column (e.g. 'business Belgrade')")
    if not (query or topic_tag):
        raise ValueError("pass query (words) and/or topic_tag")
    if days < 1:
        raise ValueError("days is required: ask the user for the window (e.g. 2 or 5 days)")
    coverage = rest.pop("coverage", "") or ("full" if query else "")   # words need the real keyword search
    return {"query": query, "topic_tag": topic_tag, "days": days, "coverage": coverage, **rest}


def estimate_leads(path: Path, **args: Any) -> dict[str, Any]:
    leads_store.preflight(path)
    est = get_top_posts_with_comments("", dry_run=True, **args)
    est["writes_to"] = str(path)
    return est


def collect_leads(api_key: str, path: Path, campaign: str, **args: Any) -> dict[str, Any]:
    result = get_top_posts_with_comments(api_key, **args)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = rows_from_top_posts(result, campaign.strip(), now)
    stored = leads_store.append_rows(path, rows)
    errors = [{"post": p.get("url"), "error": p["comments_error"]} for p in result.get("top_posts") or [] if p.get("comments_error")]
    out = {
        "campaign": campaign.strip(),
        "date_window": result.get("date_window"),
        "posts_used": len(result.get("top_posts") or []),
        "comments_found": len(rows),
        **stored,
        "preview": [{k: r[k] for k in ("username", "comment_text", "comment_url", "purchase_intent")} for r in rows[:5]],
        "search": result.get("search"),
        "credits_used_total": result.get("credits_used_total"),
        "posts_with_comment_errors": errors or None,
    }
    if stored.get("wrote_fallback_file"):
        out["rows"] = rows       # last line of defence: the paid data is in the reply too
    return out
