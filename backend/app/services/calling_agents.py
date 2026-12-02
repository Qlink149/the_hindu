"""Agents shown in dashboard pickers for whichever calling engine is active."""

from __future__ import annotations

from typing import Dict, List

from ..core.config import settings
from .bolna_agents import list_bolna_agents


async def list_calling_agents() -> List[Dict[str, str]]:
    if settings.vaanii_enabled:
        # A Vaanii campaign is the agent: one campaign id per deployment.
        return [
            {
                "id": settings.VAANII_CAMPAIGN_ID,
                "name": settings.VAANII_AGENT_NAME,
                "status": "processed",
                "provider": "vaanii",
            }
        ]
    return await list_bolna_agents()
