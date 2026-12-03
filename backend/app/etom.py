"""TM Forum eTOM (GB921) - the process elements the B2C consumer order journey follows, and the journey itself.

One source for both the Functional Map (its B2C processes and the eTOM element shown on each step) and the
journey engine (crm_core/b2c_journey.py - the stages an order goes through). eTOM Operations, Fulfillment
vertical: Customer Relationship Management (1.1.1), Service Management & Operations (1.1.2), Resource Management
& Operations (1.1.3), with Bill Payments & Receivables Management for the prepaid advance.
"""

from __future__ import annotations

from typing import Any

# eTOM process elements (classic Operations numbering) the journey uses
ETOM: dict[str, str] = {
    "1.1.1.4": "Selling",
    "1.1.1.4.3": "Negotiate Sales / Contract",
    "1.1.1.5": "Order Handling",
    "1.1.1.5.1": "Determine Customer Order Feasibility",
    "1.1.1.5.2": "Authorize Credit",
    "1.1.1.5.4": "Complete Customer Order",
    "1.1.1.5.5": "Issue Customer Orders",
    "1.1.1.10": "Bill Payments & Receivables Management",
    "1.1.2.2.1": "Design Solution",
    "1.1.2.2.2": "Allocate Specific Service Parameters to Services",
    "1.1.2.2.4": "Implement, Configure & Activate Service",
    "1.1.3.2.1": "Allocate & Install Resource",
    "1.1.3.2.2": "Configure & Activate Resource",
    "1.1.3.2.7": "Resource Logistics (deliver to customer)",
}

# The journey's stages, in order. applies(service, payment, channel, sim_type) says whether a stage is part of
# a given order's journey; intent is the step that does it.
STAGES: list[dict[str, Any]] = [
    {"key": "capture", "label": "Consumer order raised", "intent": "INT-104", "etom": ["1.1.1.5.5"]},
    {"key": "configure", "label": "Product configuration", "intent": "INT-160", "etom": ["1.1.2.2.1"]},
    {"key": "approval", "label": "Discount approval (per the approval setup)", "intent": "INT-36", "etom": ["1.1.1.4.3"]},
    {"key": "feasibility", "label": "Feasibility check", "intent": "INT-161", "etom": ["1.1.1.5.1"]},
    {"key": "reserve", "label": "Reserve resources", "intent": "INT-162", "etom": ["1.1.2.2.2", "1.1.3.2.1"]},
    {"key": "payment", "label": "Advance payment (prepaid)", "intent": "INT-163", "etom": ["1.1.1.10", "1.1.1.5.2"]},
    {"key": "activation", "label": "Activation - fulfilment pattern", "intent": "INT-164", "etom": ["1.1.2.2.4", "1.1.3.2.2"]},
    {"key": "shipping", "label": "Ship the SIM", "intent": "INT-165", "etom": ["1.1.3.2.7"]},
    {"key": "complete", "label": "Order complete", "intent": None, "etom": ["1.1.1.5.4"]},
]
STAGE_KEYS = [s["key"] for s in STAGES]


def stage_label(key: str, service: str = "", payment: str = "") -> str:
    """A stage's name for this kind of order."""
    if key == "reserve":
        return "Number reservation (number & SIM)" if service == "mobile" else "Reserve network resources"
    if key == "payment":
        return "Advance payment" if payment == "prepaid" else "Credit authorisation"
    if key == "activation":
        return "Activation - " + ("standard mobile activation (HLR/HSS, policy, charging, network) - no installation" if service == "mobile"
                                  else "5G/4G fixed-wireless pattern (SIM, router, radio)" if service == "fixed_wireless"
                                  else "fixed-line pattern (installation, test)")
    if key == "feasibility":
        if service == "mobile":
            return "Number feasibility (eligibility, vanity and standard numbers, SIM stock)"
        return "Feasibility check" + (" (radio coverage at the site)" if service == "fixed_wireless" else " (the site and the network)")
    return next(s["label"] for s in STAGES if s["key"] == key)


def etom_text(codes: list[str]) -> str:
    return " · ".join(f"{c} {ETOM[c]}" for c in codes if c in ETOM)


# The Functional Map's B2C processes - the journey's steps for each kind of order, eTOM element per step
def _steps(service: str, payment: str) -> list[str]:
    # feasibility is the order-level check (INT-161) - no Presales in a consumer order's journey
    steps = ["INT-15", "INT-41", "INT-104", "INT-160", "INT-36", "INT-161", "INT-162"]
    if payment == "prepaid":
        steps.append("INT-163")
    steps += ["INT-164", "INT-117"]
    if service == "mobile":
        steps.append("INT-165")
    else:
        steps += ["INT-26", "INT-27"]  # installation, connectivity test (TOM field work)
    return [*steps, "INT-105", "INT-71"]


STEP_ETOM: dict[str, str] = {
    "INT-15": "1.1.1.4", "INT-41": "1.1.1.4", "INT-104": "1.1.1.5.5", "INT-160": "1.1.2.2.1", "INT-36": "1.1.1.4.3",
    "INT-161": "1.1.1.5.1", "INT-162": "1.1.2.2.2", "INT-163": "1.1.1.10", "INT-164": "1.1.2.2.4",
    "INT-117": "1.1.3.2.2", "INT-26": "1.1.3.2.1", "INT-27": "1.1.3.2.2", "INT-165": "1.1.3.2.7", "INT-105": "1.1.1.5",
    "INT-71": "1.1.1.5",
}

# what a step is called in a process where it means something narrower than its intent's name
STEP_LABELS: dict[str, dict[str, str]] = {
    "mobile": {"INT-161": "Number feasibility (vanity & standard numbers)", "INT-162": "Number reservation (number & SIM)",
               "INT-164": "Standard mobile activation", "INT-117": "Mobile activation in the network (HLR/HSS, policy, charging)"},
}

B2C_PROCESSES: list[dict[str, Any]] = [
    {"key": f"b2c_{service}_{payment}", "label": f"B2C {'Mobile' if service == 'mobile' else 'Fixed line'} - {payment} (eTOM)",
     "steps": _steps(service, payment), "etom": {c: f"{STEP_ETOM[c]} {ETOM[STEP_ETOM[c]]}" for c in _steps(service, payment) if c in STEP_ETOM},
     "step_labels": STEP_LABELS.get(service, {})}
    for service in ("fixed", "mobile") for payment in ("prepaid", "postpaid")
]
