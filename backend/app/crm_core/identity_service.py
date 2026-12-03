"""KYC / identity verification (Phase 3: B2C process pack).

submit_verification is the one call INT-13 makes. _stub_check is a
deterministic stand-in for a real provider call - same
testable-without-a-live-system convention as order_service's network/SIM/
IP stand-ins: "FAIL" in the id_number rejects outright, "PENDING"
simulates a provider that can't decide synchronously (the case the 2h
kyc_verification SLA clock exists for), anything else verifies
immediately.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import sla_service
from app.models.identity import IdentityVerification, VerificationStatus
from app.models.sla import SlaClock
from app.timeutils import utcnow


# the identity documents accepted - national ones of the regions served (India: Aadhaar, PAN, voter ID; Gulf: iqama) and international
ID_TYPES = ("national_id", "passport", "aadhaar", "pan", "driving_licence", "voter_id", "residence_permit", "iqama", "commercial_registration")
_ID_ALIASES = {"aadhar": "aadhaar", "aadhaar_card": "aadhaar", "pan_card": "pan", "driving_license": "driving_licence", "dl": "driving_licence",
               "voter_card": "voter_id", "epic": "voter_id", "national_identity": "national_id", "id_card": "national_id",
               "resident_permit": "residence_permit", "cr": "commercial_registration"}


def _stub_check(id_number: str) -> str:
    upper = id_number.upper()
    if "FAIL" in upper:
        return "rejected"
    if "PENDING" in upper:
        return "pending"
    return "verified"


def submit_verification(
    db: Session, tenant_id: int, party_id: int, provider_name: str, id_type: str, id_number: str
) -> IdentityVerification:
    from app.models.crm import Party
    from app.crm_core.b2c_order_service import is_b2c
    party = db.get(Party, party_id)
    if party is None or party.tenant_id != tenant_id:
        raise ValueError("Customer not found in this workspace")
    id_type = str(id_type).strip().lower().replace(" ", "_").replace("-", "_")
    id_type = _ID_ALIASES.get(id_type, id_type)
    if id_type not in ID_TYPES:
        raise ValueError("Unsupported identity document type - use one of: " + ", ".join(ID_TYPES))
    if is_b2c(party) and id_type == "commercial_registration":
        raise ValueError("Commercial registration is for businesses. Select a personal identity document for this B2C customer.")
    if is_b2c(party) and provider_name.upper() == "WATHQ":
        raise ValueError("WATHQ is the business registration provider. Select a personal identity verification provider for this B2C customer.")
    # a connected KYC provider (Integration Hub KYC_LOOKUP) decides the documents it checks; else the built-in stand-in
    from app import capabilities

    said = capabilities.service("kyc.provider_check")(db, tenant_id, id_type, id_number, "B2C" if is_b2c(party) else "B2B")
    if said is not None:
        outcome, provider_said = said
        detail = (provider_said if outcome == "rejected" else f"Verified by the KYC provider - {provider_said}")[:300]
    else:
        outcome = _stub_check(id_number)
        detail = {
            "verified": "",
            "rejected": f"{provider_name} rejected this identity document.",
            "pending": f"{provider_name} could not decide synchronously - awaiting the KYC auto-approval window.",
        }[outcome]

    verification = IdentityVerification(
        tenant_id=tenant_id,
        party_id=party_id,
        provider_name=provider_name,
        id_type=id_type,
        id_last4=id_number[-4:],
        status=VerificationStatus(outcome),
        detail=detail,
    )
    if outcome != "pending":
        verification.resolved_at = utcnow()
    db.add(verification)
    db.flush()

    if outcome == "pending":
        sla_service.start_clock(db, tenant_id, "kyc_verification", "identity_verification", verification.id)

    return verification


def _handle_kyc_breach(db: Session, clock: SlaClock, correlation_id: int) -> dict[str, Any]:
    verification = db.get(IdentityVerification, clock.entity_id)
    if verification is None or verification.status != VerificationStatus.pending:
        return {"outcome": "skipped", "detail": "Verification is no longer pending - nothing to do."}
    verification.status = VerificationStatus.verified
    verification.resolved_at = utcnow()
    verification.detail = "Auto-approved - the KYC SLA grace period lapsed with no manual decision."
    db.flush()
    return {"outcome": "verified", "detail": f"Identity verification {verification.id} auto-approved after SLA breach."}


sla_service.register_breach_handler("kyc_verification", _handle_kyc_breach)
