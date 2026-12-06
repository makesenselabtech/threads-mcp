"""
Threads LEADS server: turn the commenters under the top posts of a topic into a flat Excel lead base.
Run: `threads-mcp-leads`.
"""

from __future__ import annotations

from typing import Any

from threads_mcp import leads, leads_store, settings
from threads_mcp.mcp_common import API_KEY, Toolset, error_payload, gated
from threads_mcp.plan import DEFAULT_MAX_CREDITS

TOOLSET = Toolset("leads")


@TOOLSET.tool
def threads_leads_collect(
    campaign: str,
    days: int,
    query: str = "",
    topic_tag: str = "",
    topic_match: str = "exact",
    posts_limit: int = 10,
    comments_per_post: int = 50,
    rank_by: str = "likes_comments",
    search_limit: int = 30,
    search_pages: int = 1,
    end_date: str = "",
    max_credits: int = DEFAULT_MAX_CREDITS,
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Build the lead base: find the most popular posts of a topic in a window the user sets, take the people who
    commented under them and APPEND them to the user's Excel file (one flat sheet, one row per comment: username,
    profile link, comment text, comment link, likes, purchase_intent, post, campaign, dates, status, notes).

    Every commenter counts as a lead (the post's own author is skipped). Rows already in the file are skipped; the
    user's own status/notes are never overwritten and follow the person. The file is one for all campaigns: the
    `campaign` column tells the searches apart. The file path is fixed by the user's settings (see
    threads_leads_summary); it cannot be chosen per call. Cost: the candidate search + 1 credit per post for its
    comments (up to 50 per post, one window, no cursor). Search is a sampled window: fewer posts than asked is normal.

    Args:
        campaign: Label for this search, written to the campaign column (e.g. "business Belgrade"). Required.
        days: Size of the window ending today (UTC) or at end_date, inclusive. Required: ask the user (e.g. 2 or 5).
        query: Words to search (real keyword search, 3 credits per post). Use query and/or topic_tag.
        topic_tag: Threads topic tags, comma separated, e.g. "Business, Entrepreneurship" (cheap tag search).
        topic_match: "exact" (default) or "contains".
        posts_limit: How many top posts to take comments from (default 10).
        comments_per_post: Comments per post, 1-50 (default 50: all the window offers).
        rank_by: "likes_comments" (default), "likes" or "likes_comments_shares".
        search_limit: Candidate posts per search page, 1-100 (default 30; 50 max with words).
        search_pages: Search pages to scan for candidates (default 1; more costs more).
        end_date: Optional ISO date (YYYY-MM-DD) to end the window on instead of today.
        max_credits: Credit budget for the candidate search (default 500); the comment calls cost extra.
        dry_run: True = only the estimate, the balance and the file path (free).
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    path = settings.LEADS_FILE

    def args() -> dict[str, Any]:
        return leads.collect_args(
            campaign, query, topic_tag, days, topic_match=topic_match, posts_limit=posts_limit,
            comments_per_post=comments_per_post, rank_by=rank_by, search_limit=search_limit,
            search_pages=search_pages, end_date=end_date, max_credits=max_credits)

    def estimate() -> dict[str, Any]:
        if comments_per_post < 1:
            raise ValueError("comments_per_post must be at least 1: comments are what this tool collects")
        return leads.estimate_leads(path, **args())

    return gated("threads_leads_collect", estimate,
                 lambda: leads.collect_leads(API_KEY, path, campaign, **args()),
                 confirmed=confirmed, dry_run=dry_run)


@TOOLSET.free
def threads_leads_summary() -> dict[str, Any]:
    """What is in the user's lead base: file path, rows, unique people, rows per campaign and per status.
    Free, local, reads the file only."""
    try:
        return leads_store.summary(settings.LEADS_FILE)
    except ValueError as exc:
        return error_payload(exc)
