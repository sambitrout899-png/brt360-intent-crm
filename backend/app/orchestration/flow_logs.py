"""Flow run log: every run of a flow, however it ended - Flow Studio's run history and the audit trail's flow entries.

record() is called by flow_engine.run_flow for every run - started by an intent, a state change, a custom action,
a page check, or continuing a paused run. The entry is held on the session and written when the session's
outermost transaction commits, so it follows what the run did:

- a run that completed is written with the rest;
- a run that completed and was then taken back (the intent that started it failed later on) is written
  marked undone - it happened, and nothing of it stayed;
- a failed run is written although its changes were undone - that is the point of a log;
- a run that was only rehearsed or simulated leaves nothing (the session is rolled back as a whole).

backfill() reads the runs from before this log existed back from the event log (flow.executed / flow.failed /
flow.waiting), the paused runs and the intents' plans - once per tenant, on first view.

listing() / story() are the screens' views; audit_rows() gives the audit trail its flow entries.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
from typing import Any

from sqlalchemy import event, func
from sqlalchemy.orm import Session

from app.models.flows import FlowDefinition, FlowRun, FlowRunLog
from app.timeutils import utcnow

log = logging.getLogger(__name__)

PENDING = "brt_flow_run_logs"
MAX_TRACE_CHARS = 60_000
_BACKFILLED: set[int] = set()

ENTITY_WORDS = {"party": "Customer", "lead": "Lead", "opportunity": "Opportunity", "quote": "Quote", "order": "Order", "ticket": "Ticket",
                "work_order": "Work order", "contact": "Contact", "asset": "Asset", "proposal": "Proposal"}
# how a run ended, for people: (label, status family the audit trail filters on)
OUTCOMES = {"completed": ("Completed", "done"), "handled": ("Completed - an error was handled", "done"), "waiting": ("Waiting", "waiting"),
            "failed": ("Failed", "failed"), "rejected": ("Turned down", "failed"), "skipped": ("Did not apply", "skipped")}


# ---------------------------------------------------------------- recording


def _chain(db: Session) -> list[Any]:
    """The transaction the run is in, and every one around it - a rollback of any of them takes the run back."""
    t = db.get_nested_transaction() or db.get_transaction()
    out = []
    while t is not None:
        out.append(t)
        t = t.parent
    return out


def _clip(value: Any, limit: int = 1500) -> Any:
    try:
        text = json.dumps(value, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return value if len(text) <= limit else {"_truncated": text[:limit] + "…"}


_KEEP = ("node_id", "type", "label", "status", "attempts", "error", "skipped", "outcome", "actual", "field", "reason", "message", "audience",
         "intent", "waiting", "run_id", "caught_by", "applied", "to_state", "from_state", "popup", "result_ids")


def compact(trace: list[Any] | None) -> list[dict[str, Any]]:
    out = []
    for e in trace or []:
        if not isinstance(e, dict):
            continue
        item = {k: e[k] for k in _KEEP if e.get(k) not in (None, "", [], {})}
        for k in ("input", "output", "request"):
            if e.get(k) not in (None, "", [], {}):
                item[k] = _clip(e[k])
        out.append(item)
    text = json.dumps(out, default=str)
    if len(text) > MAX_TRACE_CHARS:  # a very long run: keep what each step did, not what went in and out
        out = [{k: v for k, v in item.items() if k not in ("input", "output", "request")} for item in out]
    return out


def trigger_of(flow: FlowDefinition, resume: dict[str, Any] | None = None) -> str:
    if resume is not None:
        return f"resume:{resume.get('branch') or ''}"
    if flow.trigger_type == "intent":
        return f"intent:{flow.trigger_intent_type or ''}:{flow.timing or 'after'}"
    if flow.trigger_type == "state_enter":
        return f"state:{flow.entity_type or ''}:{flow.trigger_state or ''}"
    return flow.trigger_type or ""


def record(db: Session, tenant_id: int, execution_id: int | None, flow: FlowDefinition, summary: dict[str, Any] | None, outcome: str,
           started: dt.datetime, clock: float, resume: dict[str, Any] | None = None, error: dict[str, Any] | None = None,
           ctx: dict[str, Any] | None = None) -> None:
    """Holds the run's entry on the session - written when the outermost transaction commits (see the listeners below)."""
    summary = summary or {}
    trace = compact(summary.get("trace"))
    steps = [t for t in trace if t.get("type") not in ("start", "end", "skipped")]
    entity_type = summary.get("entity_type") or (ctx or {}).get("entity_type") or flow.entity_type
    entity_id = summary.get("entity_id") if summary.get("entity_id") is not None else (ctx or {}).get("entity_id")
    row = {
        "tenant_id": tenant_id, "flow_id": flow.id, "flow_name": (flow.name or "")[:150], "flow_version": flow.version or 1,
        "execution_id": execution_id or None, "run_id": summary.get("run_id") or (resume or {}).get("run_id"),
        "trigger": trigger_of(flow, resume)[:200], "entity_type": entity_type, "entity_id": entity_id if isinstance(entity_id, int) else None,
        "outcome": outcome, "undone": False, "error_code": str((error or {}).get("code") or "")[:60],
        "error_message": str((error or {}).get("message") or "")[:4000], "steps": len(steps),
        "calls": sum(1 for t in trace if t.get("type") in ("call_api", "call_api_wait") and t.get("status") in ("ok", "waiting")),
        "started_at": started, "finished_at": utcnow(), "duration_ms": round((time.perf_counter() - clock) * 1000),
        "trace_json": json.dumps(trace, default=str), "source": "live",
    }
    row["summary"] = headline(row, trace, summary.get("skipped") if isinstance(summary.get("skipped"), str) else summary.get("reason"))[:2000]
    db.info.setdefault(PENDING, []).append({"row": row, "chain": _chain(db)})


@event.listens_for(Session, "before_commit")
def _write(session: Session) -> None:
    if session.in_nested_transaction():  # a savepoint released: still inside something that can roll back
        return
    pending = session.info.pop(PENDING, None)
    for item in pending or []:
        session.add(FlowRunLog(**item["row"]))


@event.listens_for(Session, "after_soft_rollback")
def _rolled_back(session: Session, previous_transaction: Any) -> None:
    pending = session.info.get(PENDING)
    if not pending:
        return
    if previous_transaction.parent is None:  # everything taken back - a rehearsal, a simulation, a request that failed
        session.info.pop(PENDING, None)
        return
    for item in pending:
        row = item["row"]
        if any(t is previous_transaction for t in item["chain"]) and row["outcome"] not in ("failed", "rejected") and not row["undone"]:
            row["undone"] = True
            if row["outcome"] == "waiting":
                row["run_id"] = None  # the paused run went with it
            row["summary"] = f"{row['summary']} - then undone: what started it failed, so nothing it did was kept"[:2000]


# ---------------------------------------------------------------- plain words


def _short(value: Any, n: int = 80) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str) if value is not None else ""
    return text if len(text) <= n else text[: n - 1] + "…"


def step_text(t: dict[str, Any]) -> str:
    """One step of a run, in plain words."""
    kind, label, status = t.get("type"), t.get("label") or t.get("type") or "Step", t.get("status")
    out = t.get("output") if isinstance(t.get("output"), dict) else {}
    inp = t.get("input") if isinstance(t.get("input"), dict) else {}
    if status == "failed":
        return f"{label} failed: {(t.get('error') or {}).get('message') or 'error'}"
    if status == "caught":
        return f"{label} failed and the error was handled: {(t.get('error') or {}).get('message') or ''}".rstrip(": ")
    if status == "skipped":
        return f"{label} was skipped: {t.get('skipped') or ''}".rstrip(": ")
    if kind == "start":
        return "Started"
    if kind == "end":
        return "Finished"
    if kind == "condition":
        return f"Checked {t.get('field') or label}: {_short(t.get('actual'), 40)} → {'yes' if t.get('outcome') else 'no'}"
    if kind == "ai_decision":
        return f"AI decided {'yes' if t.get('outcome') else 'no'}" + (f": {_short(t.get('reason'), 120)}" if t.get("reason") else "")
    if kind == "set_field":
        applied = t.get("applied") if isinstance(t.get("applied"), dict) else inp
        return "Set " + ", ".join(f"{k} to {_short(v, 30)}" for k, v in list((applied or {}).items())[:3]) if applied else label
    if kind == "transition":
        return f"Moved the record to “{t.get('to_state') or inp.get('to_state') or '?'}”"
    if kind == "assign":
        return f"{label}"
    if kind == "notify":
        return f"Told {t.get('audience') or inp.get('audience') or 'someone'}: {_short(t.get('message') or inp.get('message'), 90)}"
    if kind == "action":
        return f"Ran the action {t.get('intent') or inp.get('intent') or label}"
    if kind == "record":
        return f"{str(inp.get('operation') or 'wrote').capitalize()} {inp.get('entity') or 'record'}" + (f" #{out.get('id')}" if out.get("id") else "")
    if kind == "call_api":
        state = out.get("status") or "sent"
        return f"Called {inp.get('operation') or 'an outside system'} - {state}" + (f" ({out.get('http_status')})" if out.get("http_status") else "")
    if kind == "call_api_wait":
        return f"Sent to {inp.get('operation') or 'an outside system'} and waited for the reply" if status == "ok" else \
            f"Sent to {inp.get('operation') or 'an outside system'} - waiting for the reply"
    if kind == "wait":
        return f"Waiting until {(t.get('waiting') or {}).get('until') or 'later'}" if status == "waiting" else "Waited"
    if kind == "wait_approval":
        w = t.get("waiting") or {}
        return f"Waiting for {w.get('approver') or 'the approver'} to decide" if status == "waiting" else "Approval decided"
    if kind == "map":
        return f"Prepared {', '.join(list(out)[:4]) or 'values'}"
    if kind == "catch":
        return "Handled the error"
    if kind == "rejected" or status == "rejected" or kind == "reject":
        return f"Turned down: {_short(t.get('message'), 120)}"
    return label


def headline(row: dict[str, Any], trace: list[dict[str, Any]], reason: str | None = None) -> str:
    outcome = row["outcome"]
    if outcome == "skipped":
        return f"Did not apply: {reason}" if reason else "Did not apply to this record"
    if outcome in ("failed", "rejected"):
        bad = next((t for t in reversed(trace) if t.get("status") in ("failed", "rejected")), None)
        where = f" at “{bad.get('label')}”" if bad and bad.get("label") else ""
        return f"{'Turned down' if outcome == 'rejected' else 'Failed'}{where}: {row.get('error_message') or 'error'}"
    done = [step_text(t) for t in trace if t.get("type") not in ("start", "end") and t.get("status") in ("ok", "caught", "waiting")]
    if outcome == "waiting":
        waiting = next((t for t in reversed(trace) if t.get("status") == "waiting"), None)
        before = "; ".join(done[:-1][:2])
        return (f"{before}; " if before else "") + (step_text(waiting) if waiting else "Waiting")
    if not done:
        return "Ran - nothing to do on this record"
    more = f" (+{len(done) - 3} more)" if len(done) > 3 else ""
    return "; ".join(done[:3]) + more


def trigger_text(db: Session, tenant_id: int, trigger: str, labels: dict[str, str] | None = None) -> str:
    kind, _, rest = (trigger or "").partition(":")
    if kind == "intent":
        code, _, timing = rest.partition(":")
        name = (labels or {}).get(code) or _intent_label(db, tenant_id, code)
        return {"before": f"Before “{name}”", "error": f"When “{name}” fails"}.get(timing, f"After “{name}”")
    if kind == "state":
        entity, _, state = rest.partition(":")
        return f"When a{'n' if ENTITY_WORDS.get(entity, entity)[:1].lower() in 'aeiou' else ''} {ENTITY_WORDS.get(entity, entity).lower()} becomes “{state}”"
    if kind == "resume":
        return {"approved": "Continued - approved", "rejected": "Continued - rejected", "expired": "Continued - nobody answered in time",
                "replied": "Continued - the reply arrived", "failed": "Continued - the call failed"}.get(rest, "Continued after the wait")
    return {"custom_intent": "Run as an action of its own", "validation": "Page check before saving"}.get(kind, kind or "—")


def _intent_label(db: Session, tenant_id: int, code: str) -> str:
    try:
        from app.intent_engine import intent_registry

        entry = intent_registry.entry(db, tenant_id, code)
        return entry["label"] if entry else code
    except Exception:  # noqa: BLE001 - a label is a nicety
        return code


# ---------------------------------------------------------------- reading back the runs from before the log


_EVENTS = ("flow.executed", "flow.failed", "flow.waiting")


def backfill(db: Session, tenant_id: int, force: bool = False) -> int:
    """Once per tenant (per process): the runs from before this log, read back from older records. Idempotent."""
    if tenant_id in _BACKFILLED and not force:
        return 0
    _BACKFILLED.add(tenant_id)
    try:
        added = _backfill(db, tenant_id)
        if added:
            db.commit()
        return added
    except Exception:  # noqa: BLE001 - old records that can't be read never spoil the page
        db.rollback()
        log.exception("Flow run history could not be read back for tenant %s", tenant_id)
        return 0


def _plan_runs(plan: Any, name: str, flow_id: int | None) -> list[dict[str, Any]]:
    """The summaries an intent's plan holds for this flow."""
    found = []
    for step in plan if isinstance(plan, list) else []:
        if not isinstance(step, dict) or not isinstance(step.get("detail"), dict):
            continue
        for key in ("flows_run", "flows_failed", "flows_skipped"):
            for run in step["detail"].get(key) or []:
                if isinstance(run, dict) and (run.get("flow_id") == flow_id or (flow_id is None and run.get("flow_name") == name)):
                    found.append(run)
    return found


def _backfill(db: Session, tenant_id: int) -> int:
    from sqlalchemy import select

    from app.models.intent_log import DomainEvent, IntentExecutionLog

    cutoff = db.query(func.min(FlowRunLog.started_at)).filter(FlowRunLog.tenant_id == tenant_id, FlowRunLog.source == "live").scalar()
    imported = select(FlowRunLog.event_id).where(FlowRunLog.tenant_id == tenant_id, FlowRunLog.event_id.isnot(None))
    query = (db.query(DomainEvent, IntentExecutionLog).join(IntentExecutionLog, IntentExecutionLog.id == DomainEvent.correlation_id)
             .filter(IntentExecutionLog.tenant_id == tenant_id, DomainEvent.event_type.in_(_EVENTS), DomainEvent.id.notin_(imported)))
    if cutoff is not None:
        query = query.filter(DomainEvent.created_at < cutoff)
    rows = query.order_by(DomainEvent.id).limit(5000).all()
    flows = {f.id: f for f in db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tenant_id)}
    by_name = {f.name: f for f in flows.values()}
    runs = {r.id: r for r in db.query(FlowRun).filter(FlowRun.tenant_id == tenant_id)}
    added = 0

    def add(flow_id: int, name: str, log_row: IntentExecutionLog, at: dt.datetime, outcome: str, *, trace: Any = None, event_id: int | None = None,
            run_id: int | None = None, trigger: str = "", error: dict[str, Any] | None = None, undone: bool = False,
            entity_type: str | None = None, entity_id: Any = None) -> None:
        nonlocal added
        flow = flows.get(flow_id)
        compacted = compact(trace)
        row = {"tenant_id": tenant_id, "flow_id": flow_id or 0, "flow_name": (name or (flow.name if flow else f"Flow #{flow_id}"))[:150],
               "flow_version": flow.version if flow else 1, "execution_id": log_row.id, "run_id": run_id,
               "trigger": (trigger or (trigger_of(flow) if flow else ""))[:200], "entity_type": entity_type or (flow.entity_type if flow else None),
               "entity_id": entity_id if isinstance(entity_id, int) else None, "outcome": outcome, "undone": undone,
               "error_code": str((error or {}).get("code") or "")[:60], "error_message": str((error or {}).get("message") or "")[:4000],
               "steps": len([t for t in compacted if t.get("type") not in ("start", "end", "skipped")]),
               "calls": sum(1 for t in compacted if t.get("type") in ("call_api", "call_api_wait") and t.get("status") in ("ok", "waiting")),
               "started_at": at, "finished_at": at, "duration_ms": None, "trace_json": json.dumps(compacted, default=str), "source": "history",
               "event_id": event_id}
        row["summary"] = headline(row, compacted)
        if undone:
            row["summary"] += " - then undone: what started it failed, so nothing it did was kept"
        db.add(FlowRunLog(**row))
        added += 1

    plans: dict[int, Any] = {}

    def plan_of(log_row: IntentExecutionLog) -> Any:
        if log_row.id not in plans:
            try:
                plans[log_row.id] = json.loads(log_row.plan_json or "[]")
            except ValueError:
                plans[log_row.id] = []
        return plans[log_row.id]

    for ev, log_row in rows:
        try:
            p = json.loads(ev.payload_json or "{}")
        except ValueError:
            continue
        flow_id = p.get("flow_id")
        if not isinstance(flow_id, int):
            continue
        name = p.get("flow_name") or (flows[flow_id].name if flow_id in flows else "")
        summaries = _plan_runs(plan_of(log_row), name, flow_id)
        trace = (summaries[0].get("trace") if summaries else None) or []
        entity_type, entity_id = p.get("entity_type"), p.get("entity_id")
        if ev.event_type == "flow.waiting":
            run = runs.get(p.get("run_id"))
            if run is not None:
                try:
                    trace = json.loads(run.state_json or "{}").get("trace") or trace
                except ValueError:
                    pass
                entity_type, entity_id = run.entity_type, run.entity_id
            add(flow_id, name, log_row, ev.created_at, "waiting", trace=trace, event_id=ev.id, run_id=p.get("run_id"),
                entity_type=entity_type, entity_id=entity_id)
            continue
        # a run that paused earlier and went on later: its continuation, not a second start
        resumed = next((r for r in runs.values() if r.execution_id == log_row.id and r.flow_id == flow_id and r.status != "waiting"
                        and ev.created_at > r.created_at + dt.timedelta(seconds=2)), None)
        trigger = ""
        if resumed is not None:
            branch = resumed.decision if resumed.wait_kind == "approval" else ("" if resumed.wait_kind == "timer" else "replied")
            trigger = f"resume:{branch or ''}"
            try:
                trace = (json.loads(resumed.outcome_json or "{}") or {}).get("trace") or trace
            except ValueError:
                pass
            entity_type, entity_id = resumed.entity_type, resumed.entity_id
        if ev.event_type == "flow.failed":
            add(flow_id, name, log_row, ev.created_at, "failed", trace=trace, event_id=ev.id, run_id=p.get("run_id") or (resumed.id if resumed else None),
                trigger=trigger, error={"code": p.get("code"), "message": p.get("message")}, entity_type=entity_type, entity_id=entity_id)
        else:
            add(flow_id, name, log_row, ev.created_at, p.get("outcome") if p.get("outcome") in ("completed", "handled") else "completed",
                trace=trace, event_id=ev.id, run_id=resumed.id if resumed else None, trigger=trigger, entity_type=entity_type, entity_id=entity_id)

    # intents that failed: their flows' events went with them - their plans still say what ran
    have = {(r.execution_id, r.flow_name) for r in db.query(FlowRunLog.execution_id, FlowRunLog.flow_name)
            .filter(FlowRunLog.tenant_id == tenant_id, FlowRunLog.source == "history", FlowRunLog.event_id.is_(None))}
    failed = db.query(IntentExecutionLog).filter(IntentExecutionLog.tenant_id == tenant_id, IntentExecutionLog.status == "failed",
                                                 IntentExecutionLog.plan_json.like("%flow%"))
    if cutoff is not None:
        failed = failed.filter(IntentExecutionLog.created_at < cutoff)
    for log_row in failed.order_by(IntentExecutionLog.id).limit(2000):
        plan = plan_of(log_row)
        for step in plan if isinstance(plan, list) else []:
            if not isinstance(step, dict):
                continue
            detail = step.get("detail") if isinstance(step.get("detail"), dict) else {}
            if str(step.get("action") or "").startswith("flow:") and step.get("status") == "ok":
                for run in detail.get("flows_run") or []:
                    if isinstance(run, dict) and (log_row.id, run.get("flow_name")) not in have:
                        have.add((log_row.id, run.get("flow_name")))
                        add(run.get("flow_id") or 0, run.get("flow_name") or "", log_row, log_row.created_at,
                            run.get("outcome") if run.get("outcome") in ("completed", "handled") else "completed", trace=run.get("trace"),
                            undone=True, entity_type=run.get("entity_type"), entity_id=run.get("entity_id"))
            err = detail.get("error_detail") if step.get("action") == "error" else None
            if isinstance(err, dict) and (err.get("flow_id") or err.get("flow")):
                fname = err.get("flow") or ""
                fid = err.get("flow_id") or (by_name[fname].id if fname in by_name else 0)
                if (log_row.id, fname) not in have:
                    have.add((log_row.id, fname))
                    add(fid, fname, log_row, log_row.created_at, "rejected" if err.get("code") == "REJECTED" else "failed",
                        trace=[{"node_id": err.get("node_id") or "", "type": err.get("node_type") or "", "label": err.get("node") or "",
                                "status": "failed", "error": {"message": err.get("message")}}] if err.get("node") else [],
                        error={"code": err.get("code"), "message": err.get("message")})
    db.flush()
    return added


# ---------------------------------------------------------------- views


def _users(db: Session, tenant_id: int, execution_ids: set[int]) -> dict[int, dict[str, Any]]:
    """Who started each run: the person behind the intent."""
    from app.models.auth import User
    from app.models.intent_log import IntentExecutionLog

    if not execution_ids:
        return {}
    pairs = db.query(IntentExecutionLog.id, IntentExecutionLog.user_id).filter(IntentExecutionLog.id.in_(list(execution_ids))).all()
    ids = {u for _, u in pairs if u}
    users = {u.id: u for u in db.query(User).filter(User.id.in_(list(ids)))} if ids else {}
    return {eid: {"id": users[uid].id, "name": users[uid].name or users[uid].email} for eid, uid in pairs if uid in users}


def status_of(row: FlowRunLog) -> str:
    """done | failed | waiting | skipped | undone - what the screens colour by."""
    if row.undone:
        return "undone"
    return OUTCOMES.get(row.outcome, ("", row.outcome))[1]


def _record(row: FlowRunLog) -> dict[str, Any] | None:
    if not row.entity_type or row.entity_id is None:
        return None
    return {"entity_type": row.entity_type, "id": row.entity_id, "label": f"{ENTITY_WORDS.get(row.entity_type, row.entity_type.replace('_', ' ').capitalize())} #{row.entity_id}"}


def view(db: Session, row: FlowRunLog, users: dict[int, dict[str, Any]], labels: dict[str, str]) -> dict[str, Any]:
    return {
        "id": row.id, "flow_id": row.flow_id, "flow_name": row.flow_name, "flow_version": row.flow_version, "at": row.started_at,
        "finished_at": row.finished_at, "duration_ms": row.duration_ms, "outcome": row.outcome, "outcome_label": OUTCOMES.get(row.outcome, (row.outcome,))[0],
        "undone": row.undone, "status": status_of(row), "trigger": trigger_text(db, row.tenant_id, row.trigger, labels), "trigger_code": row.trigger,
        "record": _record(row), "user": users.get(row.execution_id or 0), "summary": row.summary, "steps": row.steps, "calls": row.calls,
        "error": {"code": row.error_code, "message": row.error_message} if row.error_code or row.error_message else None,
        "execution_id": row.execution_id, "run_id": row.run_id, "source": row.source,
    }


def _filtered(db: Session, tenant_id: int, *, flow_id: int | None = None, status: str | None = None, days: int | None = None,
              q: str | None = None, record: str | None = None, active_only: bool = False):
    query = db.query(FlowRunLog).filter(FlowRunLog.tenant_id == tenant_id)
    if flow_id:
        query = query.filter(FlowRunLog.flow_id == flow_id)
    if active_only:
        active = [f for (f,) in db.query(FlowDefinition.id).filter(FlowDefinition.tenant_id == tenant_id, FlowDefinition.is_active.is_(True))]
        query = query.filter(FlowRunLog.flow_id.in_(active or [-1]))
    if days:
        query = query.filter(FlowRunLog.started_at >= utcnow() - dt.timedelta(days=days))
    if status == "undone":
        query = query.filter(FlowRunLog.undone.is_(True))
    elif status:
        outcomes = [k for k, (_, family) in OUTCOMES.items() if family == status] or [status]
        query = query.filter(FlowRunLog.outcome.in_(outcomes), FlowRunLog.undone.is_(False))
    if record:
        etype, _, rid = record.partition(":")
        if rid.isdigit():
            query = query.filter(FlowRunLog.entity_type == etype, FlowRunLog.entity_id == int(rid))
    if q and q.strip():
        text = q.strip()
        m = re.fullmatch(r"#?(\d+)", text)
        like = f"%{text}%"
        cond = FlowRunLog.flow_name.ilike(like) | FlowRunLog.summary.ilike(like) | FlowRunLog.error_message.ilike(like)
        if m:
            cond = cond | (FlowRunLog.id == int(m.group(1))) | (FlowRunLog.entity_id == int(m.group(1))) | (FlowRunLog.execution_id == int(m.group(1)))
        query = query.filter(cond)
    return query


def listing(db: Session, tenant_id: int, *, flow_id: int | None = None, status: str | None = None, days: int | None = 30, q: str | None = None,
            record: str | None = None, active_only: bool = False, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    """Flow Studio's run history: the runs, newest first, with counts - and each flow's tally."""
    backfill(db, tenant_id)
    base = _filtered(db, tenant_id, flow_id=flow_id, days=days, q=q, record=record, active_only=active_only)
    query = _filtered(db, tenant_id, flow_id=flow_id, status=status, days=days, q=q, record=record, active_only=active_only)
    total = query.count()
    rows = query.order_by(FlowRunLog.started_at.desc(), FlowRunLog.id.desc()).offset(offset).limit(limit).all()
    counts = {k: n for k, n in base.with_entities(FlowRunLog.outcome, func.count(FlowRunLog.id)).filter(FlowRunLog.undone.is_(False))
              .group_by(FlowRunLog.outcome)}
    undone = base.filter(FlowRunLog.undone.is_(True)).count()
    families: dict[str, int] = {}
    for outcome, n in counts.items():
        families[OUTCOMES.get(outcome, ("", outcome))[1]] = families.get(OUTCOMES.get(outcome, ("", outcome))[1], 0) + n
    users = _users(db, tenant_id, {r.execution_id for r in rows if r.execution_id})
    labels: dict[str, str] = {}
    durations = [d for (d,) in base.with_entities(FlowRunLog.duration_ms).filter(FlowRunLog.duration_ms.isnot(None)).limit(5000)]
    return {"total": total, "items": [view(db, r, users, labels) for r in rows],
            "stats": {"total": sum(counts.values()) + undone, "done": families.get("done", 0), "failed": families.get("failed", 0),
                      "waiting": families.get("waiting", 0), "skipped": families.get("skipped", 0), "undone": undone,
                      "avg_ms": round(sum(durations) / len(durations)) if durations else None}}


def per_flow(db: Session, tenant_id: int, days: int | None = 30) -> dict[int, dict[str, Any]]:
    """Each flow's runs over the period and its last run - for the flow list."""
    backfill(db, tenant_id)
    query = db.query(FlowRunLog.flow_id, FlowRunLog.outcome, FlowRunLog.undone, func.count(FlowRunLog.id), func.max(FlowRunLog.started_at)) \
        .filter(FlowRunLog.tenant_id == tenant_id)
    if days:
        query = query.filter(FlowRunLog.started_at >= utcnow() - dt.timedelta(days=days))
    out: dict[int, dict[str, Any]] = {}
    for flow_id, outcome, undone, n, last in query.group_by(FlowRunLog.flow_id, FlowRunLog.outcome, FlowRunLog.undone):
        entry = out.setdefault(flow_id, {"runs": 0, "done": 0, "failed": 0, "waiting": 0, "skipped": 0, "undone": 0, "last_at": None})
        entry["runs"] += n
        family = "undone" if undone else OUTCOMES.get(outcome, ("", outcome))[1]
        entry[family] = entry.get(family, 0) + n
        entry["last_at"] = max(filter(None, [entry["last_at"], last]), default=None)
    if out:
        latest = {}
        for row in db.query(FlowRunLog).filter(FlowRunLog.tenant_id == tenant_id, FlowRunLog.flow_id.in_(list(out)))\
                .order_by(FlowRunLog.flow_id, FlowRunLog.started_at.desc()).limit(5000):
            latest.setdefault(row.flow_id, row)
        for flow_id, row in latest.items():
            out[flow_id]["last"] = {"id": row.id, "at": row.started_at, "status": status_of(row), "summary": row.summary}
    return out


def story(db: Session, tenant_id: int, row: FlowRunLog) -> dict[str, Any]:
    """One run, step by step, in plain words - with the calls it made to outside systems."""
    users = _users(db, tenant_id, {row.execution_id} if row.execution_id else set())
    out = view(db, row, users, {})
    try:
        trace = json.loads(row.trace_json or "[]")
    except ValueError:
        trace = []
    out["steps_detail"] = [{"n": i, "node_id": t.get("node_id"), "type": t.get("type"), "label": t.get("label") or t.get("type"),
                            "status": t.get("status") or "ok", "text": step_text(t), "error": (t.get("error") or {}).get("message") if isinstance(t.get("error"), dict) else None,
                            "input": t.get("input"), "output": t.get("output"), "attempts": t.get("attempts")}
                           for i, t in enumerate(trace, start=1)]
    calls: list[dict[str, Any]] = []
    if row.execution_id:
        try:
            from app import capabilities

            calls = capabilities.service("hub.flow_messages")(db, tenant_id, row.execution_id, row.flow_id)
        except Exception:  # noqa: BLE001 - no Integration Hub: no calls to show
            calls = []
    out["calls_detail"] = calls
    # the other part of the same run: where it paused, or where it went on
    related = []
    if row.run_id:
        for other in db.query(FlowRunLog).filter(FlowRunLog.tenant_id == tenant_id, FlowRunLog.run_id == row.run_id, FlowRunLog.id != row.id) \
                .order_by(FlowRunLog.started_at):
            related.append({"id": other.id, "at": other.started_at, "status": status_of(other), "summary": other.summary,
                            "trigger": trigger_text(db, tenant_id, other.trigger)})
    out["related"] = related
    flow = db.get(FlowDefinition, row.flow_id) if row.flow_id else None
    out["flow_exists"] = flow is not None and flow.tenant_id == tenant_id
    out["flow_active"] = bool(flow and flow.is_active)
    return out


def get(db: Session, tenant_id: int, log_id: int) -> FlowRunLog | None:
    row = db.get(FlowRunLog, log_id)
    return row if row is not None and row.tenant_id == tenant_id else None


def run_story(db: Session, tenant_id: int, log_id: int) -> dict[str, Any] | None:
    """capabilities "flow.run_story": the audit trail opens a flow run."""
    row = get(db, tenant_id, log_id)
    return story(db, tenant_id, row) if row is not None else None


def audit_rows(db: Session, tenant_id: int, *, days: int | None = 30, status: str | None = None, q: str | None = None,
               record: str | None = None, limit: int = 5000) -> list[dict[str, Any]]:
    """capabilities "flow.audit_rows": the audit trail's flow entries, in its own item shape."""
    backfill(db, tenant_id)
    audit_status = {"done": "done", "failed": "failed"}.get(status or "", status)
    query = _filtered(db, tenant_id, status=audit_status if audit_status in ("done", "failed", "waiting", "skipped", "undone") else None,
                      days=days, q=q, record=record)
    if status == "review":  # the audit trail's "needs review": nothing of a flow's
        return []
    rows = query.order_by(FlowRunLog.started_at.desc(), FlowRunLog.id.desc()).limit(limit).all()
    users = _users(db, tenant_id, {r.execution_id for r in rows if r.execution_id})
    labels: dict[str, str] = {}
    out = []
    for r in rows:
        v = view(db, r, users, labels)
        out.append({"key": f"f{r.id}", "kind": "flow", "id": r.id, "brt_id": "", "at": r.started_at, "code": f"FLOW-{r.flow_id}",
                    "label": f"Flow: {r.flow_name}", "icon": "🔀", "status": v["status"], "raw_status": r.outcome, "user": v["user"],
                    "channel": "flow", "confidence": 1.0, "text": v["trigger"], "outcome": r.summary, "records": [v["record"]] if v["record"] else [],
                    "duration_ms": r.duration_ms, "overridden": False, "execution_id": r.execution_id, "flow_id": r.flow_id})
    return out


def runs_of(db: Session, tenant_id: int, execution_id: int) -> list[dict[str, Any]]:
    """capabilities "flow.runs_of": the flow runs an intent run set off - its audit story lists them."""
    rows = db.query(FlowRunLog).filter(FlowRunLog.tenant_id == tenant_id, FlowRunLog.execution_id == execution_id) \
        .order_by(FlowRunLog.started_at, FlowRunLog.id).limit(100).all()
    return [{"key": f"f{r.id}", "id": r.id, "flow_id": r.flow_id, "flow_name": r.flow_name, "at": r.started_at, "status": status_of(r),
             "summary": r.summary, "trigger": trigger_text(db, tenant_id, r.trigger)} for r in rows]


def chain_source() -> tuple[type, tuple[str, ...]]:
    """capabilities "flow.audit_chain_source": the run log joins the tamper-evident audit chain."""
    return FlowRunLog, ("id", "tenant_id", "flow_id", "flow_name", "flow_version", "execution_id", "run_id", "trigger", "entity_type", "entity_id",
                        "outcome", "undone", "summary", "error_code", "error_message", "steps", "calls", "started_at", "trace_json")
