"""Plain-language facts about what the Threads tools can and cannot do (free, no API calls)."""

from __future__ import annotations

from typing import Any

_CAN = {
    "search": [
        "Find posts by hashtag or Threads topic tag (cheap, about 1-2 credits per page of 15-35 posts).",
        "Find posts by plain words with coverage=full (real keyword search, 3 credits per post).",
        "Suggest related tags for a broad theme (threads_discover_tags) so one word becomes several real tags.",
        "Filter by likes/comments, scroll many pages within a credit budget, export to CSV, price the call first (dry_run).",
        "Most popular posts of a topic over a date window together with their top replies.",
    ],
    "comments": [
        "Load a post and its top replies and the recent posts of ANY account (style_handle) to copy its voice.",
        "Optionally learn from comments given by URL (each: the comment and the post it answered, cached afterwards).",
        "Offer several candidates in different tones: short and neutral, a discussion-starting question, expert with a fact, light irony, warm support, respectful disagreement; then rewrite on request.",
    ],
    "writing": [
        "Take the most engaging posts (likes + comments) of a topic inside a date window the user sets, plus the voice of any account, and let the model draft 3-5 new posts that differ in angle and tone.",
        "Measure a voice on its own (threads_style_profile): length, openings, questions, emoji, format.",
    ],
    "authors": [
        "Rank authors of found posts by total likes + comments and export them.",
        "Look up followers and bio of top authors (about 3 credits each).",
        "Search accounts by name or term.",
    ],
}
_CANNOT = [
    "Understand an abstract phrase semantically: the search matches tags or words, so a vague idea must first be turned into tags or concrete keywords.",
    "Guarantee completeness: search returns a sampled window and can differ between identical runs.",
    "List all replies a user wrote under other people's posts (no such endpoint); comments must be given as URLs.",
    "Use views as a metric (engagement here is likes + comments).",
    "Post, like, follow or message anything: the server only reads. Comment suggestions are text for the user to publish.",
    "Run any paid call without showing the balance and the estimate and getting a yes.",
]
_ROUTES = {
    "abstract phrase (e.g. 'burnout')": [
        "A) discover tags for it, then search those tags: cheapest, finds real topic tags.",
        "B) keyword search with coverage=full: searches the real text, 3 credits per post.",
        "C) browse a date window of a related topic: no ranking, good for a quick look.",
    ],
    "a specific hashtag": ["threads_search_hashtag; add target_matches and min_engagement to get the best posts."],
    "what is popular today": ["threads_top_posts for a topic with days=1 (posts plus their top replies)."],
    "comment under a found post": ["threads_comment_context with style_handle (whose voice?), then choose a tone."],
    "write a new post from top posts": ["threads_post_brief: ask whose style, the date window and what to search; words search is real keyword search (3 credits per post), tag searches are cheap; then 3-5 drafts differing in angle and tone."],
}
_PRICES = "see threads_price_list; every paid call is priced first and needs the user's yes"


_TOOLSETS = {
    "research": "find posts, tags, browse, top posts with replies",
    "accounts": "find accounts, followers and bios",
    "comments": "draft comments in a chosen account's style",
    "writing": "draft new posts from the top posts of a topic in a window you choose, in a chosen account's style",
}
_SCOPE_KEYS = {"research": ("search",), "accounts": ("authors",), "comments": ("comments",), "writing": ("writing",)}
_SCOPE_ROUTES = {
    "research": ("abstract phrase (e.g. 'burnout')", "a specific hashtag", "what is popular today"),
    "comments": ("comment under a found post",),
    "writing": ("write a new post from top posts",),
    "accounts": (),
}


def capabilities(topic: str = "", scope: Any = None) -> dict[str, Any]:
    """Facts for the model. `scope` = the toolsets of the asking server (a name or a list); None = everything."""
    topic = (topic or "").strip().lower()
    chosen = [scope] if isinstance(scope, str) else list(scope or [])
    if topic == "limits":
        return {"topic": topic, "cannot": _CANNOT}
    keys = [k for s in chosen for k in _SCOPE_KEYS.get(s, ())] or list(_CAN)
    routes = {g: r for g, r in _ROUTES.items() if not chosen or any(g in _SCOPE_ROUTES.get(s, ()) for s in chosen)}
    out = {"topic": "overview", "toolsets": chosen or "all", "can": {k: _CAN[k] for k in keys}, "cannot": _CANNOT,
           "routes_by_goal": routes or None, "prices": _PRICES,
           "tell_the_user": "Explain the relevant route(s) with their price, say what is not possible, and offer next steps."}
    missing = {s: d for s, d in _TOOLSETS.items() if chosen and s not in chosen}
    if missing:
        out["not_connected_here"] = {"toolsets": missing, "hint": "If the user needs one of these, say which Threads toolset/server to add."}
    return out
