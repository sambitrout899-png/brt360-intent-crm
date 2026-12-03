---
title: Using the System Test Suite
---
The system test suite (**Admin → Test Suite → Functional testing**, *System tests - generated from your own system*) generates test cases from what your organization actually has and runs them through the real platform in the background, as the administrator who starts the run. Every case runs inside a transaction that is rolled back — no record, audit entry, notification, message or number is kept — so it is safe on production.

> [!NOTE] Administrators
> The Test Suite is on the Admin page. Testers need an administrator account, or an administrator runs it and shares the report.

## What is generated

| Source | Cases |
|---|---|
| Every intent the administrator can run (built-in and custom) | **Plain English** — its example wording is understood as that intent. **Required fields** — refused (needs review) without them. **End to end** — run with values filled from your own records. |
| Every custom record type | Lifecycle (create, change, move through states, delete), Mandatory, Type check, Lookup (a link to a record that does not exist), Validation rule (each rule broken on purpose), field business rules, Relationship (link and unlink), Plain English. |
| Every switched-on Flow Studio flow | Flow — a dry run on the latest record of its type. |
| Every page validation rule of the built-in records | Page rule — values that break it are refused with its message. |

Areas follow the Functional Map processes (B2B Sales to Order, B2C New Connect, Service Management, Product Master (SID)…), then *Custom: <type>*, *Flows* and *Page rules: <entity>*.

## Running the suite
▸ To generate the test suite

1. Open **Admin → Test Suite**, tab **Functional testing**.
2. Click **Generate the test suite**. The suite reads your intents, record types, flows and rules.
3. Review the cases. Switch off any case you do not want to run.
4. After configuration changes, click **Generate** again.

▸ To run the suite

1. Run everything, or choose areas (**Every area**) and kinds of case (**Every kind**) to run. It runs in the background — you can leave the page.
2. Optionally tick *use our AI model* so plain-English cases use exactly the model your users get (by default they use the fast built-in rules, at no model cost).
3. Only one run at a time per organization. You may cancel it. Results appear as each case finishes.
4. Read the results:

| Result | Meaning |
|---|---|
| passed | Every check held. |
| failed | A check did not hold — expected and actual values are shown. |
| error | An unexpected exception, with the step. Report it as a defect. |
| skipped | Your organization has no data the case needs (for example no customer to hang a record off), or a required field could not be filled. Add the data, or test it by hand. |

## Evidence
▸ To produce test evidence

1. Open the run.
2. For each case, expand it to see each step with its checks (*Expected:* / *Result:*), and **Request, response and what it would have written** (rolled back).
3. Click **📄 PDF report** (or **PDF (every step)**) for a formal report in your organization's report design; **⬇ Excel** for results; **⬇ Test cases (Excel)** for the suite as a manual test script; **View in browser** for a self-contained evidence page.
