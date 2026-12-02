"""Futwork call_history disposition aggregation for dashboard + AI Calling alignment."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from .bolna_disposition import bolna_confidence_paths, bolna_leaf_paths
from .expo_agents import EXCLUDE_TEST_CALLS, call_agent_clause

_IST = ZoneInfo("Asia/Kolkata")

# Case-insensitive merge for known Futwork label variants.
_DISPOSITION_CANONICAL: Dict[str, str] = {
    "incomplete conversation": "Incomplete Conversation",
    "no answer": "No Answer",
    "na": "No Answer",
    "not interested": "Not Interested",
    "partially interested": "Partially Interested",
    "interested": "Interested",
    "attending": "Attending",
    "not attending": "Not Attending",
    "not-attending": "Not Attending",
    "dropped": "Dropped",
    "busy": "Busy",
    "wrong number": "Wrong Number",
    "already bought": "Already Bought",
}

# IDAC / Futwork disposition set (order matches Futwork Disposition Analysis).
IDAC_DISPOSITION_ORDER: List[str] = [
    "Dropped",
    "Attending",
    "Busy",
    "No Answer",
    "Not Attending",
    "Wrong Number",
]

DISPOSITION_ALIASES: Dict[str, List[str]] = {
    "Dropped": ["Dropped", "dropped"],
    "Attending": ["Attending", "attending"],
    "Busy": ["Busy", "busy"],
    "No Answer": ["No Answer", "NA", "Na", "na", "no answer"],
    "Not Attending": ["Not Attending", "not attending", "not-attending", "Not attending"],
    "Wrong Number": ["Wrong Number", "wrong number", "Wrong number"],
}

# IDAC dashboard KPI disposition labels
DISPOSITION_ATTENDING = "Attending"
DISPOSITION_NOT_ATTENDING = "Not Attending"
DISPOSITION_DROPPED = "Dropped"
DISPOSITION_BUSY = "Busy"
DISPOSITION_NA = "No Answer"
DISPOSITION_WRONG_NUMBER = "Wrong Number"

NO_DISPOSITION_LABEL = "No Disposition"


def _normalize_disposition_label(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s or s.lower() == "nan":
        return NO_DISPOSITION_LABEL
    key = s.lower()
    return _DISPOSITION_CANONICAL.get(key, s)


def _ist_date_to_utc_bounds(start_date: str, end_date: Optional[str] = None) -> Optional[Dict[str, Any]]:
    try:
        day_start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=_IST)
        if end_date:
            day_end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=_IST) + timedelta(days=1)
        else:
            day_end = day_start + timedelta(days=1)
        return {
            "$gte": day_start.astimezone(timezone.utc).replace(tzinfo=None),
            "$lt": day_end.astimezone(timezone.utc).replace(tzinfo=None),
        }
    except ValueError:
        return None


def call_history_date_clause(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Build created_at filter for call_history (YYYY-MM-DD interpreted as IST days)."""
    if not start_date and not end_date:
        return None

    if start_date and not end_date:
        bounds = _ist_date_to_utc_bounds(start_date)
        return {"created_at": bounds} if bounds else None

    date_filter: Dict[str, Any] = {}
    if start_date:
        try:
            day_start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=_IST)
            date_filter["$gte"] = day_start.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            pass
    if end_date:
        try:
            day_end = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=_IST) + timedelta(days=1)
            date_filter["$lt"] = day_end.astimezone(timezone.utc).replace(tzinfo=None)
        except ValueError:
            pass
    if date_filter:
        return {"created_at": date_filter}
    return None


def build_call_history_match_query(
    *,
    project: Optional[str] = None,
    days: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    lead_ids: Optional[List[str]] = None,
    mobile_digits_list: Optional[List[str]] = None,
    agent_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Mongo match for call_history aligned with dashboard filter params.

    Note: `days` uses UTC cutoff on call created_at (mirrors lead build_base_query).
    Custom dates use IST calendar-day bounds (mirrors AI Calling call-history APIs).
    """
    parts: List[Dict[str, Any]] = [dict(EXCLUDE_TEST_CALLS)]

    if days:
        cutoff = datetime.utcnow() - timedelta(days=days)
        parts.append({"created_at": {"$gte": cutoff}})
    else:
        date_clause = call_history_date_clause(start_date, end_date)
        if date_clause:
            parts.append(date_clause)

    agent_clause = call_agent_clause(agent_id)
    if agent_clause:
        parts.append(agent_clause)

    if lead_ids or mobile_digits_list:
        ors: List[Dict[str, Any]] = []
        if lead_ids:
            ors.append({"lead_id": {"$in": lead_ids}})
        if mobile_digits_list:
            ors.append({"mobile_digits": {"$in": mobile_digits_list}})
        if ors:
            parts.append({"$or": ors} if len(ors) > 1 else ors[0])
    elif project and project != "all":
        # Caller must pass resolved lead_ids / mobile_digits when project is set.
        parts.append({"_id": {"$exists": False}})

    if not parts:
        return {}
    if len(parts) == 1:
        return parts[0]
    return {"$and": parts}


async def resolve_project_call_correlation(
    db,
    project: str,
) -> tuple[List[str], List[str]]:
    """Return (lead_ids, mobile_digits) for leads in the given project."""
    if not project or project == "all":
        return [], []

    lead_ids: List[str] = []
    mobile_digits: List[str] = []
    cursor = db.leads.find(
        {"project": project},
        {"_id": 0, "id": 1, "mobile_digits": 1},
    )
    async for doc in cursor:
        lid = str(doc.get("id") or "").strip()
        if lid:
            lead_ids.append(lid)
        md = str(doc.get("mobile_digits") or "").strip()
        if md:
            mobile_digits.append(md)
    return lead_ids, mobile_digits


def merge_disposition_counts(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    """Normalize raw aggregation rows into {label: count}."""
    out: Dict[str, int] = {}
    for row in rows:
        label = _normalize_disposition_label(row.get("_id"))
        out[label] = out.get(label, 0) + int(row.get("count", 0) or 0)
    return out


async def aggregate_futwork_disposition_stats(
    db,
    *,
    project: Optional[str] = None,
    days: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    agent_id: Optional[str] = None,
) -> Dict[str, int]:
    """Group call_history by Futwork disposition (call-level, AI Calling source of truth)."""
    lead_ids: List[str] = []
    mobile_digits_list: List[str] = []
    if project and project != "all":
        lead_ids, mobile_digits_list = await resolve_project_call_correlation(db, project)
        if not lead_ids and not mobile_digits_list:
            return {}

    match_query = build_call_history_match_query(
        project=project,
        days=days,
        start_date=start_date,
        end_date=end_date,
        lead_ids=lead_ids or None,
        mobile_digits_list=mobile_digits_list or None,
        agent_id=agent_id,
    )

    pipeline: List[Dict[str, Any]] = []
    if match_query:
        pipeline.append({"$match": match_query})
    pipeline.extend(
        [
            {"$addFields": {"_disp": _coalesced_disposition_expr()}},
            {"$group": {"_id": "$_disp", "count": {"$sum": 1}}},
        ]
    )

    rows = await db.call_history.aggregate(pipeline).to_list(length=100)
    merged = merge_disposition_counts(rows)
    # Return IDAC dispositions in stable Futwork order (others appended after).
    ordered: Dict[str, int] = {}
    for label in IDAC_DISPOSITION_ORDER:
        if label in merged:
            ordered[label] = merged.pop(label)
    for label, count in sorted(merged.items(), key=lambda x: (-x[1], x[0])):
        ordered[label] = count
    return ordered


def _if_null_chain(paths: List[str], default: Any = 0) -> Dict[str, Any]:
    expr: Any = default
    for path in reversed(paths):
        expr = {"$ifNull": [f"${path}", expr]}
    return expr


def attendance_match_quality_expr() -> Dict[str, Any]:
    """1 = 40s+ transcript-confirmed call, 0 = weaker attending/not-attending label."""
    return {
        "$cond": [
            {"$eq": [{"$ifNull": ["$listen_quality", ""]}, "strong"]},
            1,
            0,
        ]
    }


def _coalesced_disposition_expr() -> Dict[str, Any]:
    """Prefer stored disposition, then Bolna attendance leaves by confidence.

    Covers Pre Event (both leaves under Attending) and On Day 3.0
    (Not Attending under its own category).
    """
    return {
        "$let": {
            "vars": {
                "direct": {"$ifNull": ["$disposition", ""]},
                "attConf": _if_null_chain(list(bolna_confidence_paths("Attending"))),
                "nattConf": _if_null_chain(list(bolna_confidence_paths("Not Attending"))),
            },
            "in": {
                "$switch": {
                    "branches": [
                        {
                            "case": {
                                "$and": [
                                    {"$ne": ["$$direct", ""]},
                                    {"$ne": ["$$direct", None]},
                                ]
                            },
                            "then": "$$direct",
                        },
                        {
                            "case": {
                                "$or": [
                                    {"$gte": ["$$attConf", 0.5]},
                                    {"$gte": ["$$nattConf", 0.5]},
                                ]
                            },
                            "then": {
                                "$cond": [
                                    {"$gte": ["$$attConf", "$$nattConf"]},
                                    "Attending",
                                    "Not Attending",
                                ]
                            },
                        },
                    ],
                    "default": "$$direct",
                }
            },
        }
    }


def canonical_disposition_label(label: str) -> str:
    """Map Futwork/UI disposition text to canonical IDAC label."""
    raw = str(label or "").strip()
    if not raw:
        return raw
    key = raw.lower()
    if key in _DISPOSITION_CANONICAL:
        return _DISPOSITION_CANONICAL[key]
    for canonical, aliases in DISPOSITION_ALIASES.items():
        if key == canonical.lower():
            return canonical
        for alias in aliases:
            if key == alias.lower():
                return canonical
    return raw


# Nested Bolna extraction paths for Hindu Pre Event and On Day 3.0.
_BOLNA_NESTED_DISPOSITION_PATHS: Dict[str, List[str]] = {
    "Attending": list(bolna_leaf_paths("Attending")),
    "Not Attending": list(bolna_leaf_paths("Not Attending")),
}


def futwork_disposition_exact(value: str) -> Dict[str, Any]:
    """Match Futwork/Bolna disposition on call_history (includes label aliases)."""
    canonical = canonical_disposition_label(value)
    aliases = DISPOSITION_ALIASES.get(canonical, [canonical])
    unique_aliases = list(dict.fromkeys(aliases))
    clauses: List[Dict[str, Any]] = [
        {"disposition": {"$in": unique_aliases}},
        {"extracted_data.disposition": {"$in": unique_aliases}},
    ]
    for path in _BOLNA_NESTED_DISPOSITION_PATHS.get(canonical, []):
        parent = path.rsplit(".", 1)[0]
        clauses.append(
            {
                "$and": [
                    {path: {"$in": unique_aliases}},
                    {f"{parent}.confidence": {"$gte": 0.5}},
                ]
            }
        )
    return {"$or": clauses}


async def count_by_disposition(db, base_query: Dict[str, Any], disposition: str) -> int:
    """Count call_history documents matching base_query and exact disposition."""
    if not base_query:
        q = futwork_disposition_exact(disposition)
    else:
        q = {"$and": [base_query, futwork_disposition_exact(disposition)]}
    return await db.call_history.count_documents(q)


async def aggregate_avg_duration_by_disposition(
    db,
    *,
    project: Optional[str] = None,
    days: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    agent_id: Optional[str] = None,
) -> Dict[str, float]:
    """Group call_history by Futwork disposition and compute average duration."""
    lead_ids: List[str] = []
    mobile_digits_list: List[str] = []
    if project and project != "all":
        lead_ids, mobile_digits_list = await resolve_project_call_correlation(db, project)
        if not lead_ids and not mobile_digits_list:
            return {}

    match_query = build_call_history_match_query(
        project=project,
        days=days,
        start_date=start_date,
        end_date=end_date,
        lead_ids=lead_ids or None,
        mobile_digits_list=mobile_digits_list or None,
        agent_id=agent_id,
    )

    pipeline: List[Dict[str, Any]] = []
    
    # Exclude 0 duration calls to get the true "connected" average per disposition
    query_with_duration = {**match_query, "duration": {"$gt": 0}} if match_query else {"duration": {"$gt": 0}}
    pipeline.append({"$match": query_with_duration})

    pipeline.extend(
        [
            {"$addFields": {"_disp": _coalesced_disposition_expr()}},
            {"$group": {
                "_id": "$_disp",
                "total_duration": {"$sum": "$duration"},
                "count": {"$sum": 1}
            }},
        ]
    )

    rows = await db.call_history.aggregate(pipeline).to_list(length=100)
    
    sums: Dict[str, float] = {}
    counts: Dict[str, int] = {}
    for row in rows:
        label = _normalize_disposition_label(row.get("_id"))
        sums[label] = sums.get(label, 0.0) + float(row.get("total_duration") or 0)
        counts[label] = counts.get(label, 0) + int(row.get("count") or 0)
        
    out: Dict[str, float] = {}
    for label in sums:
        out[label] = sums[label] / counts[label] if counts[label] > 0 else 0.0
        
    return out

