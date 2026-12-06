"""
Search plan: constants, tag parsing and argument validation shared by the
search itself (search.py) and the cost estimator (costs.py),
so both always interpret the same arguments the same way.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

# --- limits and prices (measured on the live API, see costs.py) ------
MAX_PAGES_CAP = 50           # hard ceiling on pages per search term, per call
AUTO_PAGES = 20              # pages used when target_matches is set but max_pages is not
DEFAULT_MAX_CREDITS = 500    # per-call spending guard; 0 = unlimited
COMMENTS_WINDOW = 50         # the replies endpoint has one fixed window of at most 50 comments (no cursor)
MAX_LIMIT = 100              # API maximum posts per request
FULL_MAX_LIMIT = 50          # API maximum with coverage="full"
FULL_CREDITS_PER_POST = 3    # coverage="full" price
ENRICH_CAP = 25              # max authors looked up per call
ENRICH_LOOKUP_LIMIT = 2      # exact username is the top hit; profile costs 1 credit per returned account
PREVIEW_ROWS = 10            # posts echoed back when the full set was saved to CSV
TOPIC_MATCH_MODES = ("exact", "contains")


def normalize_tag(tag: str) -> str:
    """"#Moto " -> "Moto"."""
    return (tag or "").strip().lstrip("#").strip()


def _dedupe(parts: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        tag = normalize_tag(part)
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out


def split_hashtags(value: str) -> list[str]:
    """"moto, #gymkhana  bike" -> ["moto", "gymkhana", "bike"] (a hashtag has no spaces)."""
    return _dedupe(re.split(r"[,\s;]+", value or ""))


def split_topics(value: str) -> list[str]:
    """Topic tags may contain spaces ("Small Business"), so only commas/semicolons separate them."""
    return _dedupe(re.split(r"[,;]+", value or ""))


def _check_date(name: str, value: str) -> None:
    if not value:
        return
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be an ISO date YYYY-MM-DD, got {value!r}") from None


@dataclass(frozen=True)
class SearchPlan:
    """Validated, normalized search arguments."""

    hashtags: tuple[str, ...]
    topics: tuple[str, ...]
    query: str
    topic_match: str
    terms: tuple[str, ...]       # what is actually sent to the API, one scan per term
    limit: int
    max_pages: int               # per term, already resolved (auto / capped)
    target_matches: int
    max_credits: int
    start_date: str
    end_date: str

    @property
    def single_term(self) -> bool:
        return len(self.terms) == 1

    def page_limit(self, coverage: str) -> int:
        """`limit` as the API accepts it for this coverage mode."""
        return min(self.limit, FULL_MAX_LIMIT) if coverage == "full" else self.limit


def make_plan(
    *,
    hashtags: str = "",
    topic_tag: str = "",
    topic_match: str = "exact",
    query: str = "",
    limit: int = 20,
    max_pages: int = 0,
    target_matches: int = 0,
    max_credits: int = DEFAULT_MAX_CREDITS,
    start_date: str = "",
    end_date: str = "",
) -> SearchPlan:
    """Validate arguments and resolve defaults. Raises ValueError with a message the model can act on."""
    tags = split_hashtags(hashtags)
    topics = split_topics(topic_tag)
    query = (query or "").strip()
    if not (tags or topics or query):
        raise ValueError("pass hashtags, topic_tag or query")
    if topic_match not in TOPIC_MATCH_MODES:
        raise ValueError('topic_match must be "exact" or "contains"')
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    if max_pages < 0 or target_matches < 0 or max_credits < 0:
        raise ValueError("max_pages, target_matches and max_credits cannot be negative")
    _check_date("start_date", start_date)
    _check_date("end_date", end_date)
    if start_date and end_date and start_date > end_date:
        raise ValueError("start_date is after end_date")

    if tags:
        terms = tuple(f"#{t}" for t in tags)
    else:
        terms = (query,) if query else tuple(topics)

    if max_pages == 0:
        max_pages = AUTO_PAGES if target_matches else 1
    return SearchPlan(
        hashtags=tuple(tags),
        topics=tuple(topics),
        query=query,
        topic_match=topic_match,
        terms=terms,
        limit=limit,
        max_pages=min(max_pages, MAX_PAGES_CAP),
        target_matches=target_matches,
        max_credits=max_credits,
        start_date=start_date,
        end_date=end_date,
    )


# --- search modes -------------------------------------------------------------
# The MCP search tools expose three presets instead of a dozen depth/budget knobs. Explicit
# target_matches / max_credits still override. deep_search() itself keeps every parameter.
SEARCH_MODES: dict[str, dict[str, int]] = {
    "quick": {"max_pages": 1, "limit": 20, "target_matches": 0, "max_credits": 30},     # one look, a page or two of posts
    "deep": {"max_pages": 0, "limit": 30, "target_matches": 30, "max_credits": 200},    # scroll until ~30 matches (auto, up to 20 pages)
    "bulk": {"max_pages": 50, "limit": 50, "target_matches": 0, "max_credits": 500},    # scroll as far as the budget allows, for exports
}


def apply_mode(mode: str, target_matches: int = 0, max_credits: int = 0) -> dict[str, int]:
    """Search arguments for a mode. `target_matches` > 0 asks for that many matches (the scroll depth then
    becomes automatic unless the mode is "bulk"); `max_credits` > 0 replaces the mode's budget."""
    key = (mode or "quick").strip().lower()
    if key not in SEARCH_MODES:
        raise ValueError(f"mode must be one of {', '.join(SEARCH_MODES)}, got {mode!r}")
    if target_matches < 0 or max_credits < 0:
        raise ValueError("target_matches and max_credits must be 0 or more (0 = the mode's default)")
    args = dict(SEARCH_MODES[key])
    if target_matches:
        args["target_matches"] = target_matches
        if key != "bulk":
            args["max_pages"] = 0
    if max_credits:
        args["max_credits"] = max_credits
    return args
