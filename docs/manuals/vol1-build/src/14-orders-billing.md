---
title: Orders & Billing
badge: upd
---
**Orders & Billing** (**Operations → Orders & Billing**) shows order-to-activate — provisioning state, resources and the billing ledger behind each order — and the billing workbench.

![Orders & Billing: the Orders tab.](figs/orders.jpg)

## Figures and tabs
Figures: **Orders** (and closed), **In progress** (being fulfilled), **Live** (active services), **Monthly recurring** (from live orders), **Awaiting approval** (with the billing balance).

| Tab | Contents |
|---|---|
| Orders | Every order with sub-filters **All / In progress / Live / Closed**, search (*Search by customer, order number or product…*), **Expand all / Collapse all**. Each order card shows the customer, segment, order number, product, monthly price and status, the latest milestone and progress, and buttons for the moves allowed now (for example **Manage order**, **Approve → Active**, **Terminate → Terminated**, **Revise**). **Details ▾** shows its Configuration, Sites & resources, Work orders (*n of m done*) and journey milestones. |
| Billing Accounts | Each billing account with status and **Balance**; open it for adjustments. |
| Bills, Collections & Fraud | The billing workbench: Bills, Collections, Fraud, Agreements and Provider work orders (below). |

## The order workbench
**Manage order** opens the order workbench (*Lines, shipping, payment and history - every step runs its intent*), with the order's status (*Being entered, Awaiting approval, Booked, Awaiting shipping, Partly shipped, Shipped, Delivered, Fulfilled, Cancelled, On hold*), a **Next:** suggestion, and tabs **Lines**, **Shipping & shipments**, **Payment & credit**, **Revisions & history**. The action bar offers (as allowed by the order's state): **+ Line, Discount a line, Promotion, Availability, Shipping, Tax, Payment, Credit check, Verify, Submit, Approve, Supplemental order, Ship, Confirm delivery, Follow-on order, Return items, Activity plan, Hold / Release hold, Cancel order, Resume service**.

▸ To take an order from entry to submission (Order Capture)

1. Open the order (or create one with *Create a sales order*).
2. **+ Line** — add each product (*Add line items*, INT-51). Use **Discount a line** (INT-52) or **Promotion** (INT-69) as needed.
3. **Availability** — check stock / available-to-promise (*Check availability*).
4. **Shipping** — set the ship-to address and method (*Set shipping details*).
5. **Tax** — calculate tax (*Calculate tax*).
6. **Payment** — add a payment (*Add a payment*); **Credit check** — run a credit check (*Run a credit check*) when the customer has a credit line.
7. **Verify** — check lines, prices, tax and payment (*Verify a quote or order*).
8. **Submit** — submit the order (*Submit the order*). Discounts above the approval threshold wait for approval first.

Each button opens the corresponding intent form; complete it and click **Run**. The detailed procedures are in Part 3, Order Capture.

## The consumer order journey
A consumer (B2C) order follows a guided journey based on eTOM Order Handling. The workbench of a B2C order shows a **Consumer order journey** panel: the kind of order (for example *Mobile · postpaid · physical SIM*, or *Fixed line · prepaid*), the process it follows, and each stage with its eTOM element, its status (done, **now**, *not needed*, waiting) and when it happened.

![The consumer order journey of a postpaid mobile order, at the number reservation stage, with the number choice below.](figs/order_workbench.jpg)

| Stage | What happens | Intent |
|---|---|---|
| Consumer order raised | The order and its lines are created, on the channel it came in on. | INT-104 |
| Product configuration | Attributes, discount, SIM type (mobile) or prepaid / postpaid (fixed line). | INT-160 |
| Discount approval | Only when the approval setup covers the discount; otherwise *not needed*. | INT-36 |
| Feasibility | Fixed line: the site and the network serving it (Presales when the map routes it to them, INT-159). Mobile: eligibility, free vanity and standard numbers, SIM stock. | INT-161 |
| Reservation | Mobile: the number (MSISDN) and the SIM (ICCID / IMSI). Fixed line: the network resources at the site. | INT-162 |
| Advance payment / credit authorisation | Prepaid: the first period and one-time charges are paid. Postpaid: the credit is authorised. | INT-163 |
| Activation | The fulfilment pattern for the kind of service and payment runs — mobile: number, SIM and network activation; fixed line: installation and test. | INT-164 |
| Ship the SIM | A physical SIM sold on a remote channel is shipped; in a store it is handed over (*not needed*). | INT-165 |
| Order complete | Fulfilment completes the order; the installed asset is created and billing starts. | — |

▸ To choose and reserve a mobile number

1. Open the B2C order (**Manage order**). At the reservation stage, the **Choose a number** box lists the free numbers found by the feasibility check: **Vanity** numbers (gold, silver… with their pattern and one-time charge) and **Standard** numbers (free).
2. To find a particular number, type digits (for example `786`) and click **Search**.
3. Select a number. *Reserve resources* (INT-162) opens with the number and a SIM from stock; click **Run**. A vanity number adds its one-time charge to the order.

> [!NOTE] Who can reserve numbers
> If you see *You can't reserve numbers - ask someone who can*, the reservation intent is not available to your role.

## Billing workbench

| Tab | What you do there |
|---|---|
| Bills | All bills, **Run a bill** for a customer, **Take a payment**. Columns: Bill, Customer, Period, Due, Total, Balance, Status. |
| Collections | **Run collections** to find overdue accounts; **Raise a credit alert**; per alert: **Take payment**, **Payment arrangement**, **Adjust the account**, **Suspend the service**; approve or reject items *Waiting for a supervisor*. |
| Fraud | **Run a fraud check**, **Report a stolen phone**, **Change thresholds**; review alerts and their call records (international, premium). |
| Agreements | Agreements converted from quotes, with revisions and documents (**Revise**, **Document**). |
| Provider work orders | A submitted order split into one work order per provider; **Allocate an order**. |

▸ To run a bill for a customer

1. Open **Orders & Billing → Bills, Collections & Fraud → Bills**.
2. Click **Run a bill**, choose the customer (and billing account), and click **Run**.
3. The bill appears in the list with its total, due date and balance.

▸ To take a payment

1. In **Bills**, click **Take a payment** (or **Take payment** on a collections alert).
2. Choose the customer and bill, enter the amount and method, and click **Run**. The balance updates.

▸ To agree a payment arrangement

1. In **Collections**, open the customer's alert and click **Payment arrangement**.
2. Enter the instalments and dates. Arrangements above the automatic limit wait for a supervisor (*Waiting for a supervisor*).
