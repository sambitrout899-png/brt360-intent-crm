"""Simulated outside systems (stub enablement) - Billing, Material Management (warehouse), Network Activation,
the network elements and the ERP - that answer like the real ones would: standard API paths (TMF666 / TMF678 /
TMF640 / TMF639, an ERP goods issue), real-looking request and response bodies, HTTP status, latency and a
correlation id. Every exchange is recorded in the Integration Hub's message log (HubMessage, outbound) under a
connection of its own, so an order's traffic to "Billing" or "Network Activation" can be opened and read exactly
like a real integration's - Admin -> Integration Hub -> Messages.

A system can be switched off (its calls still answer, nothing is recorded - the plain stand-in) or set to fail
(every call raises - fallout handling can be rehearsed). Swapping a stub for the real system is a Hub connection
with a real base URL and operations; nothing upstream changes.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import uuid
from typing import Any, Callable

from sqlalchemy.orm import Session

# code -> how the system looks from here
SYSTEMS: dict[str, dict[str, str]] = {
    "stub_billing": {"name": "Billing (BRM)", "base_url": "https://billing.stub.brt360.internal/tmf-api", "standard": "TMF666 Account / TMF678 Bill",
                     "what": "Registers the customer, billing account and profile; starts billing for a service"},
    "stub_material": {"name": "Material Management (warehouse)", "base_url": "https://erp-mm.stub.brt360.internal/sap/opu/odata/sap",
                      "standard": "ERP goods movement (MIGO 261)", "what": "Reserves and issues equipment - ONT, router, SIM - from a warehouse, with serial numbers"},
    "stub_network": {"name": "Network Activation (OSS)", "base_url": "https://oss.stub.brt360.internal/tmf-api", "standard": "TMF640 Service Activation",
                     "what": "Activates the service on the network once it is installed"},
    "stub_inventory": {"name": "Resource Inventory (OSS)", "base_url": "https://inventory.stub.brt360.internal/tmf-api", "standard": "TMF634 Resource Catalog",
                       "what": "Keeps the resource specifications (ONT, SIM, IP address ...) the network inventory records items of"},
    "stub_elements": {"name": "Mobile network elements", "base_url": "https://mediation.stub.brt360.internal/api", "standard": "HSS / SM-DP+ / PCF / OCS / SMSC",
                      "what": "Provisions a mobile subscriber on each network element, and applies every later change to the line"},
    "stub_marketing": {"name": "Marketing gateway (email / SMS)", "base_url": "https://mktg.stub.brt360.internal/api", "standard": "Email / SMS / WhatsApp send",
                       "what": "Sends a campaign's messages and reports delivery"},
    "stub_erp": {"name": "ERP Finance", "base_url": "https://erp-fi.stub.brt360.internal/api", "standard": "Customer master / AR postings",
                 "what": "Keeps the customer in the finance system of record; receives every bill, payment and credit memo"},
    "stub_gis": {"name": "GIS (Smallworld / PostGIS)", "base_url": "https://gis.stub.brt360.internal/geoserver", "standard": "OGC WFS 2.0 / geocoding REST",
                 "what": "Geocodes customer sites and serves the network's zones, PoPs, splice points and fibre routes (integration/stub_gis.py)"},
    "stub_kyc": {"name": "KYC provider", "base_url": "https://kyc.stub.brt360.internal/api", "standard": "GSTN / MCA21 / DigiLocker e-KYC / CKYC",
                 "what": "Verifies a GSTIN, PAN, CIN, Aadhaar, voter ID, driving licence or passport and returns the registered details "
                         "(integration/stub_kyc.py)"},
    "stub_vendor": {"name": "Equipment vendor (supplier portal)", "base_url": "https://supplier.stub.brt360.internal/api/v2",
                    "standard": "Purchase order / acknowledgement / ASN / invoice / RMA (EDI 850 / 855 / 856 / 810 style JSON)",
                    "what": "Takes purchase orders and returns, acknowledges them with a delivery date, ships with serial numbers "
                            "and invoices (crm_core/material_vendor.py)"},
}


class StubFailure(ValueError):
    """A simulated system set to fail answered with an error - a refusal the action reports (nothing is kept), as a
    real system's error would be, never a crash."""


def _connection(db: Session, tenant_id: int, code: str):
    from app.models.integration_hub import HubConnection

    row = db.query(HubConnection).filter(HubConnection.tenant_id == tenant_id, HubConnection.code == code).first()
    if row is None:
        spec = SYSTEMS[code]
        row = HubConnection(tenant_id=tenant_id, code=code, name=f"{spec['name']} - simulated", base_url=spec["base_url"], auth_type="oauth2",
                            username="brt360-crm", token_url=spec["base_url"].split("/tmf-api")[0].split("/sap")[0].split("/api")[0] + "/oauth/token",
                            headers_json=json.dumps({"X-Stub": "on"}), is_active=True)
        db.add(row)
        db.flush()
    return row


def mode(row) -> str:
    """'on' (answers, recorded) | 'fail' (every call errors) | 'off' (answers, nothing recorded)."""
    if row is None or not row.is_active:
        return "off"
    try:
        return "fail" if json.loads(row.headers_json or "{}").get("X-Stub-Fail") else "on"
    except ValueError:
        return "on"


def exchange(code: str, method: str, path: str, request: dict[str, Any], respond: Callable[[dict[str, Any]], dict[str, Any]], *,
             db: Session | None = None, tenant_id: int | None = None, source: str = "", status: int = 201) -> dict[str, Any]:
    """One call to a simulated system: the response body (respond(request)). With a session, the exchange is
    recorded in the Hub's message log as the real call would be."""
    response = respond(request)
    if db is None or tenant_id is None:
        return response
    from app.models.integration_hub import HubMessage
    from app.timeutils import utcnow

    row = _connection(db, tenant_id, code)
    how = mode(row)
    if how == "off":
        return response
    correlation = uuid.uuid4().hex
    latency = random.randint(60, 420)
    failed = how == "fail"
    body = ({"code": "503", "reason": "Service Unavailable", "message": f"{SYSTEMS[code]['name']} is not answering (simulated failure)",
             "@type": "Error"} if failed else response)
    now = utcnow()
    message = HubMessage(
        tenant_id=tenant_id, correlation_id=correlation, direction="out", kind="operation", protocol="rest", pattern="request_reply", mode="sync",
        status="failed" if failed else "succeeded", attempts=1, max_attempts=1, connection_id=row.id, source=(source or f"stub:{code}")[:100],
        http_method=method, url=f"{row.base_url}{path}",
        request_headers=json.dumps({"Authorization": "Bearer ****", "Content-Type": "application/json", "X-Correlation-ID": correlation,
                                    "X-Stub": "simulated"}),
        payload=json.dumps(request), request_body=json.dumps(request, indent=2), http_status=503 if failed else status,
        response_body=json.dumps(body, indent=2), reply_json=json.dumps(body), latency_ms=latency,
        error=body["message"] if failed else "", created_at=now, finished_at=now + dt.timedelta(milliseconds=latency))
    if failed:  # the failed step is rolled back - the caller keeps the exchange afterwards (keep_failure)
        exc = StubFailure(body["message"])
        exc.message_row = message
        raise exc
    db.add(message)
    db.flush()
    return response


def keep_failure(db: Session, exc: BaseException | None) -> None:
    """After a failed step was rolled back: the failed exchange that caused it stays in the message log."""
    seen = 0
    while exc is not None and seen < 5:
        row = getattr(exc, "message_row", None)
        if row is not None:
            db.add(row)
            db.flush()
            return
        exc, seen = exc.__cause__ or exc.__context__, seen + 1


def systems(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    """Every simulated system, its mode and its traffic - for the admin screen."""
    from sqlalchemy import case, func

    from app.models.integration_hub import HubMessage

    rows = {code: _connection(db, tenant_id, code) for code in SYSTEMS}
    # every system's traffic in one grouped count (not two scans of the message log per system)
    counts = {cid: (calls, failed or 0) for cid, calls, failed in db.query(
        HubMessage.connection_id, func.count(HubMessage.id), func.sum(case((HubMessage.status == "failed", 1), else_=0)))
        .filter(HubMessage.tenant_id == tenant_id, HubMessage.connection_id.in_([r.id for r in rows.values()]))
        .group_by(HubMessage.connection_id)}
    return [{"code": code, **spec, "connection_id": rows[code].id, "mode": mode(rows[code]),
             "calls": counts.get(rows[code].id, (0, 0))[0], "failed": int(counts.get(rows[code].id, (0, 0))[1])}
            for code, spec in SYSTEMS.items()]


def set_mode(db: Session, tenant_id: int, code: str, how: str) -> dict[str, Any]:
    if code not in SYSTEMS:
        raise ValueError(f"No simulated system '{code}'")
    if how not in ("on", "off", "fail"):
        raise ValueError("Mode must be on, off or fail")
    row = _connection(db, tenant_id, code)
    row.is_active = how != "off"
    headers = {k: v for k, v in json.loads(row.headers_json or "{}").items() if k != "X-Stub-Fail"}
    if how == "fail":
        headers["X-Stub-Fail"] = "1"
    row.headers_json = json.dumps(headers)
    db.flush()
    return next(s for s in systems(db, tenant_id) if s["code"] == code)


# ---------------------------------------------------------------- ready-made outbound operations (Flow Studio's API steps)

# code -> (system, name, method, path, pattern, what it does)
OPERATIONS: dict[str, tuple[str, str, str, str, str, str]] = {
    "BILLING_REGISTER_CUSTOMER": ("stub_billing", "Register a customer in billing", "POST", "/accountManagement/v4/party", "request_reply",
                                  "Publishes a customer or prospect (id, number, name ...) to billing and returns its acknowledgement and billing reference"),
    "BILLING_CREATE_ACCOUNT": ("stub_billing", "Create a billing account", "POST", "/accountManagement/v4/billingAccount", "request_reply",
                               "Opens a billing account for a customer and returns the account reference"),
    "BILLING_START": ("stub_billing", "Start billing for a service", "POST", "/customerBillManagement/v4/billingActivation", "request_reply",
                      "Starts charging for an activated service"),
    "NETWORK_ACTIVATE_SERVICE": ("stub_network", "Activate a service on the network", "POST", "/serviceActivation/v4/service", "request_reply",
                                 "Activates an installed service and returns the activation reference"),
    "WAREHOUSE_ISSUE_EQUIPMENT": ("stub_material", "Issue equipment from the warehouse", "POST", "/MM_GOODSMVT_SRV/GoodsIssue", "request_reply",
                                  "Reserves and issues an ONT, router or SIM and returns the serial numbers"),
    "ERP_CREATE_CUSTOMER": ("stub_erp", "Create the customer in ERP Finance", "POST", "/customers", "request_reply",
                            "Creates the customer master record in the finance system and returns its number"),
    "MOBILE_PROVISION_SUBSCRIBER": ("stub_elements", "Provision a mobile subscriber", "POST", "/subscribers", "request_reply",
                                    "Provisions a mobile line on the network elements (HSS, PCF, OCS)"),
    "MARKETING_SEND_MESSAGE": ("stub_marketing", "Send an email / SMS", "POST", "/messages", "request_only",
                               "Sends a message through the marketing gateway (nothing comes back)"),
    # the two operations GIS & geo-fencing calls (crm_core/gis_service.py) - their codes are what it asks for
    "GIS_GEOCODE": ("stub_gis", "Geocode a site address", "POST", "/geocode", "request_reply",
                    "Finds a customer site's latitude and longitude from its address"),
    "GIS_FEATURES": ("stub_gis", "Read the network's zones, PoPs and fibre routes", "GET",
                     "/wfs?service=WFS&version=2.0.0&request=GetFeature&typeNames=network:all&outputFormat=application/json", "request_reply",
                     "Returns the serviceable / build-on-demand / partner / no-go zones, PoPs, splice points and fibre routes as GeoJSON"),
    # the KYC lookup (crm_core/kyc_service.py) - a prospect's / consumer's details filled from the provider
    "KYC_LOOKUP": ("stub_kyc", "Look up a customer's KYC record", "POST", "/kyc/v1/verify", "request_reply",
                   "Verifies an identity or business number (with the customer's consent) and returns the registered name, address and contact"),
    # the vendor side of Material Management (crm_core/material_vendor.py)
    "VENDOR_PO_SEND": ("stub_vendor", "Send a purchase order to the vendor", "POST", "/purchase-orders", "request_reply",
                       "Sends a purchase order; the vendor acknowledges it with its order number and a delivery date"),
    "VENDOR_RMA_SEND": ("stub_vendor", "Return faulty units to the vendor (RMA)", "POST", "/returns", "request_reply",
                        "Raises a return (RMA) for faulty or warranty units; the vendor authorises it with an RMA number"),
    "VENDOR_STATUS": ("stub_vendor", "Ask the vendor where an order is", "POST", "/purchase-orders/status", "request_reply",
                      "Returns the shipments (ASN with serial numbers) and invoices the vendor has for a purchase order"),
}


# what each ready-made operation expects to receive ("*": required) - Flow Studio's integration assistant maps the
# flow's fields onto these
REQUEST_FIELDS: dict[str, tuple[str, ...]] = {
    "BILLING_REGISTER_CUSTOMER": ("customer_id*", "customer_number*", "name", "email", "phone", "segment"),
    "BILLING_CREATE_ACCOUNT": ("customer_id*", "account_name", "billing_address", "currency"),
    "BILLING_START": ("service_id*", "order_id", "start_date"),
    "NETWORK_ACTIVATE_SERVICE": ("service_id*", "order_id*", "address"),
    "WAREHOUSE_ISSUE_EQUIPMENT": ("order_id*", "item*", "quantity", "site"),
    "ERP_CREATE_CUSTOMER": ("customer_id*", "name*", "tax_id", "address"),
    "MOBILE_PROVISION_SUBSCRIBER": ("msisdn*", "sim*", "plan"),
    "MARKETING_SEND_MESSAGE": ("to*", "message*", "channel"),
    "GIS_GEOCODE": ("address*",),
    "GIS_FEATURES": (),
    "KYC_LOOKUP": ("idType*", "idNumber*", "segment", "consent*"),
    "VENDOR_PO_SEND": ("poNumber*", "lines*", "deliverTo", "requestedDate"),
    "VENDOR_RMA_SEND": ("rmaNumber*", "lines*", "reason"),
    "VENDOR_STATUS": ("poNumber*", "vendorOrder"),
}
# what a simulated system's acknowledgement carries (answer() below): name -> what it is
ACK_FIELDS: dict[str, str] = {"id": "the system's own reference", "status": "acknowledged", "acknowledged": "true",
                              "receivedAt": "when it was received", "message": "what the system said"}
# words in a description -> the simulated system it is about
SYSTEM_WORDS: dict[str, tuple[str, ...]] = {
    "stub_billing": ("billing", "bill", "brm", "charging", "invoice", "account"),
    "stub_network": ("network", "activation", "activate", "oss", "provision"),
    "stub_material": ("warehouse", "equipment", "material", "stock", "ont", "router", "logistics"),
    "stub_inventory": ("inventory", "resource"),
    "stub_elements": ("mobile", "subscriber", "sim", "msisdn", "hlr", "hss"),
    "stub_marketing": ("email", "sms", "whatsapp", "marketing", "campaign", "message"),
    "stub_erp": ("erp", "finance", "sap", "accounting", "ledger", "gst", "tax"),
    "stub_gis": ("gis", "map", "geocode", "coverage", "zone", "route", "geofence", "location"),
    "stub_kyc": ("kyc", "identity", "aadhaar", "gstin", "pan", "digilocker", "ckyc", "verify"),
    "stub_vendor": ("vendor", "supplier", "purchase order", "asn", "rma", "procurement"),
}


def is_simulated(conn) -> bool:
    return conn is not None and str(getattr(conn, "code", "")) in SYSTEMS


def standard_operations(db: Session, tenant_id: int) -> list[str]:
    """Adds the ready-made operations to the simulated systems (those not there yet) - the codes added."""
    from app.models.integration_hub import HubOperation

    have = {c for (c,) in db.query(HubOperation.code).filter(HubOperation.tenant_id == tenant_id)}
    added = []
    for code, (system, name, method, path, pattern, what) in OPERATIONS.items():
        if code in have:
            continue
        conn = _connection(db, tenant_id, system)
        db.add(HubOperation(tenant_id=tenant_id, connection_id=conn.id, code=code, name=name, description=f"{what} (simulated {SYSTEMS[system]['name']})",
                            protocol="rest", method=method, path=path, pattern=pattern, mode="sync", reply_via="response", is_active=True))
        added.append(code)
    db.flush()
    return added


def answer(conn, method: str, url: str, body: bytes | None) -> tuple[int, dict[str, Any]]:
    """What a simulated system answers an Integration Hub call with: an acknowledgement carrying its own reference,
    or a 503 when the system is set to fail."""
    try:
        request = json.loads(body or b"{}")
    except ValueError:
        request = {"raw": (body or b"").decode("utf-8", "replace")[:500]}
    spec = SYSTEMS.get(conn.code, {"name": conn.name})
    if mode(conn) == "fail":
        return 503, {"code": "503", "reason": "Service Unavailable", "message": f"{spec['name']} is not answering (simulated failure)", "@type": "Error"}
    if conn.code == "stub_gis":  # answers with content, not an acknowledgement: positions and the network's features
        from urllib.parse import parse_qs, urlsplit

        from app.integration import stub_gis

        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        return stub_gis.answer(method, url, {**query, **(request if isinstance(request, dict) else {})})
    if conn.code == "stub_kyc":  # answers with the registered record (or 404 / 403 / 422)
        from app.integration import stub_kyc

        return stub_kyc.answer(request if isinstance(request, dict) else {})
    if conn.code == "stub_vendor":  # acknowledgements with the vendor's own numbers and dates, shipments, invoices
        from app.integration import stub_vendor

        return stub_vendor.answer(url, request if isinstance(request, dict) else {})
    prefix = {"stub_billing": "BILL", "stub_network": "ACT", "stub_material": "GI", "stub_erp": "ERP", "stub_elements": "SUB",
              "stub_marketing": "MSG", "stub_inventory": "RES"}.get(conn.code, "REF")
    ref = f"{prefix}-{uuid.uuid4().hex[:8].upper()}"
    return 201, {"id": ref, "status": "acknowledged", "acknowledged": True, "system": spec["name"], "receivedAt": _stamp(),
                 "message": f"{spec['name']} received the request", "received": request, "@type": "Acknowledgement"}


# ---------------------------------------------------------------- what each system answers


def _stamp() -> str:
    from app.timeutils import utcnow

    return utcnow().isoformat(timespec="seconds") + "Z"


def billing_party(party_id: int, name: str) -> dict[str, Any]:
    ref = f"BCUST-{party_id:06d}"
    return {"id": ref, "href": f"/accountManagement/v4/partyAccount/{ref}", "name": name, "state": "active", "accountType": "customer",
            "creditLimit": {"unit": "INR", "value": 0}, "lastModified": _stamp(), "@type": "PartyAccount"}


def billing_account(billing_account_id: int, customer_ref: str) -> dict[str, Any]:
    ref = f"BACCT-{billing_account_id:06d}"
    return {"id": ref, "href": f"/accountManagement/v4/billingAccount/{ref}", "state": "active", "accountType": "billing",
            "relatedParty": [{"id": customer_ref, "role": "owner", "@referredType": "PartyAccount"}],
            "billStructure": {"cycleSpecification": {"name": "Monthly-01", "billingPeriod": "month"}}, "lastModified": _stamp(), "@type": "BillingAccount"}


def billing_profile(profile_id: int, account_ref: str) -> dict[str, Any]:
    ref = f"BPROF-{profile_id:06d}"
    return {"id": ref, "href": f"/accountManagement/v4/billingAccount/{account_ref}/paymentPlan/{ref}", "state": "active",
            "billingAccount": {"id": account_ref}, "@type": "BillingProfile"}


def billing_start(service_account_id: int) -> dict[str, Any]:
    ref = f"BILL-{uuid.uuid4().hex[:10].upper()}"
    return {"id": ref, "href": f"/customerBillManagement/v4/billingActivation/{ref}", "state": "billingStarted",
            "serviceAccount": {"id": f"SA-{service_account_id:06d}"}, "firstBillDate": _stamp()[:10], "proration": "daily",
            "@type": "BillingActivation"}


def network_activation(order_item_id: int) -> dict[str, Any]:
    ref = f"NETACT-{uuid.uuid4().hex[:10].upper()}"
    return {"id": ref, "href": f"/ServiceActivationAndConfiguration/v4/service/{ref}", "state": "active", "operatingStatus": "running",
            "serviceSpecification": {"id": "CFS-BROADBAND", "name": "Broadband access"}, "externalId": f"OI-{order_item_id}",
            "serviceCharacteristic": [{"name": "adminState", "value": "unlocked"}, {"name": "profile", "value": "default"}],
            "activationDate": _stamp(), "@type": "Service"}


def element_provision(element: str, label: str, payload: dict[str, Any]) -> dict[str, Any]:
    ref = f"{label}-{uuid.uuid4().hex[:10].upper()}"
    return {"id": ref, "element": label, "result": "SUCCESS", "resultCode": "2001", "transactionId": uuid.uuid4().hex[:16],
            "subscriber": {k: payload[k] for k in ("msisdn", "iccid", "imsi") if k in payload}, "completedAt": _stamp()}


WAREHOUSES = ("BLR1/FS01", "BLR1/FS02", "MUM2/FS01", "DEL1/FS03")


def material_issue(resources: list[dict[str, Any]], order_ref: str) -> dict[str, Any]:
    """An ERP goods issue (movement type 261) for the equipment an order takes - one item per device, serial numbered."""
    plant, location = random.choice(WAREHOUSES).split("/")
    doc = str(4900000000 + random.randint(1, 99999999))
    items = [{"item": f"{i * 10:04d}", "material": {"ont": "ONT-HG8245H", "cpe": "CPE-AX3000", "router": "RTR-AX3000", "fwa_cpe": "CPE-5G-NR",
                                                       "sim": "SIM-USIM-128K"}.get(r["type"], r["type"].upper()),
              "serialNumber": r.get("identifier", ""), "quantity": 1, "unit": "EA", "plant": plant, "storageLocation": location, "movementType": "261"}
             for i, r in enumerate(resources, start=1)]
    return {"d": {"MaterialDocument": doc, "MaterialDocumentYear": _stamp()[:4], "PostingDate": _stamp()[:10], "Reference": order_ref,
                  "to_MaterialDocumentItem": {"results": items}}}


def marketing_message(request: dict[str, Any]) -> dict[str, Any]:
    return {"messageId": f"MSG-{uuid.uuid4().hex[:12].upper()}", "status": "accepted", "to": request.get("to"), "queuedAt": _stamp()}


def erp_customer(name: str) -> dict[str, Any]:
    ref = f"ERP-CUST-{uuid.uuid4().hex[:8].upper()}"
    return {"Customer": ref, "CustomerName": name, "CompanyCode": "1000", "ReconciliationAccount": "140000", "Status": "created"}


def element_update(label: str, msisdn: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
    """A network element changing a subscriber it already has (barring, roaming, SIM, state, plan, balance)."""
    return {"id": f"{label}-{uuid.uuid4().hex[:10].upper()}", "element": label, "result": "SUCCESS", "resultCode": "2001",
            "transactionId": uuid.uuid4().hex[:16], "subscriber": {"msisdn": msisdn}, "operation": action,
            "applied": {k: v for k, v in payload.items() if k not in ("element", "msisdn")}, "completedAt": _stamp()}


def finance_document(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """An ERP finance posting: a customer invoice (DR), an incoming payment (DZ) or a credit memo (DG)."""
    doc_type = {"invoice": "DR", "payment": "DZ", "credit_memo": "DG"}[kind]
    doc = str({"DR": 1800000000, "DZ": 1400000000, "DG": 1700000000}[doc_type] + random.randint(1, 99999999))
    return {"AccountingDocument": doc, "AccountingDocumentType": doc_type, "CompanyCode": "1000", "FiscalYear": _stamp()[:4],
            "PostingDate": _stamp()[:10], "Reference": payload.get("Reference", ""), "Amount": payload.get("Amount"),
            "Currency": "INR", "Status": "posted"}


EQUIPMENT = ("ont", "cpe", "router", "fwa_cpe", "sim")
