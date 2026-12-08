"""The Excel lead base: ONE file, a flat sheet "Leads" (one row per comment) and a flat sheet "Hiring" (one row per
LinkedIn hiring post). `openpyxl` is an optional dependency.

Rules (what the user relies on):
* rows are only ever appended; a comment already in the file (same comment_url; on "Hiring": same post_url) is skipped;
* `status` and `notes` are the user's own columns and are never overwritten; on "Leads", when a person who already has
  a status or note in the file comments again, the new row inherits it, so the status follows the person;
* columns are found by header name, so the user may reorder them or add columns of their own;
* writes are atomic (temp file + replace); if the file cannot be written (e.g. open in Excel on Windows) the rows go
  to a `*.pending-<time>.xlsx` next to it, so paid data is never lost.
"""

from __future__ import annotations

import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from threads_mcp.posts import _cell

SHEET = "Leads"
COLUMNS = [
    "campaign", "username", "profile_url", "comment_text", "comment_url", "comment_likes", "purchase_intent",
    "language", "post_url", "post_author", "post_published_at", "comment_published_at", "collected_at", "status", "notes",
]
HIRING_SHEET = "Hiring"
HIRING_COLUMNS = [
    "campaign", "author_name", "author_headline", "author_followers", "post_text", "post_url", "apply_links", "language",
    "likes", "comments", "published_at", "collected_at", "status", "notes",
]
_SHEETS = {SHEET: COLUMNS, HIRING_SHEET: HIRING_COLUMNS}
_KEYS = {SHEET: "comment_url", HIRING_SHEET: "post_url"}   # what makes a row "already in the file"
_USER_COLUMNS = ("status", "notes")
_WIDTHS = {"author_name": 24, "author_headline": 34, "post_text": 70, "apply_links": 40, "published_at": 22, "campaign": 16, "username": 20, "profile_url": 34, "comment_text": 60, "comment_url": 40, "post_url": 40,
           "post_published_at": 22, "comment_published_at": 22, "collected_at": 22, "notes": 30}
_INSTALL_HINT = "Excel export needs the optional openpyxl package: pip install 'threads-socialcrawl-mcp[xlsx]' (or: pip install openpyxl)."


def _openpyxl():
    try:
        import openpyxl
    except ImportError:
        raise ValueError(_INSTALL_HINT) from None
    return openpyxl


def preflight(path: Path) -> None:
    """Fail BEFORE any credits are spent: the library is there, the folder is writable, an existing file is readable."""
    openpyxl = _openpyxl()
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not os.access(path.parent, os.W_OK):
            raise ValueError(f"The leads folder is not writable: {path.parent}")
        if path.exists():
            openpyxl.load_workbook(path, read_only=True).close()
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken file is a user-facing problem, reported before spending
        raise ValueError(f"The leads file {path} cannot be opened ({type(exc).__name__}: {exc}). Fix or move it, or set THREADS_LEADS_FILE.") from None


def _add_sheet(wb, name: str):
    """A new flat sheet with a bold header row (the first sheet of a new workbook is renamed, not added)."""
    from openpyxl.styles import Font
    ws = wb.active if wb.sheetnames == ["Sheet"] else wb.create_sheet(name)
    ws.title = name
    ws.append(_SHEETS[name])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.freeze_panes = "A2"
    for i, col in enumerate(_SHEETS[name], start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = _WIDTHS.get(col, 14)
    return ws


def _new_workbook():
    wb = _openpyxl().Workbook()
    for name in _SHEETS:
        _add_sheet(wb, name)
    return wb


def _headers(ws) -> dict[str, int]:
    return {str(c.value): i for i, c in enumerate(ws[1], start=1) if c.value}


def _read(ws) -> list[dict[str, Any]]:
    heads = _headers(ws)
    rows = []
    for values in ws.iter_rows(min_row=2, values_only=True):
        if not any(v not in (None, "") for v in values):
            continue
        rows.append({name: values[i - 1] if i - 1 < len(values) else None for name, i in heads.items()})
    return rows


def _load(path: Path):
    openpyxl = _openpyxl()
    if not path.exists():
        return _new_workbook()
    wb = openpyxl.load_workbook(path)
    if not any(name in wb.sheetnames for name in _SHEETS):
        raise ValueError(f"{path} has no sheet named {SHEET!r}: not a lead base made by this tool. Move it or set THREADS_LEADS_FILE.")
    for sheet, columns in _SHEETS.items():
        if sheet not in wb.sheetnames:         # a file from an older version has no Hiring sheet yet
            _add_sheet(wb, sheet)
            continue
        ws = wb[sheet]
        heads = _headers(ws)
        for name in columns:                   # a column the user deleted comes back at the end
            if name not in heads:
                ws.cell(row=1, column=ws.max_column + 1, value=name)
    return wb


def _save(wb, path: Path) -> tuple[Path, bool]:
    """Atomic save; on failure save next to it as pending and say so. Returns (path written, used_fallback)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        wb.save(tmp)
        os.replace(tmp, path)
        return path, False
    except OSError:
        tmp.unlink(missing_ok=True)
        pending = path.with_name(f"{path.stem}.pending-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.xlsx")
        wb.save(pending)
        return pending, True


def append_rows(path: Path, rows: list[dict[str, Any]], sheet: str = SHEET) -> dict[str, Any]:
    """Append new rows (comments, or hiring posts for sheet="Hiring"). Returns counts and where the data really went."""
    path = Path(path)
    wb = _load(path)
    ws = wb[sheet]
    key = _KEYS[sheet]
    existing = _read(ws)
    seen = {str(r.get(key)) for r in existing if r.get(key)}
    memory: dict[str, dict[str, Any]] = {}
    for r in existing if sheet == SHEET else []:   # status follows the person on the lead sheet only
        user = str(r.get("username") or "").lower()
        if user and user not in memory and any(r.get(k) not in (None, "") for k in _USER_COLUMNS):
            memory[user] = {k: r.get(k) for k in _USER_COLUMNS}
    added = duplicates = inherited = 0
    new_users: set[str] = set()
    known_users = {str(r.get("username") or "").lower() for r in existing}
    for row in rows:
        url = str(row.get(key) or "")
        if url and url in seen:
            duplicates += 1
            continue
        seen.add(url)
        row = dict(row)
        user = str(row.get("username") or "").lower()
        mem = memory.get(user)
        if mem:
            for k, v in mem.items():
                if row.get(k) in (None, ""):
                    row[k] = v
            inherited += 1
        target = ws.max_row + 1
        for name, col in _headers(ws).items():
            if name in row:
                ws.cell(row=target, column=col, value=_cell(row[name]))   # third-party text must not become a formula
        added += 1
        if user and user not in known_users:
            new_users.add(user)
    written, fallback = (path, False)
    if added:
        written, fallback = _save(wb, path)
    return {"file": str(written), "sheet": sheet, "added": added, "duplicates_skipped": duplicates, "status_inherited": inherited,
            "new_people": len(new_users), "total_rows": len(existing) + added, "wrote_fallback_file": fallback or None,
            "fallback_note": f"{path} could not be written (is it open in Excel?). The new rows are in {written}: merge or rename it." if fallback else None}


def summary(path: Path) -> dict[str, Any]:
    """What is in the lead base (free, local)."""
    path = Path(path)
    if not path.exists():
        return {"file": str(path), "exists": False, "message": "No lead base yet. threads_leads_collect creates it."}
    wb = _load(path)
    rows = _read(wb[SHEET])
    hiring = _read(wb[HIRING_SHEET])
    people = {str(r.get("username") or "").lower() for r in rows if r.get("username")}
    by_campaign = Counter(str(r.get("campaign") or "") for r in rows)
    by_status = Counter(str(r.get("status") or "(no status)") for r in rows)
    return {"file": str(path), "exists": True, "rows": len(rows), "unique_people": len(people),
            "by_campaign": dict(by_campaign), "by_status": dict(by_status),
            "hiring_posts": len(hiring), "hiring_by_campaign": dict(Counter(str(r.get("campaign") or "") for r in hiring))}
