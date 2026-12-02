"""Agents shown in dashboard pickers for whichever calling engine is active."""

from __future__ import annotations

from typing import Dict, List

from ..core.config import settings
from ..utils.vaanii_calls import CALL_ENGINE_PROVIDER
from .bolna_agents import list_bolna_agents


async def list_calling_agents() -> List[Dict[str, str]]:
    if settings.vaanii_enabled:
        # A Vaanii campaign is the agent: one campaign id per deployment.
        return [
            {
                "id": settings.VAANII_CAMPAIGN_ID,
                "name": settings.VAANII_AGENT_NAME,
                "status": "processed",
                "provider": CALL_ENGINE_PROVIDER,
            }
        ]
    return await list_bolna_agents()
