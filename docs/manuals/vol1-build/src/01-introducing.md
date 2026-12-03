---
title: Introducing BRT 360 Intent CRM
badge: upd
---
BRT 360 Intent CRM is a telecom customer-relationship and order-management platform built by BlueRose Technologies. It covers the whole commercial life of a telecom customer — campaign, prospect, lead, opportunity, feasibility, quote, order, fulfilment, installed asset, billing, collections, service management and field service — for business (B2B) and consumer (B2C) customers, fixed and mobile services, and wholesale partners. A governed Product Master keeps the product catalog in step with billing and provisioning, a CSR Desk serves callers in one screen, and a customer portal lets customers serve themselves. An optional Training & Learning module runs programmes, sessions and assessments on the same platform.

What makes BRT 360 different from a classic screen-by-screen CRM is the **intent**. Almost everything a user does — adding a prospect, approving a quote, recharging a prepaid line, reporting a network outage — is an intent: a named business action with a defined set of inputs. You can start an intent by typing what you want in plain English, by clicking a button on a screen, or by choosing it from a catalogue. Whichever way you start it, the same checks, approvals, automations and audit trail apply.

> [!NEW] What's new in this release
> This edition documents release 2026.12 (schema revision `e7c9b1d3f5a8`). New since the previous edition: **Service Management** (network alarms, outages, planned maintenance, recurring problems and customer notifications, with Tickets inside it), the **CSR Desk**, **Campaigns**, the **Product Master (TM Forum SID)** with catalog publication and catalog sync, the **customer portal**, the guided **B2C order journey** (eTOM Order Handling), the **account hierarchy** with billing profiles, the **Architecture** page, the **Create** menu, page **Layout** and **themes**. The catalogue grew from 158 to 179 built-in intents and from 18 to 23 standard processes.

## Who this guide is for
This volume is written for two audiences:

- **Business users** — account managers, presales engineers, sales operations, order-control (CPMO) staff, installation teams (BSD), CSRs and contact-centre agents, network operations (NOC), billing and collections staff, field engineers, marketing, product data stewards and managers. Parts 1 to 3 tell you how to do your daily work, screen by screen and process by process.
- **Testers** — functional and user-acceptance testers. Part 4 explains how to plan and run tests, how to use the built-in system test suite, and gives ready-made end-to-end test scenarios and negative tests with expected results.

Configuration administrators should read Volume 2, *Configuration & Development Guide*. System administrators should read Volume 3, *Deployment & Operations Guide*. Security administrators should read Volume 4, *Security Guide*.

## Key concepts
The following concepts appear throughout the product and this guide.

| Concept | Meaning |
|---|---|
| Intent | A business action users can run, such as *Create a quote* (INT-05). Each built-in intent has a code `INT-nn`, a label, a description, input fields and example phrases. Administrators can rename intents, restrict them to roles or positions, switch them off or add custom intents (`FLOW-nn`). |
| Intent Command Bar | The place to start any intent: type a request in your own words or pick an action. Opened from the header (**Ask BRT 360 or run an action…**), from the round assistant button at the bottom right, or with {{kbd:Ctrl+K}}. |
| Rehearsal (Preview impact) | A dry run of an intent on your live data. Everything it would do is shown and then rolled back — nothing is kept. |
| Record | A business object: customer/prospect (party), lead, opportunity, quote, order, ticket, installed asset, billing account, mobile line, campaign, incident, product master record, custom record and so on. |
| BRT_ID | The permanent external identifier of every record, for example `PTY-…` for a customer, `LEA-…` for a lead, `CMP-…` for a campaign, `PMI-…` for a product master record. Use it to find a record anywhere and to exchange data with other systems. |
| Lifecycle / state | Each record type moves through states (for example a quote: `draft` → `pending_approval` → `approved`). Some states are locked: a locked record can only be changed by a revision. |
| Position | A job in the organization chart (for example Presales, Sales Ops Head, Customer care). Records are handed to positions; you see the work of the positions you hold. |
| Data scope | How widely you see records: My data, My team's data, My department's data, All departments, or Whole organization. Your position sets the widest scope you may use. |
| Role | A set of pages (screens) and intents. A user sees the union of the pages of all their roles. |
| Approval | A decision a position must make before a record can proceed — a discount above a threshold, a lead becoming qualified, an order going to fulfilment. Approvals wait in **My Work**. |
| Process | An ordered chain of intents that makes up a business journey, such as B2B Sales to Order (17 steps) or B2C Mobile - prepaid (13 steps). Processes are shown on the Functional Map and in the command bar's **By process** view. |
| Incident / maintenance | A network outage (`INC-…`) or a planned maintenance window (`CHG-…`) in Service Management, with the customers it affects, its tickets and the messages sent to them. |
| Audit trail | Every intent run is recorded: who asked, what the system understood, every step it took and every record it changed. |

## Modules and licences
What you see depends on the modules your organization is licensed for:

| Module (licence key) | What it gives you |
|---|---|
| Telecom CRM (`telecom_crm`) | Dashboard, My Work, CSR Desk, Customer 360, Sales Pipeline, Campaigns, Orders & Billing, Service Management, Field Service, Network Inventory, Mobile Subscribers, Bulk Orders, Catalog and Product Master, Analytics & Reports, the customer portal |
| Training & Learning (`training_management`) | Learning home and the Learning pages (My trainings, Sessions, Programs, Assessments, People & places, Facilitators, Outcomes, Messages, Settings, Audit log) |
| Flow Studio (`flow_studio`) | Workflow authoring and simulation (administrators) |
| Page Designer (`page_designer`) | Page and form authoring (administrators) |
| Custom Development (`custom_development`) | Custom record types, custom fields and their business rules, custom intents, Functional Map versions, process builder |

If a page described in this guide is missing from your menu, either your organization does not hold that module or your role does not include the page. The **Architecture** and **Admin** pages are shown to administrators only. Ask your administrator.

## The record journey at a glance
For a B2B customer the standard journey is:

<div class="flow"><span class="s">Prospect</span><span class="a">›</span><span class="s">Lead</span><span class="a">›</span><span class="s">Qualified lead</span><span class="a">›</span><span class="s">Opportunity (configured)</span><span class="a">›</span><span class="s">Presales feasibility</span><span class="a">›</span><span class="s">Quote</span><span class="a">›</span><span class="s">Approved quote</span><span class="a">›</span><span class="s">Proposal</span><span class="a">›</span><span class="s">Customer PO</span><span class="a">›</span><span class="s">Match all</span><span class="a">›</span><span class="s">Order</span><span class="a">›</span><span class="s">Order approval</span><span class="a">›</span><span class="s">Install · Test · Accept</span><span class="a">›</span><span class="s">Installed asset + billing</span></div>

A campaign response enters the same journey as a lead. For a B2C (consumer) customer there is no lead, opportunity, quote or presales step; the order follows the eTOM Order Handling stages:

<div class="flow"><span class="s n">Consumer</span><span class="a">›</span><span class="s n">Order raised</span><span class="a">›</span><span class="s n">Configured</span><span class="a">›</span><span class="s n">Feasibility</span><span class="a">›</span><span class="s n">Resources reserved</span><span class="a">›</span><span class="s n">Advance payment (prepaid)</span><span class="a">›</span><span class="s n">Activated</span><span class="a">›</span><span class="s n">SIM shipped / installed &amp; tested</span><span class="a">›</span><span class="s n">Asset + billing</span></div>

Once a service is live, changes go through asset-based change orders, faults and outages through Service Management, and bills through Bill to Cash. All journeys are described step by step in Part 3.
