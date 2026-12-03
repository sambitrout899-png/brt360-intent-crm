---
title: Working with Intents
badge: upd
---
An intent is a business action. This chapter explains the Intent Command Bar, how to run an intent safely, and how to read its result. Every process in Part 3 uses the procedures in this chapter.

## The Intent Command Bar
Open it in any of these ways:

- click **Ask BRT 360 or run an action…** in the header — the drawer slides over the page you are on;
- press {{kbd:Ctrl+K}};
- click the round assistant button at the bottom right of any page;
- choose an entry of the **Create** menu (it opens that intent's form directly);
- open **Workspace → Intent Command Bar** for the full page.

![The Intent Command Bar: modes, the request box and All actions by process.](figs/command_bar.jpg)

The page asks **What would you like to do?** Below it you choose a mode:

| Mode | Use it to |
|---|---|
| 🧠 Ask anything | Ask a question about your data ("How many orders are waiting for approval?") or give any request in plain English — the assistant works out whether to answer it, run one action, chain several, or set something up. **Autonomous mode** (tick box) lets it run validated actions and build ready processes by itself; it still asks for missing information and keeps role permissions and approvals. |
| ✨ Do one thing | Run a single intent. |
| 🤖 Multi-step agent | Describe a goal that needs several actions in a row ("Add Nimbus Logistics as a B2B prospect, open a lead for SD-WAN and send it for qualification"). The agent plans the chain, shows it, and runs it step by step. |
| 🏗️ Build a process | Describe a process, journey or approval rule; the builder sets it up (administrators; see Volume 2). |

**Explain results** switches on short explanations of why each action ran the way it did. The **Try:** chips load an example request you can adapt. Type in the box and click **Go**.

Below the box, **All actions** lists every intent available to you (the count is shown, for example *174 available to you*), either **By process** or **By area**:

- **By process** — B2B Sales to Order, B2C New Connect, B2C Fixed line - prepaid (eTOM), B2C Fixed line - postpaid (eTOM), B2C Mobile - prepaid (eTOM), B2C Mobile - postpaid (eTOM), Lead to Quote, Order Capture, Order Fulfilment, In-life Changes, Bulk Ordering, Custom Records, Service Management, Account Setup, Bill to Cash, Fraud, Prepaid Mobile, Postpaid Mobile, SIM & Number Care, Wholesale & MVNO, Product Lifecycle, Product Master (SID), Workspace & Records, Other actions. Each card is numbered with its step in the process and shows how many things it needs.
- **By area** — Sales, Customers, Orders & Delivery, Service & Support, Billing & Credit, Mobile subscribers, Wholesale & partners, Products, Any record, Workspace setup, Our processes.

Use **Search actions…** to filter the cards. **Recent** shows your last actions; **Again →** repeats one with the same values.

## Running an intent
![An intent form: what was understood is filled in, required fields are marked * and listed under "Still needed"; Preview impact rehearses the action.](figs/intent_form.jpg)

▸ To run an intent by typing a request

1. Press {{kbd:Ctrl+K}} (or click **Ask BRT 360 or run an action…**). The drawer opens with **What do you want to do?**
2. Type what you want, the way you would say it to a colleague. Include the names and values you know, for example {{say:Log a complaint for Coastal Retail Pvt Ltd: internet down since morning}}.
3. Press {{kbd:Enter}}. The system prepares the form, recognises the intent and opens it with every value it understood filled in (*I filled 3 fields for you*). Fields it understood are marked **understood**.
4. Check the form. If more than one intent could match, the drawer offers the candidates — pick the right one, or start again.
5. Fill any field listed under **Still needed** (also marked in red). Open **Optional details** for the rest.
6. Click **Preview impact** to rehearse (recommended for anything that changes money, states or several records — see below).
7. Click **Run**.
8. Read the result (see *Reading the result*).

▸ To run an intent from the catalogue

1. Open **Workspace → Intent Command Bar**.
2. Under **All actions**, choose **By process** or **By area**.
3. Click the card of the action (for example *7 · Create a quote*).
4. Fill the form, preview, and click **Run** as above.

▸ To run an intent from a screen

Many screens carry buttons that start the same intents, already filled with the record you are looking at — for example **Approve → Qualified** on a lead in the Sales Pipeline, **Diagnose** on a ticket, **Raise a ticket** on the CSR Desk, or **Create change order →** on an installed asset. Clicking such a button opens the intent drawer prefilled; fill anything missing and click **Run**. Buttons for intents you are not allowed to run are hidden or disabled.

▸ To repeat a recent action

1. Open **Workspace → Intent Command Bar**.
2. Under **Recent**, click **Again →** next to the action. The form opens with the same values; change what differs and click **Run**.

## Previewing the impact (rehearsal)
**Preview impact** runs the action on your live data inside a transaction and then rolls everything back. Nothing is kept — no record, number, audit entry, message or notification. The preview window lists:

- records this action touches — new records, records that change, records removed;
- states that move (for example Quote `draft` → `pending_approval`);
- who gets the work (assignment);
- approvals that would be requested;
- automations that fire (Flow Studio flows);
- who is told (notifications) and money that changes.

If the rehearsal finds a problem it says *The rehearsal stopped before anything would happen* and why. Click **Close** to return to the form.

> [!TESTERS] Testers
> Rehearsal is the safest way to test an action on production-like data: it runs every real check and rule, and keeps nothing.

## Reading the result
After **Run** the drawer shows the outcome:

| Status | Meaning | What to do |
|---|---|---|
| Done | The action completed and was verified. | Review the records and the next step. |
| Needs your input | A value is missing or ambiguous, or the action is waiting for an approval. | Fill the highlighted field, or follow the approval in My Work. |
| Not done | The action was refused — for example a rule, a lifecycle lock, a missing permission or a failed check. The reason is shown. | Correct the cause and run again. |
| Done, but could not be verified | The action ran but the result could not be confirmed (for example an external system did not answer). | Check the record, or ask your administrator. |

The result also shows:

- **Records** — every record created or changed, with its BRT_ID; **Open →** opens it.
- **What's next** — the next actions in the process (for example after *Approve a quote*: *Generate the proposal*), each one click away.
- **Why it ran this way** — the confidence of the understanding and the rules applied.
- **Documents** generated (for example proposal or agreement PDFs attached to a quote).

## Tips for writing requests
- Name the record: a customer name, a number (`quote 128`, `order #321`, `INC-000012`) or a BRT_ID (`PTY-…`).
- Give values with their meaning: `discount 12%`, `quantity 4`, `segment B2B`.
- Use `field: value` text when you want to be exact, for example {{say:Create a quote opportunity: 661 product: Business Broadband 200 Mbps discount: 5}}.
- One request = one action in **Do one thing**. For several actions, use the **Multi-step agent** or join them with "then".

If the AI model is unavailable, BRT 360 falls back to built-in rules that understand the standard phrasings and `field: value` text — every action still works.
