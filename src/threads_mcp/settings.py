"""
Settings of the Threads MCP server: API key, endpoints, timeouts and where files are kept.

The API key comes from the environment: the MCP client's "env" block (recommended), or a .env file in the working
directory, or ~/.config/threads-mcp/.env. A real environment variable always wins over a file.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

CONFIG_DIR = Path.home() / ".config" / "threads-mcp"
load_dotenv(Path.cwd() / ".env")
load_dotenv(CONFIG_DIR / ".env")

API_KEY = os.environ.get("SOCIALCRAWL_API_KEY", "").strip()  # never hardcode secrets here


def _default_data_dir() -> Path:
    """Per-user folder for exports and caches (never inside the installed package)."""
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "threads-mcp"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "threads-mcp"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "threads-mcp"


DATA_DIR = Path(os.environ.get("THREADS_DATA_DIR") or _default_data_dir())
LEADS_FILE = Path(os.environ.get("THREADS_LEADS_FILE") or DATA_DIR / "leads.xlsx")   # the Excel lead base (one file for all campaigns)

# --- SocialCrawl endpoints -----------------------------------------------------
BASE_URL = os.environ.get("SOCIALCRAWL_BASE_URL", "https://www.socialcrawl.dev").rstrip("/")   # override for a proxy or a mock server
SEARCH_URL = f"{BASE_URL}/v1/threads/search"                  # public posts matching a keyword or phrase
POST_COMMENTS_URL = f"{BASE_URL}/v1/threads/post/comments"    # replies on one post
POST_URL = f"{BASE_URL}/v1/threads/post"                      # one post in full (a reply is a post too)
USER_POSTS_URL = f"{BASE_URL}/v1/threads/user/posts"          # a profile's recent own posts
SEARCH_USERS_URL = f"{BASE_URL}/v1/threads/search/users"      # accounts matching a term
LINKEDIN_SEARCH_POSTS_URL = f"{BASE_URL}/v1/linkedin/search/posts"   # public LinkedIn posts matching a keyword
BALANCE_URL = f"{BASE_URL}/v1/credits/balance"                # account balance, costs 0 credits

# --- HTTP behaviour ----------------------------------------------------------
TIMEOUT = 45             # seconds per request; large pages (limit 50-100) were seen to take 17s+ and sometimes exceed 30s
RETRY_AFTER_DEFAULT = 3  # seconds to wait when the API gives no Retry-After header
MAX_RETRIES_429 = 5      # give up a rate-limited request after this many retries
MAX_POLL_SECONDS = 300   # give up waiting on a background job after this long

LOG_LEVEL = "INFO"       # DEBUG, INFO, WARNING, ERROR

# --- spending guard ----------------------------------------------------------
# Paid tools refuse to run until the user has seen the balance and the estimate and agreed
# (see gate.py). Set THREADS_CONFIRM=0 in .env to switch the guard off.
CONFIRM_BEFORE_SPENDING = os.environ.get("THREADS_CONFIRM", "1").strip().lower() not in ("0", "false", "no", "off")

# --- exports and caches -----------------------------------------------------
EXPORT_DIR = DATA_DIR / "exports"   # CSVs from save_csv, the comments cache and the style-feed cache live here
