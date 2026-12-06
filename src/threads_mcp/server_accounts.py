"""
Threads ACCOUNTS server: find accounts by name or term and look up followers and bios. Run: `threads-mcp-accounts`.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from threads_mcp.client import search_users
from threads_mcp.costs import estimate_enrich, estimate_users
from threads_mcp.mcp_common import API_KEY, TOOL_ERRORS, error_payload, gated, Toolset
from threads_mcp.search import enrich_authors

logger = logging.getLogger(__name__)
TOOLSET = Toolset("accounts")


@TOOLSET.tool
def threads_enrich_authors(usernames: str, confirmed: bool = False) -> dict[str, Any]:
    """Look up follower count, bio, verified and private flags for Threads accounts (e.g.
    the top_authors of a search) via the user-search endpoint. Costs about 3 credits per
    username.

    Args:
        usernames: Comma/space separated usernames, with or without @ (max 25).
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    names = [u.lstrip("@") for u in re.split(r"[,\s;]+", usernames or "") if u.lstrip("@")]
    if not names:
        return error_payload(ValueError("usernames is required"))

    def run() -> dict[str, Any]:
        if not API_KEY:
            raise ValueError("SOCIALCRAWL_API_KEY is not set (put it in the MCP client's env block or a .env file; run `threads-mcp --check`)")
        profiles, credits, errors = enrich_authors(API_KEY, names)
        return {"profiles": list(profiles.values()), "credits_used": credits, "errors": errors or None}

    return gated("threads_enrich_authors", lambda: estimate_enrich(len(names)), run, confirmed=confirmed)


@TOOLSET.tool
def threads_search_users(query: str, limit: int = 12, include: str = "", confirmed: bool = False) -> dict[str, Any]:
    """Search Threads accounts matching a term.

    Args:
        query: Keyword or name to search for.
        limit: Max accounts to return, 1-12.
        include: "profile" to add follower count, bio, private flag and bio
            link to each match (extra credits).
        confirmed: Leave False. Without it nothing is run: you get the balance and the estimate. Set True only after the user has seen them and said yes.
    """
    return gated("threads_search_users", lambda: estimate_users(limit=limit, profile=include == "profile"),
                  lambda: search_users(API_KEY, query, limit=limit, include=include), confirmed=confirmed)


def main() -> None:
    run_server(build_server(["accounts"], name="threads-accounts"))


if __name__ == "__main__":
    main()
