"""Who the field engineers are - the people, not a list typed into Field Service.

A field engineer is an active user of the organization who holds one of the field engineer POSITIONS (by default
"Installer Engineer") and/or one of the field engineer ROLES (by default "Network Team") - Admin -> Users / Roles /
Positions. Names match case-insensitively, and a longer name counts ("Installer Engineer - North"). Whether a
position OR a role is enough, or BOTH are needed, is the "match" setting (comm settings "field_engineers").

sync() keeps the engineer records (technicians) in step with that, every time engineers are looked up:
  - each such user has their engineer record (made when first seen; their skills, region and hours are kept on it);
  - anyone else - someone who left the position or role, or an engineer recorded without a user (the old sample
    ones: "Dev Prakash", "Simran Kaur", "general") - is RETIRED: never offered, never picked, never bookable; the
    visits they did keep their name; visits still booked on them and not started go back to "unscheduled" so a real
    engineer can take them.

Both ways engineers are sent use only this roster: installation and test visits of an order (Fulfillment -> Field
Service dispatch) and visits for a ticket (INT-12, the ticket's "Assign technician").
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.assurance import Technician, TechnicianAssignment, WorkOrder
from app.models.auth import User
from app.timeutils import utcnow

RETIRED = "retired"
_SYNCED = "fs_roster_synced"


def _norm(text: str | None) -> str:
    """Lower case, single spaces, and one word for install / installer / installation ("Installation Engineer" is an
    "Installer Engineer"), engineer / engineers, technician / technicians."""
    s = re.sub(r"\s+", " ", (text or "").strip().lower())
    s = re.sub(r"\binstall(?:er|ers|ation|ations|s)?\b", "install", s)
    return re.sub(r"\b(engineer|technician)s\b", r"\1", s)


def held(db: Session, tenant_id: int, user_id: int) -> dict[str, list[str]]:
    """The active positions and roles this user holds - to say why they are (not) on the roster."""
    from app.models.lifecycle import Position, PositionMember
    from app.models.org import AppRole, UserAppRole

    positions = [p.name for _, p in db.query(PositionMember, Position).join(Position, Position.id == PositionMember.position_id)
                 .filter(Position.tenant_id == tenant_id, Position.is_active.is_(True), PositionMember.user_id == user_id)]
    roles = [r.name for _, r in db.query(UserAppRole, AppRole).join(AppRole, AppRole.id == UserAppRole.role_id)
             .filter(AppRole.tenant_id == tenant_id, AppRole.is_active.is_(True), UserAppRole.user_id == user_id)]
    return {"positions": sorted(set(positions)), "roles": sorted(set(roles))}


def _matches(name: str, wanted: list[str]) -> bool:
    n = _norm(name)
    return any(w and (n == w or w in n) for w in (_norm(x) for x in wanted))


def policy(db: Session, tenant_id: int) -> dict[str, Any]:
    from app.crm_core import comm_service

    p = comm_service.settings(db, tenant_id).get("field_engineers") or {}
    return {"positions": [str(x) for x in p.get("positions") or [] if str(x).strip()],
            "roles": [str(x) for x in p.get("roles") or [] if str(x).strip()],
            "match": "both" if p.get("match") == "both" else "either"}


def save_policy(db: Session, tenant_id: int, data: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import comm_service

    current = policy(db, tenant_id)
    new = {"positions": [str(x).strip() for x in data.get("positions", current["positions"]) if str(x).strip()],
           "roles": [str(x).strip() for x in data.get("roles", current["roles"]) if str(x).strip()],
           "match": "both" if data.get("match", current["match"]) == "both" else "either"}
    if not new["positions"] and not new["roles"]:
        raise ValueError("Name at least one position or role that field engineers hold")
    comm_service.save_settings(db, tenant_id, {"field_engineers": new})
    db.info.pop((_SYNCED, tenant_id), None)
    return roster(db, tenant_id)


def eligible(db: Session, tenant_id: int) -> dict[int, dict[str, Any]]:
    """{user_id: {"user", "positions", "roles"}} - the users who are field engineers now."""
    from app.models.lifecycle import Position, PositionMember
    from app.models.org import AppRole, UserAppRole

    p = policy(db, tenant_id)
    by_position: dict[int, list[str]] = {}
    for member, position in (db.query(PositionMember, Position).join(Position, Position.id == PositionMember.position_id)
                             .filter(Position.tenant_id == tenant_id, Position.is_active.is_(True))):
        if _matches(position.name, p["positions"]):
            by_position.setdefault(member.user_id, []).append(position.name)
    by_role: dict[int, list[str]] = {}
    for link, role in (db.query(UserAppRole, AppRole).join(AppRole, AppRole.id == UserAppRole.role_id)
                       .filter(AppRole.tenant_id == tenant_id, AppRole.is_active.is_(True))):
        if _matches(role.name, p["roles"]):
            by_role.setdefault(link.user_id, []).append(role.name)
    ids = (set(by_position) & set(by_role)) if p["match"] == "both" else (set(by_position) | set(by_role))
    users = {u.id: u for u in db.query(User).filter(User.tenant_id == tenant_id, User.is_active.is_(True), User.id.in_(ids or {0}))}
    return {uid: {"user": u, "positions": by_position.get(uid, []), "roles": by_role.get(uid, [])} for uid, u in users.items()}


def _release(db: Session, tech: Technician) -> int:
    """Visits booked on an engineer who is no longer one, not started yet: back to unscheduled."""
    from app.models.field_service import FsActivity

    released = 0
    for a in db.query(TechnicianAssignment).filter(TechnicianAssignment.technician_id == tech.id).all():
        wo = db.get(WorkOrder, a.work_order_id)
        if wo is None or wo.status not in ("scheduled", "unscheduled"):
            continue
        db.delete(a)
        act = db.query(FsActivity).filter(FsActivity.work_order_id == wo.id).first()
        if act is not None:
            act.planned_start = act.planned_end = None
            act.locked = False
        wo.status, wo.scheduled_window = "unscheduled", "not scheduled yet"
        released += 1
    return released


def sync(db: Session, tenant_id: int, force: bool = False) -> dict[str, Any]:
    """The engineer records in step with who holds the position / role (once per session unless forced)."""
    key = (_SYNCED, tenant_id)
    if db.info.get(key) and not force:
        return db.info[key]
    people = eligible(db, tenant_id)
    techs = db.query(Technician).filter(Technician.tenant_id == tenant_id).all()
    by_user = {t.user_id: t for t in techs if t.user_id}
    added, rejoined, retired, released = [], [], [], 0
    for uid, who in people.items():
        tech = by_user.get(uid)
        if tech is None:
            tech = Technician(tenant_id=tenant_id, name=who["user"].name or who["user"].email, skills="", region="ALL", status="available", user_id=uid)
            db.add(tech)
            added.append(tech.name)
        elif tech.status == RETIRED:
            tech.status = "available"
            rejoined.append(tech.name)
        if who["user"].name and tech.name != who["user"].name:
            tech.name = who["user"].name
    for tech in techs:
        if (tech.user_id is None or tech.user_id not in people) and tech.status != RETIRED:
            tech.status = RETIRED
            retired.append(tech.name)
            released += _release(db, tech)
    db.flush()
    out = {"added": added, "rejoined": rejoined, "retired": retired, "visits_released": released, "at": str(utcnow())}
    db.info[key] = out
    return out


def active(db: Session, tenant_id: int):
    """The query of engineers who may be sent - after a sync."""
    sync(db, tenant_id)
    return db.query(Technician).filter(Technician.tenant_id == tenant_id, Technician.status != RETIRED, Technician.user_id.isnot(None))


def roster(db: Session, tenant_id: int) -> dict[str, Any]:
    """The policy, who is on the roster (and why), and who was retired from it."""
    last = sync(db, tenant_id, force=True)
    people = eligible(db, tenant_id)
    on = [{"technician_id": t.id, "user_id": t.user_id, "name": t.name, "email": people[t.user_id]["user"].email,
           "positions": people[t.user_id]["positions"], "roles": people[t.user_id]["roles"], "status": t.status}
          for t in active(db, tenant_id).order_by(Technician.name) if t.user_id in people]
    off = [{"technician_id": t.id, "name": t.name, "had_user": t.user_id is not None}
           for t in db.query(Technician).filter(Technician.tenant_id == tenant_id, Technician.status == RETIRED).order_by(Technician.name)]
    return {"policy": policy(db, tenant_id), "engineers": on, "retired": off, "last_sync": last}
