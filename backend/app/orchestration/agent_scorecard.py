"""The agent's scorecard from real use - how the command bar is doing on what people actually ask.

Every request is in the assistant's journal (assistant._record: how it was read, the steps planned) with its outcome
appended when it finished (record_outcome). From that, with no hand labelling:

- how many requests were understood, ran to the end, or stopped part-way;
- the requests it did NOT understand, and the ones that stopped - the to-do list for making it better;
- replay: the requests that ran to the end are planned again by today's agent; the chain that worked then is the
  answer expected now. A changed chain is a regression to look at (or an improvement - the agent may now add a step
  that was done by hand before).

The export is also what grows tests/test_agent_scorecard.py: real requests with their expected chains.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.intent_log import IntentExecutionLog

DONE = {"done", "executed", "built"}


def _rows(db: Session, tenant_id: int, limit: int) -> list[dict[str, Any]]:
    from app.orchestration import assistant

    rows = (db.query(IntentExecutionLog).filter(IntentExecutionLog.tenant_id == tenant_id, IntentExecutionLog.intent_type == assistant.JOURNAL)
            .order_by(IntentExecutionLog.id.desc()).limit(limit).all())
    outcomes: dict[int, dict[str, Any]] = {}
    if rows:
        for o in (db.query(IntentExecutionLog).filter(IntentExecutionLog.tenant_id == tenant_id, IntentExecutionLog.intent_type == assistant.OUTCOME,
                                                       IntentExecutionLog.id > rows[-1].id)):
            try:
                data = json.loads(o.context_json or "{}")
            except ValueError:
                continue
            outcomes[int(data.get("journal_id") or 0)] = {"status": data.get("status"), "summary": data.get("summary")}
    out = []
    for r in rows:
        try:
            data = json.loads(r.context_json or "{}")
        except ValueError:
            data = {}
        steps = [s for s in data.get("steps") or [] if s] or ([data["action"]] if data.get("action") else [])
        out.append({"id": r.id, "request": r.raw_text, "at": r.created_at.isoformat(timespec="seconds") if r.created_at else None,
                    "route": data.get("route"), "steps": steps, "outcome": (outcomes.get(r.id) or {}).get("status"),
                    "summary": (outcomes.get(r.id) or {}).get("summary")})
    return out


def real_use(db: Session, tenant_id: int, user: User, limit: int = 300, replay: bool = False, replay_limit: int = 60) -> dict[str, Any]:
    items = _rows(db, tenant_id, max(1, min(limit, 2000)))
    total = len(items)
    routes = Counter(i["route"] or "unknown" for i in items)
    finished = [i for i in items if i["outcome"] in DONE]
    stopped = [i for i in items if i["outcome"] and i["outcome"] not in DONE]
    unknown = [i for i in items if (i["route"] or "unknown") == "unknown"]

    def top(rows: list[dict[str, Any]], n: int = 25) -> list[dict[str, Any]]:
        seen, out = set(), []
        for r in rows:
            key = " ".join((r["request"] or "").lower().split())
            if key in seen:
                continue
            seen.add(key)
            out.append({"request": r["request"], "at": r["at"], "route": r["route"], "steps": r["steps"], "outcome": r["outcome"], "summary": r["summary"]})
            if len(out) >= n:
                break
        return out

    report: dict[str, Any] = {
        "total": total, "routes": dict(routes),
        "understood_pct": round(100 * (total - len(unknown)) / total, 1) if total else None,
        "finished": len(finished), "stopped": len(stopped),
        "finished_pct": round(100 * len(finished) / (len(finished) + len(stopped)), 1) if finished or stopped else None,
        "not_understood": top(unknown), "stopped_requests": top(stopped),
    }
    if replay:
        report["replay"] = _replay(db, tenant_id, user, [i for i in finished if i["route"] in ("action", "chain") and i["steps"]], replay_limit)
    report["cases"] = [{"request": i["request"], "expected": i["steps"]} for i in finished if i["route"] in ("action", "chain") and i["steps"]]
    return report


def _replay(db: Session, tenant_id: int, user: User, rows: list[dict[str, Any]], limit: int) -> dict[str, Any]:
    """Today's plan for requests that ran to the end before - the same chain, or a different one to look at.
    Planned with the rules and the goal planner only (no model calls - a replay must be quick and repeatable)."""
    from app.orchestration import agent

    checked, same, changed = 0, 0, []
    seen: set[str] = set()
    for r in rows:
        key = " ".join((r["request"] or "").lower().split())
        if key in seen:
            continue
        seen.add(key)
        if checked >= limit:
            break
        checked += 1
        try:
            plan = agent.plan(db, tenant_id, user, r["request"], use_model=False)
            now = [s.get("intent_type") for s in plan["steps"]]
        except Exception as exc:  # noqa: BLE001 - one request that can't be planned is reported, not fatal
            now = [f"error: {type(exc).__name__}"]
        if now == r["steps"]:
            same += 1
        else:
            changed.append({"request": r["request"], "then": r["steps"], "now": now})
        db.rollback()  # planning reads only - nothing to keep
    return {"checked": checked, "same": same, "changed": changed[:50],
            "same_pct": round(100 * same / checked, 1) if checked else None}
