---
title: Service Management
badge: new
---
**Service Management** (**Operations → Service Management**) handles customer tickets and network outages in one place. A network alarm becomes an outage by itself — the customers it affects are found, tickets are raised for the CSR team, and every affected customer is told on the channel that suits them, from the first notice to the all-clear. Planned maintenance is announced ahead. The former **Tickets** page is the **Tickets** tab of this page.

![Service Management: the Overview tab with tickets, network figures and the open outages and maintenance.](figs/sm_overview.jpg)

The page has two buttons at the top — **🛠️ Schedule maintenance** and **🚨 Report an outage** — and seven tabs: **Overview**, **Tickets**, **Outages & maintenance**, **Network alarms**, **Recurring problems**, **Customer messages** and **Settings**. The tab you were on is remembered.

## How an outage is handled
The whole chain runs by itself once an alarm or report arrives:

| Stage | What happens |
|---|---|
| Alarm | An alarm comes from network monitoring through the Integration Hub (*Report a network alarm or outage*, INT-176), or is raised by hand. The same alarm again only counts up; a *clear* closes it; an alarm on equipment inside a running maintenance window is suppressed. |
| Correlation | The alarm joins the open incident it belongs to — on equipment that incident already took down, or on equipment feeding it (the incident's **root** then moves up), or in the same place within the correlation window. A critical or major alarm nothing explains raises a new incident (`INC-…`); a burst of minor alarms in one place (a *storm*) raises a degraded-service incident. |
| Triage | The AI model (or the rules when no model answers) works out the cause, the severity, a customer-friendly summary and an estimated restoration time from how long similar incidents took. |
| Impact | Network Inventory says what goes down with the root and which services and customers use it; where inventory doesn't reach, the customers whose service address is in the area are taken. Each affected customer gets a priority (business customer, many services, already complaining, hit recently). |
| Tickets | One **network ticket** (the parent) for the network operations team and one **customer ticket** per affected customer for the CSR team, up to the ticket cap. A customer's own open ticket is linked instead of a second one. |
| Messages | Each affected customer is told at each stage (started, updates, resolved…) on the channel that reaches them best — email, SMS or WhatsApp — respecting quiet hours and the message limits. |
| Resolution | Resolving the incident resolves its customer tickets, sends the all-clear and flags a service credit for customers down longer than the threshold. Repeated incidents on the same equipment open a **recurring problem** (`PRB-…`). |

## Overview
**Tickets**: **Open tickets**, **Raised (30 days)**, **Time to resolve a ticket** and **Satisfaction**, with **All tickets →**.

**Network**: **Open outages**, **Critical open**, **Customers affected**, **Maintenance planned**, **Time to respond** and **Time to restore** (typical, last 30 days), **Alarms (24 h)** and **Alarms handled automatically** (repeats, alarms that joined an outage, alarms during maintenance — the share that needed no new outage).

**Now** lists the open outages and maintenance — number, severity, title, status, customers, tickets, how many were told, and the ETA or window. Click one to open it. On the right: the **CSR team** customer tickets go to, **Customer messages (7 days)** by channel with waiting and failed counts, the message **Channels** and their providers, and the number of recurring problems open.

> [!CAUTION] No CSR position found
> If the CSR team box says *No CSR position found*, customer tickets cannot be routed. Pick the position in **Settings**, or name a position *CSR …* or *Customer care …* in Admin → Org Structure.

> [!NOTE] Simulated messages
> Until the system administrator configures message providers on the server (`NOTIFY_EMAIL`, `NOTIFY_SMS`, `NOTIFY_WHATSAPP` — see Volume 3), messages are recorded and shown as *simulated*, not sent. The **Channels** box says *recorded only - nothing is sent until a provider is set*.

## Tickets
The **Tickets** tab holds complaints and their diagnosis, network tickets with the customer tickets under them, and order fallout. Engineers, scheduling and dispatch are in Field Service.

![The Tickets tab with a search in your own words and the filter chips.](figs/sm_tickets.jpg)

Figures: **Last 30 days** (and today), **Open** (and network tickets), **Time to resolve** (average), **Satisfaction** (score out of 100, and fallout open).

**Search in your own words** — for example {{say:critical broadband tickets for Acme reopened this week}}, a ticket number (`TT-000123`), an outage number (`INC-000004`) or a phone number — and click **Search**. **All filters** opens every filter: status (Open, Pending verification, Diagnosing, Resolved…), severity, priority (P1–P4), SLA (Standard, Premium), category (Broadband / fibre, Mobile, Voice, Billing…), kind (Customer, Network ticket, For an outage, Order fallout), customer, product, equipment, outage number, raised by, assigned to (or Unassigned), technician, dates, reopened and overdue. Chips under the search show counts for quick filtering; **Clear all** resets them. Sort by **Newest first**, **Oldest first**, **Recently updated**, **By priority** or **By severity**.

Each ticket shows its number, severity, priority, SLA tier, status, the outage it was raised for (*raised for INC-…*), its parent, title and customer, with actions:

| Button | Intent / effect |
|---|---|
| Diagnose | *Diagnose a ticket* (INT-11) — probable root cause, shown as **Root cause:**. *⚠ escalated to human* when the system cannot decide. |
| Assign technician | Finds the best engineers for the job (skills, region, availability, and who went last time) and assigns one. |
| Solutions | Suggested fixes from the solutions knowledge base. |
| Link children | Make this ticket the parent of other tickets (an outage). |
| Resolve | Resolve the ticket with a resolution. |
| Survey | Record the customer's satisfaction survey (resolved tickets). |
| Reopen | Reopen a resolved ticket, with the reason (for example *the customer says the line drops every evening again*). |

At the top of the tab: **Log order fallout** and **Field Service** (opens Field Service to schedule engineers).

▸ To log a complaint

1. Press {{kbd:Ctrl+K}} and type, for example, {{say:Log a complaint for Coastal Retail Pvt Ltd: internet down since morning}} — or use **Create → Complaint**, or **Raise a ticket** on the CSR Desk.
2. Check the customer and description in the *Log a complaint* (INT-10) form; the ticket is classified and prioritised for you.
3. Click **Run**. The ticket appears under **Open**.

▸ To diagnose and resolve a ticket

1. Open **Tickets** and find the ticket.
2. Click **Diagnose**. Read the **Root cause**.
3. Click **Solutions** and apply a suggested fix, or **Assign technician** if an engineer is needed.
4. When fixed, click **Resolve** and record the resolution.
5. When the customer answers the survey, click **Survey** and record the score.

▸ To log order fallout

1. Click **Log order fallout** at the top of the tab.
2. Choose the order and describe the failure. The ticket is filed under *Order fallout* and the order's fulfilment is held until it is resolved (*Resolve a fulfillment fallout*, INT-118).

## Outages and maintenance
The **Outages & maintenance** tab lists incidents (🚨 `INC-…`) and planned maintenance (🛠️ `CHG-…`), filtered by **Open / Closed / All** and **Outages and maintenance / Outages / Planned maintenance**.

| Severity shown | Meaning |
|---|---|
| Critical | sev1 |
| High | sev2 |
| Medium | sev3 |
| Low | sev4 |

An incident moves *detected → investigating → identified → monitoring → resolved*; maintenance *scheduled → in progress → completed*, or *cancelled*.

▸ To report an outage by hand

1. Click **🚨 Report an outage**.
2. Enter the **Equipment** (inventory items, comma-separated, for example `BLR-EX-01`) — or the **area** (for example *Koramangala, 560034*) when you don't know the equipment.
3. Choose the **Service affected** (or *Work it out*), the **Severity** (critical, major, minor) and **What happened** (outage, node down, fibre cut, power, link down, degraded). Add **Details**.
4. Click **Report outage**. The outage is numbered (`INC-…`), triaged, its impact found, tickets raised for the CSR team and customers told by the Settings policy. It opens in the outage drawer. The same is done by typing {{say:The Koramangala exchange BLR-EX-01 is down}} (INT-176).

![Report an outage.](figs/sm_report_modal.jpg){half}

▸ To schedule planned maintenance

1. Click **🛠️ Schedule maintenance**.
2. Enter the **Equipment** or area, the **Service affected**, **Starts (local)** and **Ends (local)**, a **Title** (leave blank to have one written for you) and **Details**.
3. Leave **Tell the affected customers** ticked to tell them ahead (email), remind them shortly before (SMS / WhatsApp), and tell them when it starts, if it runs late and when it is done.
4. Click **Schedule**. The window is numbered (`CHG-…`). Alarms from the equipment during the window do not raise incidents. Typing {{say:Schedule maintenance on BLR-EX-01 tomorrow 02:00 to 04:00}} (INT-177) does the same.

## The outage drawer
Click an outage or maintenance to open its drawer. The header shows its number and title, status, severity, customers, services and tickets affected, and the ETA (with how it was estimated) or the window.

![An incident: what customers are told, the update form, and the timeline.](figs/sm_outage_drawer.jpg)

| Area | Contents |
|---|---|
| What customers are told | The customer-friendly summary, the cause and root equipment, other equipment involved, the triage notes (*Read by rules* or by the AI), the network ticket and any recurring problem. |
| Update | Move the status on, give an **ETA** (for example `17:30`), the **Cause** or a **Note**; tick **customers hear the note** to include it in their next message. **Save**. |
| Preview customer message | Shows what the next stage's message would be, how many customers and messages by channel, who opted out or is unreachable, and sample messages with why each channel was chosen. **Send it now** sends it. |
| Find the impact again | Re-runs the impact analysis — for example after inventory was corrected. |
| Timeline | Every status change, note, impact run, ticket run and message batch, newest first. Entries customers heard are marked *customers*. |
| Customers (n) | Each affected customer with segment, services, how they were found (*network link* or *address in the area*), priority, their ticket and which messages they received; *credit due* when a service credit applies. Click a name to open Customer 360. |
| Messages (n) | Every message sent for this outage. |
| Alarms (n) | The alarms that belong to it. |

![The Customers tab of an incident: found by address in the area, priority, ticket and messages.](figs/sm_outage_customers.jpg)

▸ To update an incident and tell customers

1. Open the incident.
2. Under **Update**, choose the next **Status** (for example *→ Identified*), type the **ETA** and the **Cause**, and add a **Note**. Tick **customers hear the note** if they should.
3. Click **Save**. Customers are told what matters to them — a new ETA, the all-clear — within the message limits. The same is done by typing {{say:Resolve INC-000012 - fibre spliced}} (INT-178).
4. To check the wording first, click **Preview customer message**, read the samples and click **Send it now** (INT-179).

▸ To close an incident

Set the status to **Resolved**. Its customer tickets are resolved (when **Fixing the outage resolves its customer tickets** is on in Settings), the all-clear goes out, and customers down longer than the service-credit threshold are flagged *credit due*. After every alarm has cleared, an incident is also resolved by itself after the configured minutes.

## Network alarms
The **Network alarms** tab lists every alarm — raised, equipment, alarm type and message, severity, count, status (*Open, Cleared, Suppressed*) and **Why**: what was done with it (*raised the incident*, *on equipment this incident already took down*, *watching - not severe enough to raise an incident on its own*…) with **open** to go to the incident.

Your network monitoring sends alarms through the Integration Hub. To raise one by hand, enter the **Equipment**, severity (*critical, major, minor, warning, clear*), alarm type (*node down, link down, fibre cut, power, high latency, packet loss, degraded*) and a message, and click **Send alarm**. The result says what happened (for example *Correlated - INC-000001*).

![Network alarms and what was done with each.](figs/sm_alarms.jpg)

## Recurring problems
Repeated outages on the same equipment open a recurring problem (`PRB-…`) by themselves. Each shows its status, the number of outages, minutes down, the outages and the workaround. Click one to edit its **Title**, **Status** (*New, Investigating, Known error, Resolved, Closed*), **Root cause**, **Workaround** and **Fix**; **New problem** records one by hand.

## Customer messages
Every message sent or due — recipient, address, channel, stage, status (*Queued, Scheduled, Sent, Simulated, Failed, Skipped*) and time. Click a message to read it and see why it was sent on that channel. **Send what is due now** sends the queued messages at once instead of waiting for the scheduler.

## Settings
Settings decide how alarms, tickets and messages are handled for your organization. Click **Save settings** after changing them.

![Service Management settings.](figs/sm_settings.jpg)

| Group | Setting | Meaning |
|---|---|---|
| Network alarms → outages | Critical / major alarms open an outage by themselves | Auto-raise. |
| | Correlation window (minutes) | How close in time alarms in one place join the same incident. |
| | Minor alarms in one place that make a storm | The storm threshold. |
| | Resolve this long after every alarm cleared | 0 = never resolve automatically. |
| | AI reads outages and writes customer messages | Off: the rules triage and write messages. |
| Tickets | Raise a network ticket and a CSR ticket per customer | Auto-tickets. |
| | CSR team (customer tickets) / Network operations team | The positions tickets go to; *Find it by name* uses a position named CSR / Customer care / Contact centre / Business care. |
| | Customer tickets per outage | The ticket cap; the rest are told only. |
| | Fixing the outage resolves its customer tickets | Close child tickets on resolution. |
| | Outages on the same equipment … within days | When a recurring problem is opened. |
| Customer messages | Tell affected customers automatically | Auto-notify. |
| | Stages | advance, reminder, started, update, resolved, cancelled, extended. |
| | Channels | email, SMS, WhatsApp (with the provider status). |
| | Quiet from / until / UTC offset | Quiet hours, for example 21:00 to 08:00 at +05:30. |
| | A business customer's outage is sent even in quiet hours | Urgent ignores quiet hours. |
| | Advance notice (h) / Reminder (h before) | For planned maintenance. |
| | Max messages per outage / Min gap between updates (min) | Limits per customer. |
| | Service credit after (h) | When *credit due* is flagged. |
| | Support phone | Included in messages. |
