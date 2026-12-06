"""
Comment suggestion support: gathers what is needed to write a reply in the voice of the chosen account.

SocialCrawl has no "all replies written by user X" endpoint (user/posts returns only a
profile's own top-level posts), so the user's comments are passed in as URLs. For each one
we load the comment itself and the post it answers (ext.in_reply_to_url). The server never
writes or posts a comment: it returns the material, the model writes the suggestion.
"""

from __future__ import annotations

import json
import re
from typing import Any

from datetime import datetime, timedelta, timezone

from threads_mcp.client import get_post, get_post_comments, get_user_posts
from threads_mcp.plan import COMMENTS_WINDOW
from threads_mcp.posts import num, unwrap
from threads_mcp.search import API_ERRORS
from threads_mcp.settings import EXPORT_DIR

__all__ = ["parse_urls", "estimate_comment_context", "comment_context", "MAX_SAMPLES", "style_feed", "feed_is_cached", "normalize_handle"]

MAX_SAMPLES = 10
CACHE_FILE = EXPORT_DIR / "my_comments_cache.json"
FEED_CACHE_FILE = EXPORT_DIR / "style_feeds_cache.json"
FEED_TTL_HOURS = 24
_URL = re.compile(r"https?://(?:www\.)?threads\.(?:com|net)/\S+", re.I)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")


def parse_urls(text: str) -> list[str]:
    """Split a comma / space / newline separated string into unique Threads URLs, in order."""
    seen: dict[str, None] = {}
    for u in _URL.findall(text or ""):
        seen.setdefault(u.rstrip(".,;)"), None)
    return list(seen)


def _load_cache_file(path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache_file(path, cache: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def _load_cache() -> dict[str, Any]:
    return _load_cache_file(CACHE_FILE)


def _save_cache(cache: dict[str, Any]) -> None:
    _save_cache_file(CACHE_FILE, cache)


def estimate_comment_context(my_comment_urls: str = "", max_samples: int = MAX_SAMPLES, style_handle: str = "",
                             replies_to_show: int = 5) -> dict[str, Any]:
    """Target post 1 + its replies 1 (if replies_to_show > 0) + style account's posts 1 + 2 per comment not yet cached."""
    urls = parse_urls(my_comment_urls)[:max(0, min(max_samples, MAX_SAMPLES))]
    fresh = [u for u in urls if u not in _load_cache()]
    feed_cost = 1 if style_handle.strip() and not feed_is_cached(style_handle) else 0
    total = 1 + (1 if replies_to_show > 0 else 0) + 2 * len(fresh) + feed_cost
    return {
        "items": [{"item": f"target post (1), its replies ({1 if replies_to_show > 0 else 0}), style account posts ({feed_cost}), {len(fresh)} new comment(s) x 2",
                   "credits_min": total, "credits_typical": total, "credits_max": total,
                   "note": f"{len(urls) - len(fresh)} of {len(urls)} comment(s) already cached: free"}],
        "total": {"min": total, "typical": total, "max": total},
    }


def normalize_handle(handle: str) -> str:
    return (handle or "").strip().lstrip("@").strip().lower()


def _feed_entry(handle: str, *, now: datetime | None = None) -> dict[str, Any] | None:
    entry = _load_cache_file(FEED_CACHE_FILE).get(normalize_handle(handle))
    try:
        fetched = datetime.fromisoformat(entry["fetched_at"])
    except (TypeError, KeyError, ValueError):
        return None
    return entry if (now or datetime.now(timezone.utc)) - fetched < timedelta(hours=FEED_TTL_HOURS) else None


def feed_is_cached(handle: str) -> bool:
    """True when this account's recent posts were loaded in the last 24 hours (so loading them again is free)."""
    return _feed_entry(handle) is not None


def style_feed(api_key: str, handle: str) -> tuple[list[dict[str, Any]], int, bool]:
    """Recent own posts of the style account: (posts, credits spent, from_cache). 1 credit, cached for 24 hours."""
    key = normalize_handle(handle)
    if not key:
        raise ValueError("style_handle is required: the Threads username whose voice to use")
    cached = _feed_entry(key)
    if cached:
        return cached["posts"], 0, True
    body = get_user_posts(api_key, key)
    posts = [v for v in (_post_view(unwrap(i)) for i in (body.get("data") or {}).get("items") or []) if v["text"]]
    cache = _load_cache_file(FEED_CACHE_FILE)
    cache[key] = {"fetched_at": datetime.now(timezone.utc).isoformat(), "posts": posts}
    _save_cache_file(FEED_CACHE_FILE, cache)
    return posts, 1, False


def _post_view(post: dict[str, Any]) -> dict[str, Any]:
    ext = post.get("ext") or {}
    eng = post.get("engagement") or {}
    return {
        "url": post.get("url"),
        "author": (post.get("author") or {}).get("username"),
        "text": (post.get("content") or {}).get("text") or post.get("text"),
        "published_at": post.get("published_at"),
        "likes": num(eng.get("likes")),
        "comments": num(eng.get("comments")),
        "in_reply_to_url": ext.get("in_reply_to_url"),
        "in_reply_to_username": ext.get("in_reply_to_username"),
    }


def _load_sample(api_key: str, comment_url: str) -> dict[str, Any]:
    mine = _post_view(unwrap(get_post(api_key, comment_url).get("data") or {}))
    sample = {"comment_url": comment_url, "my_comment": mine["text"], "my_comment_likes": mine["likes"],
              "parent_url": mine["in_reply_to_url"], "parent_author": mine["in_reply_to_username"],
              "parent_text": None}
    if mine["in_reply_to_url"]:
        parent = _post_view(unwrap(get_post(api_key, mine["in_reply_to_url"]).get("data") or {}))
        sample["parent_text"] = parent["text"]
        sample["parent_author"] = parent["author"] or sample["parent_author"]
    return sample


def style_stats(comments: list[str]) -> dict[str, Any]:
    """Measured, not guessed: length, questions, emoji, capitalisation of the user's comments."""
    texts = [c.strip() for c in comments if c and c.strip()]
    if not texts:
        return {}
    n = len(texts)
    return {
        "comments_measured": n,
        "avg_chars": round(sum(len(t) for t in texts) / n),
        "min_chars": min(len(t) for t in texts),
        "max_chars": max(len(t) for t in texts),
        "share_with_question": round(sum("?" in t for t in texts) / n, 2),
        "share_with_emoji": round(sum(bool(_EMOJI.search(t)) for t in texts) / n, 2),
        "share_starting_lowercase": round(sum(t[0].islower() for t in texts) / n, 2),
        "share_ending_with_period": round(sum(t.endswith(".") for t in texts) / n, 2),
    }


def comment_context(api_key: str, post_url: str, my_comment_urls: str = "", *, style_handle: str = "", max_samples: int = MAX_SAMPLES,
                    replies_to_show: int = 5) -> dict[str, Any]:
    """Target post + its top replies + the user's last comments with the posts they answered."""
    if not parse_urls(post_url):
        raise ValueError("post_url must be a threads.com / threads.net post URL")
    urls = parse_urls(my_comment_urls)[:max(0, min(max_samples, MAX_SAMPLES))]
    if not urls and not style_handle.strip():
        raise ValueError("give style_handle (whose posts set the style) and/or my_comment_urls (comments to imitate)")

    credits = 0
    my_posts: list[dict[str, Any]] = []
    if style_handle.strip():
        my_posts, spent, _cached = style_feed(api_key, style_handle)
        credits += spent
    cache, samples, errors = _load_cache(), [], []
    for u in urls:
        if u in cache:
            samples.append(cache[u])
            continue
        try:
            sample = _load_sample(api_key, u)
        except (*API_ERRORS, ValueError) as exc:
            errors.append({"comment_url": u, "error": str(exc)})
            continue
        credits += 2 if sample["parent_text"] is not None else 1
        if sample["my_comment"]:
            cache[u] = sample
            samples.append(sample)
        else:
            errors.append({"comment_url": u, "error": "no text returned"})
    if samples:
        _save_cache(cache)

    target_url = parse_urls(post_url)[0]
    # post/comments returns ONLY the replies (recorded real answer), so the post text is its own 1-credit call.
    target = _post_view(unwrap(get_post(api_key, target_url).get("data") or {}))
    credits += 1
    replies: list[dict[str, Any]] = []
    replies_error = None
    if replies_to_show > 0:
        try:
            body = get_post_comments(api_key, target_url, limit=COMMENTS_WINDOW)
            credits += 1
            replies = [c.get("comment") or c for c in (body.get("data") or {}).get("items") or []]
        except (*API_ERRORS, ValueError) as exc:
            replies_error = str(exc)
    replies.sort(key=lambda c: num((c.get("engagement") or {}).get("likes")), reverse=True)

    usable = [s for s in samples if s.get("parent_text")]
    return {
        "target_post": target,
        "target_top_replies": [
            {"author": (c.get("author") or {}).get("username"), "text": c.get("text"),
             "likes": num((c.get("engagement") or {}).get("likes"))}
            for c in replies[:max(0, replies_to_show)]
        ],
        "my_style_samples": usable,
        "my_recent_posts": [p["text"] for p in my_posts],
        "style_stats": style_stats([s["my_comment"] for s in samples]),
        "posts_style_stats": style_stats([p["text"] for p in my_posts]),
        "samples_without_parent": [s["comment_url"] for s in samples if not s.get("parent_text")],
        "replies_error": replies_error,
        "errors": errors,
        "credits_used": credits,
        "how_to_use": ("Write 1-3 candidate comments for target_post in the voice of the chosen account. Match "
                       "style_stats / posts_style_stats (length, questions, emoji, capitalisation) and the way my_style_samples "
                       "react to their parent_text. Same language as the target post. Do not post anything."),
    }
