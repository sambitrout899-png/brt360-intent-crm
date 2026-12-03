---
title: CSR Desk
badge: new
---
The **CSR Desk** (**Customers & Sales → CSR Desk**) is the customer service representative's single screen for a call, chat, email or walk-in: find the caller, open an interaction, verify who you are talking to, see what matters for the contact, act — every action runs through its own intent — and wrap up with an outcome. It serves business (B2B) and consumer (B2C) customers alike.

![The CSR Desk for a business customer affected by two network outages, with an interaction started.](figs/csr_customer.jpg)

## Finding the caller
Type at least two characters in the search box at the top left: a **name, phone, email, mobile number (MSISDN), BRT ID or order number**. Matching customers are listed below the box with their segment, phone or email, and *matched on* (what matched). Click the customer.

> [!NOTE] Data scope
> The desk shows only customers your position can see. If the message *Showing only customers your position can see* appears, choose **Whole organization** in **Records you see** on your card to serve every caller.

## What the desk shows
For the selected customer the desk shows:

| Area | Contents |
|---|---|
| Header | Name, segment and status (for example *B2B · account*), BRT_ID, and **Open 360** to open the customer in Customer 360. |
| Outage banners | For each network incident or planned maintenance that affects the customer (from Service Management): *🚨 Affected by a network outage* or *🛠️ Planned maintenance*, its number (`INC-…` / `CHG-…`), status, the customer-friendly summary, the expected restoration time or the maintenance window, the services affected, the customer's ticket and which messages the customer has already been sent. |
| Figures | **Open tickets**, **Orders**, **Services** (fixed and mobile counted separately) and **Balance**. |
| Interaction | Start an interaction, verify the caller, notes and wrap-up (below). |
| Working on | Lists that pick what the call is about: the **service (asset)** — fixed-line and mobile services in one list, a mobile one showing its number and plan — the **order**, the **bill** and the **ticket**. They are preselected from the customer's own data (the active service, the latest open order, a bill with a balance due, the first open ticket); change them as needed. **Open ticket** opens the selected ticket. |
| Actions | Buttons for what a CSR may do for this customer, filtered by segment and services (below). |
| Open tickets / Last contacts | The customer's open tickets (click one to open it) and their last interactions with channel, reason and outcome — or *First contact.* |

> [!TIP] Tell the caller about the outage
> When a banner is shown, the caller is very likely calling about it. Read the summary and ETA from the banner; the customer's ticket for the outage is already raised and will be resolved when the outage is fixed.

## Running an interaction
▸ To handle a contact from start to wrap-up

1. Find and select the customer.
2. In the interaction bar choose the **channel** (*Phone, Chat, Email, Walk in, Social, Portal*) and the **reason** (*Billing, Payment, Technical, New service, Change service, Relocation, Cancellation, Complaint, Order status, SIM or number, General*). For a business customer, type **Who is calling**. Click **Start interaction**. The interaction gets a number (*Interaction #n*).
3. Verify the caller. The badge shows **Not verified** until you do one of:
   - **Run ID check** — runs *Verify customer identity* (INT-13) through the identity provider, then click **ID check passed**; or
   - type what was confirmed in **Security questions answered** (for example *Date of birth and registered address confirmed*) and click **Verified**.

   The badge turns to **Verified** with the method.
4. Check **Working on** points at the right service, order, bill or ticket.
5. Click the action you need (below). Its intent form opens prefilled with the customer and the selected service, order, bill or ticket; complete it and click **Run**. The action is recorded on the interaction (*Done: …*).
6. Add notes as you go: type in **Note** and click **Add**.
7. Choose the outcome code — *Resolved, Follow up, Escalated, Ticket raised, Order placed, Callback, No action, Transferred* — and click **Wrap up**. The desk shows *Wrapped up* with the handling time, and the contact appears in **Last contacts**.

![An interaction with the caller verified: every action is now available.](figs/csr_interaction.jpg)

## Actions on the desk
The actions offered depend on the customer: *all* customers, *B2B* or *B2C* only, customers with a service, a *fixed* line or a *mobile* line. Actions marked 🔒 need a verified caller and stay locked until you verify.

| Action | Intent | For | Needs verification |
|---|---|---|---|
| Raise a ticket | INT-10 | all | no |
| Explain a bill | INT-90 | all | no |
| Track an order (revise / follow-on) | INT-71 | all | no |
| Duplicate bill | INT-89 | all | no |
| Satisfaction survey | INT-97 | all | no |
| Take a payment | INT-85 | all | yes |
| Bill adjustment | INT-86 | all | yes |
| Payment arrangement | INT-87 | all | yes |
| Update details | INT-29 | all | yes |
| Modify / Suspend / Resume / Disconnect the service | INT-107 | customers with a service | yes |
| Move the service | INT-107 | fixed line | yes |
| Diagnose a fault | INT-11 | fixed line | no |
| Book a technician | INT-12 | fixed line | yes |
| Service history | INT-113 | fixed line | no |
| Check balance & usage | INT-131 | mobile | no |
| Recharge | INT-129 | mobile | no |
| Change plan | INT-142 | mobile | yes |
| Swap SIM | INT-137 | mobile | yes |
| Bar / unbar a line | INT-139 | mobile | yes |
| Roaming on / off | INT-140 | mobile | yes |
| Add a contact | INT-73 | B2B | yes |
| New requirement (lead) | INT-46 | B2B | no |
| New order | INT-104 | B2C | yes |

> [!NOTE] Changes act on the asset
> A service is always changed through its installed asset (*Change an asset*, INT-107 — Modify, Suspend, Resume, Disconnect, Move), each a new asset-based order. If an order is still in progress on the selected asset, the service actions are disabled and the desk shows *⏳ … has order #n in progress* — click **Track it to revise or raise a follow-on** instead. An order itself is only tracked; it is revised or followed on from there.

▸ To raise a ticket for the caller

1. With the interaction started, select the service in **Working on**.
2. Click **Raise a ticket**. *Log a complaint* (INT-10) opens with the customer and service filled in.
3. Describe the problem and click **Run**. The ticket appears under **Open tickets** and on the Tickets tab of Service Management.

▸ To change a customer's mobile plan

1. Verify the caller.
2. In **Working on**, pick the mobile line.
3. Click **Change plan** (INT-142), choose the new plan and click **Run**.
