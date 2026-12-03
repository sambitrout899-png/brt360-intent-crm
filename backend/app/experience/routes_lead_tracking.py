"""Lead effort, cost and geography (crm_core/lead_tracking_service.py) - part of Telecom CRM, on the Sales Pipeline page.

  GET    /api/lead-tracking/leads/{id}              who owned / worked on the lead, for how long, at what cost; where it is
  POST   /api/lead-tracking/leads/{id}/work         log a call / meeting / site visit (travel km measured on the map or entered)
  DELETE /api/lead-tracking/work/{id}               remove an entry (whoever logged it, or an administrator)
  PUT    /api/lead-tracking/leads/{id}/geo          set where the lead is by hand
  POST   /api/lead-tracking/leads/{id}/geo/refresh  read it again from the customer's address and the GIS
  GET    /api/lead-tracking/report                  every lead as of a date, by country / state / district / city / ... and per salesperson
  GET    /api/lead-tracking/report.xlsx             the same, as a workbook
  GET    /api/lead-tracking/analyst/facts           every lead as one row of facts (the pages' pivot explorer)
  GET    /api/lead-tracking/analyst/insights        what stands out across every combination of the fields
  POST   /api/lead-tracking/analyst/ask             a question -> a pivot, answered
  POST   /api/lead-tracking/analyst/explain         what the facts on screen mean and what to do (the AI model, or rules)
  GET    /api/lead-tracking/rates                   hourly cost, rate per km and base location - the default and each person's
  PUT    /api/lead-tracking/rates                   set them (administrators)
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.access import get_access, require_page
from app.auth import get_current_user, require_roles
from app.crm_core import access_service
from app.crm_core import lead_tracking_service as lts
from app.crm_core.access_service import Access
from app.db import get_db
from app.models.auth import User, UserRole
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/lead-tracking", tags=["lead-tracking"],
                   dependencies=[Depends(require_roles(UserRole.admin, UserRole.agent)), Depends(require_page("pipeline", "analytics", "performance"))])
_ADMIN = [Depends(require_roles(UserRole.admin))]


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(404 if isinstance(exc, LookupError) else 400, str(exc).strip("'\""))


def _visible_lead(db: Session, tenant_id: int, access: Access, lead_id: int):
    try:
        lead = lts._lead(db, tenant_id, lead_id)
    except LookupError as exc:
        raise _bad(exc) from exc
    if not access_service.can_see(db, access, "lead", lead.id):
        raise HTTPException(404, "Lead not found")
    return lead


class WorkIn(BaseModel):
    kind: str = Field(default="call", max_length=20)
    minutes: int = Field(default=0, ge=0, le=1440)
    worked_at: str | None = Field(default=None, max_length=40)
    travel_mode: str | None = Field(default=None, max_length=20)
    travel_km: float | None = Field(default=None, ge=0, le=20000)
    round_trip: bool = True
    from_lat: float | None = Field(default=None, ge=-90, le=90)
    from_lon: float | None = Field(default=None, ge=-180, le=180)
    other_cost: float = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=2000)
    user_id: int | None = None  # an administrator logging it for someone


class GeoIn(BaseModel):
    country: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    district: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    locality: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=400)
    lat: float | None = None
    lon: float | None = None


class RateIn(BaseModel):
    user_id: int | None = None  # None = the organisation's default
    hourly_cost: float | None = Field(default=None, ge=0)
    per_km: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=3)
    base_label: str | None = Field(default=None, max_length=200)
    base_lat: float | None = None
    base_lon: float | None = None
    base_address: str | None = Field(default=None, max_length=400)


@router.get("/leads/{lead_id}")
def lead_summary(lead_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                 access: Access = Depends(get_access)) -> dict[str, Any]:
    lead = _visible_lead(db, tenant_id, access, lead_id)
    out = lts.summary(db, tenant_id, lead)
    db.commit()
    return out


@router.post("/leads/{lead_id}/work", status_code=201)
def log_work(lead_id: int, body: WorkIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
             access: Access = Depends(get_access), user: User = Depends(get_current_user)) -> dict[str, Any]:
    lead = _visible_lead(db, tenant_id, access, lead_id)
    try:
        out = lts.log_work(db, tenant_id, lead, user, body.model_dump(exclude_unset=True) | {"round_trip": body.round_trip})
    except (ValueError, LookupError) as exc:
        db.rollback()
        raise _bad(exc) from exc
    db.commit()
    return out


@router.delete("/work/{log_id}", status_code=204)
def delete_work(log_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                user: User = Depends(get_current_user)) -> Response:
    try:
        lts.delete_work(db, tenant_id, log_id, user)
    except (ValueError, LookupError) as exc:
        raise _bad(exc) from exc
    db.commit()
    return Response(status_code=204)


@router.put("/leads/{lead_id}/geo")
def set_geo(lead_id: int, body: GeoIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
            access: Access = Depends(get_access)) -> dict[str, Any]:
    lead = _visible_lead(db, tenant_id, access, lead_id)
    try:
        g = lts.set_geo(db, tenant_id, lead, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()
    return lts.geo_out(g)


@router.post("/leads/{lead_id}/geo/refresh")
def refresh_geo(lead_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                access: Access = Depends(get_access)) -> dict[str, Any]:
    lead = _visible_lead(db, tenant_id, access, lead_id)
    g = lts.refresh_geo(db, tenant_id, lead, force=True)
    db.commit()
    return lts.geo_out(g)


def _report(db: Session, tenant_id: int, access: Access, group_by: str, as_of: str | None, created_from: str | None, created_to: str | None,
            filters: dict[str, str], lead_limit: int = 500) -> dict[str, Any]:
    try:
        out = lts.report(db, tenant_id, access_service.visible_ids(db, access, "lead"), group_by, as_of, created_from, created_to, filters,
                         lead_limit=lead_limit)
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()  # lead locations filled in on the way
    return out


_FILTERS = ("country", "state", "district", "city", "locality", "postal_code", "territory", "source", "owner", "month")


@router.get("/report")
def report(group_by: str = "state", as_of: str | None = None, created_from: str | None = None, created_to: str | None = None,
           country: str | None = None, state: str | None = None, district: str | None = None, city: str | None = None,
           locality: str | None = None, postal_code: str | None = None, territory: str | None = None, source: str | None = None,
           owner: str | None = None, month: str | None = None, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
           access: Access = Depends(get_access)) -> dict[str, Any]:
    values = dict(zip(_FILTERS, (country, state, district, city, locality, postal_code, territory, source, owner, month)))
    return _report(db, tenant_id, access, group_by, as_of, created_from, created_to, values)


@router.get("/report.xlsx")
def report_xlsx(group_by: str = "state", as_of: str | None = None, created_from: str | None = None, created_to: str | None = None,
                country: str | None = None, state: str | None = None, district: str | None = None, city: str | None = None,
                locality: str | None = None, postal_code: str | None = None, territory: str | None = None, source: str | None = None,
                owner: str | None = None, month: str | None = None, db: Session = Depends(get_db),
                tenant_id: int = Depends(get_current_tenant_id), access: Access = Depends(get_access)) -> Response:
    values = dict(zip(_FILTERS, (country, state, district, city, locality, postal_code, territory, source, owner, month)))
    data = _report(db, tenant_id, access, group_by, as_of, created_from, created_to, values, lead_limit=100000)
    return Response(lts.report_xlsx(data), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="lead-report-{data["as_of"][:10]}.xlsx"'})


# ---------- the sales analyst: every lead as facts, what stands out, questions as pivots (crm_core/sales_analyst.py)


def _facts(db: Session, tenant_id: int, access: Access, as_of: str | None) -> dict[str, Any]:
    from app.crm_core import sales_analyst

    try:
        data = sales_analyst.facts(db, tenant_id, access_service.visible_ids(db, access, "lead"), as_of)
    except ValueError as exc:
        raise _bad(exc) from exc
    db.commit()  # lead locations filled in on the way
    return data


@router.get("/analyst/facts")
def analyst_facts(as_of: str | None = None, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                  access: Access = Depends(get_access)) -> dict[str, Any]:
    """Every lead the user may see as one row - for the page's pivot explorer."""
    return _facts(db, tenant_id, access, as_of)


@router.get("/analyst/insights")
def analyst_insights(as_of: str | None = None, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                     access: Access = Depends(get_access)) -> dict[str, Any]:
    from app.crm_core import sales_analyst

    data = _facts(db, tenant_id, access, as_of)
    return {"as_of": data["as_of"], "leads": len(data["rows"]), "insights": sales_analyst.insights(data), "suggested": sales_analyst.SUGGESTED}


class AskIn(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    as_of: str | None = Field(default=None, max_length=40)
    use_ai: bool = True


@router.post("/analyst/ask")
def analyst_ask(body: AskIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                access: Access = Depends(get_access)) -> dict[str, Any]:
    from app.crm_core import sales_analyst

    data = _facts(db, tenant_id, access, body.as_of)
    return sales_analyst.ask(db, tenant_id, data, body.text, body.use_ai)


class SearchIn(BaseModel):
    text: str = Field(default="", max_length=300)
    as_of: str | None = Field(default=None, max_length=40)


@router.post("/search")
def lead_search(body: SearchIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                access: Access = Depends(get_access)) -> dict[str, Any]:
    """Leads found from plain words - places, people, products, outcomes, amounts, periods, exclusions, "no activity",
    "stale", "biggest" - each part read shown back; the user's visible leads only."""
    from app.crm_core import sales_analyst

    data = _facts(db, tenant_id, access, body.as_of)
    out = sales_analyst.search(data, body.text)
    return {**out, "as_of": data["as_of"], "currency": data["currency"], "examples": sales_analyst.SEARCH_EXAMPLES}


class ExplainIn(BaseModel):
    title: str = Field(default="Pipeline report", max_length=200)
    facts: list[str] = Field(default_factory=list, max_length=40)
    use_ai: bool = True


@router.post("/analyst/explain")
def analyst_explain(body: ExplainIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """What the numbers on screen mean and what to do about them."""
    from app.crm_core import sales_analyst

    return sales_analyst.explain(db, tenant_id, body.title, body.facts, body.use_ai)


@router.get("/rates")
def rates(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user)) -> dict[str, Any]:
    out = lts.rates(db, tenant_id)
    if user.role != UserRole.admin:  # a salesperson sees the default and their own - not what colleagues cost
        out["people"] = [p for p in out["people"] if p["user_id"] == user.id]
    return out


class RatesBulkIn(BaseModel):
    user_ids: list[int] = Field(default_factory=list, max_length=5000)
    hourly_cost: float | None = Field(default=None, ge=0)
    per_km: float | None = Field(default=None, ge=0)
    base_label: str | None = Field(default=None, max_length=200)
    base_address: str | None = Field(default=None, max_length=400)
    reset: bool = False  # back to the organisation's default
    items: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)  # an imported sheet, one row per person


@router.put("/rates/bulk", dependencies=_ADMIN)
def save_rates_bulk(body: RatesBulkIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """Many people's cost rates at once - the same values for everyone chosen, back to the default, or an imported sheet.
    All or nothing."""
    values = {k: getattr(body, k) for k in ("hourly_cost", "per_km", "base_label", "base_address")}
    try:
        out = lts.save_rates_bulk(db, tenant_id, body.user_ids, values, body.reset, body.items)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc) from exc
    db.commit()
    return out


@router.put("/rates", dependencies=_ADMIN)
def save_rate(body: RateIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        out = lts.save_rate(db, tenant_id, body.model_dump(exclude_unset=True) | {"user_id": body.user_id})
    except ValueError as exc:
        db.rollback()
        raise _bad(exc) from exc
    db.commit()
    return out
