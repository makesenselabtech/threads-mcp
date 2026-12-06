"""
Post-level helpers: tag matching, engagement filters, compact post shape,
author aggregation and CSV export. Pure functions, no API calls.

Engagement everywhere means likes + comments (views are deliberately not used).
"""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from threads_mcp.settings import EXPORT_DIR


POST_COLUMNS = ["url", "author", "text", "published_at", "likes", "comments",
                "shares", "engagement", "hashtags", "topic_tag"]
AUTHOR_COLUMNS = ["username", "profile_url", "likes", "comments", "engagement",
                  "best_post_engagement", "followers", "display_name", "bio",
                  "verified", "private", "best_post"]


def profile_url(username: str) -> str:
    """Public profile link of a Threads username (with or without @)."""
    return f"https://www.threads.com/@{str(username).lstrip('@')}"


def num(value: Any) -> int:
    """API counters are nullable; None / junk counts as 0."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def unwrap(item: dict[str, Any]) -> dict[str, Any]:
    """Search results wrap the canonical post under "post"; accept either shape."""
    return item.get("post") or item


def post_key(post: dict[str, Any]) -> str:
    return post.get("url") or post.get("id") or ""


def engagement(post: dict[str, Any]) -> int:
    eng = post.get("engagement") or {}
    return num(eng.get("likes")) + num(eng.get("comments"))


# --- tag matching -----------------------------------------------------------

def post_hashtags(post: dict[str, Any]) -> set[str]:
    """Lower-cased hashtags of a post: structured ext.hashtags plus any #tags in the text."""
    tags = {str(t).lower().lstrip("#") for t in ((post.get("ext") or {}).get("hashtags") or [])}
    text = (post.get("content") or {}).get("text") or ""
    tags.update(t.lower() for t in re.findall(r"(?<![\w#])#(\w+)", text))
    return tags


def topic_of(post: dict[str, Any]) -> str:
    return (post.get("ext") or {}).get("topic_tag") or ""


def topic_matches(post: dict[str, Any], topics: tuple[str, ...] | list[str], mode: str) -> bool:
    have = topic_of(post).lower()
    if not have:
        return False
    if mode == "exact":
        return any(have == t.lower() for t in topics)
    return any(t.lower() in have for t in topics)


@dataclass(frozen=True)
class PostFilter:
    """Client-side filters: tag membership plus engagement floors."""

    hashtags: frozenset[str] = frozenset()
    topics: tuple[str, ...] = ()
    topic_match: str = "exact"
    min_likes: int = 0
    min_comments: int = 0
    min_engagement: int = 0

    def passes(self, post: dict[str, Any]) -> bool:
        if self.hashtags and not (post_hashtags(post) & self.hashtags):
            return False
        if self.topics and not topic_matches(post, self.topics, self.topic_match):
            return False
        eng = post.get("engagement") or {}
        likes, comments = num(eng.get("likes")), num(eng.get("comments"))
        return (likes >= self.min_likes and comments >= self.min_comments
                and likes + comments >= self.min_engagement)


# --- shaping ----------------------------------------------------------------

def compact_post(post: dict[str, Any]) -> dict[str, Any]:
    eng = post.get("engagement") or {}
    return {
        "url": post.get("url"),
        "author": (post.get("author") or {}).get("username"),
        "text": (post.get("content") or {}).get("text"),
        "published_at": post.get("published_at"),
        "likes": eng.get("likes"),
        "comments": eng.get("comments"),
        "shares": eng.get("shares"),
        "engagement": engagement(post),
        "hashtags": (post.get("ext") or {}).get("hashtags") or [],
        "topic_tag": topic_of(post) or None,
    }


def aggregate_authors(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per author from compact posts, best total engagement first."""
    agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"likes": 0, "comments": 0, "engagement": 0, "best_post": None, "best_post_engagement": -1}
    )
    for p in posts:
        name = p.get("author")
        if not name:
            continue
        a = agg[name]
        a["likes"] += num(p.get("likes"))
        a["comments"] += num(p.get("comments"))
        eng = num(p.get("likes")) + num(p.get("comments"))
        a["engagement"] += eng
        if eng > a["best_post_engagement"]:
            a["best_post"], a["best_post_engagement"] = p.get("url"), eng
    rows = [{"username": n, "profile_url": profile_url(n), **v} for n, v in agg.items()]
    rows.sort(key=lambda r: r["engagement"], reverse=True)
    return rows


# --- CSV export -------------------------------------------------------------

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> Any:
    """Post text and bios are third-party content: neutralize spreadsheet formulas (CSV injection)."""
    if isinstance(value, list):
        value = " ".join(str(v) for v in value)
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_cell(row.get(c)) for c in columns])


def export_paths(name: str, export_dir: Path = EXPORT_DIR) -> tuple[Path, Path]:
    """(posts_csv, authors_csv) for a bare file name, under export_dir, never overwriting an existing export."""
    name = (name or "").strip()
    if not re.fullmatch(r"[\w.\-]+", name) or name.startswith("."):
        raise ValueError("save_csv must be a plain file name like 'moto_posts' (no folders or spaces)")
    base = name[:-4] if name.lower().endswith(".csv") else name
    if not base:
        raise ValueError("save_csv must be a plain file name like 'moto_posts'")
    export_dir.mkdir(exist_ok=True)
    candidate, n = base, 1
    while (export_dir / f"{candidate}.csv").exists() or (export_dir / f"{candidate}_authors.csv").exists():
        n += 1
        candidate = f"{base}_{n}"
    return export_dir / f"{candidate}.csv", export_dir / f"{candidate}_authors.csv"
