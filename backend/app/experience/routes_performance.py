"""Performance & Incentives (crm_core/performance_service.py) - a module of its own (licence "performance_incentives",
page "performance"). What changes money runs as an intent (INT-187..191), so permissions, flows and the audit trail apply.

  GET  /api/performance/meta                          KPI catalogue, families, payee kinds, periods, default slabs
  GET/POST/PATCH /api/performance/payees[/{id}]       staff (users), channel partners, vendors (POST/PATCH: admins)
  GET/POST/PATCH /api/performance/schemes[/{id}]      KPIs, weights, targets, period, floor - and the incentive plan (admins)
  PUT  /api/performance/schemes/{id}/members          the payees a scheme measures (admins)
  GET  /api/performance/schemes/{id}/periods          its periods; ?current=true makes the current one
  GET  /api/performance/periods/{id}/scorecards       the scorecards the user may see (own / team by data scope / all)
  POST /api/performance/measures                      a KPI value captured from outside (a partner's report) (admins)
  POST /api/performance/periods/{id}/compute          INT-187
  POST /api/performance/periods/{id}/close            INT-190
  POST /api/performance/periods/{id}/pay              INT-191
  POST /api/performance/statements/{id}/dispute       INT-188
  POST /api/performance/statements/{id}/decide        INT-189
  POST /api/performance/statements/{id}/resolve       settle a dispute (admins)
  GET  /api/performance/periods/{id}/report[.pdf]     the incentivisation report
  GET  /api/performance/periods/{id}/payout.xlsx      payroll, partners' GST invoices with TDS, vendors' notes
  GET  /api/performance/my                            my scorecards and statements
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.access import get_access, require_page
from app.auth import require_roles
from app.crm_core import performance_kpis as kpis, performance_service as pi
from app.crm_core.access_service import Access
from app.db import get_db
from app.licensing import license_guard
from app.models.auth import UserRole
from app.models.performance import FAMILIES, PAYEE_KINDS, PERIODS, PiPayee, PiPeriod, PiScheme, PiScore, PiStatement
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/performance", tags=["performance"],
                   dependencies=[Depends(license_guard("performance_incentives")), Depends(require_roles(UserRole.admin, UserRole.agent))])
_PAGE = [Depends(require_page("performance"))]
_ADMIN = [Depends(require_roles(UserRole.admin)), Depends(require_page("performance"))]


def _bad(exc: ValueError) -> HTTPException:
    return HTTPException(400, str(exc))


def _intent(db: Session, access: Access, code: str, entities: dict[str, Any], text: str) -> dict[str, Any]:
    from app.capabilities import service

    try:
        return service("intents.run")(db, access.user, access, code, {k: v for k, v in entities.items() if v not in (None, "", {}, [])}, text)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)


class PayeeIn(BaseModel):
    kind: str | None = None
    user_id: int | None = None
    name: str | None = Field(default=None, max_length=200)
    role_label: str | None = Field(default=None, max_length=120)
    circle: str | None = Field(default=None, max_length=80)
    tier: str | None = Field(default=None, max_length=40)
    vendor_id: int | None = None
    employee_code: str | None = Field(default=None, max_length=40)
    gstin: str | None = Field(default=None, max_length=20)
    pan: str | None = Field(default=None, max_length=12)
    active: bool | None = None


class SchemeIn(BaseModel):
    name: str | None = Field(default=None, max_length=150)
    family: str | None = None
    payee_kind: str | None = None
    period: str | None = None
    kpis: list[dict[str, Any]] | None = Field(default=None, max_length=30)
    achievement_kpi: str | None = Field(default=None, max_length=40)
    index_floor: float | None = Field(default=None, ge=0, le=100)
    plan_amount: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=3)
    slabs: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    cap_multiplier: float | None = Field(default=None, ge=0, le=10)
    kickers: list[dict[str, Any]] | None = Field(default=None, max_length=30)
    clawback_lock_in_days: int | None = Field(default=None, ge=0, le=3650)
    clawback_mrc_multiple: float | None = Field(default=None, ge=0, le=36)
    clawback_unpaid_days: int | None = Field(default=None, ge=0, le=3650)
    clawback_unpaid_pct: float | None = Field(default=None, ge=0, le=100)
    sla_offset_per_breach: float | None = Field(default=None, ge=0)
    cost_of_sale_pct: float | None = Field(default=None, ge=0, le=100)
    approval_chain: list[str] | None = Field(default=None, max_length=6)
    dispute_days: int | None = Field(default=None, ge=0, le=60)
    gst_pct: float | None = Field(default=None, ge=0, le=40)
    tds_pct: float | None = Field(default=None, ge=0, le=40)
    active: bool | None = None


class MembersIn(BaseModel):
    members: list[dict[str, Any]] = Field(max_length=2000)


class MeasureIn(BaseModel):
    period_id: int
    payee_id: int
    kpi: str = Field(max_length=40)
    value: float
    note: str = Field(default="", max_length=400)


class DisputeIn(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class DecideIn(BaseModel):
    decision: str = Field(default="approve", pattern="^(approve|reject)$")
    note: str = Field(default="", max_length=500)


class ResolveIn(BaseModel):
    note: str = Field(min_length=3, max_length=1000)


@router.get("/meta", dependencies=_PAGE)
def meta() -> dict[str, Any]:
    return {"kpis": kpis.catalogue(), "families": FAMILIES, "payee_kinds": PAYEE_KINDS, "periods": PERIODS, "default_slabs": pi.DEFAULT_SLABS,
            "default_kpis": {f: [{"key": k, "weight": w} for k, w in rows] for f, rows in kpis.DEFAULT_KPIS.items()}}


@router.post("/setup/starter", dependencies=_ADMIN)
def starter(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), access: Access = Depends(get_access)) -> dict[str, Any]:
    """A starting set-up (payees from the users, the deck's schemes, a sample partner and vendor) - on request."""
    try:
        out = pi.starter(db, tenant_id, access.user.id)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return out


@router.get("/payees", dependencies=_PAGE)
def list_payees(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    return pi.payees(db, tenant_id)


@router.post("/payees", dependencies=_ADMIN, status_code=201)
def add_payee(body: PayeeIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        p = pi.save_payee(db, tenant_id, body.model_dump(exclude_none=True))
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return pi.payee_out(p)


@router.patch("/payees/{payee_id}", dependencies=_ADMIN)
def edit_payee(payee_id: int, body: PayeeIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        p = pi.save_payee(db, tenant_id, body.model_dump(exclude_none=True), payee_id)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return pi.payee_out(p)


@router.get("/schemes", dependencies=_PAGE)
def list_schemes(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    return pi.schemes(db, tenant_id)


@router.post("/schemes", dependencies=_ADMIN, status_code=201)
def add_scheme(body: SchemeIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        s = pi.save_scheme(db, tenant_id, body.model_dump(exclude_none=True))
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return pi.scheme_out(db, s)


@router.patch("/schemes/{scheme_id}", dependencies=_ADMIN)
def edit_scheme(scheme_id: int, body: SchemeIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        s = pi.save_scheme(db, tenant_id, body.model_dump(exclude_none=True), scheme_id)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return pi.scheme_out(db, s)


@router.put("/schemes/{scheme_id}/members", dependencies=_ADMIN)
def set_members(scheme_id: int, body: MembersIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        scheme = pi._own(db, PiScheme, tenant_id, scheme_id, "scheme")
        pi.set_members(db, tenant_id, scheme, body.members)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return pi.scheme_out(db, scheme)


@router.get("/schemes/{scheme_id}/periods", dependencies=_PAGE)
def scheme_periods(scheme_id: int, current: bool = False, db: Session = Depends(get_db),
                   tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    try:
        scheme = pi._own(db, PiScheme, tenant_id, scheme_id, "scheme")
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    if current:
        pi.period_for(db, tenant_id, scheme)
        db.commit()
    return pi.periods(db, tenant_id, scheme_id)


def _period(db: Session, tenant_id: int, period_id: int) -> PiPeriod:
    try:
        return pi._own(db, PiPeriod, tenant_id, period_id, "period")
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


def _visible(db: Session, access: Access) -> set[int] | None:
    """Whose figures a user sees: administrators everyone; anyone else their own and their reporting line's (the people in
    the positions below theirs) - never a peer's, whatever the width of their data scope - narrowed further by that scope."""
    from app.crm_core import access_service

    if access.user.role == UserRole.admin:
        return None
    below: set[int] = set()
    for _member, position in access_service.memberships(db, access.user):
        below |= access_service.descendant_positions(db, access.tenant_id, position.id) - {position.id}
    seen = access_service._members_of(db, below) | {access.user.id}
    if access.visibility is not None:
        seen &= set(access.visibility.user_ids or set()) | {access.user.id}
    return seen


@router.get("/periods/{period_id}/scorecards", dependencies=_PAGE)
def scorecards(period_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
               access: Access = Depends(get_access)) -> dict[str, Any]:
    return pi.scorecards(db, tenant_id, _period(db, tenant_id, period_id), _visible(db, access), access.user.id)


@router.get("/my", dependencies=_PAGE)
def my(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), access: Access = Depends(get_access)) -> dict[str, Any]:
    mine = db.query(PiPayee).filter(PiPayee.tenant_id == tenant_id, PiPayee.user_id == access.user.id).all()
    ids = [p.id for p in mine]
    scores = (db.query(PiScore, PiPeriod).join(PiPeriod, PiPeriod.id == PiScore.period_id).filter(PiScore.payee_id.in_(ids or [0]))
              .order_by(PiPeriod.start.desc()).limit(24).all())
    statements = db.query(PiStatement).filter(PiStatement.payee_id.in_(ids or [0])).order_by(PiStatement.id.desc()).limit(24).all()
    return {"payees": [pi.payee_out(p) for p in mine],
            "scores": [{"period": pi.period_out(p), "index": s.index_value, "achievement_pct": s.achievement_pct, "rank": s.rank,
                        "forecast": s.forecast_index, "kpis": pi._j(s.kpis_json, [])} for s, p in scores],
            "statements": [pi.statement_out(db, st) for st in statements]}


@router.post("/measures", dependencies=_ADMIN)
def record_measure(body: MeasureIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                   access: Access = Depends(get_access)) -> dict[str, Any]:
    try:
        m = pi.record_measure(db, tenant_id, _period(db, tenant_id, body.period_id), body.payee_id, body.kpi, body.value, body.note, access.user.id)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return {"id": m.id, "kpi": m.kpi, "value": m.value, "note": m.note}


@router.post("/periods/{period_id}/compute", dependencies=_PAGE)
def compute(period_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
            access: Access = Depends(get_access)) -> dict[str, Any]:
    p = _period(db, tenant_id, period_id)
    return _intent(db, access, "INT-187", {"period_id": p.id}, f"Compute the performance index ({pi.period_out(p)['label']})")


@router.post("/periods/{period_id}/close", dependencies=_ADMIN)
def close(period_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
          access: Access = Depends(get_access)) -> dict[str, Any]:
    p = _period(db, tenant_id, period_id)
    return _intent(db, access, "INT-190", {"period_id": p.id}, f"Close the incentive period ({pi.period_out(p)['label']})")


@router.post("/periods/{period_id}/pay", dependencies=_ADMIN)
def pay(period_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
        access: Access = Depends(get_access)) -> dict[str, Any]:
    p = _period(db, tenant_id, period_id)
    return _intent(db, access, "INT-191", {"period_id": p.id}, f"Pay out incentives ({pi.period_out(p)['label']})")


def _statement(db: Session, tenant_id: int, statement_id: int) -> PiStatement:
    try:
        return pi._own(db, PiStatement, tenant_id, statement_id, "statement")
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/statements/{statement_id}/dispute", dependencies=_PAGE)
def dispute(statement_id: int, body: DisputeIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
            access: Access = Depends(get_access)) -> dict[str, Any]:
    st = _statement(db, tenant_id, statement_id)
    return _intent(db, access, "INT-188", {"statement": st.number, "reason": body.reason}, f"Dispute {st.number}")


@router.post("/statements/{statement_id}/decide", dependencies=_PAGE)
def decide(statement_id: int, body: DecideIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
           access: Access = Depends(get_access)) -> dict[str, Any]:
    st = _statement(db, tenant_id, statement_id)
    return _intent(db, access, "INT-189", {"statement": st.number, "decision": body.decision, "note": body.note}, f"{body.decision.title()} {st.number}")


@router.post("/statements/{statement_id}/resolve", dependencies=_ADMIN)
def resolve(statement_id: int, body: ResolveIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        st = pi.resolve_dispute(db, tenant_id, _statement(db, tenant_id, statement_id), body.note)
    except ValueError as exc:
        raise _bad(exc)
    db.commit()
    return pi.statement_out(db, st)


@router.get("/periods/{period_id}/report", dependencies=_PAGE)
def report(period_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
           access: Access = Depends(get_access)) -> list[dict[str, Any]]:
    rows = pi.report(db, tenant_id, _period(db, tenant_id, period_id))
    seen = _visible(db, access)
    return rows if seen is None else [r for r in rows if r["payee"] and r["payee"]["user_id"] in seen]


@router.get("/periods/{period_id}/report.pdf", dependencies=_ADMIN)
def report_pdf(period_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> Response:
    data = pi.report_pdf(db, tenant_id, _period(db, tenant_id, period_id))
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="incentive-report-{period_id}.pdf"'})


@router.get("/periods/{period_id}/payout.xlsx", dependencies=_ADMIN)
def payout(period_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> Response:
    data = pi.payout_xlsx(db, tenant_id, _period(db, tenant_id, period_id))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="incentive-payout-{period_id}.xlsx"'})
