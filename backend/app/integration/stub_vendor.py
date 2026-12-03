"""The simulated equipment vendor (Admin -> Integration Hub -> Simulated systems -> "Equipment vendor") - a supplier's
order system the way BRT 360's Material Management talks to it through the Integration Hub:

  POST /purchase-orders          a purchase order (EDI 850 style)  -> acknowledgement (855): the vendor's order number,
                                 the confirmed quantities and prices, a promised delivery date
  POST /purchase-orders/status   where is it                       -> shipments (856 ASN, with serial numbers for serialised
                                 lines, carrier and AWB) and invoices (810) for what is shipped
  POST /returns                  a return (RMA request)            -> the vendor's RMA authorisation and where to ship

Stateless and repeatable: what it answers is worked out from the request, so asking again gives the same ASN and invoice
numbers (Material Management keeps each document once). Swap it for a real supplier by pointing the Hub connection and
its operations (VENDOR_PO_SEND / VENDOR_STATUS / VENDOR_RMA_SEND) at the supplier's API.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any

CARRIERS = ("Blue Dart", "Delhivery", "DTDC", "Gati")


def _h(*parts: Any, n: int = 8) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:n].upper()


def _today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def answer(url: str, request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    path = url.split("?")[0].rstrip("/")
    po = str(request.get("poNumber") or "").strip()
    if path.endswith("/returns"):
        rma = str(request.get("rmaNumber") or "").strip()
        if not rma or not request.get("lines"):
            return 400, {"status": "REJECTED", "message": "rmaNumber and lines are required"}
        return 201, {"rmaAuthorisation": f"VRMA-{_h(rma)}", "status": "AUTHORISED", "rmaNumber": rma,
                     "shipTo": "Returns desk, Plot 18, Electronics City Phase 2, Bengaluru 560100",
                     "instructions": "Pack each unit in anti-static bags; quote the authorisation on the box.",
                     "expectedResolution": (_today() + dt.timedelta(days=10)).isoformat(), "@type": "ReturnAuthorisation"}
    if not po:
        return 400, {"status": "REJECTED", "message": "poNumber is required"}
    lines = [l for l in request.get("lines") or [] if isinstance(l, dict)]
    vendor_order = str(request.get("vendorOrder") or f"SO-{_h(po, n=6)}")
    if path.endswith("/status"):
        open_lines = [l for l in lines if float(l.get("quantity") or 0) - float(l.get("received") or 0) > 0]
        shipments, invoices = [], []
        if open_lines:
            asn = f"ASN-{_h(po, [(l.get('line'), l.get('quantity'), l.get('received')) for l in open_lines])}"
            ship_lines = []
            for l in open_lines:
                qty = float(l.get("quantity") or 0) - float(l.get("received") or 0)
                serials = [f"{str(l.get('materialCode') or 'SN')[:6].replace('-', '')}{_h(asn, l.get('line'), i, n=8)}" for i in range(int(qty))] \
                    if l.get("serialised") and qty == int(qty) else []
                ship_lines.append({"line": l.get("line"), "materialCode": l.get("materialCode"), "quantity": qty, "serials": serials})
            shipments.append({"asnNumber": asn, "shippedAt": _today().isoformat(), "carrier": CARRIERS[int(_h(po, n=2), 16) % len(CARRIERS)],
                              "awb": f"{int(_h(asn, n=10), 16) % 10**10:010d}", "lines": ship_lines, "@type": "AdvanceShipNotice"})
        if any(float(l.get("received") or 0) > 0 for l in lines) or shipments:
            inv_lines = [{"line": l.get("line"), "materialCode": l.get("materialCode"), "quantity": float(l.get("quantity") or 0),
                          "unitPrice": float(l.get("unitPrice") or 0)} for l in lines]
            net = round(sum(x["quantity"] * x["unitPrice"] for x in inv_lines), 2)
            invoices.append({"invoiceNumber": f"INV-{_h(po, 'inv', n=7)}", "invoiceDate": _today().isoformat(), "currency": "INR",
                             "netAmount": net, "taxAmount": round(net * 0.18, 2), "amount": net, "lines": inv_lines,
                             "dueDate": (_today() + dt.timedelta(days=30)).isoformat(), "@type": "Invoice"})
        return 200, {"poNumber": po, "vendorOrder": vendor_order, "status": "SHIPPED" if shipments else "INVOICED" if invoices else "OPEN",
                     "shipments": shipments, "invoices": invoices}
    # a new purchase order: acknowledged in full at the prices sent, delivery after the longest lead time asked for
    if not lines:
        return 400, {"status": "REJECTED", "message": "A purchase order needs lines"}
    lead = max([int(l.get("leadTimeDays") or 7) for l in lines] + [3])
    return 201, {"poNumber": po, "vendorOrder": vendor_order, "status": "ACCEPTED", "promisedDate": (_today() + dt.timedelta(days=lead)).isoformat(),
                 "lines": [{"line": l.get("line"), "materialCode": l.get("materialCode"), "confirmedQty": l.get("quantity"),
                            "unitPrice": l.get("unitPrice")} for l in lines], "@type": "PurchaseOrderAcknowledgement"}
