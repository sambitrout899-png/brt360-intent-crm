"""Material Management - vendors as trading partners: their price lists, the documents exchanged with them, returns and
how well they perform.

  price list     per vendor and material: the vendor's part number, price, minimum order, lead time, valid to; the
                 preferred offer is what a requisition is bought on (material_service.best_offer)
  documents      purchase order -> acknowledgement (vendor order no., promised date) -> shipment notice (ASN, with serial
                 numbers) -> goods receipt from the ASN -> invoice -> three-way match (ordered / received / invoiced
                 quantity and price) -> posted to the ERP as a supplier invoice
  how            a vendor exchanges them by hand, by e-mail, or system to system through the Integration Hub (its
                 operations <prefix>_PO_SEND / <prefix>_STATUS / <prefix>_RMA_SEND - the simulated vendor for a demo);
                 documents a vendor sends any other way are recorded here (POST /api/materials/vendor-docs)
  returns (RMA)  faulty / dead on arrival / warranty units back to the vendor: authorised, shipped (out of stock),
                 then replaced (new serials in), credited (credit note) or rejected (the units come back, blocked)
  scorecard      per vendor: orders, spend, on-time delivery, average lead time, fill rate, return rate, invoice match rate,
                 and a 0-5 rating from them

Material Management reaches the Integration Hub and the simulated systems only through the capability registry.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crm_core import material_service as mm
from app.models.materials import (
    DOC_KINDS, RMA_REASONS, MmLocation, MmMaterial, MmPurchaseOrder, MmPurchaseOrderLine, MmRma, MmSerial, MmVendor, MmVendorDoc,
    MmVendorItem,
)
from app.timeutils import utcnow

EPS = 1e-9


def _svc(name: str):
    from app import capabilities

    return capabilities.service(name)


# ================================================================== the vendor's price list


def item_out(db: Session, o: MmVendorItem) -> dict[str, Any]:
    m, v = db.get(MmMaterial, o.material_id), db.get(MmVendor, o.vendor_id)
    return {"id": o.id, "vendor_id": o.vendor_id, "vendor": v.name if v else "?", "material_id": o.material_id, "material": m.code if m else "?",
            "material_name": m.name if m else "", "unit": m.unit if m else "", "vendor_part_no": o.vendor_part_no, "unit_price": o.unit_price,
            "moq": o.moq, "lead_time_days": o.lead_time_days, "preferred": o.preferred, "valid_to": o.valid_to,
            "expired": bool(o.valid_to and o.valid_to < utcnow().date())}


def items(db: Session, tenant_id: int, vendor_id: int | None = None, material_id: int | None = None) -> list[dict[str, Any]]:
    query = db.query(MmVendorItem).filter(MmVendorItem.tenant_id == tenant_id)
    if vendor_id:
        query = query.filter(MmVendorItem.vendor_id == vendor_id)
    if material_id:
        query = query.filter(MmVendorItem.material_id == material_id)
    return [item_out(db, o) for o in query.order_by(MmVendorItem.material_id, MmVendorItem.unit_price)]


def save_item(db: Session, tenant_id: int, data: dict[str, Any], item_id: int | None = None) -> MmVendorItem:
    o = db.get(MmVendorItem, item_id) if item_id else None
    if item_id and (o is None or o.tenant_id != tenant_id):
        raise ValueError("Price-list line not found")
    if o is None:
        v = mm.vendor(db, tenant_id, data.get("vendor") or data.get("vendor_id"))
        m = mm.material(db, tenant_id, data.get("material") or data.get("material_id"))
        if db.query(MmVendorItem.id).filter(MmVendorItem.vendor_id == v.id, MmVendorItem.material_id == m.id).first():
            raise ValueError(f"{v.name} already has a price for {m.code} - change that line")
        o = MmVendorItem(tenant_id=tenant_id, vendor_id=v.id, material_id=m.id)
        db.add(o)
    if "vendor_part_no" in data:
        o.vendor_part_no = str(data.get("vendor_part_no") or "").strip()[:80]
    for key, what in (("unit_price", "The price"), ("moq", "The minimum order")):
        if data.get(key) not in (None, ""):
            setattr(o, key, mm._num(data[key], what, allow_zero=True))
    if data.get("lead_time_days") not in (None, ""):
        o.lead_time_days = int(mm._num(data["lead_time_days"], "The lead time", allow_zero=True))
    if "valid_to" in data:
        o.valid_to = dt.date.fromisoformat(str(data["valid_to"])[:10]) if data.get("valid_to") else None
    if data.get("preferred") is not None:
        o.preferred = bool(data["preferred"])
        if o.preferred:  # one preferred vendor per material
            db.flush()
            for other in db.query(MmVendorItem).filter(MmVendorItem.tenant_id == tenant_id, MmVendorItem.material_id == o.material_id,
                                                       MmVendorItem.id != o.id):
                other.preferred = False
    db.flush()
    return o


# ================================================================== documents


def _doc(db: Session, tenant_id: int, kind: str, direction: str, *, vendor_id: int | None, po: MmPurchaseOrder | None = None,
         rma: MmRma | None = None, number: str = "", status: str = "received", channel: str = "manual", amount: float = 0.0,
         lines: list | None = None, payload: Any = None, note: str = "", correlation: str = "") -> MmVendorDoc:
    if kind not in DOC_KINDS:
        raise ValueError(f"A vendor document is one of {', '.join(DOC_KINDS)}")
    d = MmVendorDoc(tenant_id=tenant_id, vendor_id=vendor_id, purchase_order_id=po.id if po else None, rma_id=rma.id if rma else None,
                    kind=kind, direction=direction, number=str(number or "")[:60], status=status, channel=channel, amount=float(amount or 0),
                    lines_json=json.dumps(lines or [], default=str), payload_json=json.dumps(payload or {}, default=str)[:60000],
                    note=str(note or "")[:400], correlation_id=str(correlation or "")[:64], created_at=utcnow())
    db.add(d)
    db.flush()
    return d


def doc_out(db: Session, d: MmVendorDoc) -> dict[str, Any]:
    v = db.get(MmVendor, d.vendor_id) if d.vendor_id else None
    po = db.get(MmPurchaseOrder, d.purchase_order_id) if d.purchase_order_id else None
    rma = db.get(MmRma, d.rma_id) if d.rma_id else None
    return {"id": d.id, "kind": d.kind, "direction": d.direction, "number": d.number, "status": d.status, "channel": d.channel,
            "amount": d.amount, "lines": json.loads(d.lines_json or "[]"), "note": d.note, "at": d.created_at, "vendor": v.name if v else None,
            "vendor_id": d.vendor_id, "purchase_order": po.number if po else None, "purchase_order_id": d.purchase_order_id,
            "rma": rma.number if rma else None, "correlation_id": d.correlation_id}


def docs(db: Session, tenant_id: int, vendor_id: int | None = None, po_id: int | None = None, kind: str = "", status: str = "",
         limit: int = 200) -> list[dict[str, Any]]:
    query = db.query(MmVendorDoc).filter(MmVendorDoc.tenant_id == tenant_id)
    if vendor_id:
        query = query.filter(MmVendorDoc.vendor_id == vendor_id)
    if po_id:
        query = query.filter(MmVendorDoc.purchase_order_id == po_id)
    if kind:
        query = query.filter(MmVendorDoc.kind == kind)
    if status:
        query = query.filter(MmVendorDoc.status == status)
    return [doc_out(db, d) for d in query.order_by(MmVendorDoc.id.desc()).limit(max(1, min(limit, 1000)))]


def _lines_for_vendor(db: Session, po: MmPurchaseOrder, vendor: MmVendor) -> list[dict[str, Any]]:
    out = []
    for i, l in enumerate(db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == po.id).order_by(MmPurchaseOrderLine.id), start=1):
        m = db.get(MmMaterial, l.material_id)
        offer = db.query(MmVendorItem).filter(MmVendorItem.vendor_id == vendor.id, MmVendorItem.material_id == l.material_id).first()
        out.append({"line": i * 10, "lineId": l.id, "materialCode": m.code if m else "?", "vendorPartNo": offer.vendor_part_no if offer else "",
                    "description": m.name if m else "", "quantity": l.quantity, "received": l.received_qty, "unit": m.unit if m else "EA",
                    "unitPrice": l.unit_cost, "serialised": bool(m and m.serialised), "leadTimeDays": (offer.lead_time_days if offer else None)
                    or (m.lead_time_days if m else 7)})
    return out


def _call(db: Session, tenant_id: int, vendor: MmVendor, op: str, payload: dict[str, Any], source: str) -> dict[str, Any]:
    """One exchange with the vendor's system through the Integration Hub - its answer, or ValueError saying what went wrong."""
    from app.hub.outbound import CallFailed, NotConfigured

    code = f"{vendor.hub_prefix or 'VENDOR'}_{op}"
    try:
        answer = _svc("hub.call")(db, tenant_id, code, payload, source=source, force_sync=True)
    except NotConfigured as exc:
        raise ValueError(f"{vendor.name} is set up system to system, but {exc} - set it up in the Integration Hub "
                         "(or connect the simulated vendor), or switch the vendor to e-mail") from None
    except CallFailed as exc:
        raise ValueError(f"{vendor.name}'s system didn't take it: {exc.message}") from None
    body = answer.get("reply") if isinstance(answer, dict) and "reply" in answer else answer
    if isinstance(answer, dict) and answer.get("simulated"):
        body = {"simulated": True}
    return {"body": body if isinstance(body, dict) else {}, "correlation": answer.get("correlation_id", "") if isinstance(answer, dict) else ""}


def transmit_po(db: Session, tenant_id: int, po: MmPurchaseOrder, user_id: int | None = None) -> dict[str, Any]:
    """The purchase order to its vendor: through the Integration Hub (the acknowledgement is applied at once), else recorded
    as sent by e-mail / by hand - its acknowledgement is then recorded when it comes."""
    v = db.get(MmVendor, po.vendor_id) if po.vendor_id else None
    if v is None:
        raise ValueError(f"Choose the vendor for {po.number} first")
    loc = db.get(MmLocation, po.location_id) if po.location_id else None
    lines = _lines_for_vendor(db, po, v)
    po.sent_at, po.channel = utcnow(), v.integration or "manual"
    if (v.integration or "manual") != "api":
        how = f"e-mail to {v.email}" if v.integration == "email" and v.email else "e-mail" if v.integration == "email" else "the vendor's portal or by hand"
        _doc(db, tenant_id, "po", "out", vendor_id=v.id, po=po, number=po.number, status="recorded", channel=v.integration or "manual",
             amount=mm._po_total(db, po), lines=lines, note=f"Send it by {how}; record the vendor's acknowledgement when it comes")
        db.flush()
        return {"sent": False, "channel": po.channel}
    payload = {"poNumber": po.number, "orderDate": utcnow().date().isoformat(), "buyer": {"gstin": "", "contact": "Procurement"},
               "deliverTo": {"code": loc.code, "name": loc.name, "address": loc.address} if loc else None,
               "requestedDate": po.expected_date.isoformat() if po.expected_date else None, "currency": v.currency or "INR",
               "paymentTermsDays": v.payment_terms_days or 30, "lines": lines}
    out = _call(db, tenant_id, v, "PO_SEND", payload, f"PO {po.number}")
    _doc(db, tenant_id, "po", "out", vendor_id=v.id, po=po, number=po.number, status="sent", channel="api", amount=mm._po_total(db, po),
         lines=lines, payload=payload, correlation=out["correlation"])
    ack = out["body"]
    if ack.get("vendorOrder") or ack.get("status"):
        acknowledge(db, tenant_id, po, ack.get("vendorOrder") or "", ack.get("promisedDate"), channel="api", payload=ack,
                    accepted=str(ack.get("status", "ACCEPTED")).upper() != "REJECTED", note=str(ack.get("message") or ""))
    return {"sent": True, "channel": "api", "acknowledgement": ack}


def acknowledge(db: Session, tenant_id: int, po: MmPurchaseOrder, vendor_ref: str, promised: Any = None, channel: str = "manual",
                payload: Any = None, accepted: bool = True, note: str = "") -> dict[str, Any]:
    """The vendor confirmed the order (its own order number, a delivery date) - or turned it down."""
    if po.status not in ("ordered", "partially_received", "received"):
        raise ValueError(f"{po.number} is {po.status.replace('_', ' ')} - only an ordered one is acknowledged")
    promised_date = dt.date.fromisoformat(str(promised)[:10]) if promised else None
    _doc(db, tenant_id, "ack", "in", vendor_id=po.vendor_id, po=po, number=vendor_ref, status="applied" if accepted else "rejected", channel=channel,
         payload=payload, note=note or (f"Promised for {promised_date}" if promised_date else ""))
    if accepted:
        po.vendor_ref, po.acknowledged_at = str(vendor_ref or "")[:60], utcnow()
        if promised_date:
            po.promised_date = promised_date
            po.expected_date = promised_date
    else:
        po.note = (f"{po.note} · " if po.note else "") + f"Rejected by the vendor{': ' + note if note else ''}"[:200]
    db.flush()
    return mm.po_out(db, tenant_id, po)


def sync_po(db: Session, tenant_id: int, po: MmPurchaseOrder) -> dict[str, Any]:
    """Asks the vendor's system where the order is: new shipment notices (ASN) and invoices are kept, each once."""
    v = db.get(MmVendor, po.vendor_id) if po.vendor_id else None
    if v is None or (v.integration or "manual") != "api":
        raise ValueError(f"{v.name if v else 'The vendor'} isn't connected system to system - record its shipment notice and invoice by hand")
    out = _call(db, tenant_id, v, "STATUS", {"poNumber": po.number, "vendorOrder": po.vendor_ref or None, "lines": _lines_for_vendor(db, po, v)},
                f"PO {po.number} status")
    body = out["body"]
    added = []
    for s in body.get("shipments") or []:
        added += [record(db, tenant_id, "asn", po=po, vendor=v, number=s.get("asnNumber"), lines=s.get("lines") or [], channel="api", payload=s,
                         note=f"{s.get('carrier', '')} AWB {s.get('awb', '')}".strip())]
    for inv in body.get("invoices") or []:
        added += [record(db, tenant_id, "invoice", po=po, vendor=v, number=inv.get("invoiceNumber"), lines=inv.get("lines") or [], channel="api",
                         amount=inv.get("amount") or inv.get("netAmount") or 0, payload=inv,
                         note=f"Tax {inv.get('taxAmount', 0):,.2f} · due {inv.get('dueDate', '')}")]
    return {"purchase_order": mm.po_out(db, tenant_id, po), "new_documents": [d for d in added if d], "vendor_status": body.get("status")}


def record(db: Session, tenant_id: int, kind: str, *, po: MmPurchaseOrder | None = None, vendor: MmVendor | None = None, number: Any = "",
           lines: list | None = None, amount: Any = 0, channel: str = "manual", payload: Any = None, note: str = "",
           promised: Any = None) -> dict[str, Any] | None:
    """A document from the vendor - kept once (by kind and number). An acknowledgement is applied, an invoice matched when
    the goods are in. None when it was already there."""
    vendor = vendor or (db.get(MmVendor, po.vendor_id) if po and po.vendor_id else None)
    number = str(number or "").strip()
    if kind in ("ack", "asn", "invoice", "credit_note") and po is None:
        raise ValueError("Which purchase order is it for?")
    if not number:
        raise ValueError("Give the vendor's document number")
    if db.query(MmVendorDoc.id).filter(MmVendorDoc.tenant_id == tenant_id, MmVendorDoc.kind == kind, MmVendorDoc.number == number,
                                       MmVendorDoc.vendor_id == (vendor.id if vendor else None)).first():
        return None
    if kind == "ack":
        acknowledge(db, tenant_id, po, number, promised, channel, payload, note=note)
        return doc_out(db, db.query(MmVendorDoc).filter(MmVendorDoc.purchase_order_id == po.id, MmVendorDoc.kind == "ack").order_by(MmVendorDoc.id.desc()).first())
    status = {"asn": "open", "invoice": "received", "credit_note": "received"}.get(kind, "received")
    d = _doc(db, tenant_id, kind, "in", vendor_id=vendor.id if vendor else None, po=po, number=number, status=status, channel=channel,
             amount=float(amount or 0), lines=lines or [], payload=payload, note=note)
    if kind == "invoice" and po is not None and po.status in ("received", "partially_received"):
        match_invoice(db, tenant_id, d)
    return doc_out(db, d)


def receive_asn(db: Session, tenant_id: int, doc_id: int, user_id: int | None = None) -> dict[str, Any]:
    """Goods in from a shipment notice: its quantities and serial numbers against the purchase order's lines - nothing to type."""
    d = db.get(MmVendorDoc, doc_id)
    if d is None or d.tenant_id != tenant_id or d.kind != "asn":
        raise ValueError("Shipment notice not found")
    if d.status != "open":
        raise ValueError(f"Shipment {d.number} is {d.status} - it was received already")
    po = db.get(MmPurchaseOrder, d.purchase_order_id)
    po_lines = db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == po.id).order_by(MmPurchaseOrderLine.id).all()
    by_code = {db.get(MmMaterial, l.material_id).code: l for l in po_lines}
    receive = []
    for i, line in enumerate(json.loads(d.lines_json or "[]")):
        target = next((l for n, l in enumerate(po_lines, start=1) if line.get("line") == n * 10), None) or by_code.get(line.get("materialCode"))
        if target is None:
            raise ValueError(f"Shipment {d.number} line {line.get('line') or i + 1} ({line.get('materialCode')}) isn't on {po.number}")
        open_qty = max(target.quantity - target.received_qty, 0.0)
        qty = min(float(line.get("quantity") or 0), open_qty)
        if qty <= EPS:
            continue
        serials = line.get("serials") or []
        receive.append({"line_id": target.id, "quantity": qty, "serials": ",".join(serials[:int(qty)]) if serials else None})
    if not receive:
        raise ValueError(f"Nothing on shipment {d.number} is still open on {po.number}")
    out = mm.receive_po(db, tenant_id, po, receive, user_id)
    d.status = "applied"
    for inv in db.query(MmVendorDoc).filter(MmVendorDoc.purchase_order_id == po.id, MmVendorDoc.kind == "invoice", MmVendorDoc.status == "received"):
        match_invoice(db, tenant_id, inv)
    db.flush()
    return {**out, "shipment": doc_out(db, d)}


def match_invoice(db: Session, tenant_id: int, doc: MmVendorDoc | int, tolerance_pct: float = 1.0) -> dict[str, Any]:
    """Three-way match: what was ordered, what was received and what is invoiced - quantity and price per line, within
    the tolerance. Matched invoices are posted to the ERP; a mismatch is held with its reasons."""
    d = db.get(MmVendorDoc, doc) if isinstance(doc, int) else doc
    if d is None or d.tenant_id != tenant_id or d.kind != "invoice":
        raise ValueError("Invoice not found")
    po = db.get(MmPurchaseOrder, d.purchase_order_id)
    po_lines = db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == po.id).order_by(MmPurchaseOrderLine.id).all()
    problems, expected = [], 0.0
    lines = json.loads(d.lines_json or "[]")
    for n, l in enumerate(po_lines, start=1):
        m = db.get(MmMaterial, l.material_id)
        inv = next((x for x in lines if x.get("line") == n * 10 or x.get("materialCode") == (m.code if m else None)), None)
        if inv is None:
            continue
        qty, price = float(inv.get("quantity") or 0), float(inv.get("unitPrice") or 0)
        if qty > l.received_qty + EPS:
            problems.append(f"{m.code}: {qty:g} invoiced, {l.received_qty:g} received")
        if l.unit_cost and abs(price - l.unit_cost) > l.unit_cost * tolerance_pct / 100 + EPS:
            problems.append(f"{m.code}: invoiced at {price:,.2f}, ordered at {l.unit_cost:,.2f}")
        expected += min(qty, l.received_qty) * l.unit_cost
    if not lines:
        problems.append("The invoice has no lines")
    if d.amount and abs(d.amount - expected) > max(expected * tolerance_pct / 100, 1.0) and not problems:
        problems.append(f"Invoice total {d.amount:,.2f} vs {expected:,.2f} received at the ordered prices")
    if problems:
        d.status, d.note = "mismatch", "; ".join(problems)[:400]
        po.invoice_status = "mismatch"
        db.flush()
        return doc_out(db, d)
    d.status = "matched"
    po.invoice_status = "matched"
    db.flush()
    return post_invoice(db, tenant_id, d)


def post_invoice(db: Session, tenant_id: int, d: MmVendorDoc) -> dict[str, Any]:
    """A matched supplier invoice into the ERP (accounts payable) - the operator's ERP operation ERP_AP_INVOICE when there is
    one, else the simulated ERP; its document number is kept on the purchase order."""
    if d.status not in ("matched", "mismatch"):
        raise ValueError(f"Invoice {d.number} is {d.status}")
    po = db.get(MmPurchaseOrder, d.purchase_order_id)
    v = db.get(MmVendor, d.vendor_id) if d.vendor_id else None
    body = {"InvoiceNumber": d.number, "Supplier": v.name if v else "", "SupplierGSTIN": v.gstin if v else "", "PurchaseOrder": po.number,
            "Amount": d.amount, "Currency": v.currency if v else "INR", "PostingDate": utcnow().date().isoformat()}
    from app.models.integration_hub import HubOperation

    erp_ref = ""
    if db.query(HubOperation.id).filter(HubOperation.tenant_id == tenant_id, HubOperation.code == "ERP_AP_INVOICE").first() is not None:
        # the operator's own ERP
        try:
            answer = _svc("hub.call")(db, tenant_id, "ERP_AP_INVOICE", body, source=f"AP invoice {d.number}", force_sync=True)
        except Exception as exc:  # noqa: BLE001 - the ERP didn't take it: matched, waiting to be posted (Post again)
            d.note = f"Matched - not posted: {getattr(exc, 'message', None) or exc}"[:400]
            db.flush()
            return doc_out(db, d)
        reply = answer.get("reply") if isinstance(answer, dict) else None
        erp_ref = str((reply or {}).get("AccountingDocument") or (reply or {}).get("id") or "")
    else:  # no ERP operation set up: the simulated ERP takes it (logged in the Integration Hub)
        import random

        def respond(req: dict[str, Any]) -> dict[str, Any]:
            return {"AccountingDocument": str(5100000000 + random.randint(1, 99999999)), "AccountingDocumentType": "RE", "CompanyCode": "1000",
                    "Reference": req.get("InvoiceNumber"), "Amount": req.get("Amount"), "Status": "posted"}

        try:
            erp_ref = _svc("stub.exchange")("stub_erp", "POST", "/supplier-invoices", body, respond, db=db, tenant_id=tenant_id,
                                            source=f"AP invoice {d.number}")["AccountingDocument"]
        except ValueError as exc:  # the simulated ERP set to fail: matched, waiting to be posted
            d.note = f"Matched - not posted: {exc}"[:400]
            db.flush()
            return doc_out(db, d)
    d.status = "posted"
    d.note = f"Posted to the ERP - document {erp_ref}" if erp_ref else "Posted to the ERP"
    po.invoice_status, po.erp_ref = "posted", erp_ref[:60]
    db.flush()
    return doc_out(db, d)


# ================================================================== returns to the vendor (RMA)


def rma_out(db: Session, r: MmRma) -> dict[str, Any]:
    m, v = db.get(MmMaterial, r.material_id), db.get(MmVendor, r.vendor_id) if r.vendor_id else None
    loc = db.get(MmLocation, r.location_id) if r.location_id else None
    return {"id": r.id, "number": r.number, "status": r.status, "reason": r.reason, "material_id": r.material_id, "material": m.code if m else "?",
            "material_name": m.name if m else "", "unit": m.unit if m else "", "quantity": r.quantity, "serials": [s for s in (r.serials or "").split(",") if s],
            "vendor_id": r.vendor_id, "vendor": v.name if v else None, "vendor_integration": v.integration if v else None, "location": loc.code if loc else None,
            "vendor_rma": r.vendor_rma, "replacement_serials": [s for s in (r.replacement_serials or "").split(",") if s], "credit_amount": r.credit_amount,
            "note": r.note, "created_at": r.created_at, "closed_at": r.closed_at,
            "value": round(r.quantity * (m.standard_cost if m else 0), 2)}


def rmas(db: Session, tenant_id: int, status: str = "") -> list[dict[str, Any]]:
    query = db.query(MmRma).filter(MmRma.tenant_id == tenant_id)
    if status == "open":
        query = query.filter(MmRma.status.in_(("requested", "authorised", "shipped")))
    elif status:
        query = query.filter(MmRma.status == status)
    return [rma_out(db, r) for r in query.order_by(MmRma.id.desc()).limit(300)]


def create_rma(db: Session, tenant_id: int, material_ref: Any, location_ref: Any, serials: Any = None, quantity: Any = None, reason: str = "faulty",
               vendor_ref: Any = None, note: str = "", user_id: int | None = None) -> dict[str, Any]:
    """Faulty units (blocked at a store) back to their vendor. A warranty return needs units still in warranty."""
    from app.crm_core import material_lifecycle

    m = mm.material(db, tenant_id, material_ref)
    loc = mm.location(db, tenant_id, location_ref)
    if reason not in RMA_REASONS:
        raise ValueError(f"The reason is one of {', '.join(RMA_REASONS)}")
    nums = mm._serials(serials)
    units: list[MmSerial] = []
    if m.serialised:
        if not nums:
            raise ValueError(f"{m.code} is serialised - give the serial numbers going back")
        for n in nums:
            s = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == n).first()
            if s is None or s.location_id != loc.id or s.status not in ("blocked", "returned"):
                raise ValueError(f"Unit {n} isn't blocked at {loc.code} - mark it faulty there first")
            if reason == "warranty" and (not s.warranty_until or s.warranty_until < utcnow().date()):
                raise ValueError(f"Unit {n} is out of warranty{f' (ended {s.warranty_until})' if s.warranty_until else ''}")
            units.append(s)
        qty = float(len(units))
    else:
        qty = mm._num(quantity, "The quantity")
    stock = mm.level(db, tenant_id, m.id, loc.id)
    if stock.blocked + EPS < qty:
        raise ValueError(f"Only {stock.blocked:g} {m.unit} of {m.code} are blocked at {loc.code}")
    vendor = (mm.vendor(db, tenant_id, vendor_ref) if vendor_ref not in (None, "") else
              db.get(MmVendor, units[0].vendor_id) if units and units[0].vendor_id else db.get(MmVendor, m.vendor_id) if m.vendor_id else None)
    if vendor is None:
        raise ValueError("Which vendor does it go back to?")
    r = MmRma(tenant_id=tenant_id, number=mm._next(db, tenant_id, MmRma, "RMA"), vendor_id=vendor.id, material_id=m.id, location_id=loc.id,
              quantity=qty, serials=",".join(s.serial for s in units), reason=reason, status="requested", note=str(note or "")[:400],
              created_by=user_id, created_at=utcnow())
    db.add(r)
    db.flush()
    for s in units:
        s.rma_id = r.id
        material_lifecycle.event(db, tenant_id, s, "rma_requested", f"{reason.replace('_', ' ')} - {note}".strip(" -"), r.number, user_id)
    send_rma(db, tenant_id, r)
    return rma_out(db, r)


def send_rma(db: Session, tenant_id: int, r: MmRma) -> MmRma:
    v = db.get(MmVendor, r.vendor_id)
    m = db.get(MmMaterial, r.material_id)
    lines = [{"line": 10, "materialCode": m.code, "quantity": r.quantity, "serials": [s for s in (r.serials or "").split(",") if s]}]
    if (v.integration or "manual") == "api":
        out = _call(db, tenant_id, v, "RMA_SEND", {"rmaNumber": r.number, "reason": r.reason, "lines": lines, "note": r.note}, f"RMA {r.number}")
        _doc(db, tenant_id, "rma", "out", vendor_id=v.id, rma=r, number=r.number, status="sent", channel="api", lines=lines, correlation=out["correlation"])
        auth = out["body"]
        if str(auth.get("status", "")).upper() == "AUTHORISED":
            r.status, r.vendor_rma = "authorised", str(auth.get("rmaAuthorisation") or "")[:60]
            _doc(db, tenant_id, "rma_ack", "in", vendor_id=v.id, rma=r, number=r.vendor_rma, status="applied", channel="api", payload=auth,
                 note=str(auth.get("instructions") or "")[:400])
    else:
        _doc(db, tenant_id, "rma", "out", vendor_id=v.id, rma=r, number=r.number, status="recorded", channel=v.integration or "manual", lines=lines,
             note="Send the return request to the vendor; record its RMA authorisation when it comes")
    db.flush()
    return r


def rma_action(db: Session, tenant_id: int, rma_id: int, action: str, data: dict[str, Any] | None = None, user_id: int | None = None) -> dict[str, Any]:
    """authorise (the vendor's RMA number, recorded by hand) / ship (out of stock to the vendor) / replace (new serials in) /
    credit (a credit note) / reject (the units come back, blocked) / cancel."""
    from app.crm_core import material_lifecycle

    data = data or {}
    r = db.get(MmRma, rma_id)
    if r is None or r.tenant_id != tenant_id:
        raise ValueError("Return not found")
    m, loc = db.get(MmMaterial, r.material_id), db.get(MmLocation, r.location_id)
    units = [db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == s).first()
             for s in (r.serials or "").split(",") if s]
    units = [u for u in units if u is not None]
    if action == "authorise":
        if r.status != "requested":
            raise ValueError(f"{r.number} is {r.status}")
        ref = str(data.get("vendor_rma") or "").strip()
        if not ref:
            raise ValueError("Give the vendor's RMA authorisation number")
        r.status, r.vendor_rma = "authorised", ref[:60]
        _doc(db, tenant_id, "rma_ack", "in", vendor_id=r.vendor_id, rma=r, number=ref, status="applied")
    elif action == "ship":
        if r.status not in ("authorised", "requested"):
            raise ValueError(f"{r.number} is {r.status} - it can't be shipped")
        mm.post(db, tenant_id, "rma", m, r.quantity, src=loc, serials=[u.serial for u in units], reference=r.vendor_rma or r.number,
                note=f"blocked - to the vendor on {r.number}", user_id=user_id)
        for u in units:
            u.status, u.location_id = "rma", None
            material_lifecycle.event(db, tenant_id, u, "rma_shipped", f"Shipped to the vendor - {data.get('awb') or ''}".strip(" -"), r.number, user_id)
        r.status = "shipped"
    elif action == "replace":
        if r.status != "shipped":
            raise ValueError(f"{r.number} is {r.status} - ship it first")
        new = mm._serials(data.get("serials"))
        if m.serialised and len(new) != int(r.quantity):
            raise ValueError(f"{int(r.quantity)} replacement serial numbers are needed ({len(new)} given)")
        mm.receive(db, tenant_id, m.id, loc.id, r.quantity, new or None, reference=f"{r.number} replacement", user_id=user_id)
        for n in new:
            s = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == n).first()
            if s is not None:
                s.vendor_id = r.vendor_id
                material_lifecycle.event(db, tenant_id, s, "received_as_replacement", f"Replaces {r.serials or m.code}", r.number, user_id)
        for u in units:
            material_lifecycle.event(db, tenant_id, u, "replaced_by_vendor", f"Replaced by {', '.join(new) or 'new stock'}", r.number, user_id)
        r.status, r.replacement_serials, r.closed_at = "replaced", ",".join(new), utcnow()
    elif action == "credit":
        if r.status != "shipped":
            raise ValueError(f"{r.number} is {r.status} - ship it first")
        amount = mm._num(data.get("amount") if data.get("amount") not in (None, "") else r.quantity * (m.standard_cost or 0), "The credit", allow_zero=True)
        _doc(db, tenant_id, "credit_note", "in", vendor_id=r.vendor_id, rma=r, number=str(data.get("number") or f"CN-{r.number}"), status="received",
             amount=amount, note=f"Credit for {r.number}")
        for u in units:
            material_lifecycle.event(db, tenant_id, u, "credited_by_vendor", f"Credited {amount:,.2f}", r.number, user_id)
        r.status, r.credit_amount, r.closed_at = "credited", amount, utcnow()
    elif action == "reject":
        if r.status not in ("requested", "authorised", "shipped"):
            raise ValueError(f"{r.number} is {r.status}")
        if r.status == "shipped":  # the vendor sent them back: blocked at the store again
            stock = mm.level(db, tenant_id, m.id, loc.id)
            stock.blocked += r.quantity
            for u in units:
                u.status, u.location_id = "blocked", loc.id
        for u in units:
            u.rma_id = None
            material_lifecycle.event(db, tenant_id, u, "rma_rejected", str(data.get("reason") or "Rejected by the vendor"), r.number, user_id)
        r.status, r.closed_at = "rejected", utcnow()
        r.note = (f"{r.note} · " if r.note else "") + str(data.get("reason") or "rejected by the vendor")[:200]
    elif action == "cancel":
        if r.status not in ("requested", "authorised"):
            raise ValueError(f"{r.number} is {r.status} - it can't be cancelled")
        for u in units:
            u.rma_id = None
        r.status, r.closed_at = "cancelled", utcnow()
    else:
        raise ValueError("authorise, ship, replace, credit, reject or cancel?")
    db.flush()
    return rma_out(db, r)


# ================================================================== how well each vendor does


def scorecard(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    out = []
    for v in db.query(MmVendor).filter(MmVendor.tenant_id == tenant_id).order_by(MmVendor.name):
        pos = db.query(MmPurchaseOrder).filter(MmPurchaseOrder.tenant_id == tenant_id, MmPurchaseOrder.vendor_id == v.id,
                                               MmPurchaseOrder.status.notin_(("requested", "cancelled"))).all()
        done = [p for p in pos if p.status == "received" and p.received_at]
        on_time = [p for p in done if (p.promised_date or p.expected_date) is None or p.received_at.date() <= (p.promised_date or p.expected_date)]
        leads = [(p.received_at - (p.ordered_at or p.created_at)).days for p in done if (p.ordered_at or p.created_at)]
        ordered = received = 0.0
        for p in pos:
            for l in db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == p.id):
                ordered += l.quantity
                received += l.received_qty
        spend = sum(mm._po_total(db, p) for p in pos)
        units_in = db.query(func.count(MmSerial.id)).filter(MmSerial.tenant_id == tenant_id, MmSerial.vendor_id == v.id).scalar() or 0
        returned = db.query(func.coalesce(func.sum(MmRma.quantity), 0)).filter(MmRma.tenant_id == tenant_id, MmRma.vendor_id == v.id,
                                                                                MmRma.status != "cancelled").scalar() or 0
        invoices = db.query(MmVendorDoc).filter(MmVendorDoc.tenant_id == tenant_id, MmVendorDoc.vendor_id == v.id, MmVendorDoc.kind == "invoice").all()
        matched = [d for d in invoices if d.status in ("matched", "posted")]
        on_time_pct = round(100 * len(on_time) / len(done), 1) if done else None
        fill = round(100 * received / ordered, 1) if ordered else None
        rma_pct = round(100 * float(returned) / units_in, 1) if units_in else None
        match_pct = round(100 * len(matched) / len(invoices), 1) if invoices else None
        # 0-5: on time 40%, fill 25%, quality (1 - return rate) 25%, invoices 10% - over what is known
        parts = [(on_time_pct, 0.4), (fill, 0.25), (None if rma_pct is None else max(0.0, 100 - rma_pct * 5), 0.25), (match_pct, 0.1)]
        known = [(x, w) for x, w in parts if x is not None]
        rating = round(5 * sum(x * w for x, w in known) / (100 * sum(w for _, w in known)), 1) if known else None
        out.append({"vendor_id": v.id, "vendor": v.name, "integration": v.integration or "manual", "active": v.active, "orders": len(pos),
                    "open_orders": len([p for p in pos if p.status in ("approved", "ordered", "partially_received")]), "spend": round(spend, 2),
                    "on_time_pct": on_time_pct, "avg_lead_days": round(sum(leads) / len(leads), 1) if leads else None, "fill_rate_pct": fill,
                    "units_supplied": int(units_in), "returned": float(returned), "return_rate_pct": rma_pct, "invoice_match_pct": match_pct,
                    "rating": rating})
    return out


# ================================================================== the simulated vendor, for a demo


def connect_simulated(db: Session, tenant_id: int) -> dict[str, Any]:
    """Sets up the simulated vendor system in the Integration Hub - its connection and the VENDOR_PO_SEND / VENDOR_STATUS /
    VENDOR_RMA_SEND operations; a vendor set to "system to system" with the prefix VENDOR then trades through it."""
    from app.integration import stub_systems
    from app.models.integration_hub import HubOperation

    conn = stub_systems._connection(db, tenant_id, "stub_vendor")
    conn.is_active = True
    added = []
    for code in ("VENDOR_PO_SEND", "VENDOR_STATUS", "VENDOR_RMA_SEND"):
        system, name, method, path, pattern, what = stub_systems.OPERATIONS[code]
        op = db.query(HubOperation).filter(HubOperation.tenant_id == tenant_id, HubOperation.code == code).first()
        if op is None:
            op = HubOperation(tenant_id=tenant_id, code=code)
            db.add(op)
            added.append(code)
        op.connection_id, op.name, op.description = conn.id, name, f"{what} (simulated {stub_systems.SYSTEMS[system]['name']})"
        op.protocol, op.method, op.path, op.pattern, op.mode, op.reply_via, op.is_active = "rest", method, path, pattern, "sync", "response", True
    db.flush()
    return {"connection": conn.name, "operations": ["VENDOR_PO_SEND", "VENDOR_STATUS", "VENDOR_RMA_SEND"], "added": added, "prefix": "VENDOR"}


def integration_status(db: Session, tenant_id: int) -> dict[str, Any]:
    from app.models.integration_hub import HubOperation

    ops = {o.code: o.is_active for o in db.query(HubOperation).filter(HubOperation.tenant_id == tenant_id, HubOperation.code.like("%\\_PO\\_SEND", escape="\\"))}
    erp = db.query(HubOperation.id).filter(HubOperation.tenant_id == tenant_id, HubOperation.code == "ERP_AP_INVOICE").first() is not None
    return {"vendor_operations": ops, "erp_operation": erp}
