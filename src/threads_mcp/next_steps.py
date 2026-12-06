"""Ready-made follow-up options attached to every paid result, so the model offers them from data, not memory.

Only options that use a tool registered in the running server are offered (`available`); the siblings'
options are left out so the model never proposes something it cannot do from here."""

from __future__ import annotations

from typing import Any

_TAG_TOOLS = ("threads_search_hashtag", "threads_search_topic", "threads_search_keyword")
_COMMENT_OFFER = ("Offer a comment suggestion for one of the posts (threads_comment_context): ask whose style.", "threads_comment_context")
_BRIEF_OFFER = ("Offer to turn the best posts into post drafts (threads_post_brief): ask whose style, the date window and the search.", "threads_post_brief")
_ENRICH_OFFER = ("Offer threads_enrich_authors for the top authors (about 3 credits each).", "threads_enrich_authors")


def next_steps(tool: str, result: dict[str, Any], available: set[str] | None = None) -> list[str]:
    """Follow-up options for a finished call. Offer them to the user; never run a paid one unasked.

    `available` = tool names of this server process (None = no filtering)."""
    if not isinstance(result, dict) or result.get("success") is False:
        return ["Tell the user what failed (see error), then offer to retry or to narrow the request. Check threads_balance if credits may be the cause."]

    steps: list[tuple[str, str | None]] = []

    def add(text: str, needs: str | None = None) -> None:
        steps.append((text, needs))

    if tool in _TAG_TOOLS:
        s = result.get("summary") or {}
        stop = s.get("stopped_because")
        if s.get("error"):
            add("The search stopped on an error: say so and offer to continue from next_cursor.")
        if result.get("next_cursor") and stop in ("max_pages", "max_credits", "max_seconds"):
            add(f"Stopped early ({stop}): offer to continue deeper with next_cursor (price it first).")
        if not s.get("posts_matched"):
            add("Nothing matched: offer threads_discover_tags to find the real tags, or threads_search_keyword with coverage=full (3 credits per post).")
        else:
            add("Offer to narrow it to the best posts (min_engagement / target_matches).")
            add("Offer to export everything to CSV (save_csv).")
            add(*_ENRICH_OFFER)
            add(*_COMMENT_OFFER)
            add(*_BRIEF_OFFER)
        add("Remind the user that search is a sampled window: a repeat run may show other posts.")
    elif tool == "threads_discover_tags":
        add("Show the tags with counts and let the user pick; then offer threads_search_topic or threads_search_hashtag with the chosen ones.")
        add("Say the counts come from a sample, not totals.")
    elif tool == "threads_comment_context":
        add("Write 2-3 candidates in clearly different tones (short neutral, a question, expert with a fact, light irony, warm support, respectful disagreement) and say in one line how they differ.")
        add("Offer to rewrite: shorter, longer, other tone, other language, or in another account's style (style_handle).")
        add("State that nothing is posted: the user publishes it themselves.")
        if result.get("samples_without_parent"):
            add("Some comments came back without their parent post: say so, the tone match for those is weaker.")
    elif tool in ("threads_top_posts", "threads_browse_posts"):
        add("Offer to widen the window or add search_pages (price it first).")
        add(*_COMMENT_OFFER)
        add("Offer to export to CSV or to look up the authors (threads_enrich_authors).", "threads_enrich_authors")
    elif tool == "threads_post_brief":
        add("Show the user a SHORT analysis of source_posts (themes, hooks, length, format), then 3-5 drafts that differ in angle and tone, each labelled with one line on how it differs (see how_to_write).")
        add("Never copy or closely paraphrase a source post and never invent facts about the user's business: use [placeholders].")
        if result.get("shortfall"):
            add("Fewer posts than requested: say so with the numbers and offer a wider window, a deeper mode or softer criteria.")
        add("Offer to rewrite: shorter, longer, other angle, other tone, other language, or in another account's voice (threads_style_profile). Nothing is posted: the user publishes it.")
    elif tool == "threads_style_profile":
        add("Describe the voice back in 4-6 plain points and ask whether it feels right.")
        add("Offer to write post drafts in this voice (threads_post_brief): ask the date window and what to search.", "threads_post_brief")
    elif tool == "threads_post_comments":
        add(*_COMMENT_OFFER)
    elif tool == "threads_enrich_authors":
        add("Offer to sort or export the authors by followers.")
    elif tool == "threads_search_users":
        add("Offer to look up followers and bios of the interesting accounts (threads_enrich_authors).", "threads_enrich_authors")
        add("An account found here can serve as style_handle for comment drafts (threads_comment_context).", "threads_comment_context")
    return [t for t, needs in steps if needs is None or available is None or needs in available]
