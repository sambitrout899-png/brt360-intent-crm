"""A product's price sheet - every price it has, in one place, checked and rolled up.

    Base price            the product's list price (and what the default pricelist makes of it)
    Child products        each one's price x how many, monthly or one-time
    Option prices         each pricing attribute's options: flat / % / per unit, monthly or one-time
    Price formulas        price_formula.py - shown here, edited in their own builder

The roll-up is product_config_service.price - the very one quotes, orders, changes and the modeller's
preview use, so what the sheet shows is what is charged. check() finds what makes a roll-up surprising
(a per-unit price on a list of options, a child product's price left out, a price that can never apply,
amounts out of all proportion) and gives each its fix; save() applies prices and fixes in one go.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import product_config_service as pc

_KEY = pc._key


def _attributes(design: dict[str, Any]) -> list[dict[str, Any]]:
    """The pricing attributes - an option list (priced option by option) or a number the seller types (per unit)."""
    out = []
    for a in design.get("attributes", []):
        if a["kind"] != "pricing":
            continue
        options = [v for v in a.get("values") or [] if str(v).strip()]
        out.append({"name": a["name"], "component": a.get("component"), "unit": a.get("unit"), "options": options,
                    "number": not options, "per_unit_ok": pc.quantity_list(options),
                    "required": bool(a.get("required")), "default": a.get("default"),
                    "inherited_from": a.get("inherited_from"),
                    "impacts": [{"value": i["value"], "type": i["type"], "amount": i["amount"], "charge": pc.charge_of(i.get("charge"))}
                                for i in a.get("price_impacts") or []]})
    return out


def check(design: dict[str, Any], base: float) -> list[dict[str, Any]]:
    """What makes the roll-up wrong or surprising - each with the change that fixes it (a save() payload)."""
    findings: list[dict[str, Any]] = []

    def add(level: str, text: str, fix: dict[str, Any] | None = None, fix_label: str = "") -> None:
        findings.append({"level": level, "text": text, **({"fix": fix, "fix_label": fix_label} if fix else {})})

    comps = {_KEY(c["name"]): c for c in design.get("components", [])}
    for c in design.get("components", []):
        if c.get("price") and not c.get("charge_type") and not c.get("slot"):
            add("warning", f"{c['name']} has a price ({c['price']:g}) but doesn't say monthly or one-time - it was left out of "
                           "the total before; it is now charged monthly", {"components": [{"name": c["name"], "charge_type": "recurring"}]},
                "Confirm monthly")
        if base > 0 and (c.get("price") or 0) > 10 * base:
            add("info", f"{c['name']} costs {c['price']:g} - {c['price'] / base:.0f}x the base price ({base:g}); check it isn't a typo")
    for a in _attributes(design):
        priced = [i for i in a["impacts"]]
        if a["options"]:
            for i in priced:
                if i["type"] == "per_unit" and i["value"] == "*" and a["per_unit_ok"] and base > 0:
                    most = max((pc.per_unit_count({"values": a["options"], "unit": a["unit"]}, o) or 0) for o in a["options"]) * i["amount"]
                    if most > 10 * base:
                        add("info", f"{a['name']}: {i['amount']:g} per unit comes to {most:g} for its largest option - "
                                    f"{most / base:.0f}x the base price; check it is meant per unit, not per option")
            each = [i for i in priced if i["type"] == "per_unit" and i["value"] != "*"]
            if each:
                fixed = [{**x, "type": "flat"} if x in each else x for x in priced]
                add("warning", f"{a['name']}: {', '.join(i['value'] for i in each)} {'is' if len(each) == 1 else 'are'} priced \"each\" "
                               f"(per unit) - on a list that is the option's own price, now charged as such (before, it was "
                               f"multiplied by the number in the option's name: {each[0]['value']} -> "
                               f"{pc._num(each[0]['value']) or 0:g} x {each[0]['amount']:g})",
                    {"attributes": [{"name": a["name"], "impacts": fixed}]}, "Save as option prices")
            stale = [i for i in priced if i["type"] == "per_unit" and i["value"] == "*" and not a["per_unit_ok"]]
            for i in stale:
                keep = [x for x in priced if x is not i]
                add("error", f"{a['name']} has a hidden price of {i['amount']:g} per unit on a list of options - it multiplied "
                             f"the number in each option's name ({a['options'][0]} -> {pc._num(a['options'][0]) or 0:g} x {i['amount']:g}). "
                             "A list is priced option by option", {"attributes": [{"name": a["name"], "impacts": keep}]}, "Remove it")
            for i in priced:
                if i["type"] == "per_unit":
                    continue
                if not any(pc.impact_applies(i["value"], v, a["unit"], a["options"]) for v in a["options"]):
                    keep = [x for x in priced if x is not i]
                    add("warning", f"{a['name']}: the price for \"{i['value']}\" matches none of its options ({', '.join(a['options'])}) "
                                   "- it never applies", {"attributes": [{"name": a["name"], "impacts": keep}]}, "Remove it")
            for v in a["options"]:
                hits = [i for i in priced if i["type"] != "per_unit" and pc.impact_applies(i["value"], v, a["unit"], a["options"])]
                own = [i for i in hits if _KEY(i["value"]) == _KEY(v)]
                bands = [i for i in hits if i not in own]
                if own and bands:
                    add("warning", f"{a['name']}: {v} is priced twice - by its own price and by "
                                   f"{', '.join(i['value'] for i in bands)}; both are charged")
        if a["component"] and any(i["type"] == "percent" for i in priced):
            comp = comps.get(_KEY(a["component"]))
            if comp is not None and not comp.get("price") and not comp.get("slot"):
                add("warning", f"{a['name']} is priced as a % of {a['component']}, which has no price - it always comes to 0")
        for i in priced:
            if i["type"] == "flat" and base > 0 and abs(i["amount"]) > 10 * base:
                add("info", f"{a['name']}: {i['value']} adds {i['amount']:g} - {abs(i['amount']) / base:.0f}x the base price ({base:g}); "
                            "check it isn't a typo or meant per unit")
    return findings


def _base(db: Session, tenant_id: int, name: str) -> dict[str, Any]:
    from app.crm_core import product_model_service as pm

    offering = pm.offering_of(db, tenant_id, name)
    if offering is None:
        raise ValueError(f"No product '{name}'")
    price_list = pc.price_list_for(db, tenant_id)
    amount, source = pc.base_price(db, tenant_id, price_list, offering)
    return {"list_price": offering.price, "amount": amount, "source": source, "price_list": price_list.name if price_list else None,
            "_offering": offering, "_price_list": price_list}


def example(db: Session, tenant_id: int, name: str, design: dict[str, Any], base: dict[str, Any],
            picks: dict[str, Any] | None = None) -> dict[str, Any]:
    """The roll-up of one configuration - the defaults unless picks are given."""
    try:
        done = pc.configure(db, tenant_id, name, picks or {}, {}, base["amount"], price_list=base["_price_list"], design=design)
    except pc.ConfigurationError as exc:
        return {"ok": False, "errors": [e.strip() for e in str(exc).split(";") if e.strip()], "lines": [], "monthly": None, "one_time": None}
    return {"ok": True, "errors": [], "picks": done["pricing"], "base": done["base"], "lines": done["lines"],
            "monthly": done["configured"], "one_time": done["one_time"]}


def sheet(db: Session, tenant_id: int, name: str, picks: dict[str, Any] | None = None) -> dict[str, Any]:
    design = pc.schema(db, tenant_id, name, workspace=True)
    base = _base(db, tenant_id, name)
    components = [{"name": c["name"], "parent": c.get("parent"), "path": c.get("path"), "min_qty": c["min_qty"], "max_qty": c["max_qty"],
                   "default_qty": c["default_qty"], "price": c.get("price"), "charge": pc.charge_of(c.get("charge_type")),
                   "charge_set": bool(c.get("charge_type")),
                   "slot": {"products": (c.get("slot") or {}).get("products", [])} if c.get("slot") else None}
                  for c in design.get("components", [])]
    attributes = _attributes(design)
    formulas = [{"id": r.get("id"), "label": r.get("label"), "expression": r.get("expression"), "charge": pc.charge_of(r.get("charge"))}
                for r in design.get("price_rules") or []]
    points = 1 + sum(1 for c in components if c["price"]) + sum(len(a["impacts"]) for a in attributes) + len(formulas)
    return {"product": name, "base": {k: v for k, v in base.items() if not k.startswith("_")}, "components": components,
            "attributes": attributes, "formulas": formulas, "price_points": points,
            "findings": check(design, base["amount"]), "example": example(db, tenant_id, name, design, base, picks)}


def save(db: Session, tenant_id: int, name: str, payload: dict[str, Any]) -> list[str]:
    """Prices and fixes in one go: {"base": n, "components": [{name, price, charge_type}],
    "attributes": [{name, impacts: [{value, type, amount, charge}]}]}. All or nothing (the caller commits)."""
    from app.crm_core import product_model_service as pm

    changes: list[str] = []
    if payload.get("base") not in (None, ""):
        offering = pm.offering_of(db, tenant_id, name)
        if offering is None:
            raise ValueError(f"No product '{name}'")
        amount = float(payload["base"])
        if amount < 0:
            raise ValueError("The base price can't be negative")
        if amount != offering.price:
            offering.price = amount
            changes.append(f"Base price {amount:g}")
    for c in payload.get("components") or []:
        data = {"name": c["name"]}
        if "price" in c:
            if c["price"] not in (None, "") and float(c["price"]) < 0:
                raise ValueError(f"{c['name']}: a price can't be negative - use a price formula for a discount")
            data["price"] = c["price"] if c["price"] not in (None, "") else 0
        if "charge_type" in c:
            data["charge_type"] = pc.charge_of(c["charge_type"])
        changes.append(pm.upsert_component(db, tenant_id, name, data))
    for a in payload.get("attributes") or []:
        impacts = [{"value": str(i.get("value") or "*"), "type": i.get("type") or "flat", "amount": float(i.get("amount") or 0),
                    "charge": pc.charge_of(i.get("charge"))}
                   for i in a.get("impacts") or [] if i.get("amount") not in (None, "")]
        changes.append(pc._upsert_attribute(db, tenant_id, name, {"name": a["name"], "price_impacts": impacts}))
    db.flush()
    return changes
