---
title: Field Service
badge: upd
---
**Field Service** (**Operations → Field Service**) runs field work from the customer's call to the engineer's signature — verified, scheduled, worked and charged. Installations of orders and ticket visits are dispatched to the same engineers.

![Field Service overview.](figs/fs_overview.jpg)

## Tabs

| Tab | Contents |
|---|---|
| Overview | Open requests (and not verified), SLA at risk (breached, within 2 h), jobs today, first-time fix rate; open work by stage (Unscheduled, Scheduled, En route, On site) with **Dispatch board →**; around the operation (maintenance due, parts below minimum, repairs in the loop, charges to invoice); **Needs attention**. |
| Service requests | Requests with filters Open / Resolved & closed / All and search; **+ Service request**. |
| Dispatch board | Engineers' rows by day; drag jobs to book; **⚡ Auto-schedule**; **Today**; region filter. |
| My jobs | One engineer's day (*Whose day?* pick an engineer): today and coming up. |
| Inventory | Stock locations, parts, movements, replenishment. |
| Assets & maintenance | Customer equipment, warranties, measurements and maintenance plans. |
| Repairs | Defective parts received, in-house or vendor repair. |
| Setup | Who the field engineers are, engineers, service regions, job templates, entitlements, warranties; **Load starter setup**. |

## Who the field engineers are
Field engineers are **users**: anyone holding the engineer position or role your organization chose. Give someone that position or role in **Admin → Users** and they appear on the roster; take it away and they are no longer sent. Each engineer is linked to the user who holds the position, so their jobs appear in **My jobs** when they sign in.

▸ To choose who counts as a field engineer

1. Open **Setup**. Under **Who the field engineers are**, click **Change**.
2. Enter the **Positions** and/or **Roles** (comma-separated) and choose **Who counts**: *A position or a role*, or *Both a position and a role*.
3. Click **Save**. The roster shows how many engineers there are; if none, *nobody can be sent until someone holds the position or role*.

**Load starter setup** adds whatever is missing: two service regions, a warehouse with stock, a trunk per engineer, a repair center, job templates, a warranty and a maintenance plan.

## Service requests
▸ To log a call (service request)

1. Click **+ Log a call** (or **+ Service request** on the Service requests tab).
2. **Customer** — search and pick. **Asset** — the equipment concerned (optional). **What's wrong** — for example *Internet down at the branch since 9am*. **Severity** — leave empty to read it from the description.
3. Click **Log & verify**. (Or use the intent bar instead to log it by typing.)

▸ To work a service request

A request is handled in four numbered sections:

1. **1 · Verify - asset, entitlement, warranty** — confirm the asset and entitlement. If no current entitlement covers it, the work is billable. **Try known fixes (diagnose)…** may solve it without a visit; the diagnosis may say *dispatch an engineer*.
2. **2 · Activities** — add the job: **From template…** or describe it, then **+ Add**.
3. **3 · Charges** — charges appear when an activity is completed.
4. **4 · Close** — enter the **Resolution code** and **Notes**, then **Close request**. (Complete or cancel the open activities first.)

## Scheduling and the engineer's day
![The dispatch board: drag a job onto an engineer's row to book it.](figs/fs_dispatch.jpg)

▸ To schedule a job on the dispatch board

1. Open **Dispatch board**. Pick the day (**Today** or the date) and region.
2. Drag the job from **Unscheduled** onto an engineer's row at the start time. If the slot breaks a rule (skills, working hours, committed time) you are asked *Override and book it there anyway?* — click **Book anyway** only if justified.
3. Or click **⚡ Auto-schedule** to book every unscheduled job on the best available engineer.

▸ To follow an engineer's day

1. Open **My jobs** and choose the engineer (engineers see their own day).
2. **Today** lists the jobs in order; open a job to mark en route, on site, completed and capture the customer's signature. **Coming up** shows later bookings.

## Stock, assets and repairs
▸ To move stock

1. Open **Inventory** and click **Move stock**.
2. Choose the **Movement** — Receive from supplier, Transfer between locations, Issue to a customer, Scrap — the **Part**, **Qty**, **From / to** location, which stock (Good or Defective) and a **Note**.
3. Click **Record movement**.
4. To top up locations below minimum, use **Replenish**: every level below its minimum is topped up to its maximum from the nearest stock.

▸ To register customer equipment and plan maintenance

1. Open **Assets & maintenance**, click **+ Register asset**.
2. Enter **Customer, Product, Serial number, Installed on, Service region, Site address**; click **Register**.
3. Attach warranties and add **Measurements & readings** (counters or gauges with limits).
4. Under **Maintenance → Plans**, click **+ Plan**: name, products it covers, job template, priority and **Triggers** (every N days, usage, threshold, repeat failures). Click **Save plan**.
5. Click **Run the maintenance engine** to create a service request and activity for every maintenance due up to a date.

▸ To receive a defective part for repair

1. Open **Repairs** and click **+ Receive a defective part**.
2. Pick the customer asset (fills product, serial and warranty) or enter product and serial; describe **Symptoms**; choose **In-house** or **By a vendor** (give the vendor).
3. Click **Receive & tag**. Follow it under **In the loop** until *Repaired*.
