"""Expo agents shown in dashboard / AI Calling filters, and how each maps onto call_history.agent_id."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..core.config import settings

CHENNAI_EXPO_AGENT_ID = "hindu-chennai-expo"
CHENNAI_EXPO_AGENT_NAME = "Hindu Chennai Expo Agent"
BANGALORE_EXPO_AGENT_NAME = "Hindu Bangalore Expo Agent"

# Bolna agents that ran the Chennai expo calls; that history must stay grouped under Chennai
# even though Bolna is no longer the active engine.
CHENNAI_EXPO_CALL_AGENT_IDS = (
    "2459701f-ef45-458e-9301-ef1e44d3f36a",  # Hindu- Pre Event
    "663b03aa-0f2a-475e-8db5-e5faeccc3e84",  # Hindu On Day Version 3.0
)

EXCLUDE_TEST_CALLS: Dict[str, Any] = {"is_test_call": {"$ne": True}}


def bangalore_expo_agent_id() -> str:
    return (settings.VAANII_CAMPAIGN_ID or "").strip()


def list_expo_filter_agents() -> List[Dict[str, str]]:
    agents = [{"id": CHENNAI_EXPO_AGENT_ID, "name": CHENNAI_EXPO_AGENT_NAME, "status": "processed"}]
    bangalore_id = bangalore_expo_agent_id()
    if bangalore_id:
        agents.append({"id": bangalore_id, "name": BANGALORE_EXPO_AGENT_NAME, "status": "processed"})
    return agents


def call_agent_clause(agent_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """call_history match for one filter-agent id; None means all agents."""
    aid = (agent_id or "").strip()
    if not aid or aid == "all":
        return None
    if aid == CHENNAI_EXPO_AGENT_ID:
        return {"agent_id": {"$in": list(CHENNAI_EXPO_CALL_AGENT_IDS)}}
    return {"agent_id": aid}
