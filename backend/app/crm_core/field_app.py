"""The mobile app for sales executives and field delivery agents - the fewest fields, big buttons, works offline.

Nothing here has rules of its own: every entry is made the way the desktop makes it.

    sales    my leads (owned or raised by me) and a search over every lead I may see; a new lead in one screen - Add a
             prospect (INT-15) then Generate a lead (INT-46), so the tenant's page rules, flows and approvals all apply -
             placed on the map where the phone is, with the visit logged; a visit / call / meeting on a lead (its time,
             and the km from the salesperson's base measured on the map - lead_tracking_service.log_work)
    field    my jobs (the engineer record of the signed-in user - fs_roster): today, coming up, done today; on the way /
             arrived / leaving stamped from the phone against the site's geo-fence (gis_service.stamp); steps, parts
             used, expenses; finished as the job's own step - Complete for a service visit, INT-26 / 27 / 28 for an
             order's installation / connectivity test / acceptance letter, so the order moves on
    sync     every change comes in as one entry with the phone's own reference (client_ref); an entry sent again (a
             phone back online re-sending its queue) is answered from field_app_submissions, never saved twice

The page's fields: only what the tenant's prospect / lead page makes mandatory (page_service), beyond name, mobile and
product - nothing else is asked.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any, Callable

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crm_core import access_service, fs_roster, page_service
from app.crm_core import fs_service as fs
from app.crm_core import lead_tracking_service as lts
from app.crm_core.access_service import Access
from app.models.auth import User, UserRole
from app.models.crm import Lead, Party
from app.models.field_app import FieldAppSubmission
from app.timeutils import utcnow

SALES_PAGES = ("pipeline",)
FIELD_PAGES = ("field",)
LEAD_SOURCE = "field_visit"
VISIT_KINDS = ("visit", "call", "meeting", "demo")
# filled by the app itself - never asked again as an "extra" field
_ASKED = {"party": {"name", "phone", "email", "segment"}, "lead": {"source", "region", "requirement_summary"}}
FULFILLMENT_CLOSE = {"installation": "INT-26", "connectivity_test": "INT-27", "acceptance_letter": "INT-28"}


def _text(value: Any, limit: int = 400) -> str:
    return " ".join(str(value or "").split())[:limit]


def _num(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def _run_intent(db: Session, user: User, access: Access, code: str, entities: dict[str, Any], text: str) -> dict[str, Any]:
    from app.capabilities import service

    return service("intents.run")(db, user, access, code, {k: v for k, v in entities.items() if v not in (None, "", {}, [])}, text)


# ------------------------------------------------------------------ who am I

def technician_of(db: Session, tenant_id: int, user: User):
    from app.models.assurance import Technician

    return fs_roster.active(db, tenant_id).filter(Technician.user_id == user.id).first()


def me(db: Session, tenant_id: int, user: User, access: Access) -> dict[str, Any]:
    sales = any(p in access.pages for p in SALES_PAGES)
    field = any(p in access.pages for p in FIELD_PAGES)
    tech = technician_of(db, tenant_id, user)
    return {
        "user_id": user.id, "name": user.name or user.email, "can_change": user.role in (UserRole.admin, UserRole.agent),
        "sales": sales, "field": field and (tech is not None or user.role == UserRole.admin), "field_page": field,
        "technician_id": tech.id if tech else None,
        "field_note": None if field and (tech or user.role == UserRole.admin) else _why_not_field(db, tenant_id, user, field, tech is not None),
    }


def _why_not_field(db: Session, tenant_id: int, user: User, page: bool, on_roster: bool) -> str:
    """Exactly what is missing for the Jobs tab: the Field Service page on a role, a place on the engineer roster, or both."""
    p = fs_roster.policy(db, tenant_id)
    mine = fs_roster.held(db, tenant_id, user.id)
    has = "; ".join(x for x in (f"positions: {', '.join(mine['positions'])}" if mine["positions"] else "",
                                f"roles: {', '.join(mine['roles'])}" if mine["roles"] else "") if x) or "no position or role"
    wants = f" {'and' if p['match'] == 'both' else 'or'} ".join(x for x in (
        f"the position {' / '.join(p['positions'])}" if p["positions"] else "", f"the role {' / '.join(p['roles'])}" if p["roles"] else "") if x)
    parts = []
    if not page:
        parts.append("None of your roles opens the Field Service page - an administrator adds it to your role (Administration → Roles)")
    if not on_roster:
        parts.append(f"You aren't on the field engineer roster: it takes people with {wants}, and you hold {has}. An administrator can add "
                     "your position or role to the roster (Field Service → Setup → Who the field engineers are → Change)")
    return ". ".join(parts) + "."


# ------------------------------------------------------------------ sales

def _segment(value: Any) -> str | None:
    s = str(value or "").strip().upper()
    return s if s in page_service.SEGMENTS else None


def form(db: Session, tenant_id: int, segment: str | None) -> dict[str, Any]:
    """What a new lead asks: products to pick from, sources, and only the fields the tenant made mandatory."""
    from app.models.catalog import OfferingStatus, ProductOffering

    seg = _segment(segment)
    products = [n for (n,) in db.query(ProductOffering.name).filter(ProductOffering.tenant_id == tenant_id, ProductOffering.status != OfferingStatus.retired)
                .order_by(ProductOffering.name).all()]
    source = next((f for f in page_service.catalog(db, tenant_id, "lead", seg) if f["key"] == "source"), None)
    sources = [s.strip() for s in str((source or {}).get("allowed_values") or "").split(",") if s.strip()]
    return {"segment": seg, "products": sorted(set(products)), "sources": sources, "default_source": LEAD_SOURCE,
            "party_fields": required_fields(db, tenant_id, "party", seg), "lead_fields": required_fields(db, tenant_id, "lead", seg)}


def required_fields(db: Session, tenant_id: int, entity_type: str, segment: str | None) -> list[dict[str, Any]]:
    """The fields this tenant's page makes mandatory, beyond what the app asks anyway."""
    try:
        shown = page_service.page(db, tenant_id, entity_type, segment)
        catalog = {f["key"]: f for f in page_service.catalog(db, tenant_id, entity_type, segment)}
    except Exception:  # noqa: BLE001 - no page set up: nothing extra is asked
        return []
    out, seen = [], set(_ASKED.get(entity_type, set()))
    for section in shown["layout"]["sections"]:
        for placed in section["fields"]:
            key = placed.get("key")
            if not key or key in seen or not placed.get("mandatory") or placed.get("hidden"):
                continue
            f = catalog.get(key) or {}
            if f.get("data_type") == "joined":
                continue
            seen.add(key)
            label = placed.get("label") or (f.get("labels") or {}).get(segment or "") or f.get("label") or key
            options = [v.strip() for v in str(f.get("allowed_values") or "").split(",") if v.strip()]
            out.append({"key": key, "label": label, "data_type": f.get("data_type") or "text", "options": options})
    return out


def _lead_row(book: Any, lead: Lead, now: dt.datetime) -> dict[str, Any]:
    out = book.outcome(lead, now)
    g = book.geo.get(lead.id)
    work = book.work.get(lead.id, [])
    party = lead.party
    return {
        "id": lead.id, "customer": party.name if party else "", "phone": party.phone if party else None,
        "product": lead.interested_offering_name, "status": out["status"], "stage": out["stage"],
        "place": ", ".join(p for p in ((g.locality, g.city) if g else ()) if p) or None,
        "lat": g.lat if g else None, "lon": g.lon if g else None,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
        "last_touch": work[-1].worked_at.isoformat() if work else None, "touches": len(work),
    }


def my_leads(db: Session, tenant_id: int, user: User, access: Access, q: str = "", limit: int = 60) -> dict[str, Any]:
    """Mine (owned or raised by me) - or, with a search, every lead I may see whose customer matches."""
    from app.models.lifecycle import EntityRecordMeta

    query = access_service.apply(db.query(Lead).filter(Lead.tenant_id == tenant_id), Lead, db, access, "lead")
    term = _text(q, 80)
    if term:
        like = f"%{term}%"
        query = query.join(Party, Party.id == Lead.party_id).filter(or_(Party.name.ilike(like), Party.phone.ilike(like)))
    else:
        owned = db.query(EntityRecordMeta.entity_id).filter(EntityRecordMeta.tenant_id == tenant_id, EntityRecordMeta.entity_type == "lead",
                                                            EntityRecordMeta.owner_user_id == user.id)
        conds = [Lead.sys_created_by == user.id, Lead.id.in_(owned)]
        if user.name:
            conds.append(Lead.owner_name == user.name)
        query = query.filter(or_(*conds))
    leads = query.order_by(Lead.created_at.desc()).limit(400).all()
    book = lts._Book(db, tenant_id, leads)
    if not term:  # owned now - a lead handed over to someone else is theirs
        leads = [l for l in leads if book.current_owner(l) == user.id or (book.current_owner(l) is None and getattr(l, "sys_created_by", None) == user.id)]
    now = utcnow()
    rows = [_lead_row(book, l, now) for l in leads]
    live = {"open": 0, "converted": 1}
    rows.sort(key=lambda r: (live.get(r["status"], 2), -(dt.datetime.fromisoformat(r["last_touch"] or r["created_at"] or "1970-01-01").timestamp())))
    today = now.date()
    mine_today = [w for ws in book.work.values() for w in ws if w.user_id == user.id and w.worked_at.date() == today]
    return {
        "leads": rows[:limit], "total": len(rows),
        "today": {"touches": len(mine_today), "minutes": sum(w.minutes for w in mine_today),
                  "new": sum(1 for l in leads if l.created_at and l.created_at.date() == today and getattr(l, "sys_created_by", None) == user.id),
                  "open": sum(1 for r in rows if r["status"] in ("open", "converted"))},
    }


def lead_detail(db: Session, tenant_id: int, user: User, access: Access, lead_id: int) -> dict[str, Any]:
    lead = lts._lead(db, tenant_id, lead_id)
    if not access_service.can_see(db, access, "lead", lead.id):
        raise LookupError("Lead not found")
    book = lts._Book(db, tenant_id, [lead])
    row = _lead_row(book, lead, utcnow())
    work = list(reversed(book.work.get(lead.id, [])))[:8]
    names = lts._names(db, {w.user_id for w in work})
    row["email"] = lead.party.email if lead.party else None
    row["work"] = [{"kind": w.kind, "minutes": w.minutes, "km": w.travel_km, "notes": w.notes, "at": w.worked_at.isoformat() if w.worked_at else None,
                    "by": names.get(w.user_id, "")} for w in work]
    return row


def _place_lead(db: Session, tenant_id: int, lead: Lead, data: dict[str, Any], replace: bool) -> bool:
    lat, lon = _num(data.get("lat")), _num(data.get("lon"))
    area = _text(data.get("area"), 80)
    if lat is None or lon is None:
        if area and replace:
            lts.set_geo(db, tenant_id, lead, {"city": area})
            return True
        return False
    from app.models.lead_tracking import LeadGeo

    g = db.query(LeadGeo).filter(LeadGeo.lead_id == lead.id).first()
    if g is not None and g.lat is not None and not replace:
        return False
    lts.set_geo(db, tenant_id, lead, {"lat": lat, "lon": lon, **({"city": area} if area else {})})
    return True


def _visit(db: Session, tenant_id: int, user: User, lead: Lead, data: dict[str, Any]) -> dict[str, Any]:
    """Log the work; a visit's km measured from the salesperson's base - when it can't be, the time is still kept."""
    kind = data.get("kind") if data.get("kind") in VISIT_KINDS else "visit"
    minutes = int(_num(data.get("minutes")) or 0)
    km = _num(data.get("km"))
    entry: dict[str, Any] = {"kind": kind, "minutes": minutes, "notes": _text(data.get("notes"), 2000)}
    if kind == "visit":
        entry["travel_mode"] = data.get("travel_mode") or "car"
        if km is not None:
            entry["travel_km"] = km
    else:
        entry["travel_mode"] = "none"
    if entry.get("travel_mode") == "none" and not minutes:
        entry["minutes"] = minutes = 5
    try:
        with db.begin_nested():
            return lts.log_work(db, tenant_id, lead, user, entry)
    except ValueError as exc:
        if not str(exc).startswith("Travel distance") or not minutes:
            raise
        out = lts.log_work(db, tenant_id, lead, user, {**entry, "travel_mode": "none"})
        out["warning"] = f"Km not counted - {str(exc).split(': ', 1)[-1]}"
        return out


def new_lead(db: Session, tenant_id: int, user: User, access: Access, data: dict[str, Any]) -> dict[str, Any]:
    name = _text(data.get("name"), 200)
    if not name:
        raise ValueError("Name is required")
    segment = _segment(data.get("segment"))
    party_extra = {k: v for k, v in (data.get("party_fields") or {}).items() if v not in (None, "") and k not in _ASKED["party"]}
    lead_extra = {k: v for k, v in (data.get("lead_fields") or {}).items() if v not in (None, "") and k not in _ASKED["lead"]}
    notes = _text(data.get("notes"), 2000)
    prospect = _run_intent(db, user, access, "INT-15", {"name": name, "phone": _text(data.get("phone"), 50) or None,
                                                       "email": _text(data.get("email"), 200) or None, "segment": segment,
                                                       "details": party_extra}, f"Add a prospect: {name} (mobile)")
    party_id = prospect.get("party_id")
    if not party_id:
        raise ValueError("The prospect wasn't added")
    product = _text(data.get("product"), 200)
    lead_out = _run_intent(db, user, access, "INT-46", {
        "party_id": party_id, "products": [{"offering_name": product, "quantity": 1}] if product else [],
        "source": _text(data.get("source"), 100) or LEAD_SOURCE,
        "details": {**lead_extra, **({"requirement_summary": notes} if notes else {})},
    }, f"Generate a lead for {name} (mobile)")
    lead_id = lead_out.get("lead_id")
    if not lead_id:
        raise ValueError("The lead wasn't generated")
    lead = lts._lead(db, tenant_id, lead_id)
    placed = _place_lead(db, tenant_id, lead, data, replace=True)
    out: dict[str, Any] = {"lead_id": lead.id, "party_id": party_id, "status": lead.status.value, "placed": placed,
                           "message": f"Lead #{lead.id} for {name} saved"}
    minutes = int(_num(data.get("minutes")) or 0)
    if data.get("met") is not False and minutes > 0:
        out["visit"] = _visit(db, tenant_id, user, lead, {"kind": "visit", "minutes": minutes, "notes": notes, "travel_mode": data.get("travel_mode")})
        if out["visit"].get("warning"):
            out["warning"] = out["visit"]["warning"]
    return out


def log_visit(db: Session, tenant_id: int, user: User, access: Access, data: dict[str, Any]) -> dict[str, Any]:
    lead = lts._lead(db, tenant_id, int(data.get("lead_id") or 0))
    if not access_service.can_see(db, access, "lead", lead.id):
        raise LookupError("Lead not found")
    if data.get("kind", "visit") == "visit":
        _place_lead(db, tenant_id, lead, data, replace=False)  # at the customer's site: a lead not yet on the map is placed here
    out = _visit(db, tenant_id, user, lead, data)
    out["message"] = f"{out.get('kind_label', 'Visit')} logged on lead #{lead.id}"
    return out


# ------------------------------------------------------------------ field

def _my_job(db: Session, tenant_id: int, user: User, activity_id: int):
    act, wo = fs.activity(db, tenant_id, int(activity_id))
    tech = fs.assigned_technician(db, wo) if wo else None
    mine = technician_of(db, tenant_id, user)
    if user.role != UserRole.admin and (tech is None or mine is None or tech.id != mine.id):
        raise LookupError("That job isn't assigned to you")
    return act, wo


def _stamp(db: Session, tenant_id: int, user: User, act: Any, event: str, data: dict[str, Any]) -> dict[str, Any] | None:
    from app.crm_core import gis_service

    lat, lon = _num(data.get("lat")), _num(data.get("lon"))
    if lat is None or lon is None:
        return None
    try:
        with db.begin_nested():
            s = gis_service.stamp(db, tenant_id, user.id, act, event, lat, lon, _num(data.get("accuracy")) or 0.0)
        return {"event": event, "inside": s.inside, "distance_m": s.distance_m}
    except ValueError:
        return None  # a bad position never stops the job


def _stage(db: Session, act: Any, status: str) -> str:
    """Where the engineer is with the job: planned / on_the_way / on_site / done - an order's job from its geo stamps."""
    if status in ("complete", "cancelled"):
        return "done"
    if status in ("en_route", "on_site"):
        return "on_the_way" if status == "en_route" else "on_site"
    from app.models.gis import GeoStamp

    last = db.query(GeoStamp).filter(GeoStamp.activity_id == act.id).order_by(GeoStamp.id.desc()).first()
    return {"en_route": "on_the_way", "arrived": "on_site"}.get(last.event if last else "", "planned")


def _job_row(db: Session, tenant_id: int, row: dict[str, Any]) -> dict[str, Any]:
    party = db.get(Party, row["party_id"]) if row.get("party_id") else None
    act, _ = fs.activity(db, tenant_id, row["id"])
    return {k: row.get(k) for k in ("id", "work_order_id", "kind", "subject", "category", "priority", "priority_label", "party_name", "address",
                                    "planned_start", "planned_end", "status", "steps_done", "steps_total", "late", "asset_label", "order_id")} | {
        "phone": party.phone if party else None, "stage": _stage(db, act, row["status"]), "closes_order": row.get("close_intent") is not None}


def my_jobs(db: Session, tenant_id: int, user: User) -> dict[str, Any]:
    tech = technician_of(db, tenant_id, user)
    if tech is None:
        return {"technician": None, "today": [], "upcoming": [], "done": []}
    rows = fs.activities(db, tenant_id, "all", tech.id)
    today = utcnow().date()
    out: dict[str, list] = {"today": [], "upcoming": [], "done": []}
    for r in rows:
        day = r["planned_start"].date() if r.get("planned_start") else None
        if r["status"] in ("complete", "cancelled"):
            if (r.get("actual_end") or r.get("planned_start") or dt.datetime.min).date() == today:
                out["done"].append(_job_row(db, tenant_id, r))
        elif day is None or day <= today:
            out["today"].append(_job_row(db, tenant_id, r))  # today's, and anything overdue or not yet given a time
        else:
            out["upcoming"].append(_job_row(db, tenant_id, r))
    out["upcoming"] = out["upcoming"][:15]
    return {"technician": {"id": tech.id, "name": tech.name}, **out}


def job_detail(db: Session, tenant_id: int, user: User, activity_id: int) -> dict[str, Any]:
    from app.crm_core import gis_service

    act, wo = _my_job(db, tenant_id, user, activity_id)
    full = fs.activity_out(db, act, full=True)
    party = db.get(Party, act.party_id) if act.party_id else None
    site = gis_service.activity_site(db, tenant_id, act)
    trunk = full.get("trunk") or {}
    return {
        **{k: full.get(k) for k in ("id", "work_order_id", "kind", "subject", "category", "priority_label", "party_name", "address", "planned_start",
                                    "planned_end", "status", "steps", "items", "instructions", "description", "asset_label", "order_id", "parts",
                                    "expenses", "resolution_code", "signature", "notes", "late", "due_at")},
        "phone": party.phone if party else None, "stage": _stage(db, act, full["status"]),
        "site": {"lat": site.lat, "lon": site.lon} if site is not None else None,
        "closes": FULFILLMENT_CLOSE.get(wo.kind) if wo else None,
        "trunk": [{"product_name": l["product_name"], "available": l.get("available", l.get("on_hand"))}
                  for l in trunk.get("levels", []) if l.get("status") == "good"],
    }


def job_status(db: Session, tenant_id: int, user: User, access: Access, data: dict[str, Any]) -> dict[str, Any]:
    act, wo = _my_job(db, tenant_id, user, data.get("activity_id") or 0)
    status = str(data.get("status") or "")
    if status not in ("en_route", "on_site"):
        raise ValueError("Status is en_route or on_site")
    # an order's job keeps the order's own status - only the stamp is kept; "on the way" once on site changes nothing
    if wo.kind not in fs.FULFILLMENT_KINDS and wo.status != status and not (status == "en_route" and wo.status != "scheduled"):
        fs.set_status(db, tenant_id, act.id, status)
    stamp = _stamp(db, tenant_id, user, act, "arrived" if status == "on_site" else "en_route", data)
    if wo.kind in fs.FULFILLMENT_KINDS and stamp is None:
        raise ValueError("Turn on location - an order's job records where you are when you set off and arrive")
    out = {"activity_id": act.id, "stage": "on_site" if status == "on_site" else "on_the_way", "stamp": stamp}
    if stamp and stamp["event"] == "arrived" and stamp["inside"] is False:
        out["warning"] = f"You're {round((stamp['distance_m'] or 0))} m from the site on the map - it's recorded as outside the site's fence"
    return out


def job_step(db: Session, tenant_id: int, user: User, access: Access, data: dict[str, Any]) -> dict[str, Any]:
    act, _ = _my_job(db, tenant_id, user, data.get("activity_id") or 0)
    text = str(data.get("text") or "").strip()
    steps = fs._j(act.steps_json, [])
    if not any(s.get("text") == text for s in steps):
        raise ValueError("That step isn't on the job any more")
    fs.set_steps(db, tenant_id, act.id, [{**s, "done": bool(data.get("done"))} if s.get("text") == text else s for s in steps])
    return {"activity_id": act.id, "text": text, "done": bool(data.get("done"))}


def job_part(db: Session, tenant_id: int, user: User, access: Access, data: dict[str, Any]) -> dict[str, Any]:
    act, _ = _my_job(db, tenant_id, user, data.get("activity_id") or 0)
    name = _text(data.get("product_name"), 200)
    if not name:
        raise ValueError("Which part?")
    qty = max(_num(data.get("quantity")) or 1, 1)
    fs.use_part(db, tenant_id, act.id, name, qty, None, None, _text(data.get("serial_number"), 100))
    return {"activity_id": act.id, "message": f"{qty:g} × {name} used"}


def job_expense(db: Session, tenant_id: int, user: User, access: Access, data: dict[str, Any]) -> dict[str, Any]:
    act, _ = _my_job(db, tenant_id, user, data.get("activity_id") or 0)
    amount = _num(data.get("amount")) or 0
    if amount <= 0:
        raise ValueError("Enter the amount")
    fs.add_expense(db, tenant_id, act.id, str(data.get("kind") or "other"), amount, None, _text(data.get("note"), 400))
    return {"activity_id": act.id, "message": "Expense added"}


def job_finish(db: Session, tenant_id: int, user: User, access: Access, data: dict[str, Any]) -> dict[str, Any]:
    act, wo = _my_job(db, tenant_id, user, data.get("activity_id") or 0)
    if wo.status in ("complete", "cancelled"):
        return {"activity_id": act.id, "message": f"The job is already {wo.status}"}
    notes, signature = _text(data.get("notes"), 2000), _text(data.get("signature"), 200)
    _stamp(db, tenant_id, user, act, "departed", data)
    code = FULFILLMENT_CLOSE.get(wo.kind)
    if code == "INT-26":
        _run_intent(db, user, access, code, {"work_order_id": wo.id, "technical_parameters": notes}, f"Close the installation work order {wo.id} (mobile)")
    elif code == "INT-27":
        if not signature:
            raise ValueError("Who signed for the tested service? Enter the customer's name")
        _run_intent(db, user, access, code, {"work_order_id": wo.id, "signature": signature}, f"Close the connectivity test work order {wo.id} (mobile)")
    elif code == "INT-28":
        _run_intent(db, user, access, code, {"work_order_id": wo.id, "document_ref": _text(data.get("document_ref"), 200) or None},
                    f"Close the acceptance letter work order {wo.id} (mobile)")
    else:
        fs.complete(db, tenant_id, act.id, _text(data.get("resolution_code"), 100), notes, signature)
    return {"activity_id": act.id, "message": "Job closed" + (" - the order moves on" if code else "")}


# ------------------------------------------------------------------ sync

Handler = Callable[[Session, int, User, Access, dict[str, Any]], dict[str, Any]]
HANDLERS: dict[str, tuple[tuple[str, ...], Handler]] = {
    "lead.new": (SALES_PAGES, new_lead),
    "lead.visit": (SALES_PAGES, log_visit),
    "job.status": (FIELD_PAGES, job_status),
    "job.step": (FIELD_PAGES, job_step),
    "job.part": (FIELD_PAGES, job_part),
    "job.expense": (FIELD_PAGES, job_expense),
    "job.finish": (FIELD_PAGES, job_finish),
}


def apply(db: Session, tenant_id: int, user: User, access: Access, client_ref: str, kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """One entry from the phone - made once: sent again, it answers what it answered the first time."""
    ref = str(client_ref or "").strip()[:64]
    if not ref:
        raise ValueError("The entry has no reference")
    done = db.query(FieldAppSubmission).filter(FieldAppSubmission.tenant_id == tenant_id, FieldAppSubmission.user_id == user.id,
                                               FieldAppSubmission.client_ref == ref).first()
    if done is not None:
        return {**json.loads(done.result_json or "{}"), "already": True}
    if kind not in HANDLERS:
        raise ValueError(f"Unknown entry '{kind}'")
    pages, handler = HANDLERS[kind]
    if not any(p in access.pages for p in pages):
        raise PermissionError("Your role doesn't include this - ask your administrator")
    if user.role not in (UserRole.admin, UserRole.agent):
        raise PermissionError("Your role can look but not change anything")
    out = handler(db, tenant_id, user, access, data if isinstance(data, dict) else {})
    try:
        with db.begin_nested():
            db.add(FieldAppSubmission(tenant_id=tenant_id, user_id=user.id, client_ref=ref, kind=kind, result_json=json.dumps(out, default=str)))
    except IntegrityError:  # the same entry, sent twice at once - the other one saved it
        pass
    return out
