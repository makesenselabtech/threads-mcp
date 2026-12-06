"""
Threads WRITING toolset: material for new posts (top posts of a topic in a window the user chooses + a style account's voice).
Run alone: `threads-mcp-writing`; normally it is one toolset of the combined `threads` server.
"""

from __future__ import annotations

from typing import Any

from threads_mcp.mcp_common import API_KEY, Toolset, error_payload, gated
from threads_mcp.writing import estimate_post_brief, estimate_style_profile, post_brief, style_profile

TOOLSET = Toolset("writing")


@TOOLSET.tool
def threads_style_profile(style_handle: str, dry_run: bool = False, confirmed: bool = False) -> dict[str, Any]:
    """Load the recent posts of a Threads account and measure its voice (length, openings, questions, emoji, format),
    so drafts can be written in that voice. 1 credit, then cached for 24 hours (free again). ALWAYS ask the user whose
    style to use (their own account or another one); never assume.

    Args:
        style_handle: Threads username (no @) whose voice to analyse.
        dry_run: True = only the credit estimate and the balance (free).
        confirmed: Leave False. Set True only after the user has seen the balance and estimate and said yes.
    """
    return gated("threads_style_profile", lambda: estimate_style_profile(style_handle),
                 lambda: style_profile(API_KEY, style_handle), confirmed=confirmed, dry_run=dry_run)


@TOOLSET.tool
def threads_post_brief(
    style_handle: str,
    query: str = "",
    hashtags: str = "",
    topic_tag: str = "",
    days: int = 0,
    start_date: str = "",
    end_date: str = "",
    mode: str = "quick",
    posts_limit: int = 10,
    min_engagement: int = 0,
    topic_match: str = "exact",
    max_credits: int = 0,
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Material for writing NEW posts: the most engaging posts (likes + comments) of a topic inside a date window THE USER
    CHOOSES, plus the voice of a style account. Returns the top posts with measured patterns (hooks, length, format) and
    the style account's posts and statistics; YOU then show a short analysis and write 3-5 drafts that differ in angle and
    tone (see how_to_write in the reply). Nothing is posted.

    ALWAYS ask the user: (1) whose style (their own account or another one), (2) the date window (days=2, days=5 or dates;
    there is no default), (3) what to search: words, a hashtag or a Threads topic tag (exactly one). Words use real keyword
    search (3 credits per post) and Threads cannot filter by city, so "business in Belgrade" is a words search and the
    result is a sample; say that. Posts are ranked only by likes + comments inside the window, with no comparison to the
    author's usual numbers. Fewer posts than requested is normal: the reply says so (shortfall). Cost: search (by mode)
    + 1 credit for the style account's posts (free if loaded in the last 24 hours).

    Args:
        style_handle: Threads username (no @) whose voice to use. Required: ask every time.
        query: Words or phrase to search (real keyword search, 3 credits per post). Give exactly one of query / hashtags / topic_tag.
        hashtags: One hashtag or several, comma separated (cheap tag search).
        topic_tag: A Threads topic tag, e.g. "Business" (cheap tag search).
        days: Window length ending today (UTC): 2 = today and yesterday. Or use start_date/end_date. Required: ask the user.
        start_date: ISO date (YYYY-MM-DD) lower bound, instead of days.
        end_date: ISO date upper bound (the last day of the window when used with days).
        mode: "quick" (default, one page, at most 30 credits), "deep" (scroll until about 30 candidates, at most 200 credits) or "bulk" (up to 50 pages, at most 500). Deeper finds better top posts.
        posts_limit: How many top posts to return, default 10.
        min_engagement: Drop posts with fewer likes + comments than this.
        topic_match: For topic_tag: "exact" (default) or "contains".
        max_credits: Replace the mode's credit budget for the search (0 = the mode's budget).
        dry_run: True = only the credit estimate and the balance (free).
        confirmed: Leave False. Set True only after the user has seen the balance and estimate and said yes.
    """
    args = dict(style_handle=style_handle, query=query, hashtags=hashtags, topic_tag=topic_tag, topic_match=topic_match, days=days,
                start_date=start_date, end_date=end_date, mode=mode, min_engagement=min_engagement, posts_limit=posts_limit,
                max_credits=max_credits)
    return gated("threads_post_brief", lambda: estimate_post_brief(**args), lambda: post_brief(API_KEY, **args),
                 confirmed=confirmed, dry_run=dry_run)


def main() -> None:
    run_server(build_server(["writing"], name="threads-writing"))


if __name__ == "__main__":
    main()
