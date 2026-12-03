"""The account hierarchy, Siebel Communications style.

Every node is an account (a Party) with a class (CmAccountDetail.account_class):

    customer             the top account - or a subsidiary under another customer
    billing_aggregator   groups billing accounts (a head office paying for regions)
    billing              is billed: holds the billing account (BillingAccount, its
                         ledger) and its billing profiles (CmBillingProfile)
    service_aggregator   groups service accounts
    service              where services are installed - each service (an order's
                         ServiceAccount row, then its assets) names the billing
                         account that pays for it and the billing profile it is
                         billed on

    Tata Steel              [customer]
    ├─ Tata Billing          [billing aggregator]
    │   └─ Tata Steel Bill    [billing]  -> billing profiles
    └─ Tata Services         [service aggregator]
        ├─ Jamshedpur Plant   [service]  -> services, billed to Tata Steel Bill
        └─ Kolkata Office     [service]

A customer with no child accounts is "flat" (every B2C customer, and every
account before the hierarchy is used): it is its own billing and service
account, exactly as orders always worked.

Technical rows: a billing-class account has one BillingAccount (party_id unique);
a ServiceAccount row is one service account paired with the billing account
that pays (ServiceAccount.party_id = the service account, billing_account_id =
the payer) - a service account billed to two billing accounts has two rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.db import cached
from app.models.accounts import ServiceAccount
from app.models.comms import ACCOUNT_CLASSES, CmAccountDetail, CmBillingProfile
from app.models.crm import Party
from app.models.orders import BillingAccount

CLASS_LABELS = {"customer": "Customer", "billing_aggregator": "Billing aggregator", "billing": "Billing account",
                "service_aggregator": "Service aggregator", "service": "Service account"}
# which class an account of each class may sit under (None = the top of the tree)
ALLOWED_PARENTS: dict[str, set[str | None]] = {
    "customer": {None, "customer"},
    "billing_aggregator": {"customer", "billing_aggregator"},
    "billing": {"customer", "billing_aggregator"},
    "service_aggregator": {"customer", "service_aggregator"},
    "service": {"customer", "service_aggregator", "billing"},
}
BILLABLE = ("billing", "customer")  # accounts that can pay for a service (a flat customer pays for itself)
SERVICEABLE = ("service", "customer")  # accounts services can be installed on
MAX_DEPTH = 12


# ---------------------------------------------------------------- the tree, read once per session

def links(db: Session, tenant_id: int) -> dict[int, tuple[int | None, str]]:
    """{party id: (parent party id, class)} for every account that has a place in a hierarchy."""
    def load() -> dict[int, tuple[int | None, str]]:
        rows = db.query(CmAccountDetail.party_id, CmAccountDetail.parent_party_id, CmAccountDetail.account_class) \
            .filter(CmAccountDetail.tenant_id == tenant_id).all()
        return {pid: (parent, cls or "customer") for pid, parent, cls in rows}

    return cached(db, ("account_links", tenant_id), CmAccountDetail, load)


def class_of(db: Session, tenant_id: int, party_id: int) -> str:
    return links(db, tenant_id).get(party_id, (None, "customer"))[1]


def parent_of(db: Session, tenant_id: int, party_id: int) -> int | None:
    return links(db, tenant_id).get(party_id, (None, ""))[0]


def ancestors(db: Session, tenant_id: int, party_id: int) -> list[int]:
    """The account itself, then its parent, up to the top."""
    tree = links(db, tenant_id)
    out = [party_id]
    cur = tree.get(party_id, (None, ""))[0]
    while cur and cur not in out and len(out) < MAX_DEPTH * 4:
        out.append(cur)
        cur = tree.get(cur, (None, ""))[0]
    return out


def root_of(db: Session, tenant_id: int, party_id: int) -> int:
    return ancestors(db, tenant_id, party_id)[-1]


def children_map(db: Session, tenant_id: int) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for pid, (parent, _) in sorted(links(db, tenant_id).items()):
        if parent:
            out.setdefault(parent, []).append(pid)
    return out


def descendants(db: Session, tenant_id: int, party_id: int) -> list[int]:
    """The account and everything under it (itself first)."""
    kids = children_map(db, tenant_id)
    out, todo = [], [party_id]
    while todo:
        cur = todo.pop(0)
        if cur in out:
            continue
        out.append(cur)
        todo.extend(kids.get(cur, []))
    return out


def customer_of(db: Session, tenant_id: int, party_id: int) -> int:
    """The customer an account belongs to: the nearest customer-class account at or above it (else the top)."""
    tree = links(db, tenant_id)
    chain = ancestors(db, tenant_id, party_id)
    for pid in chain:
        if tree.get(pid, (None, "customer"))[1] == "customer":
            return pid
    return chain[-1]


def family(db: Session, tenant_id: int, party_id: int) -> list[int]:
    """Every account of the hierarchy this account is in (from its top)."""
    return descendants(db, tenant_id, root_of(db, tenant_id, party_id))


def in_family(db: Session, tenant_id: int, party_id: int, other_id: int | None) -> bool:
    return bool(other_id) and (other_id == party_id or root_of(db, tenant_id, other_id) == root_of(db, tenant_id, party_id))


# ---------------------------------------------------------------- the rules of the tree

def check_place(db: Session, tenant_id: int, party: Party, account_class: str, parent: Party | None) -> None:
    """An account of this class may sit under this parent, and its own children may stay under it."""
    if account_class not in ACCOUNT_CLASSES:
        raise ValueError(f"Account class: {', '.join(CLASS_LABELS[c] for c in ACCOUNT_CLASSES)}")
    parent_class = class_of(db, tenant_id, parent.id) if parent is not None else None
    if parent_class not in ALLOWED_PARENTS[account_class]:
        where = f"under {parent.name} ({CLASS_LABELS.get(parent_class or '', parent_class)})" if parent is not None else "at the top of a hierarchy"
        fits = ", ".join(CLASS_LABELS[c] if c else "the top" for c in sorted(ALLOWED_PARENTS[account_class], key=lambda c: c or ""))
        raise ValueError(f"A {CLASS_LABELS[account_class].lower()} can't sit {where} - it goes under: {fits}")
    tree = links(db, tenant_id)
    for child in children_map(db, tenant_id).get(party.id, []):
        child_class = tree[child][1]
        if account_class not in ALLOWED_PARENTS.get(child_class, set()):
            raise ValueError(f"{party.name} has a {CLASS_LABELS.get(child_class, child_class).lower()} under it, "
                             f"which can't sit under a {CLASS_LABELS[account_class].lower()} - move it first")
    if parent is not None:
        depth = len(ancestors(db, tenant_id, parent.id))
        if depth >= MAX_DEPTH:
            raise ValueError(f"A hierarchy can be at most {MAX_DEPTH} levels deep")


# ---------------------------------------------------------------- who pays, where it is installed

def _name(db: Session, party_id: int | None) -> str:
    p = db.get(Party, party_id) if party_id else None
    return p.name if p else ""


def _of_class(db: Session, tenant_id: int, ids: list[int], classes: tuple[str, ...]) -> list[int]:
    tree = links(db, tenant_id)
    return [i for i in ids if tree.get(i, (None, "customer"))[1] in classes]


def billing_choices(db: Session, tenant_id: int, party_id: int) -> list[int]:
    """Accounts that can pay for a service of this account: the billing accounts of its hierarchy - or, flat, itself."""
    ids = _of_class(db, tenant_id, family(db, tenant_id, party_id), ("billing",))
    return ids or [customer_of(db, tenant_id, party_id)]


def service_choices(db: Session, tenant_id: int, party_id: int) -> list[int]:
    """Accounts a service of this account can be installed on: the service accounts under it - or, flat, itself."""
    ids = _of_class(db, tenant_id, descendants(db, tenant_id, party_id), ("service",))
    return ids or [party_id]


def default_service(db: Session, tenant_id: int, party_id: int) -> int:
    if class_of(db, tenant_id, party_id) == "service":
        return party_id
    ids = _of_class(db, tenant_id, descendants(db, tenant_id, party_id), ("service",))
    return ids[0] if ids else party_id  # several: the first (the form lets the user pick another)


def default_billing(db: Session, tenant_id: int, service_party_id: int) -> int:
    """Who pays for a service on this account by default: a billing account it sits under, else the
    hierarchy's only billing account, else the account's customer (flat)."""
    tree = links(db, tenant_id)
    for pid in ancestors(db, tenant_id, service_party_id):
        if tree.get(pid, (None, "customer"))[1] == "billing":
            return pid
    ids = _of_class(db, tenant_id, family(db, tenant_id, service_party_id), ("billing",))
    if len(ids) == 1:
        return ids[0]
    return customer_of(db, tenant_id, service_party_id) if tree.get(service_party_id) else service_party_id


def profiles(db: Session, tenant_id: int, billing_party_id: int) -> list[CmBillingProfile]:
    return (db.query(CmBillingProfile).filter(CmBillingProfile.tenant_id == tenant_id, CmBillingProfile.party_id == billing_party_id)
            .order_by(CmBillingProfile.is_primary.desc(), CmBillingProfile.id).all())


def _account_ref(db: Session, tenant_id: int, party_id: int) -> dict[str, Any]:
    cls = class_of(db, tenant_id, party_id)
    return {"party_id": party_id, "name": _name(db, party_id), "account_class": cls, "class_label": CLASS_LABELS.get(cls, cls)}


def order_choices(db: Session, tenant_id: int, party: Party, service_party_id: int | None = None,
                  billing_party_id: int | None = None) -> dict[str, Any]:
    """What an order for this account may use, and what it uses by default - for the order form."""
    service_ids = service_choices(db, tenant_id, party.id)
    service = service_party_id if service_party_id in service_ids else default_service(db, tenant_id, party.id)
    billing_ids = billing_choices(db, tenant_id, party.id)
    billing = billing_party_id if billing_party_id in billing_ids else default_billing(db, tenant_id, service)
    if billing not in billing_ids:
        billing_ids = [billing, *billing_ids]
    rows = profiles(db, tenant_id, billing)
    return {
        "flat": service_ids == [party.id] and billing_ids == [party.id],
        "service_accounts": [_account_ref(db, tenant_id, i) for i in service_ids],
        "billing_accounts": [_account_ref(db, tenant_id, i) for i in billing_ids],
        "billing_profiles": [{"id": p.id, "name": p.name, "primary": p.is_primary, "payment_method": p.payment_method,
                              "bill_media": p.bill_media, "status": p.status} for p in rows],
        "default": {"service_account": service, "billing_account": billing, "billing_profile": rows[0].id if rows else None},
    }


@dataclass
class OrderAccounts:
    service_account: ServiceAccount
    billing_account: BillingAccount
    service_party_id: int
    billing_party_id: int
    billing_profile: CmBillingProfile | None


def _int(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        return None


def profile_for(db: Session, tenant_id: int, billing_party_id: int, profile_id: Any = None) -> CmBillingProfile | None:
    """The billing profile named (it must be the payer's, and not blocked) - else the payer's primary one, if any."""
    profile_id = _int(profile_id)
    if profile_id:
        profile = db.get(CmBillingProfile, profile_id)
        if profile is None or profile.tenant_id != tenant_id or profile.party_id != billing_party_id:
            raise ValueError(f"That billing profile does not belong to {_name(db, billing_party_id)}")
    else:
        rows = profiles(db, tenant_id, billing_party_id)
        profile = rows[0] if rows else None
    if profile is not None and profile.status == "red":
        raise ValueError(f"Billing profile {profile.name} is blocked{f' ({profile.blocked_reason})' if profile.blocked_reason else ''}")
    return profile


def resolve(db: Session, tenant_id: int, party: Party, entities: dict[str, Any], default_name: str) -> OrderAccounts:
    """The service account, billing account and billing profile an order of this account uses - those the
    order names (checked: inside the hierarchy, of the right class), else the defaults. A flat customer gets
    exactly what orders always made: its own billing account and a service account named `default_name`."""
    from app.crm_core import account_service
    from app.integration import order_adapter

    service_id = _int(entities.get("service_account_party_id"))
    billing_id = _int(entities.get("billing_account_party_id"))
    profile_id = _int(entities.get("billing_profile_id"))

    if service_id:
        if service_id not in service_choices(db, tenant_id, party.id):
            raise ValueError(f"{_name(db, service_id) or f'Account #{service_id}'} is not a service account of {party.name}")
    else:
        service_id = default_service(db, tenant_id, party.id)
    if billing_id:
        if billing_id not in billing_choices(db, tenant_id, party.id):
            raise ValueError(f"{_name(db, billing_id) or f'Account #{billing_id}'} is not a billing account of {party.name}'s hierarchy")
    else:
        billing_id = default_billing(db, tenant_id, service_id)
    if billing_id != party.id:
        account_service.check_standing(db, tenant_id, billing_id)  # the payer must be in good standing too

    billing = order_adapter.get_or_create_billing_account(db, tenant_id, billing_id)
    profile = profile_for(db, tenant_id, billing_id, profile_id)

    if service_id == billing_id and class_of(db, tenant_id, service_id) == "customer":
        # flat: as orders always were - one service account per product name, on the customer's own billing account
        service = account_service.get_or_create_service_account(db, tenant_id, billing.id, default_name)
    else:
        service = (db.query(ServiceAccount).filter(ServiceAccount.tenant_id == tenant_id, ServiceAccount.party_id == service_id,
                                                   ServiceAccount.billing_account_id == billing.id).order_by(ServiceAccount.id).first())
        if service is None:
            service = ServiceAccount(tenant_id=tenant_id, party_id=service_id, billing_account_id=billing.id,
                                     name=_name(db, service_id)[:200] or default_name, status="active")
            db.add(service)
            db.flush()
    return OrderAccounts(service, billing, service_id, billing_id, profile)


def stamp(order, accounts: OrderAccounts) -> None:
    """Records on the order which billing profile it is billed on."""
    order.billing_profile_id = accounts.billing_profile.id if accounts.billing_profile is not None else None


# ---------------------------------------------------------------- the picture

def view(db: Session, tenant_id: int, party_id: int) -> dict[str, Any]:
    """The whole hierarchy this account is in, as a tree: each account with its class, its billing
    account (balance) and billing profiles, its services and what they cost, rolled up the tree."""
    from collections import defaultdict

    from app.models.fulfillment import Asset, AssetStatus

    root = root_of(db, tenant_id, party_id)
    ids = descendants(db, tenant_id, root)
    tree = links(db, tenant_id)
    kids = children_map(db, tenant_id)
    parties = {p.id: p for p in db.query(Party).filter(Party.id.in_(ids))}
    details = {d.party_id: d for d in db.query(CmAccountDetail).filter(CmAccountDetail.party_id.in_(ids))}
    billing = {b.party_id: b for b in db.query(BillingAccount).filter(BillingAccount.party_id.in_(ids))}
    billing_owner = {b.id: pid for pid, b in billing.items()}
    profile_rows = defaultdict(list)
    for p in db.query(CmBillingProfile).filter(CmBillingProfile.tenant_id == tenant_id, CmBillingProfile.party_id.in_(ids)) \
            .order_by(CmBillingProfile.is_primary.desc(), CmBillingProfile.id):
        profile_rows[p.party_id].append(p)
    profile_names = {p.id: p.name for rows in profile_rows.values() for p in rows}
    accounts = db.query(ServiceAccount).filter(ServiceAccount.tenant_id == tenant_id,
                                              (ServiceAccount.party_id.in_(ids)) | (ServiceAccount.billing_account_id.in_(list(billing_owner) or [-1]))).all()
    by_id = {a.id: a for a in accounts}
    account_owner = {a.id: (a.party_id or billing_owner.get(a.billing_account_id)) for a in accounts}
    services = defaultdict(list)
    billed = defaultdict(int)
    if accounts:
        for asset in db.query(Asset).filter(Asset.tenant_id == tenant_id, Asset.service_account_id.in_(list(by_id)),
                                            Asset.superseded_by_asset_id.is_(None), Asset.status != AssetStatus.decommissioned):
            sa = by_id[asset.service_account_id]
            payer = billing_owner.get(sa.billing_account_id)
            owner = account_owner[sa.id]
            services[owner].append({"asset_id": asset.id, "name": asset.asset_type, "status": getattr(asset.status, "value", asset.status),
                                    "identifier": asset.identifier, "billed_to": _name(db, payer) if payer else "",
                                    "billed_to_party_id": payer, "billing_profile_id": asset.billing_profile_id,
                                    "billing_profile": profile_names.get(asset.billing_profile_id or 0, "")})
            if payer:
                billed[payer] += 1

    def node(pid: int, depth: int) -> dict[str, Any]:
        p, d = parties.get(pid), details.get(pid)
        cls = tree.get(pid, (None, "customer"))[1]
        acct = billing.get(pid)
        out = {"party_id": pid, "name": p.name if p else f"#{pid}", "account_class": cls, "class_label": CLASS_LABELS.get(cls, cls),
               "site": d.site if d else "", "good_standing": d.good_standing if d else True, "block_reason": d.block_reason if d else "",
               "billing_account": {"id": acct.id, "brt_id": acct.brt_id, "status": acct.status, "balance": round(acct.balance or 0, 2)} if acct else None,
               "billing_profiles": [{"id": x.id, "name": x.name, "primary": x.is_primary, "payment_method": x.payment_method,
                                     "frequency": x.frequency, "bill_media": x.bill_media, "status": x.status} for x in profile_rows.get(pid, [])],
               "services": services.get(pid, []), "services_billed_here": billed.get(pid, 0),
               "allowed_children": [c for c in ACCOUNT_CLASSES if cls in ALLOWED_PARENTS[c]],
               "children": [node(c, depth + 1) for c in kids.get(pid, [])] if depth < MAX_DEPTH else []}
        out["rollup_balance"] = round((out["billing_account"] or {}).get("balance", 0) + sum(c["rollup_balance"] for c in out["children"]), 2)
        out["rollup_services"] = len(out["services"]) + sum(c["rollup_services"] for c in out["children"])
        return out

    return {"root_party_id": root, "current_party_id": party_id, "tree": node(root, 0), "classes": CLASS_LABELS,
            "allowed_parents": {k: sorted(v, key=lambda c: c or "") for k, v in ALLOWED_PARENTS.items()}}
