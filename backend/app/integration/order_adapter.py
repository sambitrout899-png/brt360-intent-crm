"""Internal adapter shaped like TMF622 (Product Ordering) / TMF637 (Inventory)
/ TMF678 (Billing) - HLD 6.2. Same rationale as tmf620_adapter.py: crm_core
and orchestration never touch these ORM models directly for order/billing
operations, only through this module, so a real OSM/UIM/BRM integration
later is a contained change.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from app.models.orders import (
    BillingAccount,
    BillingAdjustment,
    Order,
    OrderItem,
    OrderStatus,
    OrderType,
    Resource,
    ResourceStatus,
    ServiceOrder,
    ServiceOrderStatus,
)


def create_order(
    db: Session,
    *,
    tenant_id: int,
    party_id: int,
    service_account_id: int,
    quote_id: int | None,
    order_type: OrderType,
    monthly_price: float,
    contract_months: int = 12,
) -> Order:
    if order_type == OrderType.new:
        _check_new_sale(db, tenant_id, party_id, quote_id)
    order = Order(
        tenant_id=tenant_id,
        party_id=party_id,
        service_account_id=service_account_id,
        quote_id=quote_id,
        order_type=order_type,
        status=OrderStatus.created,
        monthly_price=monthly_price,
        contract_months=contract_months,
    )
    db.add(order)
    db.flush()
    if quote_id:
        # what Presales held in Inventory for the deal now belongs to its order - SOM uses exactly those items
        from app.crm_core import inventory_service
        from app.models.crm import Quote

        quote = db.get(Quote, quote_id)
        if quote is not None:
            inventory_service.transfer_to_order(db, tenant_id, quote.opportunity_id, order.id)
    return order


def _check_new_sale(db: Session, tenant_id: int, party_id: int, quote_id: int | None) -> None:
    """Siebel's checks before a sales order exists: the account is in good
    standing, and a quote is ordered only while it is still valid."""
    from app.crm_core import account_service
    from app.models.order_mgmt import OmQuoteDetail
    from app.timeutils import utcnow

    account_service.check_standing(db, tenant_id, party_id)
    if quote_id:
        detail = db.query(OmQuoteDetail).filter(OmQuoteDetail.quote_id == quote_id).first()
        if detail is not None and detail.effective_through and detail.effective_through < utcnow().date():
            raise ValueError(f"Quote {detail.quote_number or quote_id} expired on {detail.effective_through} - "
                             "revise it (a new quote version) before ordering")


def add_order_item(db: Session, order_id: int, product_offering_id: int, quantity: int = 1) -> OrderItem:
    item = OrderItem(order_id=order_id, product_offering_id=product_offering_id, quantity=quantity)
    db.add(item)
    db.flush()
    return item


def create_service_order(db: Session, order_id: int, site_label: str = "Primary") -> ServiceOrder:
    so = ServiceOrder(order_id=order_id, site_label=site_label, status=ServiceOrderStatus.pending)
    db.add(so)
    db.flush()
    return so


def add_resource(db: Session, service_order_id: int, resource_type: str, identifier: str) -> Resource:
    resource = Resource(
        service_order_id=service_order_id,
        resource_type=resource_type,
        identifier=identifier,
        status=ResourceStatus.reserved,
    )
    db.add(resource)
    db.flush()
    return resource


def activate_service_order(db: Session, service_order_id: int) -> ServiceOrder:
    so = db.get(ServiceOrder, service_order_id)
    if so is None:
        raise ValueError(f"ServiceOrder {service_order_id} not found")
    so.status = ServiceOrderStatus.active
    for r in so.resources:
        r.status = ResourceStatus.active
    db.flush()
    return so


def release_service_order(db: Session, service_order_id: int) -> ServiceOrder:
    so = db.get(ServiceOrder, service_order_id)
    if so is None:
        raise ValueError(f"ServiceOrder {service_order_id} not found")
    so.status = ServiceOrderStatus.released
    for r in so.resources:
        r.status = ResourceStatus.released
    db.flush()
    return so


def set_order_status(db: Session, order_id: int, status: OrderStatus) -> Order:
    order = db.get(Order, order_id)
    if order is None:
        raise ValueError(f"Order {order_id} not found")
    if status in (OrderStatus.active, OrderStatus.completed) and order.status != OrderStatus.completed:
        from app.crm_core import abo_service
        abo_service.complete(db, order)
    elif order.status == OrderStatus.completed and status != OrderStatus.completed:
        raise ValueError("Completed orders are immutable. Start a change order from the asset.")
    else:
        order.status = status
    db.flush()
    return order


def get_or_create_billing_account(db: Session, tenant_id: int, party_id: int) -> BillingAccount:
    account = db.query(BillingAccount).filter(BillingAccount.party_id == party_id).first()
    if account is None:
        account = BillingAccount(tenant_id=tenant_id, party_id=party_id, status="active")
        db.add(account)
        db.flush()
    return account


def billing_account_of(db: Session, order: Order) -> BillingAccount:
    """The billing account that pays for an order: its service account's (the account hierarchy - a service
    account can be billed to a billing account above it) - for a flat customer, the customer's own."""
    from app.models.accounts import ServiceAccount

    sa = db.get(ServiceAccount, order.service_account_id) if order.service_account_id else None
    account = db.get(BillingAccount, sa.billing_account_id) if sa is not None and sa.billing_account_id else None
    if account is not None and account.tenant_id == order.tenant_id:
        return account
    return get_or_create_billing_account(db, order.tenant_id, order.party_id)


def apply_billing_adjustment(
    db: Session, billing_account_id: int, order_id: int | None, amount: float, reason: str
) -> BillingAdjustment:
    adjustment = BillingAdjustment(billing_account_id=billing_account_id, order_id=order_id, amount=amount, reason=reason)
    db.add(adjustment)
    account = db.get(BillingAccount, billing_account_id)
    account.balance += amount
    db.flush()
    return adjustment


def set_billing_account_status(db: Session, billing_account_id: int, status: str, rate_plan: str | None = None) -> BillingAccount:
    account = db.get(BillingAccount, billing_account_id)
    if account is None:
        raise ValueError(f"BillingAccount {billing_account_id} not found")
    account.status = status
    if rate_plan is not None:
        account.rate_plan = rate_plan
    db.flush()
    return account
