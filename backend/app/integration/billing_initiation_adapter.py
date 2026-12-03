"""Internal adapter representing the external Billing system being told
to start billing a service account for real (TMF678 Billing territory) -
fired when the Acceptance Letter work order (Phase 5 fulfillment chain)
closes, distinct from order_adapter.apply_billing_adjustment (ongoing
proration against an already-billing account) and
order_adapter.set_billing_account_status (this platform's own
BillingAccount record). Simulated (stub_systems): answers like a billing
system's TMF666 / TMF678 API, and - given a session - each exchange is
recorded in the Integration Hub's message log.
"""

from __future__ import annotations

from typing import Any

from app.integration import stub_systems as stub


def initiate_billing(service_account_id: int, **trace: Any) -> str:
    return stub.exchange("stub_billing", "POST", "/customerBillManagement/v4/billingActivation",
                         {"serviceAccount": {"id": f"SA-{service_account_id:06d}"}, "action": "start", "@type": "BillingActivation"},
                         lambda _r: stub.billing_start(service_account_id), **trace)["id"]


def change_billing(service_account_id: int, asset_id: int, state: str, **trace: Any) -> str:
    """Billing told a service was suspended (billing paused), resumed, or terminated (final bill, billing stopped)."""
    action = {"suspend": "suspend", "resume": "resume", "terminate": "stop"}[state]
    return stub.exchange("stub_billing", "POST", "/customerBillManagement/v4/billingActivation",
                         {"serviceAccount": {"id": f"SA-{service_account_id:06d}"}, "service": {"id": f"AS-{asset_id}"}, "action": action,
                          "@type": "BillingActivation"},
                         lambda _r: {**stub.billing_start(service_account_id), "state": {"suspend": "billingSuspended", "resume": "billingStarted",
                                                                                         "stop": "billingStopped"}[action]}, **trace)["id"]


# Customer order management registers the billing hierarchy before anything is
# provisioned (eTOM Billing & Revenue Management - TMF666 Account Management):
# customer -> billing account -> billing profile. Each returns the billing
# system's reference for the record.


def register_customer(party_id: int, name: str, **trace: Any) -> str:
    return stub.exchange("stub_billing", "POST", "/accountManagement/v4/partyAccount",
                         {"name": name, "externalId": f"PARTY-{party_id}", "accountType": "customer", "@type": "PartyAccount"},
                         lambda _r: stub.billing_party(party_id, name), **trace)["id"]


def register_billing_account(billing_account_id: int, customer_ref: str, **trace: Any) -> str:
    return stub.exchange("stub_billing", "POST", "/accountManagement/v4/billingAccount",
                         {"externalId": f"BA-{billing_account_id}", "relatedParty": [{"id": customer_ref, "role": "owner"}], "@type": "BillingAccount"},
                         lambda _r: stub.billing_account(billing_account_id, customer_ref), **trace)["id"]


def register_billing_profile(billing_profile_id: int, billing_account_ref: str, **trace: Any) -> str:
    return stub.exchange("stub_billing", "POST", f"/accountManagement/v4/billingAccount/{billing_account_ref}/paymentPlan",
                         {"externalId": f"BP-{billing_profile_id}", "@type": "BillingProfile"},
                         lambda _r: stub.billing_profile(billing_profile_id, billing_account_ref), **trace)["id"]
