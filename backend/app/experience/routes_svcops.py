"""Service Management (crm_core/svcops_service.py, crm_core/svcops_notify.py) - agents and administrators with the
Service Management page. Changes run as their intents (INT-176..179) so permissions, flows and the audit trail apply.

  GET  /api/service-ops/overview                         KPIs, the open incidents and maintenance, the CSR team
  GET  /api/service-ops/outages?status=open&kind=        incidents (INC) and maintenance (CHG)
  GET  /api/service-ops/outages/{ref}                    one, with impact, customers, timeline, alarms, messages
  POST /api/service-ops/outages                          report an outage (INT-176) or schedule maintenance (INT-177)
  POST /api/service-ops/outages/{ref}/update             status, ETA, cause, note, equipment (INT-178)
  POST /api/service-ops/outages/{ref}/notify             send a stage's messages (INT-179)
  GET  /api/service-ops/outages/{ref}/preview?stage=     what a stage would send - nothing is kept
  POST /api/service-ops/outages/{ref}/reanalyse          find the impact again and raise the missing tickets
  GET  /api/service-ops/events?status=   POST /events    alarms (POST = INT-176, as monitoring sends them)
  GET  /api/service-ops/problems   POST   PUT /problems/{id}
  GET  /api/service-ops/notifications?status=&party_id=  POST /notifications/dispatch (send what is due now)
  GET  /api/service-ops/customers/{party_id}             a customer's open incidents, preferences, messages
  PUT  /api/service-ops/customers/{party_id}/preferences
  GET  /api/service-ops/settings   PUT (admins)          GET /channels - which provider each channel uses
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.access import require_page
from app.auth import require_roles
from app.crm_core import notification_channels, svcops_notify, svcops_service as ops
from app.crm_core.access_service import Access
from app.db import get_db
from app.models.auth import UserRole

router = APIRouter(prefix="/api/service-ops", tags=["service-ops"], dependencies=[Depends(require_roles(UserRole.admin, UserRole.agent))])
_PAGE = require_page("tickets", "csr")  # the Service Management page; the CSR desk reads what a caller is affected by
_OPS = require_page("tickets")


def _intent(db: Session, access: Access, code: str, entities: dict[str, Any], text: str) -> dict[str, Any]:
    from app.capabilities import service

    try:
        return service("intents.run")(db, access.user, access, code, {k: v for k, v in entities.items() if v not in (None, "")}, text)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))


def _read(db: Session, fn):
    try:
        out = fn()
    except ops.OpsError as exc:
        db.rollback()
        raise HTTPException(404 if str(exc).startswith("No ") or "not found" in str(exc) else 400, str(exc))
    db.commit()
    return out


@router.get("/overview")
def overview(db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    return _read(db, lambda: {**ops.overview(db, access.tenant_id), "channels": notification_channels.status()})


@router.get("/outages")
def outages(status: str = "", kind: str = "", db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return ops.list_outages(db, access.tenant_id, status, kind)


@router.get("/outages/{ref}")
def outage(ref: str, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return _read(db, lambda: ops.outage_out(db, ops.outage_of(db, access.tenant_id, ref), full=True))


class OutageIn(BaseModel):
    kind: str = "unplanned"
    node: str = ""
    region: str = ""
    severity: str = ""
    event_type: str = ""
    message: str = ""
    service_type: str = ""
    starts_at: str = ""
    ends_at: str = ""
    title: str = ""
    description: str = ""
    notify: bool = True


@router.post("/outages")
def create_outage(payload: OutageIn, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    if payload.kind == "planned":
        return _intent(db, access, "INT-177", {"node": payload.node, "region": payload.region, "starts_at": payload.starts_at,
                                               "ends_at": payload.ends_at, "outage_title": payload.title, "description": payload.description,
                                               "service_type": payload.service_type, "notify": payload.notify},
                       f"Schedule maintenance on {payload.node or payload.region}")
    return _intent(db, access, "INT-176", {"node": payload.node, "region": payload.region, "severity": payload.severity or "critical",
                                           "event_type": payload.event_type or "outage", "message": payload.message or payload.description,
                                           "service_type": payload.service_type, "alarm_source": "manual"},
                   f"Report an outage on {payload.node or payload.region}")


class UpdateIn(BaseModel):
    status: str = ""
    eta: str = ""
    cause: str = ""
    note: str = ""
    public: bool = False
    add_items: str = ""
    severity: str = ""


@router.post("/outages/{ref}/update")
def update_outage(ref: str, payload: UpdateIn, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    o = _read(db, lambda: ops.outage_of(db, access.tenant_id, ref))
    return _intent(db, access, "INT-178", {"outage_number": o.number, "outage_status": payload.status, "eta": payload.eta, "cause": payload.cause,
                                           "note": payload.note, "public": payload.public, "add_items": payload.add_items, "severity": payload.severity},
                   f"Update {o.number}")


class NotifyIn(BaseModel):
    stage: str = ""
    channel: str = ""


@router.post("/outages/{ref}/notify")
def notify(ref: str, payload: NotifyIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    o = _read(db, lambda: ops.outage_of(db, access.tenant_id, ref))
    return _intent(db, access, "INT-179", {"outage_number": o.number, "notify_stage": payload.stage, "notify_channel": payload.channel},
                   f"Notify the customers of {o.number}")


@router.get("/outages/{ref}/preview")
def preview(ref: str, stage: str = "", channel: str = "", db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.orchestration.actions_svcops import _STAGE_OF_STATUS

    def run():
        o = ops.outage_of(db, access.tenant_id, ref)
        return svcops_notify.plan(db, access.tenant_id, o, stage or _STAGE_OF_STATUS.get(o.status, "update"), preview=True, force=True,
                                  channel_only=channel)

    return _read(db, run)


@router.post("/outages/{ref}/reanalyse")
def reanalyse(ref: str, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    def run():
        o = ops.outage_of(db, access.tenant_id, ref)
        impact = ops.analyse_impact(db, access.tenant_id, o)
        tickets = ops.raise_tickets(db, access.tenant_id, o, access.user.name or "") if o.status not in ("resolved", "completed", "cancelled") else None
        ops.note(db, o, "impact", f"Impact found again: {impact['customers']} customer(s), {impact['services']} service(s)", by=access.user.name or "")
        return {"impact": impact, "tickets": tickets, "outage": ops.outage_out(db, o)}

    return _read(db, run)


@router.get("/events")
def events(status: str = "", db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> list[dict[str, Any]]:
    return ops.list_events(db, access.tenant_id, status)


class EventIn(BaseModel):
    node: str = ""
    region: str = ""
    severity: str = "major"
    event_type: str = "alarm"
    message: str = ""
    service_type: str = ""
    source: str = "manual"
    external_id: str = ""


@router.post("/events")
def post_event(payload: EventIn, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    return _intent(db, access, "INT-176", {"node": payload.node, "region": payload.region, "severity": payload.severity, "event_type": payload.event_type,
                                           "message": payload.message, "service_type": payload.service_type, "alarm_source": payload.source,
                                           "alarm_id": payload.external_id}, f"{payload.severity} {payload.event_type} on {payload.node or payload.region}")


class BatchIn(BaseModel):
    source: str = "nms"
    events: list[dict[str, Any]]


@router.post("/events/batch")
def post_events(payload: BatchIn, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    """Many alarms or status changes at once - an NMS / external inventory poll: [{node, severity (critical / major / minor /
    clear, or the status down / degraded / up), event_type?, message?, external_id?, region?}]. Higher equipment first,
    so one outage forms with the right root."""
    if not payload.events or len(payload.events) > 2000:
        raise HTTPException(400, "Send between 1 and 2000 events")
    status_words = {"down": "critical", "degraded": "major", "up": "clear"}
    events = [{**e, "source": e.get("source") or payload.source,
               "severity": status_words.get(str(e.get("severity") or e.get("status") or "").lower(), e.get("severity") or e.get("status") or "major")}
              for e in payload.events if isinstance(e, dict)]
    return _read(db, lambda: ops.ingest_batch(db, access.tenant_id, events, by=access.user.name or payload.source))


class LookupIn(BaseModel):
    node: str


@router.post("/network/test-lookup")
def network_test(payload: LookupIn, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    """What an outage on this equipment would take down, found the way an outage would find it - nothing is kept."""
    try:
        return ops.test_lookup(db, access.tenant_id, payload.node.strip())
    finally:
        db.commit()  # only the Integration Hub's record of the call is kept


@router.get("/network/source")
def network_source(db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    from app.crm_core import inventory_service

    s = ops.settings(db, access.tenant_id)
    return {"source": ops.network_source(db, access.tenant_id), "chosen": s.get("inventory_source"), "watch_inventory": s.get("watch_inventory"),
            "brt_inventory_in_use": inventory_service.in_use(db, access.tenant_id), "external_inventory": s.get("external_inventory")}


@router.get("/problems")
def problems(db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> list[dict[str, Any]]:
    return ops.problems(db, access.tenant_id)


@router.post("/problems")
def create_problem(payload: dict[str, Any], db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    return _read(db, lambda: ops.save_problem(db, access.tenant_id, payload))


@router.put("/problems/{problem_id}")
def update_problem(problem_id: int, payload: dict[str, Any], db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    return _read(db, lambda: ops.save_problem(db, access.tenant_id, payload, problem_id))


@router.get("/notifications")
def notifications(status: str = "", party_id: int | None = None, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return svcops_notify.listing(db, access.tenant_id, status, party_id)


@router.post("/notifications/dispatch")
def dispatch(db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    return _read(db, lambda: svcops_notify.dispatch_due(db, access.tenant_id))


@router.get("/customers/{party_id}")
def customer(party_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.access import check_party

    check_party(db, access, party_id)
    return {"outages": ops.customer_outages(db, access.tenant_id, party_id),
            "preferences": svcops_notify.preference_out(svcops_notify.preference(db, access.tenant_id, party_id)),
            "notifications": svcops_notify.listing(db, access.tenant_id, party_id=party_id, limit=30)}


@router.put("/customers/{party_id}/preferences")
def save_preferences(party_id: int, payload: dict[str, Any], db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.access import check_party

    check_party(db, access, party_id)
    try:
        out = svcops_notify.save_preference(db, access.tenant_id, party_id, payload)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    db.commit()
    return out


@router.get("/settings")
def get_settings_(db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    return {**ops.settings(db, access.tenant_id), "csr_team": ops.csr_team(db, access.tenant_id), "channels_status": notification_channels.status()}


@router.put("/settings")
def put_settings(payload: dict[str, Any], db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    if access.user.role != UserRole.admin:
        raise HTTPException(403, "Only an administrator changes the Service Management settings")
    payload = {k: v for k, v in payload.items() if k not in ("csr_team", "channels_status")}
    out = _read(db, lambda: ops.save_settings(db, access.tenant_id, payload))
    return {**out, "csr_team": ops.csr_team(db, access.tenant_id), "channels_status": notification_channels.status()}


# ---------------------------------------------------------------- tickets: search, reopen, send a technician


@router.get("/tickets/search")
def search_tickets(q: str = "", status: str = "", severity: str = "", priority: str = "", origin: str = "", product_line: str = "",
                   category: str = "", sla_class: str = "", segment: str = "", customer: str = "", assignee: str = "", unassigned: str = "",
                   technician: str = "", dispatched: str = "", overdue: str = "", reopened: str = "", created_from: str = "", created_to: str = "",
                   node: str = "", outage: str = "", ticket: str = "", sort: str = "newest", limit: int = Query(100, ge=1, le=500),
                   db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    """Plain-language search (q) and/or filters - what the panel sets wins over what the words say."""
    from app.access import visible_parties
    from app.crm_core import ticket_search

    given = {"status": status, "severity": severity, "priority": priority, "origin": origin, "product_line": product_line, "category": category,
             "sla_class": sla_class, "segment": segment, "customer": customer, "assignee": assignee, "unassigned": unassigned, "technician": technician,
             "dispatched": dispatched, "overdue": overdue, "reopened": reopened, "created_from": created_from, "created_to": created_to, "node": node,
             "outage": outage, "ticket": int(ticket) if ticket.strip().isdigit() else ""}
    out = ticket_search.search(db, access.tenant_id, visible_parties(db, access), q, given, sort if sort in ticket_search.SORTS else "newest",
                               limit, use_ai=bool(ops.settings(db, access.tenant_id).get("use_ai")))
    db.rollback()
    return out


@router.post("/tickets/{ticket_id}/technicians")
def technicians(ticket_id: int, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    """The engineers ranked for this ticket's visit (skills, region, workload, earliest free slot) - and who went before.
    Nothing is kept: a visit is only created when one is booked."""
    from app.access import check_party
    from app.crm_core import fs_schedule, fs_service
    from app.models.assurance import TroubleTicket, WorkOrder
    from app.models.comms import CmTicketDetail

    ticket = db.get(TroubleTicket, ticket_id)
    if ticket is None or ticket.tenant_id != access.tenant_id:
        raise HTTPException(404, "Ticket not found")
    if ticket.party_id:
        check_party(db, access, ticket.party_id)
    detail = db.query(CmTicketDetail).filter(CmTicketDetail.ticket_id == ticket.id).first()
    previous = []
    for wo in db.query(WorkOrder).filter(WorkOrder.ticket_id == ticket.id).order_by(WorkOrder.id):
        t = fs_service.assigned_technician(db, wo)
        if t is not None:
            previous.append({"technician_id": t.id, "name": t.name, "status": wo.status, "window": wo.scheduled_window})
    out: dict[str, Any] = {"ticket_id": ticket.id, "status": ticket.status, "reopened": bool(detail and (detail.reopened_count or detail.sub_status == "reopened")),
                           "previous": previous, "candidates": [], "message": ""}
    from app.crm_core import fs_roster

    fs_roster.sync(db, access.tenant_id, force=True)
    db.commit()  # engineer records made for new roster members are kept - the trial visit below is not
    try:
        if fs_service.ticket_is_mobile(db, access.tenant_id, ticket):
            out["message"] = fs_service.MOBILE_NO_DISPATCH
            return out
        act = None
        for wo in db.query(WorkOrder).filter(WorkOrder.ticket_id == ticket.id, WorkOrder.status.in_(("unscheduled", "scheduled"))).order_by(WorkOrder.id.desc()):
            act = fs_service.ensure(db, wo)
            break
        if act is None:
            act = fs_service.create_activity(db, access.tenant_id, ticket_id=ticket.id)
        went = {p["technician_id"] for p in previous if p["status"] == "complete"}
        out["candidates"] = [{**c, "went_before": c["technician_id"] in went} for c in fs_schedule.rank(db, access.tenant_id, act.id)]
        if not out["candidates"]:
            p = fs_roster.policy(db, access.tenant_id)
            out["message"] = (f"No field engineers yet - give users the {' / '.join(p['positions'])} position or the {' / '.join(p['roles'])} role "
                              "(Admin -> Users)")
    except ValueError as exc:
        out["message"] = str(exc)
    finally:
        db.rollback()  # the trial visit used for ranking is not kept
    return out


class AssignIn(BaseModel):
    technician_id: int
    start: str = ""
    force: bool = False


@router.post("/tickets/{ticket_id}/assign")
def assign_technician(ticket_id: int, payload: AssignIn, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    return _intent(db, access, "INT-12", {"ticket_id": ticket_id, "technician": str(payload.technician_id), "start": payload.start,
                                          "force": payload.force}, f"Send a technician to ticket {ticket_id}")


class ReopenIn(BaseModel):
    reason: str = ""
    technician_id: int | None = None
    start: str = ""
    force: bool = False


@router.post("/tickets/{ticket_id}/reopen")
def reopen_ticket(ticket_id: int, payload: ReopenIn, db: Session = Depends(get_db), access: Access = Depends(_OPS)) -> dict[str, Any]:
    """Reopen (with why) - and, when an engineer is chosen, book them for it straight away. The reopen stands even when
    the booking can't be made; the answer says why."""
    if not payload.reason.strip():
        raise HTTPException(400, "Say why the ticket is reopened")
    out = {"reopened": _intent(db, access, "INT-96", {"ticket_id": ticket_id, "ticket_action": "reopen", "reopen_reason": payload.reason.strip()},
                               f"Reopen ticket {ticket_id}")}
    if payload.technician_id:
        try:
            out["visit"] = _intent(db, access, "INT-12", {"ticket_id": ticket_id, "technician": str(payload.technician_id), "start": payload.start,
                                                          "force": payload.force}, f"Send a technician to reopened ticket {ticket_id}")
        except HTTPException as exc:
            out["visit_error"] = exc.detail
    return out


@router.get("/channels")
def channels_status(access: Access = Depends(_OPS)) -> dict[str, Any]:
    return notification_channels.status()
