"""Periodic Vaanii sync so calls still land when a post-call webhook is missed."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Optional, Set

import httpx

from ..core.config import settings
from ..core.database import db_instance
from ..utils.campaign_stats import is_terminal_status
from ..utils.vaanii_calls import (
    CALL_ENGINE_PROVIDER,
    finalize_vaanii_status,
    vaanii_call_id,
    vaanii_status_raw,
)
from .vaanii_client import VaaniiError, get_call, list_call_history

logger = logging.getLogger(__name__)

IngestFn = Callable[[Any, Dict[str, Any]], Awaitable[Dict[str, Any]]]


def _applied(result: Dict[str, Any]) -> bool:
    return result.get("status") == "ok" and not result.get("duplicate")

_PENDING_STATUSES = ["queued", "initiated", "ringing", "in-progress", "scheduled", ""]
_MIN_AGE = timedelta(minutes=2)
_MAX_AGE = timedelta(hours=24)
_MISSING_TRANSCRIPT_WINDOW = timedelta(hours=2)
_ROW_LIMIT = 200
_HISTORY_PAGES = 3


def _parse_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


async def _refresh_pending_rows(db, ingest: IngestFn, http: httpx.AsyncClient, seen: Set[str]) -> int:
    now = datetime.utcnow()
    query = {
        "provider": CALL_ENGINE_PROVIDER,
        "created_at": {"$gte": now - _MAX_AGE, "$lte": now - _MIN_AGE},
        "$or": [
            {"status": {"$in": _PENDING_STATUSES}},
            {
                "status": "completed",
                "transcript": {"$in": ["", None]},
                "created_at": {"$gte": now - _MISSING_TRANSCRIPT_WINDOW},
            },
        ],
    }
    rows = (
        await db.call_history.find(query, {"_id": 0, "id": 1, "created_at": 1})
        .sort("created_at", 1)
        .limit(_ROW_LIMIT)
        .to_list(_ROW_LIMIT)
    )
    updated = 0
    for row in rows:
        call_id = str(row.get("id") or "")
        if not call_id or call_id in seen:
            continue
        seen.add(call_id)
        try:
            call = await get_call(call_id, client=http)
        except VaaniiError as e:
            if e.status_code == 404:
                await db.call_history.update_one(
                    {"id": call_id},
                    {"$set": {"status": "failed", "futwork_status": "failed", "updated_at": now}},
                )
            else:
                logger.warning("Vaanii reconcile fetch failed | call_id=%s | %s", call_id, e)
            continue
        call = finalize_vaanii_status(call, created_at=_parse_dt(row.get("created_at")))
        if is_terminal_status(vaanii_status_raw(call)) and _applied(await ingest(db, call)):
            updated += 1
    return updated


async def _sweep_recent_history(db, ingest: IngestFn, http: httpx.AsyncClient, seen: Set[str]) -> int:
    """Pick up finished calls we never recorded (auto-dial mode, lost webhooks)."""
    cutoff = datetime.utcnow() - _MAX_AGE
    updated = 0
    for page in range(1, _HISTORY_PAGES + 1):
        rows = await list_call_history(
            campaign_id=settings.VAANII_CAMPAIGN_ID, page=page, per_page=100, client=http
        )
        if not rows:
            break
        reached_old = False
        for row in rows:
            created = _parse_dt(row.get("created_at"))
            if created is not None and created < cutoff:
                reached_old = True
                continue
            call_id = vaanii_call_id(row)
            if not call_id or call_id in seen or not is_terminal_status(vaanii_status_raw(row)):
                continue
            seen.add(call_id)
            existing = await db.call_history.find_one(
                {"id": call_id}, {"_id": 0, "futwork_status": 1, "transcript": 1, "duration": 1}
            )
            if (
                existing
                and is_terminal_status(existing.get("futwork_status"))
                and existing.get("transcript")
                and int(existing.get("duration") or 0) == int(float(row.get("duration_seconds") or 0))
            ):
                continue
            try:
                call = await get_call(call_id, client=http)
            except VaaniiError as e:
                logger.warning("Vaanii history refetch failed | call_id=%s | %s", call_id, e)
                continue
            if _applied(await ingest(db, call)):
                updated += 1
        if reached_old or len(rows) < 100:
            break
    return updated


async def reconcile_vaanii_calls(db, ingest: IngestFn) -> int:
    seen: Set[str] = set()
    async with httpx.AsyncClient(timeout=30.0) as http:
        updated = await _refresh_pending_rows(db, ingest, http, seen)
        try:
            updated += await _sweep_recent_history(db, ingest, http, seen)
        except VaaniiError as e:
            logger.warning("Vaanii history sweep failed: %s", e)
    if updated:
        logger.info("Vaanii reconcile applied %s call update(s)", updated)
    return updated


async def run_vaanii_reconciler(ingest: IngestFn) -> None:
    interval = settings.vaanii_reconcile_interval_seconds
    await asyncio.sleep(min(60, interval))
    while True:
        try:
            db = db_instance.db
            if db is not None and settings.vaanii_enabled:
                await reconcile_vaanii_calls(db, ingest)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Vaanii reconcile cycle failed")
        await asyncio.sleep(interval)
