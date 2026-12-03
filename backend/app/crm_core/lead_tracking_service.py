"""Lead effort, cost and geography - who works on a lead, for how long, what it costs, where it is, how it ends.

    owners       every salesperson who owned the lead and for how long (assignment history), from creation to close
    work         each call / meeting / site visit logged against the lead: minutes, travel km (measured on the map from the
                 salesperson's base to the lead's site, round trip, x ROAD_FACTOR - or entered), and its cost:
                 hours x hourly cost + km x rate per km + other expenses - priced when logged and kept
    outcome      open -> converted (an opportunity) -> won / lost, or rejected - "as of" any date, from the state history
    geography    country / state / district / city / locality / PIN of the lead, from the customer's address, the GIS
                 (the operator's own, through the Integration Hub) or typed in
    report       every lead "as of" a date, grouped by any of those (or territory, source, owner, month): counts, conversion,
                 win rate, pipeline and won value, hours, km, cost, cost per win, cycle time - and per salesperson
    payee stats  what the Performance Index reads for a salesperson's lead KPIs (conversion, cost per win, cost of sale,
                 cycle time) and the incentive's cost-of-sale deduction

Who a lead belongs to: its owner (Assign / hand over) - else the user named as its territory owner - else whoever created it.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from app.models.auth import User, UserRole
from app.models.crm import Lead, LeadStatus, Opportunity, Quote, QuoteStatus
from app.models.lead_tracking import TRAVEL_MODES, WORK_KINDS, LeadGeo, LeadWorkLog, SalesCostRate
from app.timeutils import utcnow

ROAD_FACTOR = 1.3  # road distance vs. straight line, for a visit measured on the map
NOT_SET = "Not set"
DIMENSIONS = {"country": "Country", "state": "State", "district": "District", "city": "City", "locality": "Locality",
              "postal_code": "PIN code", "territory": "Territory", "source": "Source", "owner": "Salesperson", "month": "Month created"}
GEO_LEVELS = ("country", "state", "district", "city", "locality")
CLOSED = ("won", "lost", "rejected")

# India: the first two digits of a PIN code -> the state (postal circle). Used when the address doesn't say.
_PIN_STATE = [
    (11, 11, "Delhi"), (12, 13, "Haryana"), (14, 16, "Punjab"), (17, 17, "Himachal Pradesh"), (18, 19, "Jammu & Kashmir"),
    (20, 28, "Uttar Pradesh"), (30, 34, "Rajasthan"), (36, 39, "Gujarat"), (40, 44, "Maharashtra"), (45, 48, "Madhya Pradesh"),
    (49, 49, "Chhattisgarh"), (50, 50, "Telangana"), (51, 53, "Andhra Pradesh"), (56, 59, "Karnataka"), (60, 64, "Tamil Nadu"),
    (67, 69, "Kerala"), (70, 74, "West Bengal"), (75, 77, "Odisha"), (78, 78, "Assam"), (79, 79, "North East"),
    (80, 80, "Bihar"), (81, 83, "Jharkhand"), (84, 85, "Bihar"),
]
# big cities -> their district, when the address has the city but not the district
_CITY_DISTRICT = {
    "bengaluru": "Bengaluru Urban", "bangalore": "Bengaluru Urban", "mysuru": "Mysuru", "mysore": "Mysuru", "mangaluru": "Dakshina Kannada",
    "mangalore": "Dakshina Kannada", "hubballi": "Dharwad", "hubli": "Dharwad", "mumbai": "Mumbai", "navi mumbai": "Thane", "thane": "Thane",
    "pune": "Pune", "nagpur": "Nagpur", "delhi": "New Delhi", "new delhi": "New Delhi", "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "noida": "Gautam Buddh Nagar", "chennai": "Chennai", "coimbatore": "Coimbatore", "hyderabad": "Hyderabad", "secunderabad": "Hyderabad",
    "kolkata": "Kolkata", "ahmedabad": "Ahmedabad", "surat": "Surat", "jaipur": "Jaipur", "lucknow": "Lucknow", "kochi": "Ernakulam",
    "cochin": "Ernakulam", "thiruvananthapuram": "Thiruvananthapuram", "bhubaneswar": "Khordha", "indore": "Indore", "bhopal": "Bhopal",
    "chandigarh": "Chandigarh", "visakhapatnam": "Visakhapatnam", "vijayawada": "NTR",
}


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def state_of_pin(pin: str) -> str:
    m = re.fullmatch(r"([1-9]\d)\d{4}", (pin or "").strip())
    if not m:
        return ""
    two = int(m.group(1))
    return next((s for lo, hi, s in _PIN_STATE if lo <= two <= hi), "")


def _lead(db: Session, tenant_id: int, lead_id: int) -> Lead:
    lead = db.get(Lead, int(lead_id))
    if lead is None or lead.tenant_id != tenant_id:
        raise LookupError("Lead not found")
    return lead


# ------------------------------------------------------------------ cost rates

def rate_out(r: SalesCostRate | None, user: User | None = None) -> dict[str, Any]:
    if r is None:
        return {"id": None, "user_id": user.id if user else None, "user_name": user.name if user else None, "hourly_cost": 0.0, "per_km": 0.0,
                "currency": "INR", "base_label": "", "base_lat": None, "base_lon": None, "set": False}
    return {"id": r.id, "user_id": r.user_id, "user_name": user.name if user else None, "hourly_cost": r.hourly_cost, "per_km": r.per_km,
            "currency": r.currency, "base_label": r.base_label, "base_lat": r.base_lat, "base_lon": r.base_lon, "set": True}


def _rates(db: Session, tenant_id: int) -> dict[int | None, SalesCostRate]:
    return {r.user_id: r for r in db.query(SalesCostRate).filter(SalesCostRate.tenant_id == tenant_id).all()}


def rate_for(db: Session, tenant_id: int, user_id: int | None) -> dict[str, Any]:
    """The person's own rates, with anything they don't set taken from the organisation's default."""
    rows = _rates(db, tenant_id)
    own, default = rows.get(user_id), rows.get(None)
    pick = lambda attr, empty: next((getattr(r, attr) for r in (own, default) if r is not None and getattr(r, attr) not in (None, empty)), None)  # noqa: E731
    return {"hourly_cost": pick("hourly_cost", 0.0) or 0.0, "per_km": pick("per_km", 0.0) or 0.0,
            "currency": (own or default).currency if (own or default) else "INR",
            "base_label": pick("base_label", "") or "", "base_lat": pick("base_lat", None), "base_lon": pick("base_lon", None),
            "from": "own" if own is not None else "default" if default is not None else "none"}


def _org_of(db: Session, user_ids: list[int]) -> dict[int, dict[str, list[str]]]:
    """Each user's positions and departments (the org chart) - for choosing whose rates to set together."""
    from app.models.lifecycle import Position, PositionMember
    from app.models.org import Department

    out: dict[int, dict[str, list[str]]] = {}
    for chunk in range(0, len(user_ids), 900):
        for uid, pos, dept in (db.query(PositionMember.user_id, Position.name, Department.name)
                               .join(Position, Position.id == PositionMember.position_id)
                               .outerjoin(Department, Department.id == Position.department_id)
                               .filter(PositionMember.user_id.in_(user_ids[chunk:chunk + 900] or [-1]))):
            o = out.setdefault(uid, {"positions": [], "departments": []})
            if pos and pos not in o["positions"]:
                o["positions"].append(pos)
            if dept and dept not in o["departments"]:
                o["departments"].append(dept)
    return out


def rates(db: Session, tenant_id: int) -> dict[str, Any]:
    rows = _rates(db, tenant_id)
    users = db.query(User).filter(User.tenant_id == tenant_id, User.is_active.is_(True), User.role.in_((UserRole.admin, UserRole.agent))) \
        .order_by(User.name).all()
    org = _org_of(db, [u.id for u in users])
    people = [{**rate_out(rows.get(u.id), u), "email": u.email, "role": u.role.value,
               **org.get(u.id, {"positions": [], "departments": []})} for u in users]
    return {"default": rate_out(rows.get(None)), "people": people}


def _user_by(db: Session, tenant_id: int, item: dict[str, Any]) -> User | None:
    """A user named in an import row: by id, e-mail or exact name."""
    q = db.query(User).filter(User.tenant_id == tenant_id)
    if item.get("user_id") not in (None, ""):
        try:
            return q.filter(User.id == int(item["user_id"])).first()
        except (TypeError, ValueError):
            return None
    if (item.get("email") or "").strip():
        return q.filter(User.email.ilike(str(item["email"]).strip())).first()
    if (item.get("name") or "").strip():
        hits = q.filter(User.name.ilike(str(item["name"]).strip())).limit(2).all()
        return hits[0] if len(hits) == 1 else None
    return None


def save_rates_bulk(db: Session, tenant_id: int, user_ids: list[int] | None = None, values: dict[str, Any] | None = None,
                    reset: bool = False, items: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Many people's rates at once - all or nothing:
      user_ids + values   the same hourly cost / per km / base for everyone chosen (only the values given change)
      user_ids + reset    they go back to the organisation's default
      items               an imported sheet: one row per person (user_id, e-mail or name; hourly_cost, per_km, base ...);
                          a row with no user is the default. Rows naming nobody known are reported, and nothing is saved."""
    changed, problems = 0, []
    if items:
        for n, item in enumerate(items, start=1):
            who = (item.get("email") or item.get("name") or item.get("user_id") or "")
            is_default = str(who).strip().lower() in ("", "default", "default (everyone)", "everyone")
            user = None if is_default else _user_by(db, tenant_id, item)
            if not is_default and user is None:
                problems.append(f"Row {n}: no single user is “{who}”")
                continue
            data = {k: item[k] for k in ("hourly_cost", "per_km", "base_label", "base_lat", "base_lon", "base_address", "currency")
                    if k in item and item[k] not in (None, "")}
            try:
                save_rate(db, tenant_id, data | {"user_id": user.id if user else None})
                changed += 1
            except ValueError as exc:
                problems.append(f"Row {n} ({who}): {exc}")
    else:
        ids = list(dict.fromkeys(int(i) for i in (user_ids or [])))
        if not ids:
            raise ValueError("Choose the people to change")
        found = {u.id for u in db.query(User.id).filter(User.tenant_id == tenant_id, User.id.in_(ids))}
        if len(found) != len(ids):
            raise ValueError("Some of those people aren't users of this organisation")
        if reset:
            changed = db.query(SalesCostRate).filter(SalesCostRate.tenant_id == tenant_id, SalesCostRate.user_id.in_(ids)) \
                .delete(synchronize_session=False)
        else:
            data = {k: v for k, v in (values or {}).items() if v not in (None, "")}
            if not data:
                raise ValueError("Give the hourly cost, the rate per km or the base to set")
            for uid in ids:
                save_rate(db, tenant_id, data | {"user_id": uid})
                changed += 1
    if problems:
        raise ValueError("Nothing was saved - " + "; ".join(problems[:10]) + (f" (and {len(problems) - 10} more)" if len(problems) > 10 else ""))
    db.flush()
    return {"changed": changed, **rates(db, tenant_id)}


def save_rate(db: Session, tenant_id: int, data: dict[str, Any]) -> dict[str, Any]:
    user_id = data.get("user_id")
    user = None
    if user_id is not None:
        user = db.get(User, int(user_id))
        if user is None or user.tenant_id != tenant_id:
            raise ValueError("No such user")
    r = db.query(SalesCostRate).filter(SalesCostRate.tenant_id == tenant_id,
                                       SalesCostRate.user_id.is_(None) if user_id is None else SalesCostRate.user_id == int(user_id)).first()
    if r is None:
        r = SalesCostRate(tenant_id=tenant_id, user_id=int(user_id) if user_id is not None else None)
        db.add(r)
    for key in ("hourly_cost", "per_km"):
        if data.get(key) is not None:
            if float(data[key]) < 0:
                raise ValueError(f"{key.replace('_', ' ')} can't be negative")
            setattr(r, key, round(float(data[key]), 2))
    if data.get("currency"):
        r.currency = str(data["currency"]).upper()[:3]
    if data.get("base_label") is not None:
        r.base_label = _clean(data["base_label"])[:200]
    for key, lo, hi in (("base_lat", -90, 90), ("base_lon", -180, 180)):
        if key in data:
            v = data[key]
            if v in (None, ""):
                setattr(r, key, None)
            elif not lo <= float(v) <= hi:
                raise ValueError("Latitude is -90..90 and longitude -180..180")
            else:
                setattr(r, key, float(v))
    if data.get("base_address") and (data.get("base_lat") in (None, "") or data.get("base_lon") in (None, "")):
        from app.crm_core import gis_service

        spot = gis_service.admin_area(db, tenant_id, str(data["base_address"]))
        if spot.get("lat") is None:
            raise ValueError("That address isn't on the map and the GIS doesn't know it - give the position")
        r.base_lat, r.base_lon = spot["lat"], spot["lon"]
        r.base_label = _clean(data.get("base_label")) or _clean(data["base_address"])[:200]
    db.flush()
    return rate_out(r, user)


# ------------------------------------------------------------------ geography

def geo_out(g: LeadGeo | None) -> dict[str, Any]:
    if g is None:
        return {k: "" for k in ("country", "state", "district", "city", "locality", "postal_code", "address")} | {"lat": None, "lon": None, "source": ""}
    return {"country": g.country, "state": g.state, "district": g.district, "city": g.city, "locality": g.locality, "postal_code": g.postal_code,
            "address": g.address, "lat": g.lat, "lon": g.lon, "source": g.source}


def _address_parts(db: Session, tenant_id: int, lead: Lead) -> dict[str, str]:
    """The customer's address, as parts: the site on the deal, the primary service address, the premises, the customer page."""
    from app.crm_core import feasibility_service, page_service
    from app.models.comms import CmAddress, CmPremise
    from app.models.crm import Party

    out: dict[str, str] = {}
    opp = lead.opportunity
    if opp is not None and opp.config is not None and (opp.config.site_address or "").strip():
        out["address"] = opp.config.site_address.strip()
    addr = (db.query(CmAddress).filter(CmAddress.tenant_id == tenant_id, CmAddress.party_id == lead.party_id)
            .order_by((CmAddress.kind == "service").desc(), CmAddress.is_primary.desc(), CmAddress.id.desc()).first())
    if addr is not None:
        out.setdefault("address", addr.standard_form or addr.raw or ", ".join(x for x in (addr.street, addr.city, addr.postal_code) if x))
        out |= {k: v for k, v in (("city", addr.city), ("state", addr.region), ("postal_code", addr.postal_code), ("country", addr.country)) if _clean(v)}
    else:
        premise = db.query(CmPremise).filter(CmPremise.tenant_id == tenant_id, CmPremise.party_id == lead.party_id).order_by(CmPremise.id.desc()).first()
        if premise is not None:
            out.setdefault("address", ", ".join(x for x in (premise.address, premise.city, premise.postal_code) if x))
            out |= {k: v for k, v in (("city", premise.city), ("state", premise.region), ("postal_code", premise.postal_code)) if _clean(v)}
        else:
            party = db.get(Party, lead.party_id)
            if party is not None:
                v = page_service.record_values(db, tenant_id, "party", party)
                for k, src in (("city", "city"), ("state", "state"), ("postal_code", "postal_code"), ("country", "country"), ("district", "district")):
                    if _clean(v.get(src)):
                        out[k] = _clean(v.get(src))
                if "address" not in out:
                    text, _ = feasibility_service.party_site(db, tenant_id, lead.party_id)
                    if text:
                        out["address"] = text
    if "postal_code" not in out:
        pin = re.findall(r"\b([1-9]\d{5})\b", out.get("address", ""))
        if pin:
            out["postal_code"] = pin[-1]
    return {k: _clean(v) for k, v in out.items() if _clean(v)}


def refresh_geo(db: Session, tenant_id: int, lead: Lead, force: bool = False) -> LeadGeo:
    """Where the lead is, from its address (+ the GIS). A location typed in by hand is kept unless forced."""
    from app.crm_core import gis_service

    g = db.query(LeadGeo).filter(LeadGeo.lead_id == lead.id).first()
    if g is None:
        g = LeadGeo(tenant_id=tenant_id, lead_id=lead.id)
        db.add(g)
    elif g.source == "manual" and not force:
        return g
    parts = _address_parts(db, tenant_id, lead)
    area = gis_service.admin_area(db, tenant_id, parts["address"]) if parts.get("address") else {}
    merged = {**{k: v for k, v in area.items() if k in gis_service.AREA_PARTS}, **parts}  # the customer's own address wins
    merged.setdefault("state", state_of_pin(merged.get("postal_code", "")))
    if not merged.get("country") and (merged.get("state") or re.fullmatch(r"[1-9]\d{5}", merged.get("postal_code", ""))):
        merged["country"] = "India"
    if not merged.get("district") and merged.get("city"):
        merged["district"] = _CITY_DISTRICT.get(merged["city"].lower(), "")
    for k in ("country", "state", "district", "city", "locality", "postal_code"):
        setattr(g, k, (merged.get(k) or "")[:120 if k == "locality" else 80])
    g.address = (parts.get("address") or "")[:400]
    g.lat, g.lon = area.get("lat"), area.get("lon")
    g.source = area.get("source", "address") if area else ("address" if parts else "")
    db.flush()
    return g


def geo_of(db: Session, tenant_id: int, lead: Lead) -> LeadGeo:
    return db.query(LeadGeo).filter(LeadGeo.lead_id == lead.id).first() or refresh_geo(db, tenant_id, lead)


def set_geo(db: Session, tenant_id: int, lead: Lead, data: dict[str, Any]) -> LeadGeo:
    g = db.query(LeadGeo).filter(LeadGeo.lead_id == lead.id).first() or LeadGeo(tenant_id=tenant_id, lead_id=lead.id)
    db.add(g)
    for k in ("country", "state", "district", "city", "locality", "postal_code", "address"):
        if data.get(k) is not None:
            setattr(g, k, _clean(data[k])[:400 if k == "address" else 80])
    for k, lo, hi in (("lat", -90, 90), ("lon", -180, 180)):
        if k in data:
            v = data[k]
            if v in (None, ""):
                setattr(g, k, None)
            elif not lo <= float(v) <= hi:
                raise ValueError("Latitude is -90..90 and longitude -180..180")
            else:
                setattr(g, k, float(v))
    g.source = "manual"
    db.flush()
    return g


# ------------------------------------------------------------------ work logs

def work_out(w: LeadWorkLog, names: dict[int, str]) -> dict[str, Any]:
    return {"id": w.id, "lead_id": w.lead_id, "user_id": w.user_id, "user_name": names.get(w.user_id, f"User #{w.user_id}"),
            "kind": w.kind, "kind_label": WORK_KINDS.get(w.kind, w.kind), "worked_at": w.worked_at.isoformat() if w.worked_at else None,
            "minutes": w.minutes, "hours": round(w.minutes / 60, 2), "travel_mode": w.travel_mode, "travel_km": w.travel_km,
            "distance_source": w.distance_source, "labour_cost": w.labour_cost, "travel_cost": w.travel_cost, "other_cost": w.other_cost,
            "total_cost": round(w.labour_cost + w.travel_cost + w.other_cost, 2), "currency": w.currency, "notes": w.notes}


def _names(db: Session, ids: set[int]) -> dict[int, str]:
    ids = {i for i in ids if i}
    return {u.id: u.name for u in db.query(User).filter(User.id.in_(ids)).all()} if ids else {}


def visit_km(db: Session, tenant_id: int, lead: Lead, user_id: int, from_lat: float | None = None, from_lon: float | None = None,
             round_trip: bool = True) -> tuple[float | None, str]:
    """(km, how it was measured) from where the salesperson starts (their base, or the position given) to the lead's site."""
    from app.crm_core import gis_service

    g = geo_of(db, tenant_id, lead)
    if g.lat is None or g.lon is None:
        return None, "the lead's site isn't on the map - enter the km"
    if from_lat is None or from_lon is None:
        r = rate_for(db, tenant_id, user_id)
        from_lat, from_lon = r["base_lat"], r["base_lon"]
        if from_lat is None or from_lon is None:
            return None, "no base location is set for this salesperson - enter the km"
    km = gis_service.distance_m(float(from_lat), float(from_lon), g.lat, g.lon) / 1000 * ROAD_FACTOR * (2 if round_trip else 1)
    return round(km, 1), f"{'round trip ' if round_trip else ''}on the map (straight line × {ROAD_FACTOR:g} for roads)"


def log_work(db: Session, tenant_id: int, lead: Lead, user: User, data: dict[str, Any]) -> dict[str, Any]:
    kind = data.get("kind") or "call"
    if kind not in WORK_KINDS:
        raise ValueError(f"Kind is one of: {', '.join(WORK_KINDS)}")
    worker_id = int(data.get("user_id") or user.id)
    if worker_id != user.id and user.role != UserRole.admin:
        raise ValueError("You log your own work - an administrator can log it for someone else")
    worker = db.get(User, worker_id)
    if worker is None or worker.tenant_id != tenant_id:
        raise ValueError("No such user")
    minutes = int(data.get("minutes") or 0)
    if minutes < 0 or minutes > 24 * 60:
        raise ValueError("Minutes are 0 to 1440 for one entry")
    mode = data.get("travel_mode") or ("car" if kind == "visit" else "none")
    if mode not in TRAVEL_MODES:
        raise ValueError(f"Travel is one of: {', '.join(TRAVEL_MODES)}")
    other = float(data.get("other_cost") or 0)
    if other < 0:
        raise ValueError("Other expenses can't be negative")
    km, source, note = 0.0, "none", ""
    if mode != "none":
        if data.get("travel_km") not in (None, ""):
            km, source = float(data["travel_km"]), "entered"
            if km < 0:
                raise ValueError("Km can't be negative")
        else:
            measured, note = visit_km(db, tenant_id, lead, worker_id, data.get("from_lat"), data.get("from_lon"), data.get("round_trip", True) is not False)
            if measured is None:
                raise ValueError(f"Travel distance: {note}")
            km, source = measured, "map"
    if not minutes and not km and not other:
        raise ValueError("Say how long it took, how far you travelled or what it cost")
    worked_at = data.get("worked_at")
    if isinstance(worked_at, str) and worked_at:
        worked_at = dt.datetime.fromisoformat(worked_at.replace("Z", "+00:00")).replace(tzinfo=None)
    worked_at = worked_at or utcnow()
    if worked_at > utcnow() + dt.timedelta(minutes=5):
        raise ValueError("Work can't be logged in the future")
    rate = rate_for(db, tenant_id, worker_id)
    w = LeadWorkLog(tenant_id=tenant_id, lead_id=lead.id, user_id=worker_id, kind=kind, worked_at=worked_at, minutes=minutes,
                    travel_mode=mode, travel_km=round(km, 1), distance_source=source, other_cost=round(other, 2), currency=rate["currency"],
                    labour_cost=round(minutes / 60 * rate["hourly_cost"], 2), travel_cost=round(km * rate["per_km"], 2),
                    notes=_clean(data.get("notes"))[:2000])
    db.add(w)
    db.flush()
    out = work_out(w, {worker.id: worker.name})
    out["measured"] = note
    if rate["from"] == "none":
        out["warning"] = "No cost rates are set yet - time and km are kept, cost is 0 until an administrator sets the rates (Administration → Sales cost rates)"
    return out


def delete_work(db: Session, tenant_id: int, log_id: int, user: User) -> None:
    w = db.get(LeadWorkLog, int(log_id))
    if w is None or w.tenant_id != tenant_id:
        raise LookupError("Work entry not found")
    if w.user_id != user.id and user.role != UserRole.admin:
        raise ValueError("Only the person who logged it (or an administrator) can remove it")
    db.delete(w)
    db.flush()


# ------------------------------------------------------------------ owners and outcome (bulk, for many leads at once)

class _Book:
    """Everything the report needs about a set of leads, read in a few queries."""

    def __init__(self, db: Session, tenant_id: int, leads: list[Lead]):
        from app.models.lifecycle import EntityAssignmentHistory, EntityRecordMeta, EntityStateHistory
        from app.models.orders import Order, OrderStatus

        self.db, self.tenant_id, self.leads = db, tenant_id, leads
        ids = [l.id for l in leads] or [0]
        self.opps: dict[int, Opportunity] = {}
        for o in db.query(Opportunity).filter(Opportunity.tenant_id == tenant_id, Opportunity.lead_id.in_(ids)).order_by(Opportunity.id).all():
            self.opps.setdefault(o.lead_id, o)
        opp_ids = [o.id for o in self.opps.values()] or [0]
        self.meta = {m.entity_id: m for m in db.query(EntityRecordMeta).filter(EntityRecordMeta.tenant_id == tenant_id,
                                                                               EntityRecordMeta.entity_type == "lead", EntityRecordMeta.entity_id.in_(ids))}
        self.handovers: dict[int, list] = defaultdict(list)
        for h in db.query(EntityAssignmentHistory).filter(EntityAssignmentHistory.tenant_id == tenant_id, EntityAssignmentHistory.entity_type == "lead",
                                                          EntityAssignmentHistory.entity_id.in_(ids)).order_by(EntityAssignmentHistory.id):
            self.handovers[h.entity_id].append(h)
        self.opp_moves: dict[int, list] = defaultdict(list)
        for m in (db.query(EntityStateHistory).filter(EntityStateHistory.tenant_id == tenant_id, EntityStateHistory.entity_type == "opportunity",
                                                      EntityStateHistory.entity_id.in_(opp_ids), EntityStateHistory.to_state.in_(("won", "lost")))
                  .order_by(EntityStateHistory.id)):
            self.opp_moves[m.entity_id].append(m)
        self.lead_moves: dict[int, list] = defaultdict(list)
        for m in db.query(EntityStateHistory).filter(EntityStateHistory.tenant_id == tenant_id, EntityStateHistory.entity_type == "lead",
                                                     EntityStateHistory.entity_id.in_(ids), EntityStateHistory.to_state == "rejected"):
            self.lead_moves[m.entity_id].append(m)
        quotes = db.query(Quote).filter(Quote.tenant_id == tenant_id, Quote.opportunity_id.in_(opp_ids)).all()
        self.quotes: dict[int, list[Quote]] = defaultdict(list)
        for q in quotes:
            self.quotes[q.opportunity_id].append(q)
        q_opp = {q.id: q.opportunity_id for q in quotes}
        self.orders: dict[int, list] = defaultdict(list)
        if q_opp:
            for o in db.query(Order).filter(Order.tenant_id == tenant_id, Order.quote_id.in_(list(q_opp)),
                                            Order.status.notin_([OrderStatus.cancelled, OrderStatus.rejected])).all():
                self.orders[q_opp[o.quote_id]].append(o)
        self.geo = {g.lead_id: g for g in db.query(LeadGeo).filter(LeadGeo.tenant_id == tenant_id, LeadGeo.lead_id.in_(ids))}
        self.work: dict[int, list[LeadWorkLog]] = defaultdict(list)
        for w in db.query(LeadWorkLog).filter(LeadWorkLog.tenant_id == tenant_id, LeadWorkLog.lead_id.in_(ids)).order_by(LeadWorkLog.worked_at):
            self.work[w.lead_id].append(w)
        self.users_by_name = {u.name.strip().lower(): u.id for u in db.query(User).filter(User.tenant_id == tenant_id).all() if u.name}

    # -- outcome
    def outcome(self, lead: Lead, as_of: dt.datetime) -> dict[str, Any]:
        """{"status": open | converted | won | lost | rejected, "closed_at", "opportunity_id", "stage"} as things stood at as_of."""
        opp = self.opps.get(lead.id)
        if lead.status == LeadStatus.rejected:
            at = max((m.created_at for m in self.lead_moves.get(lead.id, [])), default=None) or getattr(lead, "sys_updated_at", None) or lead.created_at
            if at <= as_of:
                return {"status": "rejected", "closed_at": at, "opportunity_id": None, "stage": None}
            return {"status": "open", "closed_at": None, "opportunity_id": None, "stage": None}
        if opp is None or opp.created_at > as_of:
            return {"status": "open", "closed_at": None, "opportunity_id": None, "stage": None}
        moves = [m for m in self.opp_moves.get(opp.id, []) if m.created_at <= as_of]
        if moves:
            last = moves[-1]
            return {"status": last.to_state, "closed_at": last.created_at, "opportunity_id": opp.id, "stage": last.to_state}
        if opp.stage.value in ("won", "lost") and not self.opp_moves.get(opp.id):
            at = opp.updated_at or opp.created_at
            if at <= as_of:
                return {"status": opp.stage.value, "closed_at": at, "opportunity_id": opp.id, "stage": opp.stage.value}
        return {"status": "converted", "closed_at": None, "opportunity_id": opp.id, "stage": opp.stage.value if opp.stage.value not in ("won", "lost") else "qualified"}

    # -- owners
    def first_owner(self, lead: Lead) -> int | None:
        hs = self.handovers.get(lead.id)
        if hs:
            return hs[0].from_user_id or self._named_owner(lead)
        return self.current_owner(lead)

    def _named_owner(self, lead: Lead) -> int | None:
        return self.users_by_name.get((lead.owner_name or "").strip().lower()) or getattr(lead, "sys_created_by", None)

    def current_owner(self, lead: Lead) -> int | None:
        m = self.meta.get(lead.id)
        return (m.owner_user_id if m is not None and m.owner_user_id else None) or self._named_owner(lead)

    def tenures(self, lead: Lead, until: dt.datetime) -> list[dict[str, Any]]:
        """[{user_id, start, end, days}] - who owned the lead from its creation until `until` (its close, or as_of)."""
        spans, owner, start = [], self.first_owner(lead), lead.created_at
        for h in self.handovers.get(lead.id, []):
            if h.created_at > until:
                break
            if h.to_user_id == owner:
                continue
            spans.append((owner, start, h.created_at))
            owner, start = h.to_user_id, h.created_at
        spans.append((owner, start, until))
        return [{"user_id": u, "start": s, "end": e, "days": round(max(0.0, (e - s).total_seconds()) / 86400, 1)} for u, s, e in spans if e >= s]

    def owner_at(self, lead: Lead, when: dt.datetime) -> int | None:
        spans = self.tenures(lead, max(when, lead.created_at))
        return spans[-1]["user_id"] if spans else None

    # -- value
    def value(self, lead: Lead, as_of: dt.datetime) -> tuple[float, float]:
        """(pipeline: the latest live quote's monthly price, won: monthly price of the orders booked from it) as of the date."""
        opp = self.opps.get(lead.id)
        if opp is None:
            return 0.0, 0.0
        live = [q for q in self.quotes.get(opp.id, []) if q.created_at <= as_of and q.status not in (QuoteStatus.cancelled, QuoteStatus.superseded)]
        pipeline = max(live, key=lambda q: q.id).total_price if live else 0.0
        won = sum(o.monthly_price or 0 for o in self.orders.get(opp.id, []) if o.created_at <= as_of)
        return float(pipeline or 0), float(won)


def _lead_row(book: _Book, lead: Lead, as_of: dt.datetime, names: dict[int, str]) -> dict[str, Any]:
    out = book.outcome(lead, as_of)
    until = out["closed_at"] or as_of
    owner = book.owner_at(lead, until)
    g = book.geo.get(lead.id)
    logs = [w for w in book.work.get(lead.id, []) if w.worked_at <= as_of]
    pipeline, won = book.value(lead, as_of)
    return {
        "lead_id": lead.id, "customer": lead.party.name if lead.party else "", "source": lead.source, "territory": lead.region or "ALL",
        "created_at": lead.created_at.isoformat(), "month": lead.created_at.strftime("%Y-%m"),
        "status": out["status"], "stage": out["stage"], "opportunity_id": out["opportunity_id"],
        "closed_at": out["closed_at"].isoformat() if out["closed_at"] else None,
        "cycle_days": round((out["closed_at"] - lead.created_at).total_seconds() / 86400, 1) if out["closed_at"] else None,
        "age_days": round((until - lead.created_at).total_seconds() / 86400, 1),
        "owner_id": owner, "owner": names.get(owner, NOT_SET) if owner else NOT_SET,
        **{k: (getattr(g, k) if g is not None else "") or "" for k in ("country", "state", "district", "city", "locality", "postal_code")},
        "lat": g.lat if g is not None else None, "lon": g.lon if g is not None else None,
        "pipeline": round(pipeline, 2), "won_mrc": round(won, 2),
        "hours": round(sum(w.minutes for w in logs) / 60, 2), "km": round(sum(w.travel_km for w in logs), 1),
        "labour_cost": round(sum(w.labour_cost for w in logs), 2), "travel_cost": round(sum(w.travel_cost for w in logs), 2),
        "other_cost": round(sum(w.other_cost for w in logs), 2), "cost": round(sum(w.labour_cost + w.travel_cost + w.other_cost for w in logs), 2),
        "people": sorted({w.user_id for w in logs} | {t["user_id"] for t in book.tenures(lead, until) if t["user_id"]}),
    }


# ------------------------------------------------------------------ one lead, in full

def summary(db: Session, tenant_id: int, lead: Lead) -> dict[str, Any]:
    geo_of(db, tenant_id, lead)
    book = _Book(db, tenant_id, [lead])
    now = utcnow()
    ids = {w.user_id for w in book.work.get(lead.id, [])} | {h.from_user_id for h in book.handovers.get(lead.id, [])} \
        | {h.to_user_id for h in book.handovers.get(lead.id, [])} | {book.current_owner(lead) or 0}
    names = _names(db, {i for i in ids if i})
    row = _lead_row(book, lead, now, names)
    until = dt.datetime.fromisoformat(row["closed_at"]) if row["closed_at"] else now
    tenures = book.tenures(lead, until)
    people: dict[int, dict[str, Any]] = {}

    def person(uid: int) -> dict[str, Any]:
        return people.setdefault(uid, {"user_id": uid, "name": names.get(uid, f"User #{uid}"), "owned_days": 0.0, "owned_from": None, "owned_to": None,
                                       "entries": 0, "hours": 0.0, "km": 0.0, "labour_cost": 0.0, "travel_cost": 0.0, "other_cost": 0.0, "cost": 0.0,
                                       "is_owner": False})

    for t in tenures:
        if t["user_id"]:
            p = person(t["user_id"])
            p["owned_days"] = round(p["owned_days"] + t["days"], 1)
            p["owned_from"] = p["owned_from"] or t["start"].isoformat()
            p["owned_to"] = t["end"].isoformat()
    for w in book.work.get(lead.id, []):
        p = person(w.user_id)
        p["entries"] += 1
        p["hours"] = round(p["hours"] + w.minutes / 60, 2)
        p["km"] = round(p["km"] + w.travel_km, 1)
        for k in ("labour_cost", "travel_cost", "other_cost"):
            p[k] = round(p[k] + getattr(w, k), 2)
        p["cost"] = round(p["labour_cost"] + p["travel_cost"] + p["other_cost"], 2)
    if row["owner_id"] in people:
        people[row["owner_id"]]["is_owner"] = True
    currency = rate_for(db, tenant_id, None)["currency"]
    return {
        "lead": row, "currency": currency, "geo": geo_out(book.geo.get(lead.id)),
        "people": sorted(people.values(), key=lambda p: (-p["is_owner"], -p["cost"], -p["owned_days"])),
        "tenures": [{"user_id": t["user_id"], "name": names.get(t["user_id"], NOT_SET) if t["user_id"] else NOT_SET, "from": t["start"].isoformat(),
                     "to": t["end"].isoformat(), "days": t["days"]} for t in tenures],
        "work": [work_out(w, names) for w in sorted(book.work.get(lead.id, []), key=lambda w: w.worked_at, reverse=True)],
        "totals": {k: row[k] for k in ("hours", "km", "labour_cost", "travel_cost", "other_cost", "cost")}
        | {"people": len(people), "cost_per_won_mrc": round(row["cost"] / row["won_mrc"], 2) if row["won_mrc"] else None},
        "kinds": WORK_KINDS, "travel_modes": TRAVEL_MODES,
    }


# ------------------------------------------------------------------ the report

def _as_dt(value: Any, end_of_day: bool = False) -> dt.datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        d = value
    else:
        text = str(value)
        if "T" in text:
            return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        d = dt.date.fromisoformat(text)
    return dt.datetime.combine(d, dt.time.max if end_of_day else dt.time.min)


def _bucket(rows: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        out[str(r.get(key) or "") or NOT_SET].append(r)
    return out


def _stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    count = lambda s: sum(1 for r in rows if r["status"] == s)  # noqa: E731
    won, lost, rejected, converted, open_ = count("won"), count("lost"), count("rejected"), count("converted"), count("open")
    closed = won + lost + rejected
    cost = round(sum(r["cost"] for r in rows), 2)
    won_mrc = round(sum(r["won_mrc"] for r in rows), 2)
    cycles = [r["cycle_days"] for r in rows if r["cycle_days"] is not None and r["status"] == "won"]
    return {
        "leads": n, "open": open_, "converted": converted, "won": won, "lost": lost, "rejected": rejected,
        "conversion_pct": round(100 * (converted + won + lost) / n, 1) if n else None,  # leads that became an opportunity
        "win_pct": round(100 * won / closed, 1) if closed else None,
        "pipeline": round(sum(r["pipeline"] for r in rows if r["status"] in ("open", "converted")), 2), "won_mrc": won_mrc,
        "hours": round(sum(r["hours"] for r in rows), 1), "km": round(sum(r["km"] for r in rows), 1),
        "labour_cost": round(sum(r["labour_cost"] for r in rows), 2), "travel_cost": round(sum(r["travel_cost"] for r in rows), 2),
        "other_cost": round(sum(r["other_cost"] for r in rows), 2), "cost": cost,
        "cost_per_lead": round(cost / n, 2) if n else None, "cost_per_win": round(cost / won, 2) if won else None,
        "cost_of_sale_pct": round(100 * cost / (won_mrc * 12), 2) if won_mrc else None,  # of the first year's revenue
        "avg_cycle_days": round(sum(cycles) / len(cycles), 1) if cycles else None,
    }


def report(db: Session, tenant_id: int, lead_ids: set[int] | None, group_by: str = "state", as_of: Any = None, created_from: Any = None,
           created_to: Any = None, filters: dict[str, str] | None = None, lead_limit: int = 500) -> dict[str, Any]:
    """Every lead as it stood at `as_of` (default now), grouped by `group_by` - and per salesperson. lead_ids: the leads the
    user may see (None = all)."""
    if group_by not in DIMENSIONS:
        raise ValueError(f"Group by one of: {', '.join(DIMENSIONS)}")
    as_of_dt = _as_dt(as_of, end_of_day=True) or utcnow()
    q = db.query(Lead).filter(Lead.tenant_id == tenant_id, Lead.created_at <= as_of_dt)
    if lead_ids is not None:
        q = q.filter(Lead.id.in_(lead_ids or {-1}))
    if created_from:
        q = q.filter(Lead.created_at >= _as_dt(created_from))
    if created_to:
        q = q.filter(Lead.created_at <= _as_dt(created_to, end_of_day=True))
    leads = q.order_by(Lead.id).all()
    placed = {i for (i,) in db.query(LeadGeo.lead_id).filter(LeadGeo.tenant_id == tenant_id)}
    missing = [l for l in leads if l.id not in placed]
    for lead in missing[:200]:  # placed once; a big back-log fills on later runs
        refresh_geo(db, tenant_id, lead)
    book = _Book(db, tenant_id, leads)
    ids = {w.user_id for ws in book.work.values() for w in ws} | {h.to_user_id for hs in book.handovers.values() for h in hs if h.to_user_id} \
        | {h.from_user_id for hs in book.handovers.values() for h in hs if h.from_user_id} | {book.current_owner(l) or 0 for l in leads}
    names = _names(db, ids)
    rows = [_lead_row(book, l, as_of_dt, names) for l in leads]
    for key, want in (filters or {}).items():
        if want in (None, "") or key not in DIMENSIONS:
            continue
        rows = [r for r in rows if (str(r.get(key) or "") or NOT_SET).lower() == str(want).lower()]
    groups = [{"key": k, **_stats(v)} for k, v in _bucket(rows, group_by).items()]
    groups.sort(key=lambda g: (g["key"] == NOT_SET, -g["leads"], g["key"]))
    # per salesperson: leads they owned (as of the date or their close), and the cost of everyone's own work
    people: dict[int, dict[str, Any]] = {}
    lead_by_id = {l.id: l for l in leads}
    shown = {r["lead_id"] for r in rows}
    for r in rows:
        if r["owner_id"]:
            people.setdefault(r["owner_id"], {"owned": []})["owned"].append(r)
    for lid in shown:
        for w in book.work.get(lid, []):
            if w.worked_at <= as_of_dt:
                people.setdefault(w.user_id, {"owned": []}).setdefault("logs", []).append(w)
    owned_days: dict[int, float] = defaultdict(float)
    for r in rows:
        until = dt.datetime.fromisoformat(r["closed_at"]) if r["closed_at"] else as_of_dt
        for t in book.tenures(lead_by_id[r["lead_id"]], until):
            if t["user_id"]:
                owned_days[t["user_id"]] += t["days"]
                people.setdefault(t["user_id"], {"owned": []})
    salespeople = []
    for uid, p in people.items():
        owned, logs = p.get("owned", []), p.get("logs", [])
        st = _stats(owned)
        cost = round(sum(w.labour_cost + w.travel_cost + w.other_cost for w in logs), 2)
        days = owned_days.get(uid, 0.0)
        salespeople.append({
            "user_id": uid, "name": names.get(uid, f"User #{uid}"), "leads_owned": st["leads"], "worked_on": len({w.lead_id for w in logs}),
            "open": st["open"], "converted": st["converted"], "won": st["won"], "lost": st["lost"], "rejected": st["rejected"],
            "win_pct": st["win_pct"], "won_mrc": st["won_mrc"], "pipeline": st["pipeline"], "owned_days": round(days, 1),
            "hours": round(sum(w.minutes for w in logs) / 60, 1), "km": round(sum(w.travel_km for w in logs), 1),
            "labour_cost": round(sum(w.labour_cost for w in logs), 2), "travel_cost": round(sum(w.travel_cost for w in logs), 2),
            "other_cost": round(sum(w.other_cost for w in logs), 2), "cost": cost,
            "cost_per_win": round(cost / st["won"], 2) if st["won"] else None,
            "cost_of_sale_pct": round(100 * cost / (st["won_mrc"] * 12), 2) if st["won_mrc"] else None,
            "avg_cycle_days": st["avg_cycle_days"],
        })
    salespeople.sort(key=lambda s: (-s["won_mrc"], -s["leads_owned"], s["name"]))
    nxt = GEO_LEVELS[GEO_LEVELS.index(group_by) + 1] if group_by in GEO_LEVELS[:-1] else None
    return {
        "as_of": as_of_dt.isoformat(), "group_by": group_by, "group_label": DIMENSIONS[group_by], "drill_to": nxt, "dimensions": DIMENSIONS,
        "filters": {k: v for k, v in (filters or {}).items() if v}, "currency": rate_for(db, tenant_id, None)["currency"],
        "totals": _stats(rows), "groups": groups, "salespeople": salespeople,
        # month by month (when created) - the charts' trend; the last 12 months that have leads
        "trend": [{"key": k, **_stats(v)} for k, v in sorted(_bucket(rows, "month").items())][-12:],
        "leads": sorted(rows, key=lambda r: -r["lead_id"])[:lead_limit], "lead_count": len(rows),
        "not_located": sum(1 for r in rows if not r["state"] and not r["city"]),
    }


def report_xlsx(data: dict[str, Any]) -> bytes:
    from app.documents import xlsx

    cur = data["currency"]
    stat_head = ["Leads", "Open", "Converted", "Won", "Lost", "Rejected", "Conversion %", "Win %", f"Pipeline MRC ({cur})", f"Won MRC ({cur})",
                 "Hours", "Km", f"Time cost ({cur})", f"Travel cost ({cur})", f"Other ({cur})", f"Total cost ({cur})", f"Cost per lead ({cur})",
                 f"Cost per win ({cur})", "Cost of sale % (1st year)", "Avg days to win"]
    stat_keys = ["leads", "open", "converted", "won", "lost", "rejected", "conversion_pct", "win_pct", "pipeline", "won_mrc", "hours", "km",
                 "labour_cost", "travel_cost", "other_cost", "cost", "cost_per_lead", "cost_per_win", "cost_of_sale_pct", "avg_cycle_days"]
    blank = lambda v: "" if v is None else v  # noqa: E731
    groups = [[data["group_label"], *stat_head]] + [[g["key"], *[blank(g[k]) for k in stat_keys]] for g in data["groups"]] \
        + [["Total", *[blank(data["totals"][k]) for k in stat_keys]]]
    sp_keys = ["leads_owned", "worked_on", "open", "converted", "won", "lost", "rejected", "win_pct", "won_mrc", "pipeline", "owned_days", "hours",
               "km", "labour_cost", "travel_cost", "other_cost", "cost", "cost_per_win", "cost_of_sale_pct", "avg_cycle_days"]
    people = [["Salesperson", "Leads owned", "Worked on", "Open", "Converted", "Won", "Lost", "Rejected", "Win %", f"Won MRC ({cur})",
               f"Pipeline ({cur})", "Days owning leads", "Hours", "Km", f"Time cost ({cur})", f"Travel cost ({cur})", f"Other ({cur})",
               f"Total cost ({cur})", f"Cost per win ({cur})", "Cost of sale %", "Avg days to win"]] \
        + [[s["name"], *[blank(s[k]) for k in sp_keys]] for s in data["salespeople"]]
    lead_keys = ["lead_id", "customer", "status", "stage", "owner", "country", "state", "district", "city", "locality", "postal_code", "territory",
                 "source", "created_at", "closed_at", "cycle_days", "pipeline", "won_mrc", "hours", "km", "labour_cost", "travel_cost", "other_cost", "cost"]
    leads = [["Lead", "Customer", "Status", "Stage", "Owner", "Country", "State", "District", "City", "Locality", "PIN", "Territory", "Source",
              "Created", "Closed", "Days to close", f"Pipeline ({cur})", f"Won MRC ({cur})", "Hours", "Km", f"Time cost ({cur})",
              f"Travel cost ({cur})", f"Other ({cur})", f"Total cost ({cur})"]] + [[blank(r[k]) for k in lead_keys] for r in data["leads"]]
    about = [["Lead report"], [f"As of {data['as_of'][:10]}"], [f"Grouped by {data['group_label']}"],
             *[[f"{data['dimensions'].get(k, k)}: {v}"] for k, v in data["filters"].items()]]
    return xlsx([{"name": "About", "rows": about, "header": False}, (f"By {data['group_label']}", groups), ("Salespeople", people), ("Leads", leads)])


# ------------------------------------------------------------------ what the Performance Index reads

def payee_stats(db: Session, tenant_id: int, user_id: int | None, start: dt.datetime, end: dt.datetime) -> dict[str, Any]:
    """A salesperson's leads closed in [start, end) (owner at close) and their own lead costs logged in it."""
    if user_id is None:
        return {"closed": [], "logs": []}
    from app.models.lifecycle import EntityStateHistory

    # leads that could have closed in the period: rejected, or their opportunity won/lost (by history or by stage)
    opp_ids = {i for (i,) in db.query(EntityStateHistory.entity_id).filter(
        EntityStateHistory.tenant_id == tenant_id, EntityStateHistory.entity_type == "opportunity", EntityStateHistory.to_state.in_(("won", "lost")),
        EntityStateHistory.created_at >= start, EntityStateHistory.created_at < end)}
    from app.models.crm import OpportunityStage

    opp_ids |= {i for (i,) in db.query(Opportunity.id).filter(Opportunity.tenant_id == tenant_id,
                                                               Opportunity.stage.in_((OpportunityStage.won, OpportunityStage.lost)),
                                                               Opportunity.updated_at >= start, Opportunity.updated_at < end)}
    lead_ids = {i for (i,) in db.query(Opportunity.lead_id).filter(Opportunity.id.in_(opp_ids or {0}))}
    lead_ids |= {i for (i,) in db.query(Lead.id).filter(Lead.tenant_id == tenant_id, Lead.status == LeadStatus.rejected, Lead.created_at < end)}
    leads = db.query(Lead).filter(Lead.id.in_(lead_ids or {0})).all()
    book = _Book(db, tenant_id, leads)
    closed = []
    for lead in leads:
        out = book.outcome(lead, end - dt.timedelta(microseconds=1))
        if out["status"] in CLOSED and out["closed_at"] is not None and start <= out["closed_at"] < end:
            if book.owner_at(lead, out["closed_at"]) == user_id:
                _p, won = book.value(lead, out["closed_at"] + dt.timedelta(days=3650))
                closed.append({"lead_id": lead.id, "status": out["status"], "closed_at": out["closed_at"], "won_mrc": won,
                               "days": round((out["closed_at"] - lead.created_at).total_seconds() / 86400, 1)})
    logs = db.query(LeadWorkLog).filter(LeadWorkLog.tenant_id == tenant_id, LeadWorkLog.user_id == user_id, LeadWorkLog.worked_at >= start,
                                        LeadWorkLog.worked_at < end).all()
    return {"closed": closed, "logs": logs}


def cost_of(logs: list[LeadWorkLog]) -> float:
    return round(sum(w.labour_cost + w.travel_cost + w.other_cost for w in logs), 2)
