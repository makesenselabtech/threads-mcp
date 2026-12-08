"""
Shared base of the Threads MCP server(s).

The tools live in toolsets (research, accounts, comments, writing, leads, news, linkedin: one module each). `build_server` assembles
any combination into one MCP server, so the same code runs as a single `threads` server or as separate
ones. This module holds what every combination needs and must behave identically in all of them:

* `gated`: the one path every paid tool goes through (balance + estimate + confirmation);
* confirmation by the user's own client: when the client supports MCP elicitation, the human is asked
  directly (the model's `confirmed` flag is then ignored); otherwise the `confirmed=true` protocol stays;
* tool annotations, error shaping, the three free helper tools (registered once per server).
"""

from __future__ import annotations

import asyncio
import functools
import importlib
import inspect
import logging
import os
from pathlib import Path
from typing import Any
from collections.abc import Callable, Iterable

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from threads_mcp.client import SocialCrawlError, get_balance
from threads_mcp.costs import price_list
from threads_mcp.gate import require_confirmation, with_balance
from threads_mcp.help import capabilities
from threads_mcp.next_steps import next_steps
from threads_mcp.search import API_ERRORS
from threads_mcp.settings import API_KEY, LOG_LEVEL

logger = logging.getLogger(__name__)

TOOL_ERRORS = (*API_ERRORS, ValueError)
TOOLSET_MODULES = {
    "research": "threads_mcp.server_research",
    "accounts": "threads_mcp.server_accounts",
    "comments": "threads_mcp.server_comments",
    "writing": "threads_mcp.server_writing",
    "leads": "threads_mcp.server_leads",
    "news": "threads_mcp.server_news",
    "linkedin": "threads_mcp.server_linkedin",
}
AVAILABLE: set[str] = set()   # tool names of the server being run; next_steps only offers these
_INSTRUCTIONS = Path(__file__).resolve().parent / "instructions"

# Paid tools read the open web through SocialCrawl, change nothing of the user's and may return a different sample each time.
PAID = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
FREE_LOCAL = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
FREE_REMOTE = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=True)


class Toolset:
    """A named group of tool functions; a server module declares one and decorates its tools with `@TOOLSET.tool`."""

    def __init__(self, name: str):
        self.name = name
        self.tools: list[Callable[..., Any]] = []   # paid tools: go through the spending guard
        self.free_tools: list[Callable[..., Any]] = []   # free local tools: no guard
        self.free_remote_tools: list[Callable[..., Any]] = []   # free tools that read the open web (no credits): no guard

    def tool(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self.tools.append(fn)
        return fn

    def free(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self.free_tools.append(fn)
        return fn

    def free_remote(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        self.free_remote_tools.append(fn)
        return fn


def error_payload(exc: Exception) -> dict[str, Any]:
    """Shape any failure the same way the API itself would: success=false plus an error."""
    if isinstance(exc, SocialCrawlError):
        return {"success": False, "error": exc.error}
    return {"success": False, "error": {"type": type(exc).__name__, "message": str(exc)}}


def gated(tool_name: str, estimate_fn, run_fn, *, confirmed: bool, dry_run: bool = False) -> dict[str, Any]:
    """The single path every paid tool goes through.

    1. price the call (free, validates the arguments);
    2. dry_run: return the estimate with the current balance and stop;
    3. otherwise, unless confirmed, return needs_confirmation (balance + estimate) and stop;
    4. only then run the paid call. Every failure becomes an error payload.
    """
    try:
        estimate = estimate_fn()
        if dry_run:
            return with_balance(estimate, API_KEY)
        held = require_confirmation(API_KEY, tool_name, estimate, confirmed)
        if held is not None:
            return held
        result = run_fn()
        if isinstance(result, dict):
            result["next_steps"] = next_steps(tool_name, result, AVAILABLE)
        return result
    except TOOL_ERRORS as exc:
        logger.warning("%s failed: %s", tool_name, exc)
        return error_payload(exc)


# --- confirmation by the user's own client (MCP elicitation) -------------------------------------

class ConfirmSpend(BaseModel):
    run: bool = Field(description="Run this paid call and spend the credits shown above?")


def _client_can_elicit(ctx: Any) -> bool:
    try:
        return getattr(ctx.client_capabilities, "elicitation", None) is not None
    except Exception:  # noqa: BLE001 - no request context, old client: just use the flag protocol
        return False


def with_elicitation(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap a paid tool so a client that supports elicitation asks the HUMAN to confirm.

    With such a client the model's own `confirmed` flag is ignored: the tool is first run unconfirmed, and if
    it answers needs_confirmation the user gets a yes/no dialog with the balance and the estimate. Declined or
    cancelled means nothing is spent. Clients without elicitation keep the confirmed=true protocol unchanged.
    """
    sig = inspect.signature(fn)
    if "confirmed" not in sig.parameters:
        return fn

    @functools.wraps(fn)
    async def wrapper(*args: Any, ctx: Context | None = None, **kwargs: Any) -> Any:
        if ctx is None or not _client_can_elicit(ctx):
            return await asyncio.to_thread(functools.partial(fn, *args, **kwargs))
        kwargs["confirmed"] = False
        first = await asyncio.to_thread(functools.partial(fn, *args, **kwargs))
        if not (isinstance(first, dict) and first.get("status") == "needs_confirmation"):
            return first
        try:
            answer = await ctx.elicit(message=str(first.get("ask_the_user") or "Run this paid call?"), schema=ConfirmSpend)
        except Exception as exc:  # noqa: BLE001 - the client advertised it but failed: fall back to the chat protocol
            logger.warning("elicitation failed (%s); falling back to confirmed=true protocol", exc)
            return first
        if answer.action == "accept" and getattr(answer.data, "run", False):
            kwargs["confirmed"] = True
            return await asyncio.to_thread(functools.partial(fn, *args, **kwargs))
        return {"status": "declined", "credits_spent": 0,
                "message": "The user declined in their client. Nothing was spent. Ask what to change (cheaper mode, fewer posts, other tool)."}

    wrapper.__annotations__ = {**getattr(fn, "__annotations__", {}), "ctx": Context}   # the SDK finds the context parameter here
    wrapper.__signature__ = sig.replace(parameters=[
        *sig.parameters.values(),
        inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=Context),
    ])
    return wrapper


# --- free helper tools ----------------------------------------------------------------------------

def threads_balance() -> dict[str, Any]:
    """Current SocialCrawl credit balance, with the recent burn rate and how many days it lasts.
    Free (0 credits). Show it to the user before any paid call."""
    try:
        if not API_KEY:
            raise ValueError("SOCIALCRAWL_API_KEY is not set (put it in the client's env block or a .env file)")
        return get_balance(API_KEY)
    except TOOL_ERRORS as exc:
        logger.warning("threads_balance failed: %s", exc)
        return error_payload(exc)


def threads_price_list() -> dict[str, Any]:
    """Credit prices of every Threads action (measured on the live API): pages, coverage=full,
    bios, replies. Free, no API call."""
    return price_list()


# --- assembling a server -----------------------------------------------------------------------------

def _wants_helpers(toolsets: list[str]) -> bool:
    """Helpers (balance, prices, capabilities) once per server: with research, or in any combined server."""
    return "research" in toolsets or len(toolsets) > 1 or os.environ.get("THREADS_HELPERS", "").strip() in ("1", "true", "yes")


def build_server(toolsets: Iterable[str] | None = None, name: str = "threads") -> MCPServer:
    """One MCP server with the chosen toolsets (default: all). Instructions = common.md + one file per toolset."""
    chosen = list(dict.fromkeys(toolsets or TOOLSET_MODULES))
    unknown = [t for t in chosen if t not in TOOLSET_MODULES]
    if unknown:
        raise ValueError(f"unknown toolset(s) {unknown}; choose from {', '.join(TOOLSET_MODULES)}")
    text = "\n\n".join((_INSTRUCTIONS / f"{part}.md").read_text(encoding="utf-8").strip() for part in ("common", *chosen))
    mcp = MCPServer(name=name, instructions=text)
    AVAILABLE.clear()

    def add(fn: Callable[..., Any], annotations: ToolAnnotations, *, guarded: bool = False) -> None:
        AVAILABLE.add(fn.__name__)
        mcp.add_tool(with_elicitation(fn) if guarded else fn, annotations=annotations)

    for key in chosen:
        toolset = importlib.import_module(TOOLSET_MODULES[key]).TOOLSET
        for fn in toolset.tools:
            add(fn, PAID, guarded=True)
        for fn in toolset.free_tools:
            add(fn, FREE_LOCAL)
        for fn in toolset.free_remote_tools:
            add(fn, FREE_REMOTE)

    if _wants_helpers(chosen):
        add(threads_balance, FREE_REMOTE)
        add(threads_price_list, FREE_LOCAL)

        def threads_capabilities(topic: str = "") -> dict[str, Any]:
            """What this server can and cannot do, with the routes for common goals and what the Threads toolsets
            not connected here would add. Free, no API call. MANDATORY: call it before answering what the
            tools can do and before any vague or abstract request, and follow it strictly.

            Args:
                topic: "" = overview; or "limits".
            """
            return capabilities(topic, chosen)

        add(threads_capabilities, FREE_LOCAL)
    return mcp


def run(mcp: MCPServer) -> None:
    logging.basicConfig(level=LOG_LEVEL)    # logs go to stderr; stdout belongs to the MCP protocol
    if not API_KEY:
        logger.warning("SOCIALCRAWL_API_KEY is not set; every tool call will fail with an auth error.")
    mcp.run(transport="stdio")
