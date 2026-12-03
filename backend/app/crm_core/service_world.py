"""Where a customer stands after the sale - orders, installed services, mobile lines, open tickets and work orders,
unpaid invoices. The service-side sibling of crm_core/sales_world.py, read by the agent's goal planner through the
capability registry (telecom.service_world).

    world(db, tenant_id, known) -> {"ids": {"order_id": 31, "asset_id": 9, "ticket_id": 4, "work_order_id": 7, "party_id": 2},
                                    "values": {"msisdn": "9876543210", "invoice": "INV-000123"},
                                    "states": {"order": "active", "asset": "active", "line": "active", "ticket": "open"},
                                    "notes": ["3 mobile lines - say which number"]}

A record is picked only when it is clearly the one meant: the customer's single active mobile line (with several,
the planner asks which number), the latest order still in play, the latest open ticket, the oldest unpaid invoice.
Known ids lead back to the customer (an order's customer, a line's customer, a ticket's customer).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

_ORDER_DONE = {"cancelled", "terminated", "rejected"}
_TICKET_DONE = {"resolved", "closed", "cancelled"}
_WO_DONE = {"complete", "completed", "cancelled"}
_INVOICE_OPEN = ("open", "partially_paid", "overdue")


def _v(value: Any) -> Any:
    return getattr(value, "value", value)


def world(db: Session, tenant_id: int, known: dict[str, Any] | None = None) -> dict[str, Any]:
    from app.models.accounts import ServiceAccount
    from app.models.assurance import TroubleTicket, WorkOrder
    from app.models.comms import CmInvoice
    from app.models.fulfillment import Asset
    from app.models.mobile import MbLine
    from app.models.orders import Order

    known = dict(known or {})
    ids: dict[str, int] = {k: int(v) for k, v in known.items() if k.endswith("_id") and str(v).isdigit()}
    values: dict[str, str] = {}
    states: dict[str, str] = {}
    notes: list[str] = []

    def own(model, key):
        obj = db.get(model, ids[key]) if ids.get(key) else None
        return obj if obj is not None and obj.tenant_id == tenant_id else None

    # known records lead back to the customer
    msisdn = str(known.get("msisdn") or "").strip()
    line = db.query(MbLine).filter(MbLine.tenant_id == tenant_id, MbLine.msisdn == msisdn).first() if msisdn else None
    if line is not None:
        ids.setdefault("party_id", line.party_id)
    order = own(Order, "order_id")
    if order is not None:
        ids.setdefault("party_id", order.party_id)
        if order.quote_id:
            ids.setdefault("quote_id", order.quote_id)
    ticket = own(TroubleTicket, "ticket_id")
    if ticket is not None and ticket.party_id:
        ids.setdefault("party_id", ticket.party_id)
    asset = own(Asset, "asset_id")
    if asset is not None and "party_id" not in ids:
        account = db.get(ServiceAccount, asset.service_account_id)
        if account is not None and account.party_id:
            ids["party_id"] = account.party_id
    party_id = ids.get("party_id")

    if party_id:
        if order is None:
            orders = (db.query(Order).filter(Order.tenant_id == tenant_id, Order.party_id == party_id).order_by(Order.id.desc()).limit(20).all())
            live = [o for o in orders if _v(o.status) not in _ORDER_DONE]
            order = live[0] if live else None
            if order is not None:
                ids["order_id"] = order.id
        if asset is None:
            accounts = [a.id for a in db.query(ServiceAccount.id).filter(ServiceAccount.tenant_id == tenant_id, ServiceAccount.party_id == party_id)]
            assets = (db.query(Asset).filter(Asset.tenant_id == tenant_id, Asset.service_account_id.in_(accounts), Asset.superseded_by_asset_id.is_(None))
                      .order_by(Asset.id.desc()).limit(20).all() if accounts else [])
            active = [a for a in assets if _v(a.status) in ("active", "suspended")]
            if len(active) == 1:
                asset = active[0]
                ids["asset_id"] = asset.id
            elif len(active) > 1:
                notes.append(f"{len(active)} installed services - say which one")
        if line is None:
            lines = (db.query(MbLine).filter(MbLine.tenant_id == tenant_id, MbLine.party_id == party_id, MbLine.status.in_(("active", "suspended", "barred")))
                     .order_by(MbLine.id.desc()).limit(20).all())
            if len(lines) == 1:
                line = lines[0]
            elif len(lines) > 1:
                notes.append(f"{len(lines)} mobile lines - say which number")
        if ticket is None:
            ticket = next((t for t in db.query(TroubleTicket).filter(TroubleTicket.tenant_id == tenant_id, TroubleTicket.party_id == party_id)
                           .order_by(TroubleTicket.id.desc()).limit(20) if t.status not in _TICKET_DONE), None)
            if ticket is not None:
                ids["ticket_id"] = ticket.id
        invoice = (db.query(CmInvoice).filter(CmInvoice.tenant_id == tenant_id, CmInvoice.party_id == party_id, CmInvoice.status.in_(_INVOICE_OPEN))
                   .order_by(CmInvoice.due_date, CmInvoice.id).first())
        if invoice is not None and invoice.invoice_number:
            values["invoice"] = invoice.invoice_number
            states["invoice"] = invoice.status
    if "work_order_id" not in ids and (ticket is not None or order is not None):
        q = db.query(WorkOrder).filter(WorkOrder.tenant_id == tenant_id)
        q = q.filter(WorkOrder.ticket_id == ticket.id) if ticket is not None else q.filter(WorkOrder.order_id == order.id)
        wo = next((w for w in q.order_by(WorkOrder.id.desc()).limit(10) if w.status not in _WO_DONE), None)
        if wo is not None:
            ids["work_order_id"] = wo.id
            states["work_order"] = wo.status

    if line is not None:
        values["msisdn"] = line.msisdn
        states["line"] = line.status
    if order is not None:
        states["order"] = _v(order.status)
    if asset is not None:
        states["asset"] = _v(asset.status)
    if ticket is not None:
        states["ticket"] = ticket.status
    return {"ids": ids, "values": values, "states": states, "notes": notes}
