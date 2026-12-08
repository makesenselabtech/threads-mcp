"""
Command line of the Threads MCP server.

    threads-mcp                         start the server (all toolsets) over stdio, for an MCP client
    threads-mcp --toolsets research     only some toolsets (research, accounts, comments, writing)
    threads-mcp --check                 verify the setup: key present, balance readable (free), where files go
    threads-mcp --print-config          print the MCP client config to paste (the key stays a placeholder)
    threads-mcp --version

`threads-mcp-research`, `-accounts`, `-comments` and `-writing` are the same server with a single toolset.
The `THREADS_TOOLSETS` environment variable (comma separated) is used when --toolsets is not given.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from importlib.metadata import PackageNotFoundError, version
from collections.abc import Sequence

from threads_mcp import settings
from threads_mcp.mcp_common import TOOLSET_MODULES, build_server, run

DIST_NAME = "threads-socialcrawl-mcp"


def _version() -> str:
    try:
        return version(DIST_NAME)
    except PackageNotFoundError:   # running from a source checkout that is not installed
        return "0+unknown"


def _mask(key: str) -> str:
    return "(not set)" if not key else (key[:3] + "…" + key[-4:] if len(key) > 10 else "(set)")


def _parse_toolsets(raw: str | None) -> list[str] | None:
    names = [t.strip().lower() for t in (raw or "").split(",") if t.strip()]
    unknown = [t for t in names if t not in TOOLSET_MODULES]
    if unknown:
        raise SystemExit(f"unknown toolset(s): {', '.join(unknown)}. Choose from: {', '.join(TOOLSET_MODULES)}")
    return names or None


def check() -> int:
    """Print a setup report. Reads the balance (free, 0 credits); returns 0 when everything works."""
    from threads_mcp.client import SocialCrawlError, get_balance
    import requests

    print(f"threads-mcp {_version()}")
    print(f"API key:      {_mask(settings.API_KEY)}")
    print(f"Data folder:  {settings.DATA_DIR}  (exports and caches)")
    print(f"Spending guard: {'on (asks before every paid call)' if settings.CONFIRM_BEFORE_SPENDING else 'OFF (THREADS_CONFIRM=0)'}")
    if not settings.API_KEY:
        print("\nNo API key. Create one at https://www.socialcrawl.dev and put SOCIALCRAWL_API_KEY in the MCP client's env block "
              f"(or in {settings.CONFIG_DIR / '.env'}). Run `threads-mcp --print-config` for a ready snippet.")
        return 1
    try:
        info = get_balance(settings.API_KEY)
    except SocialCrawlError as exc:
        print(f"\nThe API rejected the key: {exc}")
        return 1
    except requests.RequestException as exc:
        print(f"\nCould not reach SocialCrawl: {exc}")
        return 1
    print(f"Balance:      {info.get('balance')} credits (about {info.get('days_left')} days at the recent pace)")
    print("\nOK. Add the server to your MCP client (`threads-mcp --print-config`) and ask it: \"What can you do with Threads?\"")
    return 0


def print_config(toolsets: list[str] | None) -> None:
    env = {"SOCIALCRAWL_API_KEY": "sc_your_key"}
    if toolsets:
        env["THREADS_TOOLSETS"] = ",".join(toolsets)
    config = {"mcpServers": {"threads": {"command": "uvx", "args": ["--from", DIST_NAME, "threads-mcp"], "env": env}}}
    print(json.dumps(config, indent=2))
    print(f"\nClaude Code: claude mcp add threads -e SOCIALCRAWL_API_KEY=sc_your_key -- uvx --from {DIST_NAME} threads-mcp", file=sys.stderr)


def main(argv: Sequence[str] | None = None, *, toolsets: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="threads-mcp", description="MCP server for public Threads data via SocialCrawl.")
    parser.add_argument("--toolsets", help=f"comma separated subset of: {', '.join(TOOLSET_MODULES)} (default: all)")
    parser.add_argument("--check", action="store_true", help="verify the key and the balance (free) and exit")
    parser.add_argument("--print-config", action="store_true", help="print an MCP client config snippet and exit")
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    args = parser.parse_args(argv)

    chosen = list(toolsets) if toolsets else _parse_toolsets(args.toolsets or os.environ.get("THREADS_TOOLSETS"))
    if args.check:
        return check()
    if args.print_config:
        print_config(chosen)
        return 0
    name = "threads" if not chosen or len(chosen) > 1 else f"threads-{chosen[0]}"
    run(build_server(chosen, name=name))
    return 0


def _single(toolset: str):
    def entry() -> None:
        raise SystemExit(main(toolsets=[toolset]))
    entry.__name__ = f"main_{toolset}"
    return entry


def cli() -> None:
    raise SystemExit(main())


main_research, main_accounts, main_comments, main_writing, main_leads, main_news, main_linkedin = (
    _single(t) for t in ("research", "accounts", "comments", "writing", "leads", "news", "linkedin"))
