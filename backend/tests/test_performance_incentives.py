"""Performance Index & Incentives (crm_core/performance_service.py) - a module of its own (licence performance_incentives).
KPIs read from the work the platform records, scored 0-100 into one index per payee; the incentive plan's slabs, gate,
kickers and clawbacks give each statement; a dispute window, then close, maker-checker approval and payout files."""

import datetime as dt

from app.crm_core import performance_service as pi
from app.documents import read_xlsx
from app.licensing import LEGACY_MODULES
from app.models.auth import UserRole
from app.models.lifecycle import EntityStateHistory
from app.models.orders import OrderStatus
from app.models.performance import PiPeriod, PiScheme
from app.models.tenant import Tenant
from app.seed import get_or_create_user
from test_standard_fulfillment_plans import _order

P = "/api/performance"


def _license(client, on=True):
    with client.TestSessionLocal() as db:
        db.get(Tenant, 1).licensed_modules = [*LEGACY_MODULES, *(["performance_incentives"] if on else [])]
        db.commit()


def _user(client, email, role):
    with client.TestSessionLocal() as db:
        u = get_or_create_user(db, tenant_id=1, email=email, password="x-not-used", name=email.split("@")[0].title(), role=role)
        db.commit()
        return u.id


def _admin_id(client):
    from app.models.auth import User

    with client.TestSessionLocal() as db:
        return db.query(User).filter(User.email == "test-admin@default.local").one().id


def _orders(client, user_id, n, mrc=500):
    ids = []
    with client.TestSessionLocal() as db:
        for i in range(n):
            o = _order(db, "fixed", "B2B", name=f"Logo {user_id}-{i}")
            o.monthly_price, o.sys_created_by = mrc, user_id
            ids.append(o.id)
        db.commit()
    return ids


def _scheme(client, admin_id, rep_id):
    a = client.post(f"{P}/payees", json={"kind": "staff", "user_id": admin_id, "role_label": "Key-account manager", "circle": "West",
                                         "employee_code": "E-001"}).json()
    r = client.post(f"{P}/payees", json={"kind": "staff", "user_id": rep_id, "role_label": "Key-account manager", "circle": "South"}).json()
    s = client.post(f"{P}/schemes", json={"name": "Sales West", "family": "sales", "plan_amount": 10000, "index_floor": 50,
                                          "achievement_kpi": "booking", "kpis": [{"key": "booking", "weight": 70, "target": 1000},
                                                                                 {"key": "win_rate", "weight": 30}],
                                          "kickers": [{"name": "Fixed line", "keywords": "plan fixed", "amount": 500}]})
    assert s.status_code == 201, s.text
    sid = s.json()["id"]
    assert client.put(f"{P}/schemes/{sid}/members", json={"members": [{"payee_id": a["id"]}, {"payee_id": r["id"]}]}).status_code == 200
    period = client.get(f"{P}/schemes/{sid}/periods", params={"current": True}).json()[0]
    return sid, period["id"], a["id"], r["id"]


def test_not_licensed_means_not_there(client):
    _license(client, on=False)
    assert client.get(f"{P}/meta").status_code == 403
    _license(client)
    meta = client.get(f"{P}/meta").json()
    assert {"booking", "sla_met", "on_time_arrival", "material_accuracy", "doa_rate"} <= {k["key"] for k in meta["kpis"]}


def test_index_statements_dispute_close_maker_checker_and_payout(client):
    _license(client)
    admin_id = _admin_id(client)
    rep_id = _user(client, "rep.south@default.local", UserRole.agent)
    checker_id = _user(client, "finance.checker@default.local", UserRole.admin)
    sid, period_id, admin_payee, rep_payee = _scheme(client, admin_id, rep_id)
    _orders(client, admin_id, 3)  # 3 x 500 MRC booked by the admin

    computed = client.post(f"{P}/periods/{period_id}/compute").json()
    assert computed["payees"] == 2, computed
    cards = client.get(f"{P}/periods/{period_id}/scorecards").json()["scorecards"]
    top = cards[0]
    assert top["payee"]["id"] == admin_payee and top["rank"] == 1
    booking = next(k for k in top["kpis"] if k["key"] == "booking")
    assert booking["value"] == 1500 and booking["score"] == 100 and booking["evidence_count"] == 3
    assert next(k for k in top["kpis"] if k["key"] == "win_rate")["value"] is None  # nothing closed: left out of the weights
    st = top["statement"]
    # achievement 150% -> the 1.5x slab (capped at 1.5) on 10,000; the fixed-line kicker on each order
    assert st["achievement_pct"] == 150 and st["earned"] == 15000 and st["payable"] == 16500, st
    rep = next(c for c in cards if c["payee"]["id"] == rep_payee)
    assert rep["index"] == 0 and rep["statement"]["payable"] == 0 and "floor" in rep["statement"]["explain"]

    # data scope: the rep sees their own scorecard only
    as_rep = {"X-Test-User-Id": str(rep_id)}
    mine = client.get(f"{P}/periods/{period_id}/scorecards", headers=as_rep).json()["scorecards"]
    assert [c["payee"]["id"] for c in mine] == [rep_payee]

    # the rep disputes; the period can't close until it is settled
    rep_st = rep["statement"]["id"]
    assert client.post(f"{P}/statements/{rep_st}/dispute", json={"reason": "order for Beta Networks is missing"}, headers=as_rep).status_code == 200
    assert client.post(f"{P}/periods/{period_id}/close").status_code == 400
    assert client.post(f"{P}/statements/{rep_st}/resolve", json={"note": "Beta's order was booked next month"}).status_code == 200
    closed = client.post(f"{P}/periods/{period_id}/close")
    assert closed.status_code == 200, closed.text
    # frozen: no recompute
    assert client.post(f"{P}/periods/{period_id}/compute").status_code == 400

    # maker-checker: the admin closed it, so another person approves
    assert client.post(f"{P}/statements/{st['id']}/decide", json={"decision": "approve"}).status_code == 400
    as_checker = {"X-Test-User-Id": str(checker_id)}
    for sid_ in (st["id"], rep_st):
        ok = client.post(f"{P}/statements/{sid_}/decide", json={"decision": "approve"}, headers=as_checker)
        assert ok.status_code == 200, ok.text
    paid = client.post(f"{P}/periods/{period_id}/pay", headers=as_checker)
    assert paid.status_code == 200, paid.text
    report = client.get(f"{P}/periods/{period_id}/report").json()
    assert all(r["status"] == "paid" and r["payout_ref"].startswith("PAY-") for r in report)

    sheets = dict(read_xlsx(client.get(f"{P}/periods/{period_id}/payout.xlsx").content))
    assert {"Incentive report", "Payroll", "Partners - GST invoices", "Vendors - notes"} <= set(sheets)
    assert any(row[0] == "E-001" and float(row[6]) == 16500 for row in sheets["Payroll"][1:])
    pdf = client.get(f"{P}/periods/{period_id}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-"
    # the audit trail: every money step ran as an intent
    from app.models.intent_log import IntentExecutionLog

    with client.TestSessionLocal() as db:
        ran = {r.intent_type for r in db.query(IntentExecutionLog).filter(IntentExecutionLog.status == "executed")}
    assert {"INT-187", "INT-188", "INT-189", "INT-190", "INT-191"} <= ran


def test_partners_gst_and_tds_vendor_debit_note_and_clawback(client):
    _license(client)
    admin_id = _admin_id(client)
    with client.TestSessionLocal() as db:
        partner = pi.save_payee(db, 1, {"kind": "partner", "name": "Sai Netlink", "tier": "Tier 2", "gstin": "27AAPFU0939F1ZV", "pan": "AAPFU0939F"})
        vendor = pi.save_payee(db, 1, {"kind": "vendor", "name": "FibreWorks Pvt Ltd"})
        staff = pi.save_payee(db, 1, {"kind": "staff", "user_id": admin_id})
        ps = pi.save_scheme(db, 1, {"name": "LCO", "family": "partner", "plan_amount": 100000,
                                    "kpis": [{"key": "first_time_right", "weight": 100, "target": 90}]})
        vs = pi.save_scheme(db, 1, {"name": "Install vendors", "family": "vendor", "plan_amount": 0, "sla_offset_per_breach": 10000,
                                    "kpis": [{"key": "sla_penalties", "weight": 100, "target": 1}]})
        ss = pi.save_scheme(db, 1, {"name": "KAM", "family": "sales", "plan_amount": 1000, "index_floor": 0,
                                    "kpis": [{"key": "booking", "weight": 100, "target": 100}]})
        for scheme, payee in ((ps, partner), (vs, vendor), (ss, staff)):
            pi.set_members(db, 1, scheme, [{"payee_id": payee.id}])
        try:
            pi.save_payee(db, 1, {"kind": "partner", "name": "Bad", "gstin": "NOTAGSTIN"})
            raise AssertionError("a bad GSTIN was accepted")
        except ValueError as exc:
            assert "GSTIN" in str(exc)
        pp, vp, sp = (pi.period_for(db, 1, s) for s in (ps, vs, ss))
        pi.record_measure(db, 1, pp, partner.id, "first_time_right", 90, "from the partner's monthly report", admin_id)
        pi.record_measure(db, 1, vp, vendor.id, "sla_penalties", 4, "4 installations past the SLA", admin_id)
        # an order booked in the lock-in, cancelled this period: clawed back
        order = _order(db, "fixed", "B2B", name="Clawback Co")
        order.sys_created_by, order.monthly_price, order.status = admin_id, 800, OrderStatus.cancelled
        order.created_at = dt.datetime.combine(sp.start, dt.time(10))
        db.add(EntityStateHistory(tenant_id=1, entity_type="order", entity_id=order.id, from_state="active", to_state="cancelled"))
        db.flush()
        part = pi.compute(db, 1, pp, admin_id)["statements"][0]
        assert part["earned"] == 125000  # achievement = index 100 -> the 100-119% slab: 1.25x
        vend = pi.compute(db, 1, vp, admin_id)["statements"][0]
        assert vend["payable"] == -40000 and vend["document"] == "debit note"
        mine = pi.compute(db, 1, sp, admin_id)["statements"][0]
        assert any(a["kind"] == "clawback" and a["amount"] == -800 for a in mine["adjustments"]), mine
        for period in (pp,):
            pi.close_period(db, 1, period, None)
        from app.models.auth import User

        approver = db.query(User).filter(User.email == "test-admin@default.local").one()
        st = db.query(pi.PiStatement).filter(pi.PiStatement.period_id == pp.id).one()
        pi.decide(db, 1, st, approver, "approve")
        pi.pay(db, 1, pp)
        sheets = dict(read_xlsx(pi.payout_xlsx(db, 1, pp)))
        row = sheets["Partners - GST invoices"][1]
        taxable, gst, total, tds, net = (float(x) for x in row[5:10])
        assert gst == round(taxable * 0.18, 2) and tds == round(taxable * 0.02, 2) and net == round(taxable + gst - tds, 2)
        db.rollback()


def test_the_quick_start_sets_up_the_decks_schemes_and_computes(client):
    _license(client)
    out = client.post(f"{P}/setup/starter")
    assert out.status_code == 200, out.text
    assert len(out.json()["schemes"]) == 5 and out.json()["staff"] >= 1
    assert client.post(f"{P}/setup/starter").status_code == 400  # once, on an empty set-up
    schemes = client.get(f"{P}/schemes").json()
    partner = next(s for s in schemes if s["family"] == "partner")
    period = client.get(f"{P}/schemes/{partner['id']}/periods", params={"current": True}).json()[0]
    assert client.post(f"{P}/periods/{period['id']}/compute").status_code == 200
    card = client.get(f"{P}/periods/{period['id']}/scorecards").json()["scorecards"][0]
    assert card["index"] > 60 and all(k["source"] == "recorded" for k in card["kpis"])
    sales = next(s for s in schemes if s["family"] == "sales")
    sp = client.get(f"{P}/schemes/{sales['id']}/periods", params={"current": True}).json()[0]
    assert client.post(f"{P}/periods/{sp['id']}/compute").status_code == 200


def test_periods_follow_the_indian_financial_year():
    assert pi.bounds("monthly", dt.date(2026, 2, 14)) == (dt.date(2026, 2, 1), dt.date(2026, 2, 28))
    assert pi.bounds("quarterly", dt.date(2026, 5, 3)) == (dt.date(2026, 4, 1), dt.date(2026, 6, 30))
    assert pi.bounds("quarterly", dt.date(2027, 2, 3)) == (dt.date(2027, 1, 1), dt.date(2027, 3, 31))
    assert pi.bounds("annual", dt.date(2027, 2, 3)) == (dt.date(2026, 4, 1), dt.date(2027, 3, 31))
    assert PiScheme.__tablename__ and PiPeriod.__tablename__


def test_the_command_bar_reads_the_incentive_actions(client):
    from app.intent_engine import classifier

    with client.TestSessionLocal() as db:
        for text, code in (("Compute the performance index for Sales West", "INT-187"), ("Dispute INC-000012 - order 45 is missing", "INT-188"),
                           ("Approve INC-000012", "INT-189"), ("Close the incentive period for Sales West", "INT-190"),
                           ("Pay out the incentives for Sales West", "INT-191")):
            got = classifier.classify(text, db, 1, None, use_model=False)
            assert got.intent_type == code, (text, got.intent_type)
