"""
Threads COMMENTS server: gathers the material for a comment suggestion (target post, style account's posts,
optional own comments). The model writes the candidates; nothing is posted. Run: `threads-mcp-comments`.
"""

from __future__ import annotations

from typing import Any

from threads_mcp.mcp_common import API_KEY, build_server, gated, Toolset
from threads_mcp.style import comment_context, estimate_comment_context

TOOLSET = Toolset("comments")


@TOOLSET.tool
def threads_comment_context(
    post_url: str,
    style_handle: str = "",
    my_comment_urls: str = "",
    replies_to_show: int = 5,
    dry_run: bool = False,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Material for suggesting a comment under a found post in the user's own voice.

    Loads the target post and its top replies, the recent posts of the style account (style_handle) and/or their last
    comments (up to 10) with the post each one answered, and measures that style (length, questions,
    emoji, capitalisation). The reply is a bundle: YOU then write 1-3 candidate comments matching
    that style. Nothing is posted. SocialCrawl cannot list a user's replies, so comments need URLs; loaded comments are cached locally and cost
    nothing next time. Cost: 1 (the post) + 1 (its replies, if replies_to_show > 0) + 1 (style account's posts) + 2 per not-yet-cached comment.

    Args:
        post_url: The found post to comment on (threads.com / threads.net URL).
        style_handle: Threads username (no @) whose voice to copy: the user's own, or any other account the user names. Loads that account's ~15 recent own posts as the style source (1 credit). Ask the user whose style if they did not say.
        my_comment_urls: Optional URLs of the user's own last comments, up to 10, comma or newline separated; add the posts they answered.
        replies_to_show: How many top replies under the target post to include, 0-50.
        dry_run: True = only the credit estimate and balance (free).
        confirmed: Leave False. Set True only after the user has seen the balance and estimate and said yes.
    """
    return gated(
        "threads_comment_context",
        lambda: estimate_comment_context(my_comment_urls, style_handle=style_handle, replies_to_show=replies_to_show),
        lambda: comment_context(API_KEY, post_url, my_comment_urls, style_handle=style_handle, replies_to_show=replies_to_show),
        confirmed=confirmed, dry_run=dry_run,
    )


def main() -> None:
    run_server(build_server(["comments"], name="threads-comments"))


if __name__ == "__main__":
    main()
