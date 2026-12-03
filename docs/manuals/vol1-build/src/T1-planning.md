---
title: Planning Tests on BRT 360
badge: upd
---
This chapter helps functional, system-integration and user-acceptance testers plan a test cycle on BRT 360.

## What to test
BRT 360 behaviour is a combination of the standard product and your organization's configuration. Plan tests at three levels:

| Level | What it covers | Main tools |
|---|---|---|
| Configuration checks | Every intent your organization uses, every custom record type, flow and page rule. | Admin → Test Suite → Functional testing (generated, automatic) |
| End-to-end process tests | Each business process from first to last step, with hand-overs between positions and approvals. | Chapter *End-to-End Test Scenarios*; rehearsal; the Audit Log |
| Control tests | Permissions, data scope, approvals, lifecycle locks, point of no return, segment rules, licences, portal isolation. | Chapter *Negative and Control Tests*; test users per role |

New in this release and worth a dedicated test pass: the guided B2C order journey (fixed and mobile, prepaid and postpaid), Service Management (alarm correlation, impact, tickets and customer messages), the CSR Desk (verification locks), Campaigns (response → prospect → lead), the Product Master (lifecycle, readiness, publication, catalog sync) and the customer portal.

## Test environments
- **Staging** — a separate copy of BRT 360 with its own database (see Volume 3). The header shows a **STAGING** badge. Use it for destructive tests and for anything that sends real email, SMS or WhatsApp, or calls integrations.
- **Production** — use only **Preview impact** (rehearsal) and the system test suite, both of which roll back everything they do.

> [!WARNING] Actions on production are real
> Running an intent on production creates real records, numbers, notifications and integration calls. Reporting a test outage on production would message real customers. Use rehearsal or staging for anything that should not be kept.

## Test users
Create one test user per role you test (ask your administrator): for example Account Manager, Presales, Sales Ops Head, CPMO, Installation team (BSD), CSR / Customer care, Network operations (NOC), field engineer, marketing, product data steward, billing agent, billing supervisor, an agent with no Admin page and a viewer (read-only). Give each the position and data scope a real user would have. Approvals and hand-overs can only be tested properly with separate users, because by default nobody approves their own request. For the portal, register a test consumer and issue a test business sign-in.

## Test data
- Use dedicated test customers whose names start with a marker (for example `ZZTEST-`), so they are easy to find and to exclude from reports.
- For B2B tests you need a product on sale in the B2B segment and a pricelist; for B2C, a B2C product; for mobile, mobile plans, number pools and SIM stock (on staging: **Mobile Subscribers → Plans & packs → Load a sample mobile catalog**; **Network Inventory → Load a sample fibre network**).
- For Service Management, equipment in Network Inventory and test customers whose service address is in the test area.
- For the Product Master, **Load the SID starter library** on staging.
- Note every record's number or BRT_ID as you go — later steps need it.

## Entry and exit criteria

| Criteria | |
|---|---|
| Entry | Configuration frozen for the test cycle (Admin → Releases & Workspaces shows the release under test); test users and data created; message providers off or pointed at test addresses; system test suite generated. |
| Exit | All end-to-end scenarios passed or have accepted defects; no open critical/high defects; system test suite run with no failed or error cases (or each explained); control tests passed; evidence filed. |
