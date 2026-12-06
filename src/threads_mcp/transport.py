"""
Minimal HTTP layer for the SocialCrawl API: GET with 429 retries and background-job (202) polling.
The API key travels only in the x-api-key header and is never logged.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import requests

from threads_mcp.settings import MAX_POLL_SECONDS, MAX_RETRIES_429, RETRY_AFTER_DEFAULT, TIMEOUT

logger = logging.getLogger(__name__)


class SocialCrawlError(Exception):
    """Raised when the API answers with success: false."""

    def __init__(self, error: dict[str, Any]):
        self.error = error
        super().__init__(f"{error.get('type')}: {error.get('message')}")


def get_json(session: requests.Session, api_key: str, url: str, params: dict[str, str]) -> dict[str, Any]:
    """GET url with 429 retries, resolving a 202 background job to its final response.

    Empty parameter values are dropped. Error responses (402, 400, ...) carry
    success:false with a real error type/message, so the body is parsed before
    the HTTP status is raised on.
    """
    params = {k: v for k, v in params.items() if v}
    headers = {
        "Cache-Control": "no-cache",
        "Idempotency-Key": str(uuid.uuid4()),
        "x-api-key": api_key,
    }

    for attempt in range(MAX_RETRIES_429 + 1):
        response = session.get(url, headers=headers, params=params, timeout=TIMEOUT)
        if response.status_code != 429:
            break
        if attempt == MAX_RETRIES_429:
            logger.error("Rate limited after %d retries, giving up", MAX_RETRIES_429)
            response.raise_for_status()
        wait = float(response.headers.get("Retry-After", RETRY_AFTER_DEFAULT))
        logger.warning("Rate limited (429), waiting %.0fs before retry %d/%d", wait, attempt + 1, MAX_RETRIES_429)
        time.sleep(wait)

    try:
        body = response.json()
    except ValueError:
        response.raise_for_status()
        raise

    if response.status_code == 202:
        job_url = response.headers.get("Location") or body["data"]["results_url"]
        logger.info("Submitted as background job, polling %s", job_url)
        return _poll_job(session, api_key, job_url, int(response.headers.get("Retry-After", RETRY_AFTER_DEFAULT)))

    if "success" not in body:
        response.raise_for_status()
    return body


def _poll_job(session: requests.Session, api_key: str, job_url: str, wait_seconds: int) -> dict[str, Any]:
    headers = {"x-api-key": api_key}
    elapsed = 0
    while elapsed < MAX_POLL_SECONDS:
        time.sleep(wait_seconds)
        elapsed += wait_seconds
        res = session.get(job_url, headers=headers, timeout=TIMEOUT)
        res.raise_for_status()
        data = res.json()["data"]
        logger.debug("Job %s status=%s (%ds elapsed)", job_url, data["status"], elapsed)
        if data["status"] in ("completed", "failed"):
            return data["results"][0]["response"]
        wait_seconds = int(res.headers.get("Retry-After", RETRY_AFTER_DEFAULT))

    logger.error("Job %s timed out after %ds", job_url, MAX_POLL_SECONDS)
    raise TimeoutError(f"Job {job_url} did not complete within {MAX_POLL_SECONDS}s")
