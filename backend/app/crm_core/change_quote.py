"""B2B post-order changes: an order straight away, or the quote process first.

A business (B2B) customer asks to change an installed service - modify (upgrade / downgrade), product or
promotion change, relocation, account transfer, disconnect, ... (INT-107 Change an asset, INT-08 Change a
live service). The change is worked out without placing it (abo_service.preview: the change order it
would make, rolled back) and the system decides whether it changes what the customer pays:

    commercial      the monthly (recurring) price of the service changes - for a change that keeps the
                    service (modify, product / promotion change, relocation, account transfer, MNP), or
                    it brings a one-time charge (an early termination charge, a relocation fee, ...)
    not commercial  same price, no charge - a technical change (a setting, a port-in, a resume, a
                    disconnect with nothing to pay)

Not commercial: the B2B change order is created at once (abo_service.submit), as before.

Commercial: the change goes through the B2B quote process, exactly as a new sale does - a quote on its own
opportunity ("Tata Steel - Modify: Fiber 900"), priced at the new monthly price, then
    INT-06 approve (its discount routes on the approval chain), INT-19 / INT-116 / INT-30 revise it,
    INT-109 / INT-22 the proposal (revised proposals for revised quotes), INT-23 the customer's answer,
    or INT-39 / INT-40 the customer's PO matched by Sales Ops,
    INT-24 (or INT-40's match) creates the order - here the CHANGE order of the installed service, at
    the price the customer accepted on the quote.

B2C customers are not touched: their changes are ordered directly, as before.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.abo import QuoteChange
from app.models.crm import Lead, LeadStatus, Opportunity, OpportunityConfig, OpportunityStage, Party, Quote, QuoteItem, QuoteStatus

# changes that take the service away (their recurring price going to nothing is not a renegotiation) or
# pause it - only a one-time charge makes these commercial
_NO_RECURRING = ("disconnect", "terminate", "port_out", "suspend", "resume")
_CENT = 0.005


def _r(value: Any) -> float:
    return round(float(value or 0), 2)


def is_b2b(party: Party | None) -> bool:
    from app.crm_core import b2c_order_service

    return party is not None and not b2c_order_service.is_b2c(party)


def _asset(db: Session, tenant_id: int, asset_id: Any, values: dict[str, Any]):
    from app.crm_core import abo_service
    from app.models.fulfillment import Asset

    try:
        asset = db.get(Asset, int(asset_id))
    except (TypeError, ValueError):
        asset = None
    if asset is None or asset.tenant_id != tenant_id:
        raise ValueError("Pick the installed service (asset) - a change is always ordered from the asset")
    return asset


def customer_of_asset(db: Session, tenant_id: int, asset) -> Party | None:
    from app.crm_core import abo_service

    _, party_id = abo_service.account(db, tenant_id, asset.service_account_id)
    return db.get(Party, party_id) if party_id else None


def assess(db: Session, tenant_id: int, asset_id: int, operation: str, values: dict[str, Any]) -> dict[str, Any]:
    """Does this change alter what the customer pays? Worked out on the change order it would make (rolled back)."""
    from app.crm_core import abo_service

    shown = abo_service.preview(db, tenant_id, asset_id, operation, {**values, "_priced_on_quote": True})
    op = shown["operation"]
    current, new = _r(shown.get("current_monthly")), _r(shown.get("new_monthly"))
    one_time = _r((shown.get("totals") or {}).get("one_time"))
    reasons: list[str] = []
    if op not in _NO_RECURRING and abs(new - current) > _CENT:
        reasons.append(f"the monthly price goes from {current:,.2f} to {new:,.2f} ({'+' if new > current else ''}{new - current:,.2f})")
    if one_time > _CENT:
        what = "early termination charge" if shown.get("promotion_penalty") else "one-time charges"
        reasons.append(f"{what} of {one_time:,.2f}")
    return {"commercial": bool(reasons), "reasons": reasons, "operation": op, "operation_label": abo_service.LABELS[op],
            "offering_name": shown.get("offering_name"), "current_monthly": current, "new_monthly": new,
            "monthly_change": _r(new - current), "one_time": one_time, "order_lines": shown.get("order_lines") or [],
            "direction": shown.get("direction")}


def _kept(values: dict[str, Any]) -> dict[str, Any]:
    """What was asked for, as the change order replays it (no internal keys)."""
    skip = {"asset_id", "asset_operation", "fulfil_now", "quote_id"}
    return {k: v for k, v in (values or {}).items() if not str(k).startswith("_") and k not in skip and v not in (None, "", [], {})}


def open_quote(db: Session, tenant_id: int, asset, party: Party, operation: str, values: dict[str, Any],
               assessment: dict[str, Any], actor_id: int | None = None) -> dict[str, Any]:
    """The change's own opportunity and its draft quote at the new price - the B2B quote process starts here."""
    from app.crm_core import lead_service
    from app.crm_core import product_model_service as pm

    open_one = (db.query(QuoteChange).filter(QuoteChange.tenant_id == tenant_id, QuoteChange.asset_id == asset.id,
                                             QuoteChange.status == "quoted").first())
    if open_one is not None:
        live = latest_quote(db, db.get(Quote, open_one.quote_id))
        raise ValueError(f"Installed service #{asset.id} already has a change being quoted (quote #{live.id}, "
                         f"{live.status.value.replace('_', ' ')}) - finish or cancel it first")
    offering = pm.offering_of(db, tenant_id, assessment["offering_name"]) if assessment.get("offering_name") else None
    if offering is None:
        raise ValueError(f"{assessment.get('offering_name')} is not in the catalog - the change can't be quoted")
    data = json.loads(asset.instance_json or "{}")
    quantity = max(int(values.get("quantity") or data.get("quantity") or 1), 1)
    label = assessment["operation_label"].split(" (")[0]
    lead = Lead(tenant_id=tenant_id, party_id=party.id, source="existing_customer", region="ALL",
                owner_name=lead_service.assign_territory_owner(db, tenant_id, "ALL"), propensity_score=1.0,
                status=LeadStatus.qualified, interested_offering_name=offering.name)
    db.add(lead)
    db.flush()
    opportunity = Opportunity(tenant_id=tenant_id, lead_id=lead.id, name=f"{party.name} - {label}: {offering.name}"[:200],
                              stage=OpportunityStage.quoted, offering_name=offering.name, quantity=quantity)
    db.add(opportunity)
    db.flush()
    if actor_id:  # the Account Manager is whoever asked for the change (as process_service.set_account_manager does)
        db.add(OpportunityConfig(opportunity_id=opportunity.id, account_manager_user_id=actor_id))
    discount = float(values.get("requested_discount_pct") or data.get("discount_pct") or 0) if operation != "promotion_change" else 0.0
    new_monthly = assessment["new_monthly"]
    reasons = "; ".join(assessment["reasons"])
    quote = Quote(tenant_id=tenant_id, opportunity_id=opportunity.id, status=QuoteStatus.draft, total_price=new_monthly,
                  requested_discount_pct=discount,
                  discount_justification=str(values.get("discount_justification") or "")[:2000] or
                  f"Change of installed service #{asset.id} ({assessment['operation_label']}): {reasons}")
    db.add(quote)
    db.flush()
    db.add(QuoteItem(quote_id=quote.id, product_offering_id=offering.id, quantity=quantity, unit_price=_r(new_monthly / quantity)))
    link = QuoteChange(tenant_id=tenant_id, quote_id=quote.id, opportunity_id=opportunity.id, asset_id=asset.id, operation=assessment["operation"],
                       base_version=asset.version, values_json=json.dumps(_kept(values), default=str),
                       assessment_json=json.dumps(assessment, default=str), status="quoted")
    db.add(link)
    db.flush()
    return {"route": "quote", "commercial": True, "reasons": assessment["reasons"], "quote_id": quote.id,
            "opportunity_id": opportunity.id, "lead_id": lead.id, "party_id": party.id, "asset_id": asset.id,
            "operation": assessment["operation"], "operation_label": assessment["operation_label"], "offering_name": offering.name,
            "current_monthly": assessment["current_monthly"], "new_monthly": new_monthly, "monthly_change": assessment["monthly_change"],
            "one_time": assessment["one_time"], "quote_status": quote.status.value, "change_quote_id": link.id,
            "note": f"This change alters what {party.name} pays ({reasons}) - it goes through the quote process: approve the "
                    f"quote, send the proposal, record the customer's answer (or match their PO), then create the order."}


def route(db: Session, tenant_id: int, asset_id: Any, operation: str, values: dict[str, Any]) -> dict[str, Any]:
    """INT-107 / INT-08 for an installed service: a B2B change that alters the price goes to the quote process;
    any other change (and every B2C change) becomes its change order at once."""
    from app.crm_core import abo_service

    values = dict(values or {})
    asset = _asset(db, tenant_id, asset_id, values)
    party = customer_of_asset(db, tenant_id, asset)
    if not is_b2b(party):
        out = abo_service.submit(db, tenant_id, asset.id, operation, values)
        return _b2c_presales(db, tenant_id, out, values)
    assessment = assess(db, tenant_id, asset.id, operation, values)
    if not assessment["commercial"]:
        out = abo_service.submit(db, tenant_id, asset.id, operation, values)
        return {**out, "route": "order", "commercial": False,
                "note": "No change to what the customer pays - the B2B change order was created directly."}
    actor = int(values["_actor_user_id"]) if values.get("_actor_user_id") else None
    return open_quote(db, tenant_id, asset, party, assessment["operation"], values, assessment, actor)


def _b2c_presales(db: Session, tenant_id: int, out: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """A B2C change that alters how a fixed-line service is built (relocation, product / speed change) waits for
    Presales' feasibility check before fulfilment - as B2B fixed line does (b2c_order_service.presales_decide, INT-159)."""
    from app.crm_core import b2c_order_service as b2c, om_service as om
    from app.models.orders import Order

    if not b2c.change_needs_presales(db, tenant_id, out.get("operation") or "", out, values):
        return out
    order = db.get(Order, out["order_id"])
    site = str(values.get("target_site") or "").strip()
    if site:  # a relocation: Presales checks the new site
        om.order_detail(db, tenant_id, order).installation_address = site[:400]
    held = b2c.to_presales(db, tenant_id, order, f"{out.get('operation_label') or out.get('operation')} of {out.get('offering_name')}")
    return {**out, **held, "note": f"The change waits for Presales' feasibility check (a fixed-line service changes) - "
                                   "it goes to fulfilment once they mark it feasible"}


# ---------------------------------------------------------------- from the accepted quote to the change order

def for_quote(db: Session, quote: Quote | None) -> QuoteChange | None:
    """The change a quote prices - its own, or that of the quote it is a revision of."""
    seen = 0
    while quote is not None and seen < 50:
        link = db.query(QuoteChange).filter(QuoteChange.quote_id == quote.id).first()
        if link is not None:
            return link
        quote = db.get(Quote, quote.revision_of_quote_id) if quote.revision_of_quote_id else None
        seen += 1
    return None


def latest_quote(db: Session, quote: Quote) -> Quote:
    """The newest revision of a quote."""
    while True:
        newer = db.query(Quote).filter(Quote.revision_of_quote_id == quote.id).order_by(Quote.id.desc()).first()
        if newer is None:
            return quote
        quote = newer


def order_from_quote(db: Session, tenant_id: int, quote: Quote, link: QuoteChange) -> dict[str, Any]:
    """The accepted quote's change order: the change asked for, at the monthly price the customer accepted."""
    from app.crm_core import abo_service
    from app.models.abo import AssetChange
    from app.models.fulfillment import Asset
    from app.models.orders import Order

    if link.status != "quoted":
        raise ValueError(f"The change on quote #{quote.id} is already {link.status}" + (f" (order {link.order_id})" if link.order_id else ""))
    asset = db.get(Asset, link.asset_id)
    if asset is None or asset.version != link.base_version:
        raise ValueError(f"Installed service #{link.asset_id} changed since the change was quoted (version {link.base_version} -> "
                         f"{asset.version if asset else '?'}) - quote the change again")
    values = {**json.loads(link.values_json or "{}"), "_priced_on_quote": True}
    out = abo_service.submit(db, tenant_id, asset.id, link.operation, values)
    order = db.get(Order, out["order_id"])
    order.quote_id = quote.id
    agreed = _r(quote.total_price)
    if link.operation not in _NO_RECURRING and abs(agreed - _r(out["new_monthly"])) > _CENT:
        # the price on the accepted quote (revised, discounted, negotiated) is what the changed service costs
        item = order.items[0]
        quantity = max(int(item.quantity or 1), 1)
        order.monthly_price = agreed
        item.net_unit_price = _r(agreed / quantity)
        change = db.query(AssetChange).filter(AssetChange.order_id == order.id).first()
        if change is not None:
            requested = json.loads(change.requested_json or "{}")
            requested["net_unit_price"] = item.net_unit_price
            change.requested_json = json.dumps(requested, default=str)
        out.update(quoted_monthly=agreed, priced_monthly=out["new_monthly"], new_monthly=agreed,
                   monthly_change=_r(agreed - _r(out["current_monthly"])))
    link.status, link.order_id = "ordered", order.id
    opportunity = db.get(Opportunity, link.opportunity_id)
    if opportunity is not None:
        opportunity.stage = OpportunityStage.won
    db.flush()
    return {"order_id": order.id, "order_status": order.status.value, "service_account_id": order.service_account_id,
            "order_item_ids": [i.id for i in order.items], "change_of_asset_id": asset.id, "operation": link.operation,
            "change": {k: v for k, v in out.items() if k not in ("order_id", "order_item_id")}}


def cancel_for_quote(db: Session, quote: Quote) -> None:
    """A change quote withdrawn or rejected for good: the change is no longer being quoted."""
    link = for_quote(db, quote)
    if link is not None and link.status == "quoted" and latest_quote(db, quote).id == quote.id:
        link.status = "cancelled"
        db.flush()


def summary(db: Session, quote: Quote) -> dict[str, Any] | None:
    """What a change quote is about - for the quote's page."""
    link = for_quote(db, quote)
    if link is None:
        return None
    assessment = json.loads(link.assessment_json or "{}")
    return {"asset_id": link.asset_id, "operation": link.operation, "operation_label": assessment.get("operation_label"),
            "current_monthly": assessment.get("current_monthly"), "new_monthly": assessment.get("new_monthly"),
            "one_time": assessment.get("one_time"), "reasons": assessment.get("reasons", []), "status": link.status, "order_id": link.order_id}
