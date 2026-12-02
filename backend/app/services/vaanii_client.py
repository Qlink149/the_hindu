"""Thin async client for the Vaanii AI REST API (https://www.vaanii.ai/docs)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from ..core.config import settings

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_MAX_ATTEMPTS = 3
_DEFAULT_TIMEOUT = 30.0


class VaaniiError(Exception):
    """Non-2xx response (or transport failure, status_code=0) from Vaanii."""

    def __init__(self, status_code: int, detail: str, path: str = ""):
        self.status_code = int(status_code or 0)
        self.detail = str(detail or "").strip()
        self.path = path
        # Exception text can end up in stored lead / upload errors the client sees.
        super().__init__(f"Calling engine {path} -> {self.status_code}: {self.detail}")

    @property
    def _detail_lower(self) -> str:
        return self.detail.lower()

    @property
    def is_duplicate_lead(self) -> bool:
        return self.status_code in (400, 409) and "already exists" in self._detail_lower

    @property
    def is_campaign_not_found(self) -> bool:
        return "campaign" in self._detail_lower and "not found" in self._detail_lower

    @property
    def is_invalid_phone(self) -> bool:
        return self.status_code in (400, 422) and "phone" in self._detail_lower

    @property
    def is_invalid_first_name(self) -> bool:
        return self.status_code in (400, 422) and "first_name" in self._detail_lower.replace(" ", "_")

    @property
    def is_auth_error(self) -> bool:
        return self.status_code in (401, 403)

    @property
    def is_credit_error(self) -> bool:
        return self.status_code == 402


def _base_url() -> str:
    return (settings.VAANII_BASE_URL or "").rstrip("/")


def _headers() -> Dict[str, str]:
    return {
        "X-API-Key": settings.VAANII_API_KEY,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:
        return (response.text or "")[:500]
    if isinstance(body, dict):
        detail = body.get("detail") or body.get("message") or body.get("error")
        if isinstance(detail, list):
            parts = []
            for item in detail:
                if isinstance(item, dict):
                    loc = ".".join(str(p) for p in item.get("loc", []) if p != "body")
                    parts.append(f"{loc}: {item.get('msg', '')}".strip(": "))
                else:
                    parts.append(str(item))
            return "; ".join(parts)[:500]
        if detail:
            return str(detail)[:500]
    return (response.text or "")[:500]


def _retry_after_seconds(response: httpx.Response, attempt: int) -> float:
    raw = response.headers.get("Retry-After", "")
    try:
        return min(max(float(raw), 0.5), 30.0)
    except ValueError:
        return min(2.0 ** attempt, 10.0)


async def vaanii_request(
    method: str,
    path: str,
    *,
    json_body: Optional[Dict[str, Any]] = None,
    params: Optional[Dict[str, Any]] = None,
    client: Optional[httpx.AsyncClient] = None,
    retry_on_timeout: bool = True,
) -> Any:
    """
    Call Vaanii and return parsed JSON. Raises VaaniiError on failure.

    retry_on_timeout=False is for non-idempotent calls (POST /calls/make): a read
    timeout means Vaanii may already be dialing, so retrying could double-dial.
    """
    if not settings.VAANII_API_KEY:
        raise VaaniiError(0, "calling engine API key is not configured", path)
    url = f"{_base_url()}{path}"
    clean_params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT)
    try:
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                response = await http.request(
                    method,
                    url,
                    json=json_body,
                    params=clean_params or None,
                    headers=_headers(),
                )
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
                if attempt < _MAX_ATTEMPTS:
                    await asyncio.sleep(min(2.0 ** attempt, 10.0))
                    continue
                raise VaaniiError(0, f"connection failed: {e}", path) from e
            except httpx.TimeoutException as e:
                if retry_on_timeout and attempt < _MAX_ATTEMPTS:
                    await asyncio.sleep(min(2.0 ** attempt, 10.0))
                    continue
                raise VaaniiError(0, f"timeout: {e}", path) from e
            except httpx.HTTPError as e:
                raise VaaniiError(0, f"transport error: {e}", path) from e

            if response.status_code in _RETRYABLE_STATUS and attempt < _MAX_ATTEMPTS:
                logger.warning(
                    "Vaanii %s %s -> %s, retrying (attempt %s)",
                    method,
                    path,
                    response.status_code,
                    attempt,
                )
                await asyncio.sleep(_retry_after_seconds(response, attempt))
                continue
            if response.status_code >= 400:
                raise VaaniiError(response.status_code, _error_detail(response), path)
            if not response.content:
                return {}
            try:
                return response.json()
            except ValueError:
                return {}
        raise VaaniiError(0, "exhausted retries", path)
    finally:
        if owns_client:
            await http.aclose()


async def create_lead(
    *,
    campaign_id: str,
    first_name: str,
    phone_e164: str,
    custom_fields: Optional[Dict[str, Any]] = None,
    schedule_mode: str = "manual",
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    body = {
        "campaign_id": campaign_id,
        "first_name": first_name,
        "phone_e164": phone_e164,
        "country_code": "IN",
        "custom_fields": custom_fields or {},
        "schedule_mode": schedule_mode,
    }
    data = await vaanii_request("POST", "/api/v1/leads/create", json_body=body, client=client)
    return data if isinstance(data, dict) else {}


async def get_lead(lead_id: str, *, client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    data = await vaanii_request("GET", f"/api/v1/leads/{lead_id}", client=client)
    return data if isinstance(data, dict) else {}


async def update_lead(
    lead_id: str,
    patch: Dict[str, Any],
    *,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    data = await vaanii_request("PUT", f"/api/v1/leads/{lead_id}", json_body=patch, client=client)
    return data if isinstance(data, dict) else {}


async def list_leads(
    *,
    campaign_id: str,
    search: str = "",
    page: int = 1,
    per_page: int = 100,
    client: Optional[httpx.AsyncClient] = None,
) -> List[Dict[str, Any]]:
    data = await vaanii_request(
        "GET",
        "/api/v1/leads/list",
        params={
            "campaign_id": campaign_id,
            "search": search,
            "page": page,
            "per_page": max(1, min(per_page, 100)),
        },
        client=client,
    )
    leads = (data or {}).get("leads") if isinstance(data, dict) else None
    return [l for l in (leads or []) if isinstance(l, dict)]


def _digits(value: Any) -> str:
    return "".join(c for c in str(value or "") if c.isdigit())


async def find_lead_by_phone(
    *,
    campaign_id: str,
    phone10: str,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[Dict[str, Any]]:
    """Locate an existing Vaanii lead in this campaign by its last 10 digits."""
    if len(phone10) != 10:
        return None
    for term in (phone10, f"+91{phone10}"):
        leads = await list_leads(campaign_id=campaign_id, search=term, client=client)
        for lead in leads:
            if str(lead.get("campaign_id") or campaign_id) != campaign_id:
                continue
            if _digits(lead.get("phone_e164"))[-10:] == phone10:
                return lead
    return None


async def make_call(lead_id: str, *, client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    data = await vaanii_request(
        "POST",
        "/api/v1/calls/make",
        json_body={"lead_id": lead_id},
        client=client,
        retry_on_timeout=False,
    )
    return data if isinstance(data, dict) else {}


async def get_call(call_id: str, *, client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    data = await vaanii_request("GET", f"/api/v1/calls/{call_id}", client=client)
    return data if isinstance(data, dict) else {}


async def fetch_call_audio(call_id: str, *, download: bool = False) -> httpx.Response:
    """Raw response from Vaanii's audio endpoint (usually a 307 to a signed GCS URL)."""
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=False) as http:
        return await http.get(
            f"{_base_url()}/api/v1/calls/{call_id}/audio",
            params={"download": "true"} if download else None,
            headers={"X-API-Key": settings.VAANII_API_KEY},
        )


async def list_call_history(
    *,
    campaign_id: str,
    page: int = 1,
    per_page: int = 100,
    client: Optional[httpx.AsyncClient] = None,
) -> List[Dict[str, Any]]:
    data = await vaanii_request(
        "GET",
        "/api/v1/calls/history",
        params={"campaign_id": campaign_id, "page": page, "per_page": max(1, min(per_page, 100))},
        client=client,
    )
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = next(
            (data[k] for k in ("calls", "items", "data", "results") if isinstance(data.get(k), list)),
            [],
        )
    else:
        rows = []
    return [r for r in rows if isinstance(r, dict)]


async def get_campaign(campaign_id: str, *, client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    data = await vaanii_request("GET", f"/api/v1/campaigns/{campaign_id}", client=client)
    return data if isinstance(data, dict) else {}


async def set_campaign_webhook(
    campaign_id: str,
    webhook_url: str,
    *,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    # The live API accepts the URL as a query param; the docs show a JSON body. Send both.
    data = await vaanii_request(
        "PATCH",
        f"/api/v1/campaigns/{campaign_id}/webhook",
        params={"webhook_url": webhook_url},
        json_body={"webhook_url": webhook_url},
        client=client,
    )
    return data if isinstance(data, dict) else {}


def vaanii_webhook_url() -> str:
    """Webhook URL to register on the Vaanii campaign, or "" when no public host is known."""
    base = (settings.VAANII_WEBHOOK_URL or "").strip()
    if not base:
        public = (settings.PUBLIC_API_URL or "").strip().rstrip("/")
        if not public:
            return ""
        base = f"{public}/api/webhooks/vaanii"
    secret = (settings.VAANII_WEBHOOK_SECRET or "").strip()
    if secret and "token=" not in base:
        sep = "&" if "?" in base else "?"
        base = f"{base}{sep}{urlencode({'token': secret})}"
    return base


def mask_webhook_url(url: str) -> str:
    if "token=" not in url:
        return url
    head, _, _ = url.partition("token=")
    return f"{head}token=***"


async def register_campaign_webhook() -> bool:
    """Point the Vaanii campaign's post-call webhook at this API. Safe to call on every boot."""
    if not settings.vaanii_enabled or not settings.vaanii_auto_register_webhook:
        return False
    url = vaanii_webhook_url()
    if not url:
        logger.warning(
            "Vaanii webhook not registered: set PUBLIC_API_URL (or VAANII_WEBHOOK_URL) "
            "so Vaanii can reach /api/webhooks/vaanii"
        )
        return False
    if len(url) > 512:
        logger.error("Vaanii webhook URL exceeds 512 chars; not registering")
        return False
    try:
        current = await get_campaign(settings.VAANII_CAMPAIGN_ID)
        if str(current.get("webhook_url") or "").strip() == url:
            logger.info("Vaanii webhook already set | url=%s", mask_webhook_url(url))
            return True
    except VaaniiError as e:
        logger.warning("Vaanii campaign lookup failed before webhook registration: %s", e)
    try:
        await set_campaign_webhook(settings.VAANII_CAMPAIGN_ID, url)
        logger.info("Vaanii webhook registered | url=%s", mask_webhook_url(url))
        return True
    except VaaniiError as e:
        logger.error("Vaanii webhook registration failed: %s", e)
        return False
