---
title: Audit Log
---
The **Audit Log** (**Product & Governance → Audit Log**) shows everything anyone asked the CRM to do — who, when, what it understood, every step it took and what it changed. Actions run from the CSR Desk, the customer portal, Service Management, Campaigns, the Product Master and bulk orders are recorded the same way, because each runs through its intent.

![The audit trail: every action with its full story.](figs/audit.jpg)

## Finding actions
Figures: **Actions, Done, Needs review, Failed, Straight through, Average time**. Filters: period (24 hours, 7 days, 30 days, 90 days, All time), all actions (by intent), everyone (by person), all channels, and a search box (*Search words, a person, a value or #id…*). **Clear filters** resets them.

Selecting an action shows its full story:

| Section | Contents |
|---|---|
| What was asked | The request as typed or the form submitted. |
| How it was understood | The engine used (AI model or rules) and how sure it was (%). |
| What it checked first | Permission, availability, required fields, lifecycle, approvals. |
| Why it ran this way | The rules and decisions applied. |
| What it did | Each step, with status. |
| Records it touched | Every record created, changed or removed; **Show everything that touched it** lists all actions on a record. |
| Events it raised | Notifications and integration events. |

## Exporting and tracing
▸ To export the audit trail

1. Set the filters (period, action, person, search).
2. Click **📄 PDF report**, **⬇ Excel** or **CSV**. The export contains exactly the filtered actions and uses your organization's report design.

▸ To trace everything done to a record

1. Search the record's number or BRT_ID.
2. Open any action that touched it and click **Show everything that touched it**.
