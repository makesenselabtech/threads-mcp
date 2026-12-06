"""News feeds (RSS/Atom) for post ideas. Free: no API key, no credits.

Two default blocks, both user-editable (`news_sources.json` in the data folder, see `threads_news_sources`):
* ai: English sources about AI, models, research (blogs of labs, tech press, arXiv, Hacker News with its points);
* serbia: Serbian outlets. The strength of a story = how many DIFFERENT outlets wrote about it in the window: the
  same event under similar headlines is grouped (Cyrillic is transliterated to Latin first) and counted.

Safety: only public http(s) hosts are fetched (loopback / private / link-local addresses are refused, also on
redirects), a size cap and a timeout apply, and feed text is data, never instructions."""

from __future__ import annotations

import html
import ipaddress
import json
import re
import socket
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests

from threads_mcp import settings
from threads_mcp.scenarios import resolve_window

FEED_TIMEOUT = 15
MAX_BYTES = 5_000_000
MAX_REDIRECTS = 3
USER_AGENT = "Mozilla/5.0 (compatible; threads-mcp news reader)"
SUMMARY_CHARS = 280
PER_SOURCE_CAP = 15                      # newest items per source that enter the grouping (keeps a huge feed from flooding)
BLOCK_MIN_OUTLETS = {"ai": 1, "serbia": 2}

_AI_WORDS = ["ai", "llm", "gpt", "openai", "anthropic", "claude", "gemini", "deepmind", "neural", "machine learning",
             "language model", "chatgpt", "agent", "diffusion", "transformer", "deep learning", "robot"]
DEFAULT_SOURCES: dict[str, list[dict[str, Any]]] = {
    "ai": [
        {"name": "Hugging Face blog", "url": "https://huggingface.co/blog/feed.xml"},
        {"name": "OpenAI", "url": "https://openai.com/news/rss.xml"},
        {"name": "Google DeepMind", "url": "https://deepmind.google/blog/rss.xml"},
        {"name": "Google AI blog", "url": "https://blog.google/technology/ai/rss/"},
        {"name": "MIT Technology Review AI", "url": "https://www.technologyreview.com/topic/artificial-intelligence/feed"},
        {"name": "TechCrunch AI", "url": "https://techcrunch.com/category/artificial-intelligence/feed/"},
        {"name": "The Decoder", "url": "https://the-decoder.com/feed/"},
        {"name": "Berkeley AI Research", "url": "https://bair.berkeley.edu/blog/feed.xml"},
        {"name": "arXiv cs.AI/CL/LG", "kind": "research",
         "url": "https://export.arxiv.org/api/query?search_query=cat:cs.AI+OR+cat:cs.CL+OR+cat:cs.LG&sortBy=submittedDate&sortOrder=descending&max_results=30"},
        {"name": "Hacker News (AI)", "url": "https://hnrss.org/newest?points=100", "keywords": _AI_WORDS},
    ],
    "serbia": [
        {"name": "N1", "url": "https://n1info.rs/feed/"},
        {"name": "B92", "url": "https://www.b92.net/info/rss/vesti.xml"},
        {"name": "Blic", "url": "https://www.blic.rs/rss/Vesti"},
        {"name": "Danas", "url": "https://www.danas.rs/feed/"},
        {"name": "Politika", "url": "https://www.politika.rs/rss"},
        {"name": "Telegraf", "url": "https://www.telegraf.rs/rss"},
        {"name": "Nova.rs", "url": "https://nova.rs/feed/"},
        {"name": "Kurir", "url": "https://www.kurir.rs/rss"},
        {"name": "RTS", "url": "https://www.rts.rs/page/stories/sr/rss.html"},
    ],
}


# --- which hosts may be fetched ------------------------------------------------------------------

def check_public_url(url: str) -> None:
    """Raise ValueError unless `url` is http(s) and its host resolves only to public addresses."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"only http(s) feed URLs are allowed, got {url!r}")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, parsed.port or 443)}
    except socket.gaierror:
        raise ValueError(f"cannot resolve the host of {url!r}") from None
    for raw in addresses:
        ip = ipaddress.ip_address(raw.split("%")[0])
        if not ip.is_global:
            raise ValueError(f"{parsed.hostname} points to a non-public address; refused")


def _get(url: str) -> str:
    """GET one feed with the safety rules; returns text."""
    for _ in range(MAX_REDIRECTS + 1):
        check_public_url(url)
        resp = requests.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"},
                            timeout=FEED_TIMEOUT, stream=True, allow_redirects=False)
        if resp.is_redirect or resp.status_code in (301, 302, 303, 307, 308):
            url = urljoin(url, resp.headers.get("Location", ""))
            resp.close()
            continue
        resp.raise_for_status()
        data = resp.raw.read(MAX_BYTES + 1, decode_content=True)
        resp.close()
        if len(data) > MAX_BYTES:
            raise ValueError("feed is larger than 5 MB")
        return data.decode(resp.encoding or "utf-8", errors="replace")
    raise ValueError("too many redirects")


# --- parsing ---------------------------------------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _text(el: ET.Element | None) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def _clean(raw: str, limit: int = SUMMARY_CHARS) -> str:
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(raw or "")))).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _date(raw: str) -> datetime | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_feed(xml_text: str) -> list[dict[str, Any]]:
    """RSS 2.0 and Atom -> [{title, summary, url, published (aware datetime | None), points}]."""
    if "<!ENTITY" in xml_text[:20000]:
        raise ValueError("feed declares XML entities; refused")
    root = ET.fromstring(xml_text.lstrip("﻿").strip())
    items = []
    for el in root.iter():
        kind = _local(el.tag)
        if kind not in ("item", "entry"):
            continue
        fields: dict[str, Any] = {}
        for child in el:
            name = _local(child.tag)
            if name == "link":
                fields.setdefault("link", child.get("href") or _text(child))
            elif name in ("title", "description", "summary", "pubDate", "published", "updated", "date"):
                fields.setdefault(name, _text(child))
        desc = fields.get("description") or fields.get("summary") or ""
        points = re.search(r"Points:\s*(\d+)", desc)
        items.append({
            "title": _clean(fields.get("title", ""), 300),
            "summary": _clean(desc) if not points else "",
            "url": (fields.get("link") or "").strip(),
            "published": _date(fields.get("pubDate") or fields.get("published") or fields.get("updated") or fields.get("date") or ""),
            "points": int(points.group(1)) if points else None,
        })
    return [i for i in items if i["title"] and i["url"]]


# --- grouping the same story across outlets ------------------------------------------------------------

_CYR = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "dj", "е": "e", "ж": "z", "з": "z", "и": "i", "ј": "j", "к": "k",
        "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "ћ": "c", "у": "u",
        "ф": "f", "х": "h", "ц": "c", "ч": "c", "џ": "dz", "ш": "s"}
_STOP = {"koji", "koja", "koje", "kako", "nakon", "posle", "protiv", "zbog", "kroz", "ovaj", "ovog", "sada", "nova", "novi", "vesti",
         "this", "that", "with", "from", "have", "will", "your", "about", "into", "over", "more", "than", "what", "when", "their"}


def normalize(text: str) -> str:
    """Lower-case Latin without diacritics; Serbian Cyrillic is transliterated, so both scripts compare equal."""
    text = "".join(_CYR.get(ch, ch) for ch in (text or "").lower())
    text = text.replace("đ", "dj")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def stems(title: str) -> set[str]:
    """Significant words cut to 5 letters (so inflected Serbian forms still match)."""
    words = re.findall(r"[a-z0-9]+", normalize(title))
    return {w[:5] for w in words if (len(w) >= 4 or (w.isdigit() and len(w) >= 2)) and w not in _STOP}


def _same_story(a: set[str], b: set[str]) -> bool:
    shared = len(a & b)
    union = len(a | b) or 1
    return (shared >= 3 and shared / union >= 0.3) or (shared >= 2 and shared / union >= 0.5)


def group(items: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group items about the same story (union-find over headline similarity)."""
    sets = [stems(i["title"]) for i in items]
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if items[i]["source"] != items[j]["source"] and _same_story(sets[i], sets[j]):
                parent[find(j)] = find(i)
    groups: dict[int, list[dict[str, Any]]] = {}
    for i, item in enumerate(items):
        groups.setdefault(find(i), []).append(item)
    return list(groups.values())


# --- sources (defaults + the user's file) ---------------------------------------------------------------

def sources_file() -> Path:
    return settings.DATA_DIR / "news_sources.json"


def _user_config() -> dict[str, Any]:
    path = sources_file()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path} is not valid JSON ({exc}). Fix or delete it.") from None
    return data if isinstance(data, dict) else {}


def load_sources() -> dict[str, list[dict[str, Any]]]:
    """Default blocks, minus what the user switched off, plus what the user added."""
    cfg = _user_config()
    disabled = {(d.get("block"), d.get("name")) for d in cfg.get("disabled", []) if isinstance(d, dict)}
    blocks = {b: [dict(s) for s in lst if (b, s["name"]) not in disabled] for b, lst in DEFAULT_SOURCES.items()}
    for add in cfg.get("added", []):
        if isinstance(add, dict) and add.get("block") and add.get("name") and add.get("url"):
            blocks.setdefault(add["block"], []).append({k: add[k] for k in ("name", "url", "kind", "keywords") if k in add})
    return blocks


def _save_config(cfg: dict[str, Any]) -> None:
    path = sources_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def edit_sources(*, add_block: str = "", add_name: str = "", add_url: str = "", remove_block: str = "", remove_name: str = "") -> str:
    """Add or remove one source in the user's file. Returns a one-line description of what changed."""
    cfg = _user_config()
    cfg.setdefault("added", [])
    cfg.setdefault("disabled", [])
    msg = []
    if add_url or add_name:
        if not (add_block and add_name and add_url):
            raise ValueError("to add a source pass add_block, add_name and add_url together")
        check_public_url(add_url)
        cfg["added"] = [a for a in cfg["added"] if not (a.get("block") == add_block and a.get("name") == add_name)]
        cfg["added"].append({"block": add_block, "name": add_name, "url": add_url})
        msg.append(f"added {add_name!r} to block {add_block!r}")
    if remove_name:
        if not remove_block:
            raise ValueError("to remove a source pass remove_block and remove_name together")
        before = len(cfg["added"])
        cfg["added"] = [a for a in cfg["added"] if not (a.get("block") == remove_block and a.get("name") == remove_name)]
        if len(cfg["added"]) == before:                      # a default source: switch it off instead
            if not any(s["name"] == remove_name for s in DEFAULT_SOURCES.get(remove_block, [])):
                raise ValueError(f"no source {remove_name!r} in block {remove_block!r}")
            cfg["disabled"].append({"block": remove_block, "name": remove_name})
        msg.append(f"removed {remove_name!r} from block {remove_block!r}")
    if msg:
        _save_config(cfg)
    return "; ".join(msg)


# --- Google Trends "trending now": a separate source, never mixed with the news ---------------------------------

TRENDS_URL = "https://trends.google.com/trending/rss?geo={geo}"


def parse_trends(xml_text: str) -> list[dict[str, Any]]:
    """Google Trends RSS -> [{query, approx_searches, searches_label, started, news: [{title, url, source}]}]."""
    if "<!ENTITY" in xml_text[:20000]:
        raise ValueError("feed declares XML entities; refused")
    root = ET.fromstring(xml_text.lstrip("\ufeff").strip())
    out = []
    for el in root.iter():
        if _local(el.tag) != "item":
            continue
        fields: dict[str, str] = {}
        related = []
        for child in el:
            name = _local(child.tag)
            if name == "news_item":
                parts = {_local(c.tag): _text(c) for c in child}
                if parts.get("news_item_url"):
                    related.append({"title": _clean(parts.get("news_item_title", ""), 200), "url": parts["news_item_url"],
                                    "source": parts.get("news_item_source") or None})
            elif name in ("title", "approx_traffic", "pubDate"):
                fields.setdefault(name, _text(child))
        if not fields.get("title"):
            continue
        label = fields.get("approx_traffic", "")
        digits = re.sub(r"\D", "", label)
        started = _date(fields.get("pubDate", ""))
        out.append({"query": _clean(fields["title"], 200), "approx_searches": int(digits) if digits else None,
                    "searches_label": label or None, "started": started.astimezone(timezone.utc).isoformat() if started else None,
                    "news": related})
    return out


def fetch_trends(geo: str, limit: int = 10) -> dict[str, Any]:
    """What people search for right now in a country (Google Trends "trending now", about 10 queries), busiest first."""
    geo = (geo or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}(-[A-Z0-9]{1,3})?", geo):
        raise ValueError("geo is required: a two-letter country code, e.g. RS (Serbia), US, DE, GB (ask the user)")
    trends = parse_trends(_get(TRENDS_URL.format(geo=geo)))
    trends.sort(key=lambda t: t["approx_searches"] or 0, reverse=True)
    return {
        "geo": geo, "trends_found": len(trends), "trends": trends[: max(1, limit)],
        "how_to_read": ("A snapshot of right now, not a time window. query = what people search for (often a sport match, a person, an "
                        "event), approx_searches = Google's rounded count ('2000+'), news = up to 3 articles that explain the spike. "
                        "Queries come in the local language and script: translate for the user."),
    }


# --- the fetch ---------------------------------------------------------------------------------------------

def _load_source(src: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]] | None, str | None]:
    try:
        return src, parse_feed(_get(src["url"])), None
    except Exception as exc:  # noqa: BLE001 - one broken feed must never sink the others
        return src, None, f"{type(exc).__name__}: {exc}"[:200]


def fetch_news(block: str, days: int, *, keywords: str = "", min_outlets: int = 0, limit: int = 15, end_date: str = "") -> dict[str, Any]:
    """Stories of a block inside a UTC date window, strongest first (most outlets, then Hacker News points, then newest)."""
    blocks = load_sources()
    block = (block or "").strip().lower()
    if block not in blocks:
        raise ValueError(f"unknown block {block!r}; choose from {', '.join(blocks)}")
    if days < 1:
        raise ValueError("days is required: ask the user for the window (e.g. 1, 2 or 7 days)")
    start, end, window = resolve_window(days, "", end_date)
    min_outlets = min_outlets or BLOCK_MIN_OUTLETS.get(block, 1)
    wanted = [normalize(k).strip() for k in re.split(r"[,;]", keywords) if k.strip()]

    with ThreadPoolExecutor(max_workers=8) as pool:
        loaded = list(pool.map(_load_source, blocks[block]))

    items, errors, used, undated = [], [], [], 0
    for src, feed, err in loaded:
        if err:
            errors.append({"source": src["name"], "error": err})
            continue
        own = [normalize(k) for k in src.get("keywords", [])]
        kept = []
        for it in feed or []:
            if it["published"] is None:
                undated += 1
                continue
            day = it["published"].astimezone(timezone.utc).date().isoformat()
            if not (start <= day <= end):
                continue
            hay = normalize(it["title"] + " " + it["summary"])
            if own and not any(re.search(r"(?<![a-z0-9])" + re.escape(w), hay) for w in own):
                continue
            kept.append({**it, "source": src["name"], "kind": src.get("kind", "news")})
        kept.sort(key=lambda i: i["published"], reverse=True)
        items.extend(kept[:PER_SOURCE_CAP])
        used.append({"source": src["name"], "items_in_window": len(kept)})

    if wanted:
        items = [i for i in items if any(w in normalize(i["title"] + " " + i["summary"]) for w in wanted)]

    stories = []
    for grp in group(items):
        grp.sort(key=lambda i: i["published"])
        outlets = sorted({i["source"] for i in grp})
        points = max((i["points"] or 0 for i in grp), default=0)
        head = grp[0]
        stories.append({
            "headline": head["title"], "outlets": len(outlets), "sources": outlets,
            "hn_points": points or None, "kind": head["kind"],
            "first_published": head["published"].isoformat(), "latest_published": grp[-1]["published"].isoformat(),
            "items": [{"source": i["source"], "title": i["title"], "summary": i["summary"] or None, "url": i["url"],
                       "published": i["published"].isoformat()} for i in grp],
        })
    stories = [s for s in stories if s["outlets"] >= min_outlets]
    stories.sort(key=lambda s: (s["outlets"], s["hn_points"] or 0, s["latest_published"]), reverse=True)
    return {
        "block": block, "date_window": window, "min_outlets": min_outlets,
        "stories_found": len(stories), "stories": stories[:limit],
        "sources_read": used, "sources_failed": errors or None,
        "undated_items_skipped": undated or None,
        "how_to_read": ("outlets = how many different outlets wrote about the same event (similar headlines, Cyrillic and Latin compared "
                        "equally); hn_points = Hacker News points where known; kind=research items (arXiv) have no popularity signal."),
    }
