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
    "leads": [
        "Find the most popular posts of a topic in a window the user sets and save everyone who commented under them to ONE flat Excel file (username, profile and comment links, comment text, likes, purchase_intent, post, campaign, status, notes).",
        "Re-runs only add new comments; the user's own status and notes are kept and follow the person. Summary of the file is free (threads_leads_summary).",
    ],
    "news": [
        "Read free RSS news feeds (no credits): block 'ai' = English AI sources (lab blogs, tech press, arXiv, Hacker News with points); block 'serbia' = Serbian outlets, where a story's strength is how many different outlets covered it.",
        "Google Trends 'trending now' for a country (threads_trends_now, free): what people search for right now, as context for light attention-grabbing posts. A separate source, not compared with the news.",
        "Return the strongest stories of a window the user sets, with source links; the model translates headlines and uses them as the occasion for a post (with threads_style_profile for the voice). Sources are editable (threads_news_sources).",
    ],
    "linkedin": [
        "What is discussed on LinkedIn: the most engaging public posts of a topic in a window the user sets (LinkedIn search cannot sort by popularity, so the top is picked from posts read: 1 credit per 5 posts).",
        "Hiring posts: find posts where people are hiring (role, region, language chosen in the chat) and append them to the sheet 'Hiring' of the same Excel file; newest first, links found in the post kept, duplicates skipped.",
        "Posts only: no profiles, no company data, no emails.",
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
    "collect people from comments (lead base)": ["threads_leads_collect: ask the campaign label, the window in days and what to search; words = real keyword search (3 credits per post), tags are cheap; plus 1 credit per post for its comments. Appends to the Excel file."],
    "what is discussed on LinkedIn": ["threads_linkedin_top_posts: ask the topic words and the window in days (and a language if it matters); 1 credit per 5 posts read (50 candidates = 10 credits)."],
    "hiring posts on LinkedIn": ["threads_linkedin_hiring_posts: ask the campaign label, role, region or remote, language(s) and the window in days; build the query with OR for synonyms and languages; 1 credit per 5 posts; appends to the sheet 'Hiring' of the Excel file."],
    "light attention-grabbing post from what is trending": ["threads_trends_now (free): ask the country code (e.g. RS); it is a snapshot of now, not a window; then ask whose style and use threads_style_profile; 3-5 light non-expert drafts, facts only from the linked articles."],
    "post from the news": ["threads_news_fetch (free): ask the block (ai or serbia) and the window in days; then ask whose style and use threads_style_profile (1 credit, cached 24 h) for the voice; write 3-5 drafts; cite the source links, facts only from the items."],
    "write a new post from top posts": ["threads_post_brief: ask whose style, the date window and what to search; words search is real keyword search (3 credits per post), tag searches are cheap; then 3-5 drafts differing in angle and tone."],
}
_PRICES = "see threads_price_list; every paid call is priced first and needs the user's yes"


_TOOLSETS = {
    "research": "find posts, tags, browse, top posts with replies",
    "accounts": "find accounts, followers and bios",
    "comments": "draft comments in a chosen account's style",
    "writing": "draft new posts from the top posts of a topic in a window you choose, in a chosen account's style",
    "leads": "collect the commenters under top posts into an Excel lead base",
    "linkedin": "top LinkedIn posts of a topic and hiring posts into the Excel file (sheet Hiring)",
    "news": "free news feeds (AI in English, Serbia by number of outlets) as occasions for posts",
}
_SCOPE_KEYS = {"research": ("search",), "accounts": ("authors",), "comments": ("comments",), "writing": ("writing",), "leads": ("leads",), "news": ("news",), "linkedin": ("linkedin",)}
_SCOPE_ROUTES = {
    "research": ("abstract phrase (e.g. 'burnout')", "a specific hashtag", "what is popular today"),
    "comments": ("comment under a found post",),
    "writing": ("write a new post from top posts",),
    "leads": ("collect people from comments (lead base)",),
    "linkedin": ("what is discussed on LinkedIn", "hiring posts on LinkedIn"),
    "news": ("post from the news", "light attention-grabbing post from what is trending"),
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
