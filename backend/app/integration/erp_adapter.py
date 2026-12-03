"""Internal adapter shaped like an ERP system touch point (customer
master data / financial account sync - billing's system of record for
revenue recognition in most real telecom deployments, as distinct from
this platform's own BillingAccount which is operational, not financial).
Simulated (stub_systems); given a session, each exchange is recorded in
the Integration Hub's message log.
"""

from __future__ import annotations

from typing import Any

from app.integration import stub_systems as stub


def sync_customer(party_name: str, **trace: Any) -> str:
    return stub.exchange("stub_erp", "POST", "/customer/v1/customers", {"CustomerName": party_name, "CompanyCode": "1000"},
                         lambda _r: stub.erp_customer(party_name), **trace)["Customer"]


def post_finance(kind: str, reference: str, amount: float, customer: str, **trace: Any) -> str:
    """A bill (invoice), a payment or a credit memo posted to the finance system's receivables - its document number."""
    path = {"invoice": "/ar/v1/invoices", "payment": "/ar/v1/incomingPayments", "credit_memo": "/ar/v1/creditMemos"}[kind]
    body = {"Reference": reference, "Amount": round(float(amount), 2), "Currency": "INR", "CustomerName": customer, "CompanyCode": "1000"}
    return stub.exchange("stub_erp", "POST", path, body, lambda r: stub.finance_document(kind, r), **trace)["AccountingDocument"]


def issue_material(resources: list[dict[str, Any]], order_ref: str, **trace: Any) -> str:
    """The equipment an order takes (ONT, router, SIM ...) issued from the warehouse - the material document number."""
    items = [r for r in resources if r.get("type") in stub.EQUIPMENT]
    if not items:
        return ""
    answer = stub.exchange("stub_material", "POST", "/API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentHeader",
                           {"GoodsMovementCode": "03", "Reference": order_ref,
                            "to_MaterialDocumentItem": [{"Material": r["type"].upper(), "SerialNumber": r.get("identifier", ""), "Quantity": 1,
                                                         "GoodsMovementType": "261"} for r in items]},
                           lambda _r: stub.material_issue(items, order_ref), **trace)
    return answer["d"]["MaterialDocument"]
