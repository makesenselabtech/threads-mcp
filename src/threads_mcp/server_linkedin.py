"""
Threads LINKEDIN server: what is being discussed on LinkedIn (top posts of a topic) and who is hiring (hiring posts into Excel).
Run: `threads-mcp-linkedin`.
"""

from __future__ import annotations

from typing import Any

from threads_mcp import leads_store, linkedin, settings
from threads_mcp.mcp_common import API_KEY, Toolset, gated

TOOLSET = Toolset("linkedin")


@TOOLSET.tool
def threads_linkedin_top_posts(
    query: str,
    days: int,
    posts_limit: int = 10,
    candidates: int = linkedin.DEFAULT_CANDIDATES,
    languages: str = "",
    end_date: str = "",
    max_credits: int = 0,
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    """What is being discussed on LinkedIn: the most engaging public posts of a topic in a window the user sets.

    LinkedIn search cannot sort by popularity, so this reads `candidates` posts for the topic, drops the off-topic
    ones, ranks the rest by likes + comments and returns the best `posts_limit` (text, author and headline, likes,
    comments, shares, date, link). Cost: 1 credit per 5 posts read (50 candidates = 10 credits; 200 = 40).
    Search covers LinkedIn's public post index, not every post.

    Args:
        query: Words or a phrase. AND / OR / NOT work (at most 5), e.g. "generative AI" or "marketing AND (AI OR automation)".
        days: Size of the window ending today (UTC) or at end_date, inclusive. Required: ask the user.
        posts_limit: How many top posts to return (default 10).
        candidates: How many posts to read to find the top, 1-200 (default 50). More = a better top, more credits.
        languages: Optional, comma separated language codes to keep (e.g. "en" or "en,sr"); the language is detected per post.
        end_date: Optional ISO date (YYYY-MM-DD) to end the window on instead of today.
        max_credits: Optional ceiling; the call is refused when the estimate is above it (0 = no ceiling).
        dry_run: True = only the estimate and the balance (free).
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    def estimate() -> dict[str, Any]:
        est = linkedin.estimate_linkedin(candidates, what=f"read {candidates} LinkedIn posts for the topic")
        if max_credits and est["total"]["max"] > max_credits:
            raise ValueError(f"the estimate ({est['total']['max']} credits) is above max_credits={max_credits}: lower candidates or raise the ceiling")
        return est

    return gated("threads_linkedin_top_posts", estimate,
                 lambda: linkedin.top_posts(API_KEY, query, days, posts_limit=posts_limit, candidates=candidates, languages=languages, end_date=end_date),
                 confirmed=confirmed, dry_run=dry_run)


@TOOLSET.tool
def threads_linkedin_hiring_posts(
    campaign: str,
    query: str,
    days: int,
    limit: int = linkedin.DEFAULT_HIRING_LIMIT,
    languages: str = "",
    jobs_only: bool = False,
    end_date: str = "",
    max_credits: int = 0,
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Find LinkedIn posts where people are hiring and APPEND them to the sheet "Hiring" of the user's Excel file
    (the same file as the lead base): author, headline, full post text, post link, links found in the post (often the
    application link), language, likes, comments, date, campaign, status, notes. Newest first; a post already in the
    file is skipped; the user's own status and notes are never overwritten. The file path is fixed by the user's
    settings (see threads_leads_summary) and cannot be chosen per call. Profiles are not collected.

    Cost: 1 credit per 5 posts returned (50 posts = 10 credits). Search covers LinkedIn's public post index, not every post.

    Args:
        campaign: Label for this search, written to the campaign column (e.g. "marketing Serbia"). Required.
        query: Words to search. Build them from what the user asked (role, region, remote) and use OR for synonyms and
            languages, e.g. "hiring AND (marketing OR marketing manager) AND remote" or "hiring OR zapošljavamo OR tražimo AND marketing".
            A "#hiring" hashtag works too. At most 5 AND / OR / NOT operators.
        days: Size of the window ending today (UTC) or at end_date, inclusive. Required: ask the user (e.g. 1, 3 or 7).
        limit: How many posts to read, 1-200 (default 50).
        languages: Optional, comma separated language codes to keep (e.g. "en,sr"); the language is detected per post.
        jobs_only: True = only posts LinkedIn itself marks as job posts (stricter, usually fewer).
        end_date: Optional ISO date (YYYY-MM-DD) to end the window on instead of today.
        max_credits: Optional ceiling; the call is refused when the estimate is above it (0 = no ceiling).
        dry_run: True = only the estimate, the balance and the file path (free).
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    path = settings.LEADS_FILE

    def estimate() -> dict[str, Any]:
        leads_store.preflight(path)
        est = linkedin.estimate_linkedin(limit, what=f"read up to {limit} LinkedIn posts, newest first", writes_to=path)
        if max_credits and est["total"]["max"] > max_credits:
            raise ValueError(f"the estimate ({est['total']['max']} credits) is above max_credits={max_credits}: lower limit or raise the ceiling")
        return est

    return gated("threads_linkedin_hiring_posts", estimate,
                 lambda: linkedin.hiring_posts(API_KEY, path, campaign, query, days, limit=limit, languages=languages,
                                               jobs_only=jobs_only, end_date=end_date),
                 confirmed=confirmed, dry_run=dry_run)
