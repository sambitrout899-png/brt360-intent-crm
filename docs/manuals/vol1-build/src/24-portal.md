---
title: The Customer Portal
badge: new
---
The **customer portal** is where your customers serve themselves: see their services, bills and orders, pay, change their plan, recharge, report a problem and order a new connection. It has its own address and sign-in, separate from the workspace, and carries your organization's name, colour and logo. Every change a customer makes runs through the same intent a CSR would use, so its rules, approvals, fulfilment and audit apply exactly as on the CSR Desk.

This chapter is for staff who support portal customers and for testers. Customers need no training: the portal explains itself.

![The portal home of a signed-in consumer.](figs/portal_home.jpg)

## Getting customers onto the portal
The portal's address is your BRT 360 address followed by `/portal/<organization>` (for example `https://crm.example.com/portal/acme`). Your administrator gives you the exact address.

| Customer | How they get a sign-in |
|---|---|
| Consumer (B2C) | Registers themselves: **New customer** on the portal's sign-in page — full name, mobile number, email, any sign-up fields your organization asks for, a password of at least 12 characters, and **Send me offers and news** (marketing consent). Registering creates a B2C prospect (INT-15) with the sign-in. The link `…/portal/<organization>?signup` opens straight on *New customer*. |
| Business (B2B) contact | The Account Manager issues a sign-in from Customer 360 (**Profile → Customer portal sign-ins → + Portal sign-in**). The one-time password is shown once and handed over offline; at first sign-in the contact must **Set your own password**. *Business customer? Use the sign-in your Account Manager gave you.* |

![The portal sign-in page with Sign in and New customer.](figs/portal_signin.jpg){half}

> [!NOTE] Security
> Portal sign-in has its own rate limits and lock-out; the session ends when the customer closes the tab. Everything is looked up through the signed-in customer — never by an id alone — so a customer sees only their own services, bills and orders.

## What customers can do

| Page | What the customer sees and does |
|---|---|
| Home | A greeting with their customer ID; services, amount due, open orders and open requests; shortcuts **Pay bill, Report a problem, Track an order, Change plan, New connection**; the amount due (**Pay now**, **View bill**), the next bill so far (monthly charges, usage, taxes and one-time charges), orders in progress and their services. |
| Services | **My services**: each installed service with its plan, options, address and status. **Manage →** to change the plan or options, move (fixed line), pause (suspend), resume or end (disconnect) a service — every change is priced first (difference, early-exit charge) and runs *Change an asset* (INT-107) as an asset-based order. Mobile lines show balance, validity, allowances left, barrings and roaming, with **Recharge** (INT-129), add a pack (INT-130), change plan (INT-142), roaming (INT-140) and **Block my number** — *Lost your phone or SIM?* (INT-139). |
| Bills | **Bills & payments**: amount due, overdue, next bill so far and the payment method; **Bills** (each explained in plain words — INT-90's story — and downloadable as a PDF), **Payments**, **Usage** by month; **Pay** (INT-85). |
| Orders | New connections and changes, step by step, with their timeline; a change order not yet past its point of no return can be cancelled (**Cancel this change**, INT-110). |
| Shop | **Get a new connection**: home internet and mobile plans with price, features and pictures — **Get it** places a consumer order on the web channel (INT-104), which then follows the guided order journey. Business orders are placed with the Account Manager. |
| Support | **Help & support**: choose what it is about (*No service, Slow or dropping connection, Router, SIM or device problem, Billing question, Moving or address change, Something else*), which service, and describe the problem; **Raise a request** creates a ticket linked to that service (INT-10). **My requests** follows each to the fix. |
| Profile (the initial at the top right) | Customer ID, contact details, last sign-in, **Change password**. Name, address or ID changes are raised as a request, because they are verified. |

![Bills & payments on the portal.](figs/portal_bills.jpg)

## Supporting portal customers
- Every portal action is in the **Audit Log** with the channel *portal* and the customer as the requester, and on the customer's timeline in Customer 360.
- Tickets raised on the portal appear on the Tickets tab of Service Management and on the CSR Desk like any other.
- Orders from the **Shop** appear in Orders & Billing with the channel *Web* and follow the consumer order journey; changes appear as asset-based orders.
- Customers affected by a network outage are told by Service Management messages, not on the portal; their outage ticket appears under **My requests**.
- A business contact who has lost their password: **Reset** the sign-in in Customer 360 and hand over the new one-time password. **Disable** stops a sign-in at once.
