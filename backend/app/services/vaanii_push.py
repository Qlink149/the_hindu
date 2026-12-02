"""Push CRM leads to Vaanii AI: ensure a Vaanii lead exists, then dial it."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import httpx

from ..core.config import settings
from ..utils.vaanii_calls import CALL_ENGINE_PROVIDER, scrub_vendor_name
from ..utils.webhook_lead import is_placeholder_customer_name
from .bolna_push import (
    display_name_for_lead,
    e164_phone,
    record_outbound_call_placeholder,
    ten_digit_phone,
)
from .vaanii_client import (
    VaaniiError,
    create_lead,
    find_lead_by_phone,
    make_call,
    update_lead,
)

logger = logging.getLogger(__name__)

FALLBACK_FIRST_NAME = "Customer"
_HONORIFICS = frozenset({"mr", "mrs", "ms", "miss", "dr", "shri", "sri", "smt", "prof", "er", "adv"})
# Strip only punctuation: Indic vowel signs are not \w and must survive.
_EDGE_PUNCTUATION = ".,;:!?()[]{}\"'`-_/\\|*#@&"
# Consecutive non-fatal failures before the batch is treated as an outage and stopped.
_CIRCUIT_BREAKER_FAILURES = 25
_PROGRESS_EVERY = 25

ProgressCallback = Callable[[int, int, int], Awaitable[None]]


@dataclass
class VaaniiDialOutcome:
    ok: bool
    call_id: str = ""
    vaanii_lead_id: str = ""
    error: str = ""
    fatal: bool = False


@dataclass
class VaaniiPushResult:
    pushed: int = 0
    failed: int = 0
    fatal_reason: str = ""
    errors: Dict[str, int] = field(default_factory=dict)


def vaanii_first_name(lead: Dict[str, Any]) -> str:
    """Greeting name for the agent: first real word of the lead's name."""
    candidates = (
        str(lead.get("first_name") or "").strip(),
        display_name_for_lead(lead),
    )
    for raw in candidates:
        if not raw or is_placeholder_customer_name(raw) or raw.lower() == "unknown":
            continue
        for token in raw.split():
            word = token.strip(_EDGE_PUNCTUATION)
            if len(word) >= 2 and word.lower() not in _HONORIFICS and not word.isdigit():
                return word[:50]
    return FALLBACK_FIRST_NAME


def vaanii_custom_fields(lead: Dict[str, Any]) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    full_name = display_name_for_lead(lead)
    if full_name and full_name != "Unknown":
        fields["full_name"] = full_name
    for src, dest in (
        ("id", "crm_lead_id"),
        ("upload_batch_id", "upload_batch_id"),
        ("upload_batch_name", "upload_batch_name"),
        ("project", "project"),
    ):
        value = str(lead.get(src) or "").strip()
        if value:
            fields[dest] = value
    return fields


def _classify_fatal(err: VaaniiError, *, during: str) -> str:
    """Return a user-facing reason when the error will fail every remaining lead too."""
    if err.status_code == 401:
        return "Calling engine rejected the API key (401). Check the calling engine API key."
    if err.status_code == 403:
        return f"Calling engine refused the request (403): {scrub_vendor_name(err.detail) or 'account not allowed to dial'}"
    if err.is_credit_error:
        return "Calling engine account is out of credits (402). Top up and retry failed leads."
    if during == "create" and err.is_campaign_not_found:
        return "Calling engine campaign not found. Check the calling engine campaign ID."
    if err.status_code == 0 and "not configured" in err.detail:
        return "Calling engine is not configured."
    return ""


def _short_error(err: VaaniiError) -> str:
    code = f"HTTP {err.status_code}" if err.status_code else "network"
    return f"{code}: {scrub_vendor_name(err.detail)}"[:300] if err.detail else code


async def _save_lead_sync(
    db,
    lead: Dict[str, Any],
    phone10: str,
    patch: Dict[str, Any],
) -> None:
    if db is None:
        return
    patch = {**patch, "updated_at": datetime.utcnow()}
    lead_id = str(lead.get("id") or "").strip()
    flt = {"id": lead_id} if lead_id else {"mobile_digits": phone10}
    try:
        await db.leads.update_one(flt, {"$set": patch})
    except Exception:
        logger.exception("Failed to save Vaanii sync state | lead=%s", lead_id or phone10)


async def _ensure_vaanii_lead(
    http: httpx.AsyncClient,
    lead: Dict[str, Any],
    *,
    vaanii_campaign_id: str,
    phone10: str,
    phone_e164: str,
    first_name: str,
    schedule_mode: str,
) -> Tuple[str, bool]:
    """Return (vaanii_lead_id, created_now). Raises VaaniiError."""
    stored_id = str(lead.get("engine_lead_id") or "").strip()
    if stored_id and str(lead.get("engine_campaign_id") or "") == vaanii_campaign_id:
        return stored_id, False

    custom_fields = vaanii_custom_fields(lead)
    name = first_name
    for _ in range(2):
        try:
            created = await create_lead(
                campaign_id=vaanii_campaign_id,
                first_name=name,
                phone_e164=phone_e164,
                custom_fields=custom_fields,
                schedule_mode=schedule_mode,
                client=http,
            )
            new_id = str(created.get("id") or "").strip()
            if not new_id:
                raise VaaniiError(0, "lead create returned no id", "/api/v1/leads/create")
            return new_id, True
        except VaaniiError as e:
            if e.is_duplicate_lead:
                existing = await find_lead_by_phone(
                    campaign_id=vaanii_campaign_id, phone10=phone10, client=http
                )
                existing_id = str((existing or {}).get("id") or "").strip()
                if not existing_id:
                    raise
                if str(existing.get("first_name") or "") != name:
                    try:
                        await update_lead(
                            existing_id,
                            {"first_name": name, "custom_fields": custom_fields},
                            client=http,
                        )
                    except VaaniiError as ue:
                        logger.warning("Vaanii lead name refresh failed | id=%s | %s", existing_id, ue)
                return existing_id, False
            if e.is_invalid_first_name and name != FALLBACK_FIRST_NAME:
                name = FALLBACK_FIRST_NAME
                continue
            raise
    raise VaaniiError(0, "could not create Vaanii lead", "/api/v1/leads/create")


async def dial_lead_via_vaanii(
    http: httpx.AsyncClient,
    db,
    lead: Dict[str, Any],
    *,
    campaign_id: Optional[str] = None,
) -> VaaniiDialOutcome:
    """Create/reuse the Vaanii lead and place (or schedule) the call. Persists sync state."""
    vaanii_campaign_id = settings.VAANII_CAMPAIGN_ID
    phone10 = ten_digit_phone(lead)
    phone_e164 = e164_phone(lead)
    if len(phone10) != 10 or not phone_e164:
        return VaaniiDialOutcome(ok=False, error="invalid phone number")

    first_name = vaanii_first_name(lead)
    auto_mode = settings.vaanii_dial_mode == "auto"
    sync_base: Dict[str, Any] = {"engine_campaign_id": vaanii_campaign_id}
    if campaign_id:
        sync_base["campaign_id"] = campaign_id

    async def fail(err: VaaniiError, during: str, vaanii_lead_id: str = "") -> VaaniiDialOutcome:
        fatal_reason = _classify_fatal(err, during=during)
        message = fatal_reason or _short_error(err)
        logger.error(
            "Vaanii %s failed | phone=%s | lead=%s | %s",
            during,
            phone10,
            lead.get("id"),
            err,
        )
        patch = {**sync_base, "futwork_sync_status": "failed", "futwork_sync_error": message}
        if vaanii_lead_id:
            patch["engine_lead_id"] = vaanii_lead_id
            patch["futwork_lead_id"] = vaanii_lead_id
        await _save_lead_sync(db, lead, phone10, patch)
        return VaaniiDialOutcome(
            ok=False,
            vaanii_lead_id=vaanii_lead_id,
            error=message,
            fatal=bool(fatal_reason),
        )

    try:
        vaanii_lead_id, created = await _ensure_vaanii_lead(
            http,
            lead,
            vaanii_campaign_id=vaanii_campaign_id,
            phone10=phone10,
            phone_e164=phone_e164,
            first_name=first_name,
            schedule_mode="now" if auto_mode else "manual",
        )
    except VaaniiError as e:
        return await fail(e, "create")

    lead_patch: Dict[str, Any] = {
        **sync_base,
        "engine_lead_id": vaanii_lead_id,
        "futwork_lead_id": vaanii_lead_id,
        "engine_first_name": first_name,
    }

    if auto_mode and created:
        await _save_lead_sync(
            db,
            lead,
            phone10,
            {**lead_patch, "futwork_sync_status": "pushed", "futwork_sync_error": ""},
        )
        return VaaniiDialOutcome(ok=True, vaanii_lead_id=vaanii_lead_id)

    try:
        call = await make_call(vaanii_lead_id, client=http)
    except VaaniiError as e:
        stale_reference = e.status_code == 404 and not created
        if not stale_reference:
            return await fail(e, "dial", vaanii_lead_id)
        # Lead was deleted on Vaanii since we stored its id: recreate once and redial.
        stale_lead = {**lead, "engine_lead_id": "", "engine_campaign_id": ""}
        try:
            vaanii_lead_id, _ = await _ensure_vaanii_lead(
                http,
                stale_lead,
                vaanii_campaign_id=vaanii_campaign_id,
                phone10=phone10,
                phone_e164=phone_e164,
                first_name=first_name,
                schedule_mode="manual",
            )
            lead_patch["engine_lead_id"] = vaanii_lead_id
            lead_patch["futwork_lead_id"] = vaanii_lead_id
            call = await make_call(vaanii_lead_id, client=http)
        except VaaniiError as e2:
            return await fail(e2, "dial", vaanii_lead_id)

    call_id = str(call.get("call_id") or call.get("id") or "").strip()
    await _save_lead_sync(
        db,
        lead,
        phone10,
        {
            **lead_patch,
            "futwork_sync_status": "pushed",
            "futwork_sync_error": "",
            "engine_last_call_id": call_id,
        },
    )
    if call_id:
        await record_outbound_call_placeholder(
            db,
            lead,
            execution_id=call_id,
            agent_id=vaanii_campaign_id,
            campaign_id=vaanii_campaign_id,
            provider=CALL_ENGINE_PROVIDER,
            from_number="",
        )
    logger.info(
        "Vaanii call queued | call_id=%s | vaanii_lead=%s | phone=%s",
        call_id,
        vaanii_lead_id,
        phone10,
    )
    return VaaniiDialOutcome(ok=True, call_id=call_id, vaanii_lead_id=vaanii_lead_id)


async def push_leads_to_vaanii(
    db,
    leads: List[Dict[str, Any]],
    *,
    campaign_id: Optional[str] = None,
    progress: Optional[ProgressCallback] = None,
) -> VaaniiPushResult:
    """Dial many leads with bounded concurrency. Stops early on account-wide failures."""
    result = VaaniiPushResult()
    if not leads:
        return result

    semaphore = asyncio.Semaphore(settings.vaanii_push_concurrency)
    state = {"done": 0, "consecutive_failures": 0}
    lock = asyncio.Lock()

    async def report() -> None:
        if progress is None:
            return
        try:
            await progress(state["done"], result.pushed, result.failed)
        except Exception:
            logger.exception("Vaanii push progress callback failed")

    async def mark_skipped(lead: Dict[str, Any]) -> None:
        phone10 = ten_digit_phone(lead)
        await _save_lead_sync(
            db,
            lead,
            phone10,
            {"futwork_sync_status": "failed", "futwork_sync_error": result.fatal_reason},
        )

    async def run_one(lead: Dict[str, Any], http: httpx.AsyncClient) -> None:
        async with semaphore:
            if result.fatal_reason:
                outcome = VaaniiDialOutcome(ok=False, error=result.fatal_reason)
                await mark_skipped(lead)
            else:
                try:
                    outcome = await dial_lead_via_vaanii(http, db, lead, campaign_id=campaign_id)
                except Exception as e:
                    logger.exception("Vaanii dial crashed | lead=%s", lead.get("id"))
                    outcome = VaaniiDialOutcome(ok=False, error=f"unexpected error: {scrub_vendor_name(e)}")
        async with lock:
            state["done"] += 1
            if outcome.ok:
                result.pushed += 1
                state["consecutive_failures"] = 0
            else:
                result.failed += 1
                key = outcome.error.split(":")[0] if outcome.error else "unknown"
                result.errors[key] = result.errors.get(key, 0) + 1
                state["consecutive_failures"] += 1
                if outcome.fatal and not result.fatal_reason:
                    result.fatal_reason = outcome.error
                elif (
                    not result.fatal_reason
                    and state["consecutive_failures"] >= _CIRCUIT_BREAKER_FAILURES
                ):
                    result.fatal_reason = (
                        f"Stopped after {_CIRCUIT_BREAKER_FAILURES} consecutive calling engine failures "
                        f"(last: {outcome.error or 'unknown'})"
                    )
            should_report = state["done"] % _PROGRESS_EVERY == 0
        if should_report:
            await report()

    async with httpx.AsyncClient(timeout=30.0) as http:
        await asyncio.gather(*(run_one(lead, http) for lead in leads))
    await report()

    if result.fatal_reason:
        logger.error(
            "Vaanii push aborted early | pushed=%s failed=%s | reason=%s",
            result.pushed,
            result.failed,
            result.fatal_reason,
        )
    logger.info(
        "Vaanii push complete | pushed=%s failed=%s total=%s errors=%s",
        result.pushed,
        result.failed,
        len(leads),
        result.errors,
    )
    return result
