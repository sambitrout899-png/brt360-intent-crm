---
title: Working with Records
---
Records are the business objects BRT 360 keeps: customers and prospects, leads, opportunities, quotes, orders, tickets, installed assets, campaigns, incidents, product master records and your organization's custom records. This chapter explains the record panel, About this record, finding records and the lifecycle states of the core records.

## The record panel
Click a record anywhere (a customer, lead, opportunity, quote, order) to open its record panel on the right. The panel shows:

| Section | Contents |
|---|---|
| Header | Record type, number, title, BRT_ID, current state, owner. |
| ⓘ About | Opens **About this record** (below). |
| ⏳ Waiting for … approval | Shown when the record is waiting for an approval, with who decides. |
| Network feasibility | For opportunities and orders: the result of feasibility checks. |
| Actions | The intents that can be run on the record in its current state, and buttons your administrator added in the Page Designer. |
| Fields | The record's fields, including custom fields. **Edit** switches to an edit form. |
| + Add product / bundle | On leads, opportunities and quotes: add a product line. |
| Revisions | Earlier versions (for example superseded quotes). |
| Approvals | Approval requests and decisions on the record. |
| History | Every lifecycle change: from, to, by whom, when. |

Drag the panel's left edge to widen it; the width is remembered.

▸ To edit a record's fields

1. Open the record panel.
2. Click **Edit**.
3. Change the fields. Mandatory fields are marked; rules set in the Page Designer — and business rules on custom fields (text length, character type, number range) — are checked when you save.
4. Click **Save**.

> [!CAUTION] Locked records
> If the record is in a non-editable state (for example an approved quote), **Edit** is not offered or the save is refused: changes need a revision. Use the revision action instead — for a quote, *New quote revision* (INT-30); for an order, *Revise an order* (INT-21) — subject to the point of no return.

▸ To assign or transfer a record

1. Open the record panel and click **Assign / Transfer**.
2. Choose a **User**, a **Position**, or a whole department.
3. Optionally type a reason.
4. Confirm. The record now appears in the new owner's My Work; if you no longer own it and your data scope is narrow, it may disappear from your lists.

The same can be done from the command bar with *Assign / hand over* (INT-32).

▸ To move a record to another stage

1. Open the record panel. Under **Actions**, the stage moves allowed from the current state are listed (for example **Close lost → Lost**).
2. Click the move. If the move belongs to a business action (for example *Send to Presales*), that action's form opens so its steps run. Other moves run as *Move to another stage* (INT-31).
3. If the target state needs an approval, the request is created and the record shows **⏳ Waiting for … approval** until it is decided.

## About this record
**About this record** gathers everything about a record into one window, with tabs:

| Tab | Contents |
|---|---|
| Overview | Key facts, **Around it** (related records) and **Latest activity**. |
| All fields | Every field and value, including custom and page fields. Use **Find a field or value…** to search. |
| Related | Parent and child records, lines, payments, linked custom records. Click one to drill in; **← Back** returns. |
| Details | Lines, configuration, documents. |
| Timeline | Everything that happened, newest first. |

Click **Open record panel →** to act on the record.

## Finding records
- Each list page has a search box (for example *Search by customer, order number or product…* on Orders & Billing).
- The **CSR Desk** finds a customer by name, phone, email, mobile number, BRT_ID or order number in one box.
- In the command bar, *Find records* (INT-156) searches any record type.
- The **Tickets** tab of Service Management accepts a search in your own words, for example *critical broadband tickets for Acme reported this week*.
- The BRT_ID is unique across the platform; searching by it always finds exactly one record (if your data scope allows you to see it).

## Lifecycle states of the core records
The built-in states and moves of this release are below. Your administrator may have added custom sub-states (**Admin → Lifecycle**). A move shown as *Move to another stage (INT-31)* belongs to no specific business action.

{{LIFECYCLE}}
