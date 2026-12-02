"""Calling agents available for outbound dials."""

from typing import Any, Dict, List

from fastapi import APIRouter

from ...core.config import settings
from ...services.calling_agents import list_calling_agents
from ...utils.expo_agents import list_expo_filter_agents

router = APIRouter()


@router.get("", response_model=List[Dict[str, Any]])
@router.get("/", response_model=List[Dict[str, Any]], include_in_schema=False)
async def list_agents():
    """Agents for the dashboard / campaign / calling pickers (Vaanii campaign or Bolna agent)."""
    if not settings.calling_engine_ready:
        return []
    return await list_calling_agents()


@router.get("/filters", response_model=List[Dict[str, Any]])
async def list_filter_agents():
    """Per-expo agents for Dashboard / AI Calling filters (includes past, non-dialable expos)."""
    return list_expo_filter_agents()
