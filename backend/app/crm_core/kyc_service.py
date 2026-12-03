"""KYC from the provider: a prospect's or consumer's details filled in from a KYC lookup instead of typed.

The user gives one number - a GSTIN, PAN or CIN for a business; Aadhaar, PAN, voter ID, driving licence or passport
for a person - and the customer's consent. The lookup goes to the operator's KYC provider through the Integration Hub
(operation KYC_LOOKUP), never anywhere else, and every exchange is in the Hub's message log. What comes back is
mapped onto the customer's form: the name, e-mail and phone the form asks for, and the party page's own fields
(registered legal name, GSTIN, PAN, CIN, company type, address, primary contact; first / last name, date of birth,
gender, ID proof, address for a person).

The lookup hands the form a signed token of what the provider verified. When the prospect (INT-15) or consumer (INT-41)
is created with it, `attach` writes the verified details the user didn't change and records the identity check as
passed (IdentityVerification, provider + masked number) - the KYC is then done, not just typed. A token is only good
for this tenant and for a day, and can't be altered: a forged or edited one is ignored.

For a demo, "Connect the simulated provider" (integration/stub_kyc.py) sets up the Hub connection and operation; a
real provider is the same operation pointed at its address.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

from sqlalchemy.orm import Session

OPERATION = "KYC_LOOKUP"
TOKEN_HOURS = 24
# what can be looked up, per kind of customer
ID_TYPES: dict[str, list[dict[str, str]]] = {
    "B2B": [{"key": "gstin", "label": "GSTIN", "hint": "15 characters, e.g. 29AABCS1429B1ZB"},
            {"key": "pan", "label": "PAN", "hint": "Business PAN, e.g. AABCS1429B"},
            {"key": "cin", "label": "CIN", "hint": "21 characters, e.g. U72200KA2011PTC123456"}],
    "B2C": [{"key": "aadhaar", "label": "Aadhaar", "hint": "12 digits"},
            {"key": "pan", "label": "PAN", "hint": "e.g. ABCPS1234K"},
            {"key": "voter_id", "label": "Voter ID", "hint": "3 letters + 7 digits"},
            {"key": "driving_licence", "label": "Driving licence", "hint": "e.g. KA0120110012345"},
            {"key": "passport", "label": "Passport", "hint": "a letter + 7 digits"}],
}
# the party page's ID proof picklist values
_ID_PROOF = {"aadhaar": "Aadhaar", "pan": "PAN", "voter_id": "Voter ID", "driving_licence": "Driving licence", "passport": "Passport"}


class KycError(ValueError):
    pass


# ---------------------------------------------------------------- set-up


def status(db: Session, tenant_id: int) -> dict[str, Any]:
    """Whether a KYC provider is connected (the Hub operation KYC_LOOKUP, switched on) - and which."""
    from app.integration import stub_systems
    from app.models.integration_hub import HubConnection, HubOperation

    op = db.query(HubOperation).filter(HubOperation.tenant_id == tenant_id, HubOperation.code == OPERATION).first()
    conn = db.get(HubConnection, op.connection_id) if op is not None else None
    ready = bool(op is not None and op.is_active and conn is not None and conn.is_active)
    return {"connected": ready, "provider": conn.name if conn is not None else None,
            "simulated": bool(conn is not None and stub_systems.is_simulated(conn)), "id_types": ID_TYPES}


def connect_simulated(db: Session, tenant_id: int) -> dict[str, Any]:
    """Connects the simulated KYC provider: its Hub connection and the KYC_LOOKUP operation. Swap it for the real provider
    by pointing the connection's base URL (and the operation's path) at it."""
    from app.integration import stub_systems
    from app.models.integration_hub import HubOperation

    conn = stub_systems._connection(db, tenant_id, "stub_kyc")
    conn.is_active = True
    system, name, method, path, pattern, what = stub_systems.OPERATIONS[OPERATION]
    op = db.query(HubOperation).filter(HubOperation.tenant_id == tenant_id, HubOperation.code == OPERATION).first()
    if op is None:
        op = HubOperation(tenant_id=tenant_id, code=OPERATION)
        db.add(op)
    op.connection_id, op.name, op.description = conn.id, name, f"{what} (simulated {stub_systems.SYSTEMS[system]['name']})"
    op.protocol, op.method, op.path, op.pattern, op.mode, op.reply_via, op.is_active = "rest", method, path, pattern, "sync", "response", True
    db.flush()
    return status(db, tenant_id)


# ---------------------------------------------------------------- the lookup


def _clean(id_type: str, number: str) -> str:
    from app.crm_core import contact_format

    text = "".join(str(number or "").split()).replace("-", "").upper()
    if not text:
        raise KycError("Enter the number to look up")
    problem = contact_format.format_problem(id_type, text) if id_type in contact_format.FORMATS else None
    if problem:
        label = next((t["label"] for ts in ID_TYPES.values() for t in ts if t["key"] == id_type), id_type)
        raise KycError(f"{label} {problem}")
    return text


def lookup(db: Session, tenant_id: int, id_type: str, id_number: str, segment: str | None = None, consent: bool = False,
           user_id: int | None = None) -> dict[str, Any]:
    """Asks the provider; returns what to put on the form: {values (name/email/phone/segment), details (the party page's
    fields), verified (what the provider says, for the panel), token}."""
    from app import capabilities

    id_type = str(id_type or "").strip().lower()
    seg = (segment or "").upper()[:3] or None
    if seg not in (None, "B2B", "B2C"):
        seg = None
    allowed = {t["key"] for t in ID_TYPES.get(seg or "", ID_TYPES["B2B"] + ID_TYPES["B2C"])}
    if id_type not in allowed:
        raise KycError(f"For a {seg or 'customer'} look up one of: " + ", ".join(sorted(allowed)))
    if not consent:
        raise KycError("Confirm the customer agreed to the KYC lookup first")
    number = _clean(id_type, id_number)
    if not status(db, tenant_id)["connected"]:
        raise KycError("No KYC provider is connected - an administrator connects one (or the simulated provider for a demo)")
    from app.hub.outbound import CallFailed, NotConfigured

    try:
        answer = capabilities.service("hub.call")(db, tenant_id, OPERATION, {"idType": id_type, "idNumber": number, "segment": seg or "",
                                                                             "consent": True}, source="KYC lookup", force_sync=True)
    except CallFailed as failure:
        said = ""
        if failure.response is not None:
            try:
                said = json.loads(failure.response.body or b"{}").get("message", "")
            except ValueError:
                said = ""
        if failure.status == 404:
            raise KycError(said or "The provider has no record for this number - check it, or fill the details by hand") from None
        raise KycError(said or f"The KYC provider didn't answer ({failure.message}) - try again, or fill the details by hand") from None
    except NotConfigured as problem:
        raise KycError(str(problem)) from None
    record = answer.get("reply") if isinstance(answer, dict) and "reply" in answer else answer
    if not isinstance(record, dict) or not isinstance(record.get("entity"), dict):
        raise KycError("The KYC provider's answer had no record in it")
    entity = record["entity"]
    kind = "B2B" if entity.get("kind") == "business" else "B2C"
    if seg and seg != kind:
        raise KycError(f"This {id_type.upper()} belongs to a {'business' if kind == 'B2B' else 'person'} - pick the matching customer type")
    values, details = _form(kind, id_type, number, entity)
    verified = {"provider": record.get("provider") or "KYC provider", "source": record.get("source") or "", "status": record.get("status") or "VERIFIED",
                "reference": record.get("requestId") or "", "id_type": id_type, "id_masked": record.get("idNumberMasked") or number[-4:],
                "match_score": record.get("matchScore"), "verified_at": record.get("verifiedAt") or "", "segment": kind,
                "fields": len(details) + len([v for v in values.values() if v])}
    token = _sign({"t": tenant_id, "u": user_id, "at": int(time.time()), "seg": kind, "id_type": id_type, "last4": number[-4:],
                   "provider": verified["provider"], "ref": verified["reference"], "source": verified["source"], "details": details})
    return {"values": values, "details": details, "verified": verified, "token": token}


def _form(kind: str, id_type: str, number: str, e: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The provider's record as the form's values and the party page's fields."""
    address = e.get("address") or {}
    common = {"address_line1": address.get("line1"), "address_line2": address.get("line2") or address.get("locality"),
              "city": address.get("city"), "state": address.get("state"), "postal_code": address.get("pincode"), "country": address.get("country") or "India"}
    contact = e.get("contact") or {}
    if kind == "B2B":
        details = {"legal_name": e.get("legalName"), "trading_name": e.get("tradeName"), "company_type": e.get("constitution"),
                   "registration_number": e.get("cin") or None, "tax_id": e.get("gstin"), "pan": e.get("pan"), "website": e.get("website"),
                   "annual_revenue": e.get("turnoverBand"), "employee_count": e.get("employeesBand"),
                   "contact_name": contact.get("name"), "contact_designation": contact.get("designation"),
                   "contact_email": contact.get("email"), "contact_phone": contact.get("mobile"), **common}
        values = {"segment": "B2B", "name": e.get("tradeName") or e.get("legalName"), "email": contact.get("email"), "phone": contact.get("mobile")}
    else:
        name = e.get("name") or {}
        details = {"first_name": name.get("first"), "last_name": name.get("last"), "date_of_birth": e.get("dateOfBirth"), "gender": e.get("gender"),
                   "id_type": _ID_PROOF.get(id_type), "id_number": number, "kyc_status": "Verified", **common}
        values = {"segment": "B2C", "name": name.get("full") or " ".join(x for x in (name.get("first"), name.get("last")) if x),
                  "email": contact.get("email"), "phone": contact.get("mobile")}
    return ({k: v for k, v in values.items() if v not in (None, "")}, {k: v for k, v in details.items() if v not in (None, "")})


# ---------------------------------------------------------------- the token: what the provider verified, signed


def _key() -> bytes:
    from app.config import get_settings

    return hashlib.sha256(("kyc-prefill:" + get_settings().jwt_secret_key).encode()).digest()


def _sign(payload: dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":"), default=str).encode()).decode().rstrip("=")
    mac = hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{mac}"


def read_token(token: Any, tenant_id: int) -> dict[str, Any] | None:
    """The verified lookup a token carries - None when it is missing, altered, another tenant's or more than a day old."""
    if not isinstance(token, str) or token.count(".") != 1 or len(token) > 20000:
        return None
    body, mac = token.split(".")
    if not hmac.compare_digest(hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()[:32], mac):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("t") != tenant_id or time.time() - float(payload.get("at") or 0) > TOKEN_HOURS * 3600:
        return None
    return payload


def attach(db: Session, tenant_id: int, party, token: Any, typed: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """A customer created from a KYC lookup: the verified details the user didn't type over are written to the party, and
    the identity check is recorded as passed. Nothing happens without a valid token."""
    payload = read_token(token, tenant_id)
    if payload is None:
        return None
    from app.crm_core import page_service
    from app.models.identity import IdentityVerification, VerificationStatus
    from app.timeutils import utcnow

    typed = typed or {}
    # the number that was verified, changed on the form afterwards: that is not what the provider checked
    key = {"gstin": "tax_id", "pan": "pan", "cin": "registration_number"}.get(str(payload.get("id_type")), "id_number")
    if payload.get("seg") == "B2C" and payload.get("id_type") == "pan":
        key = "id_number"
    now = "".join(str(typed.get(key) or "").split()).upper()
    if now and not now.endswith(str(payload.get("last4") or "").upper()):
        return None
    details = {k: v for k, v in (payload.get("details") or {}).items() if k not in typed and k not in ("name", "segment")}
    if details:
        try:
            page_service.save_values(db, tenant_id, "party", party, details)
        except ValueError:
            pass  # a field the page doesn't take - the verification below still stands
    check = IdentityVerification(tenant_id=tenant_id, party_id=party.id, provider_name=str(payload.get("provider") or "KYC provider")[:100],
                                 id_type=str(payload.get("id_type") or "")[:50], id_last4=str(payload.get("last4") or "")[-4:],
                                 status=VerificationStatus.verified, resolved_at=utcnow(),
                                 detail=f"Fetched from {payload.get('source') or 'the KYC provider'} - ref {payload.get('ref') or '-'}"[:300])
    db.add(check)
    db.flush()
    return {"verification_id": check.id, "kyc": "verified", "provider": check.provider_name}


def provider_check(db: Session, tenant_id: int, id_type: str, id_number: str, segment: str | None) -> tuple[str, str] | None:
    """INT-13's identity check through the connected provider: ("verified" | "rejected", what it said). None when no
    provider is connected or the document isn't one it checks - the built-in check decides then."""
    id_type = str(id_type or "").lower()
    if id_type not in {t["key"] for ts in ID_TYPES.values() for t in ts} or not status(db, tenant_id)["connected"]:
        return None
    try:
        found = lookup(db, tenant_id, id_type, id_number, segment, consent=True)
    except KycError as exc:
        return "rejected", str(exc)[:300]
    v = found["verified"]
    return "verified", f"{v['provider']}: {v['source']} - ref {v['reference']}"[:300]
