"""
Threads RESEARCH server: find posts by hashtag, topic tag or keyword, discover tags, browse a date window,
most popular posts with their top replies, replies of one post. Run: `threads-mcp-research`.
"""

from __future__ import annotations

import inspect
from typing import Any

from threads_mcp.client import get_post_comments
from threads_mcp.costs import estimate_comments, estimate_cost, estimate_discover
from threads_mcp.mcp_common import API_KEY, Toolset, error_payload, gated
from threads_mcp.plan import DEFAULT_MAX_CREDITS, apply_mode
from threads_mcp.scenarios import browse_posts, get_top_posts_with_comments
from threads_mcp.search import deep_search, discover_tags

TOOLSET = Toolset("research")
_ESTIMATE_ARGS = frozenset(inspect.signature(estimate_cost).parameters)


def _deep(tool_name: str, target: dict[str, str], dry_run: bool, confirmed: bool, **kwargs: Any) -> dict[str, Any]:
    """Deep search through the spending guard."""
    def estimate() -> dict[str, Any]:
        known = {k: v for k, v in {**target, **kwargs}.items() if k in _ESTIMATE_ARGS}
        return estimate_cost(**known)

    return gated(tool_name, estimate, lambda: deep_search(API_KEY, **target, **kwargs),
                  confirmed=confirmed, dry_run=dry_run)





def _doc(head: str, specific_args: str):
    """Give a search tool its description: a unique head + its own args + the args all three share."""

    def decorate(fn):
        fn.__doc__ = f"{head}\n\n    Args:\n{specific_args}{_COMMON_ARGS}"
        return fn

    return decorate


_COMMON_ARGS = """
        mode: How hard to look. "quick" (default) = one page, at most 30 credits; "deep" = scroll until about 30 matches (up to 20 pages, at most 200 credits); "bulk" = scroll as far as the budget allows (up to 50 pages, at most 500 credits), for exports. State the mode you chose and why.
        target_matches: Stop once this many matching posts are collected (0 = the mode's default).
        min_engagement: Drop posts whose likes + comments are below this (views are not used).
        start_date: Optional ISO date (YYYY-MM-DD) lower bound.
        end_date: Optional ISO date (YYYY-MM-DD) upper bound.
        cursor: next_cursor from a previous call, to continue where it stopped.
        max_credits: Replace the mode's credit budget (0 = the mode's budget). The search stops before a page that would exceed it.
        save_csv: File name (no folders), e.g. "moto_posts". Saves ALL matches to <data dir>/exports/<name>.csv (the reply says the exact path) and authors to <name>_authors.csv; the reply then carries only a 10-post preview.
        dry_run: True = do not search, only return the credit estimate and the account balance for these exact arguments (free).
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
"""


def _search(tool_name: str, target: dict[str, str], *, mode: str, target_matches: int, max_credits: int,
            dry_run: bool, confirmed: bool, **kwargs: Any) -> dict[str, Any]:
    """Resolve the mode into the full set of search arguments, then run through the spending guard."""
    try:
        depth = apply_mode(mode, target_matches, max_credits)
    except ValueError as exc:
        return error_payload(exc)
    return _deep(tool_name, target, dry_run, confirmed, **depth, **kwargs)


@TOOLSET.tool
@_doc(
    """Search Threads posts by HASHTAG. The default search only knows hashtags that are Threads
    topic tags (e.g. #motorcycle); niche hashtags need fallback_full=true: real keyword search
    at 3 credits per post. Returns slim posts, a summary (pages, matches, credits, why it
    stopped), top authors and next_cursor to continue.""",
    """        hashtags: One or more hashtags, comma/space separated, e.g. "motogymkhana" or "#moto, #gymkhana". A post matches if it has ANY of them (checked in ext.hashtags and the text); results are merged and de-duplicated.
        fallback_full: If a hashtag finds nothing, retry it once with real keyword search (3 credits per post).
""",
)
def threads_search_hashtag(
    hashtags: str,
    mode: str = "quick",
    fallback_full: bool = False,
    target_matches: int = 0,
    min_engagement: int = 0,
    start_date: str = "",
    end_date: str = "",
    cursor: str = "",
    max_credits: int = 0,
    save_csv: str = "",
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    return _search(
        "threads_search_hashtag", {"hashtags": hashtags}, mode=mode, target_matches=target_matches,
        max_credits=max_credits, dry_run=dry_run, confirmed=confirmed, fallback_full=fallback_full,
        start_date=start_date, end_date=end_date, cursor=cursor, min_engagement=min_engagement, save_csv=save_csv,
    )


@TOOLSET.tool
@_doc(
    """Search Threads posts by TOPIC TAG: the category Threads itself assigns to a post
    (post.ext.topic_tag; not a hashtag in the text). Each topic name is the search term and
    results are filtered to posts carrying that tag. Use threads_discover_tags to find real
    topic names. Returns slim posts, a summary (pages, matches, credits, why it stopped),
    top authors and next_cursor.""",
    """        topic_tag: One or more Threads topic tags, comma separated, e.g. "Business, Entrepreneurship, Marketing" (case-insensitive). Every topic is searched and merged without duplicates.
        topic_match: "exact" (default) = the post's tag must equal one of the topics; "contains" = it may merely contain it ("business" also matches "Small Business").
""",
)
def threads_search_topic(
    topic_tag: str,
    mode: str = "quick",
    topic_match: str = "exact",
    target_matches: int = 0,
    min_engagement: int = 0,
    start_date: str = "",
    end_date: str = "",
    cursor: str = "",
    max_credits: int = 0,
    save_csv: str = "",
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    return _search(
        "threads_search_topic", {"topic_tag": topic_tag, "topic_match": topic_match}, mode=mode,
        target_matches=target_matches, max_credits=max_credits, dry_run=dry_run, confirmed=confirmed,
        start_date=start_date, end_date=end_date, cursor=cursor, min_engagement=min_engagement, save_csv=save_csv,
    )


@TOOLSET.tool
@_doc(
    """Search Threads posts by plain KEYWORD or phrase with Threads' real keyword search (3
    credits per post, so price it first). It has no tag filter and is the least precise mode;
    prefer threads_search_hashtag / threads_search_topic when a tag exists.""",
    """        query: Keyword or phrase to search for.
""",
)
def threads_search_keyword(
    query: str,
    mode: str = "quick",
    target_matches: int = 0,
    min_engagement: int = 0,
    start_date: str = "",
    end_date: str = "",
    cursor: str = "",
    max_credits: int = 0,
    save_csv: str = "",
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    return _search(
        "threads_search_keyword", {"query": query}, mode=mode, target_matches=target_matches,
        max_credits=max_credits, dry_run=dry_run, confirmed=confirmed, coverage="full",
        start_date=start_date, end_date=end_date, cursor=cursor, min_engagement=min_engagement, save_csv=save_csv,
    )


@TOOLSET.tool
def threads_discover_tags(query: str, pages: int = 2, coverage: str = "", top: int = 15,
                          confirmed: bool = False) -> dict[str, Any]:
    """Expand a broad theme into REAL tags. Searches the theme, then counts the topic tags
    and hashtags that actually appear on the returned posts, so tag suggestions come from
    live data instead of guesses. Use it first when the user names a broad theme
    ("business", "motorcycles"), then search with the relevant tags it returns. Cheap
    (about 1-2 credits per page).

    Args:
        query: Theme or keyword, e.g. "business".
        pages: Pages to sample, 1-5 (default 2).
        coverage: "full" = real keyword search (3 credits per post); use for niche themes the default search does not know.
        top: How many tags of each kind to return.
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    return gated(
        "threads_discover_tags",
        lambda: estimate_discover(pages=pages, coverage=coverage),
        lambda: discover_tags(API_KEY, query, pages=pages, coverage=coverage, top=top),
        confirmed=confirmed,
    )


@TOOLSET.tool
def threads_browse_posts(
    query: str = "",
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
    confirmed: bool = False,
) -> dict[str, Any]:
    """Show Threads posts for a keyword and/or topic over a clear date window, in Threads'
    own search order: no popularity ranking, no replies lookup. Use threads_top_posts to
    rank by engagement with top replies; use threads_search_hashtag / threads_search_topic
    for tag searches without a date window helper.

    Date window: pass `days` for an unambiguous window ending today (UTC) or at end_date
    (days=1 = just that day, days=N = that day and the N-1 before it), or raw
    start_date/end_date. With none of them there is no date restriction. The exact window
    used comes back in date_window, so quote it instead of guessing what "today" meant.

    Pass `query` and/or `topic_tag`. Threads has no server-side "every post under this tag"
    mode: the topic filter runs on the fetched pages and can miss untagged posts, so scroll
    deeper with max_pages / target_matches. The reply has the same shape as the search tools
    (summary, posts, next_cursor) plus date_window.

    Args:
        query: Keyword, phrase or category name to search for (optional when topic_tag is given).
        days: Size of the date window ending at end_date (or today), inclusive. 0 = no date filter.
        end_date: Optional ISO date (YYYY-MM-DD) to anchor the window on instead of today (UTC).
        start_date: Optional ISO date lower bound; use instead of days for a custom range.
        topic_tag: Optional Threads topic tags, comma separated, e.g. "Business, Marketing" (case-insensitive).
        topic_match: "exact" (default) or "contains" ("business" also matches "Small Business").
        limit: Posts per page request, 1-100 (50 max with coverage="full").
        cursor: next_cursor from a previous call, to page to older results (single search term only).
        coverage: "full" = Threads' real keyword search (3 credits per post).
        max_pages: How many pages to scroll. 0 = auto: 1, or up to 20 when target_matches is set.
        target_matches: Stop once this many matching posts are collected (0 = off).
        max_credits: Credit budget; stops before a page that would exceed it (default 500, 0 = unlimited).
        min_engagement: Drop posts whose likes + comments are below this.
        save_csv: File name (no folders), e.g. "business_today"; saves all matches to the exports folder (the reply gives the path) and returns a 10-post preview.
        dry_run: True = return only the credit estimate and the account balance, no search.
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    args = dict(
        days=days, end_date=end_date, start_date=start_date, topic_tag=topic_tag, topic_match=topic_match,
        limit=limit, cursor=cursor, coverage=coverage, max_pages=max_pages, target_matches=target_matches,
        max_credits=max_credits, min_engagement=min_engagement, save_csv=save_csv,
    )
    return gated(
        "threads_browse_posts",
        lambda: browse_posts(API_KEY, query, **args, dry_run=True),
        lambda: browse_posts(API_KEY, query, **args),
        confirmed=confirmed, dry_run=dry_run,
    )


@TOOLSET.tool
def threads_post_comments(url: str, limit: int = 20, confirmed: bool = False) -> dict[str, Any]:
    """Fetch the replies on one Threads post.

    Args:
        url: Full post URL, e.g. https://www.threads.com/@zuck/post/DZpPDXbCeTt.
        limit: Max replies to return, 1-50 (there is one reply window and no cursor).
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    return gated("threads_post_comments", estimate_comments,
                  lambda: get_post_comments(API_KEY, url, limit=limit), confirmed=confirmed)


@TOOLSET.tool
def threads_top_posts(
    query: str = "",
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
    confirmed: bool = False,
) -> dict[str, Any]:
    """Find the most popular Threads posts for a keyword and/or topic over a date window,
    each with its own most popular replies, in one call.

    "Popular" is `rank_by`: "likes_comments" (default), "likes" or "likes_comments_shares"
    (views are not used). The search fetches `search_pages` pages of up to `search_limit`
    candidate posts inside the window, keeps the ones matching query / topic_tag, ranks
    them and fetches replies only for the final top posts (1 credit each), re-ranked by
    likes. If a replies call fails that post carries comments_error and the rest still
    return. The exact UTC date_window used comes back in the reply. Threads search is a
    sampled window, so fewer than posts_limit posts is normal; add search_pages to widen the
    candidate pool.

    Args:
        query: Keyword, phrase or category name (optional when topic_tag is given).
        days: Size of the date window ending at end_date (or today UTC), inclusive. 1 = just that day.
        end_date: Optional ISO date (YYYY-MM-DD) to anchor the window on instead of today (UTC).
        rank_by: "likes_comments" (default), "likes" or "likes_comments_shares".
        posts_limit: How many top posts to return.
        comments_per_post: How many top (by likes) replies per post, 0-50.
        search_limit: Candidate posts per search page, 1-100 (default 30; big pages are slow and can time out; 50 max with coverage="full").
        search_pages: How many search pages to scan for candidates (default 1; more costs more credits).
        coverage: "full" = Threads' real keyword search (3 credits per post).
        topic_tag: Optional Threads topic tags, comma separated (case-insensitive).
        topic_match: "exact" (default) or "contains".
        max_credits: Credit budget for the candidate search (default 500, 0 = unlimited); replies cost extra.
        dry_run: True = return only the credit estimate (search + replies) and the account balance, no calls.
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    args = dict(
        days=days, end_date=end_date, rank_by=rank_by, posts_limit=posts_limit,
        comments_per_post=comments_per_post, search_limit=search_limit, search_pages=search_pages,
        coverage=coverage, topic_tag=topic_tag, topic_match=topic_match, max_credits=max_credits,
    )
    return gated(
        "threads_top_posts",
        lambda: get_top_posts_with_comments(API_KEY, query, **args, dry_run=True),
        lambda: get_top_posts_with_comments(API_KEY, query, **args),
        confirmed=confirmed, dry_run=dry_run,
    )


def main() -> None:
    run_server(build_server(["research"], name="threads-research"))


if __name__ == "__main__":
    main()
