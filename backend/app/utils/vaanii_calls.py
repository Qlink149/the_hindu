"""Map Vaanii AI Call Objects onto the internal calling-webhook schema."""
from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from ..core.config import settings
from .bolna_disposition import disposition_from_summary, extract_bolna_disposition
from .campaign_stats import is_terminal_status

# Stored on call_history / campaigns and returned to the client, so it must never name the vendor.
CALL_ENGINE_PROVIDER = "clara"
RECORDING_ROUTE = "/api/webhooks/call-recording"

# "2026-12-02T09:47:32.771+00:00:- assistant: [cache_hit] Hello"
_TRANSCRIPT_LINE = re.compile(r"^\s*(?:\d{4}-\d{2}-\d{2}T[\d:.+\-Z]+:-\s*)?([A-Za-z_]+)\s*:\s*(.*)$")
_TRANSCRIPT_TAGS = re.compile(r"\[[a-z_]+\]\s*")
_CUSTOMER_ROLES = frozenset({"user", "customer", "human", "lead"})
_AGENT_ROLES = frozenset({"assistant", "agent", "bot", "ai"})
_VENDOR_NAME = re.compile(r"vaanii(?:\s*ai)?", re.IGNORECASE)


def scrub_vendor_name(text: str, replacement: str = "calling engine") -> str:
    """For any vendor text that may be stored or shown to the client (errors, transcripts)."""
    return _VENDOR_NAME.sub(replacement, str(text or ""))

_CALL_WRAPPER_KEYS = ("call", "data", "payload", "result", "call_data")
_CALL_ID_KEYS = ("call_id", "callId", "id")
_EXTRACTION_KEYS = ("extractions", "extraction", "extracted_data", "extractedData", "custom_extractions")

_ANSWERED_OUTCOMES = frozenset({"answered", "completed", "connected", "human"})
_NO_ANSWER_OUTCOMES = frozenset({"no-answer", "noanswer", "not-answered", "unanswered", "voicemail", "missed"})
_FAILED_OUTCOMES = frozenset({"failed", "error", "rejected", "invalid", "cancelled", "canceled"})
_FINISHED_STATUSES = frozenset({"completed", "complete", "ended", "finished", "done", "processed"})
_LIVE_STATUSES = frozenset({"in-progress", "inprogress", "ongoing", "active", "connected", "answered"})
_QUEUED_STATUSES = frozenset({"ready", "pending", "queued", "scheduled", "created", "new"})
_FINISHED_EVENTS = frozenset({"call.completed", "call.ended", "call.analysed", "call.analyzed"})
_FAILED_EVENTS = frozenset({"call.failed"})
# Campaign calls are capped at 10 minutes, so a call this old cannot still be live.
STALE_LIVE_CALL_AGE = timedelta(minutes=20)

_ATTENDING_VALUES = frozenset({"attending", "will attend", "yes", "confirmed", "true"})
_NOT_ATTENDING_VALUES = frozenset(
    {"not attending", "will not attend", "no", "declined", "false", "not interested", "dnd", "do not call"}
)
_NOT_INTERESTED_LEVELS = frozenset({"not interested", "not-interested", "not_interested", "none"})


def _norm(value: Any) -> str:
    return str(value or "").strip().lower().replace("_", "-")


def _first_str(*values: Any) -> str:
    for value in values:
        if isinstance(value, (str, int)) and str(value).strip():
            return str(value).strip()
    return ""


def unwrap_vaanii_call(payload: Any) -> Dict[str, Any]:
    """Webhook bodies may wrap the call object; return the innermost dict that has a call id."""
    if not isinstance(payload, dict):
        return {}
    for key in _CALL_WRAPPER_KEYS:
        inner = payload.get(key)
        if isinstance(inner, dict) and any(inner.get(k) for k in _CALL_ID_KEYS):
            return inner
    return payload


def vaanii_call_id(payload: Any) -> str:
    call = unwrap_vaanii_call(payload)
    return _first_str(call.get("call_id"), call.get("callId"), call.get("id"))


def vaanii_status_raw(call: Dict[str, Any]) -> str:
    """Translate Vaanii status/outcome into the shared raw status vocabulary."""
    outcome = _norm(call.get("outcome"))
    status = _norm(call.get("status"))
    if outcome in _ANSWERED_OUTCOMES:
        return "completed"
    if outcome in _NO_ANSWER_OUTCOMES:
        return "no-answer"
    if outcome == "busy":
        return "busy"
    if outcome in _FAILED_OUTCOMES:
        return "failed"
    if status in _FINISHED_STATUSES:
        answered = _safe_int(call.get("duration_seconds")) > 0 or bool(vaanii_transcript(call))
        return "completed" if answered else "no-answer"
    if status in ("failed", "error"):
        return "failed"
    if status in ("cancelled", "canceled", "stopped"):
        return "canceled"
    if status == "busy":
        return "busy"
    if status in ("no-answer", "noanswer"):
        return "no-answer"
    if status in _LIVE_STATUSES:
        return "in-progress"
    if status == "ringing":
        return "ringing"
    if status in ("initiated", "dialing", "calling"):
        return "initiated"
    return "queued"


def finalize_vaanii_status(
    call: Dict[str, Any],
    *,
    event: str = "",
    created_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """The engine's call record can stay "in_progress"/"pending" after the call has ended,
    so a finished webhook event, or a call older than any allowed call length, wins."""
    if is_terminal_status(vaanii_status_raw(call)):
        return call
    event = str(event or "").strip().lower()
    if event in _FAILED_EVENTS:
        return {**call, "status": "failed"}
    stale = created_at is not None and datetime.utcnow() - created_at > STALE_LIVE_CALL_AGE
    if event in _FINISHED_EVENTS or stale:
        return {**call, "status": "completed"}
    return call


def _safe_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def vaanii_transcript(call: Dict[str, Any]) -> str:
    raw = call.get("transcript")
    if isinstance(raw, str):
        return clean_engine_transcript(raw)
    if isinstance(raw, list):
        lines: List[str] = []
        for turn in raw:
            if not isinstance(turn, dict):
                if str(turn or "").strip():
                    lines.append(str(turn).strip())
                continue
            role = _norm(turn.get("role") or turn.get("speaker"))
            text = _first_str(turn.get("text"), turn.get("content"), turn.get("message"))
            if not text:
                continue
            label = "Customer" if role in _CUSTOMER_ROLES else "Agent"
            lines.append(f"{label}: {_TRANSCRIPT_TAGS.sub('', text).strip()}")
        return scrub_vendor_name("\n".join(lines), "Clara AI")
    return ""


def clean_engine_transcript(text: str) -> str:
    """Drop per-turn timestamps and engine debug tags; label turns Agent / Customer."""
    lines: List[str] = []
    for line in str(text or "").splitlines():
        if not line.strip():
            continue
        m = _TRANSCRIPT_LINE.match(line)
        role = (m.group(1).lower() if m else "")
        if m and (role in _CUSTOMER_ROLES or role in _AGENT_ROLES):
            label = "Customer" if role in _CUSTOMER_ROLES else "Agent"
            body = _TRANSCRIPT_TAGS.sub("", m.group(2)).strip()
            if body:
                lines.append(f"{label}: {body}")
        else:
            lines.append(_TRANSCRIPT_TAGS.sub("", line).strip())
    return scrub_vendor_name("\n".join(lines), "Clara AI")


def vaanii_extracted_data(call: Dict[str, Any]) -> Dict[str, Any]:
    extracted: Dict[str, Any] = {}
    insights = call.get("ai_insights")
    if isinstance(insights, dict):
        extracted.update(insights)
    for key in _EXTRACTION_KEYS:
        value = call.get(key)
        if isinstance(value, dict):
            extracted.update(value)
    summary = _first_str(call.get("summary"))
    if summary and not extracted.get("summary"):
        extracted["summary"] = summary
    return _scrub_strings(extracted)


def _scrub_strings(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_vendor_name(value, "Clara AI")
    if isinstance(value, dict):
        return {k: _scrub_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_strings(v) for v in value]
    return value


def _attendance_from_value(value: Any) -> str:
    if isinstance(value, bool):
        return "Attending" if value else "Not Attending"
    text = _norm(value).replace("-", " ")
    if text in _ATTENDING_VALUES:
        return "Attending"
    if text in _NOT_ATTENDING_VALUES:
        return "Not Attending"
    return ""


def engine_attendance_status(call: Dict[str, Any]) -> str:
    """Raw attendance status from the engine's post-call analysis (e.g. "CONFIRMED", "NO-RESPONSE").

    It is nested under custom_extraction_fields, so top-level key scans never see it."""
    insights = call.get("ai_insights")
    if not isinstance(insights, dict):
        return ""
    for section in (insights.get("custom_extraction_fields"), insights.get("ai_extraction_fields"), insights):
        if not isinstance(section, dict):
            continue
        for key, value in section.items():
            if "attend" in str(key).lower() and isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def disposition_from_attendance_status(status: str) -> str:
    text = _norm(status).replace("-", " ")
    if text in _ATTENDING_VALUES:
        return "Attending"
    if text in _NOT_ATTENDING_VALUES:
        return "Not Attending"
    return ""


def extract_vaanii_disposition(call: Dict[str, Any]) -> str:
    # The engine's own attendance verdict is authoritative; "NO-RESPONSE", "BUSY",
    # "MAYBE" etc. deliberately map to no disposition instead of a summary guess.
    if not _safe_int(call.get("duration_seconds") or call.get("duration")) and not vaanii_transcript(call):
        return ""
    attendance = engine_attendance_status(call)
    if attendance:
        return disposition_from_attendance_status(attendance)
    extracted = vaanii_extracted_data(call)
    direct = extract_bolna_disposition(extracted)
    if direct:
        return direct
    for key, value in extracted.items():
        k = str(key).lower()
        if "attend" in k or "disposition" in k:
            found = _attendance_from_value(value)
            if found:
                return found
    if _norm(extracted.get("interest_level")).replace("-", " ") in _NOT_INTERESTED_LEVELS:
        return "Not Attending"
    return disposition_from_summary(extracted.get("summary") or call.get("summary"))


def recording_signature(call_id: str) -> str:
    key = (settings.VAANII_WEBHOOK_SECRET or settings.SECRET_KEY or "").encode()
    return hmac.new(key, call_id.encode(), hashlib.sha256).hexdigest()[:32]


def vaanii_recording_url(call: Dict[str, Any]) -> str:
    """
    Browser-playable recording URL.

    Vaanii stores GCS object names and signs them per request behind an API-key
    endpoint, so we expose a signed proxy on this API when a public host is known.
    """
    call_id = vaanii_call_id(call)
    audio = _first_str(call.get("audio_url"), call.get("recording_url"))
    if not call_id or not audio:
        return ""
    public = (settings.PUBLIC_API_URL or "").strip().rstrip("/")
    if public:
        return f"{public}{RECORDING_ROUTE}/{call_id}?sig={recording_signature(call_id)}"
    return audio if audio.startswith(("http://", "https://")) else ""


def normalize_vaanii_call(call: Dict[str, Any]) -> Dict[str, Any]:
    call = unwrap_vaanii_call(call)
    call_id = vaanii_call_id(call)
    campaign_id = _first_str(call.get("campaign_id"), settings.VAANII_CAMPAIGN_ID)
    phone = _first_str(call.get("lead_number"), call.get("phone_e164"), call.get("to_number"))
    custom = call.get("custom_fields") if isinstance(call.get("custom_fields"), dict) else {}
    recipient_data: Dict[str, Any] = {"customer_name": _first_str(call.get("lead_name"), call.get("first_name"))}
    crm_lead_id = _first_str(custom.get("crm_lead_id"))
    if crm_lead_id:
        recipient_data["lead_id"] = crm_lead_id
    for key in ("upload_batch_id", "upload_batch_name"):
        if _first_str(custom.get(key)):
            recipient_data[key] = _first_str(custom.get(key))
    return {
        "callSid": call_id,
        "leadId": _first_str(call.get("lead_id")),
        "campaignId": campaign_id,
        "agentId": campaign_id,
        "status": vaanii_status_raw(call),
        "transcript": vaanii_transcript(call),
        "disposition": extract_vaanii_disposition(call),
        "extractedData": vaanii_extracted_data(call) or None,
        "telephonyData": {
            "duration": _safe_int(call.get("duration_seconds") or call.get("duration")),
            "recordingUrl": vaanii_recording_url(call),
            "toNumber": phone,
            "fromNumber": _first_str(call.get("from_number")),
            "provider": CALL_ENGINE_PROVIDER,
            "providerCallId": call_id,
        },
        "contextDetails": {
            "recipientPhoneNumber": phone,
            "recipientData": recipient_data,
        },
    }
