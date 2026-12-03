---
title: Glossary
---
<table class="gloss"><thead><tr><th>Term</th><th>Definition</th></tr></thead><tbody>
<tr><td>Account</td><td>A prospect that has bought — converted by <i>Convert to an account</i> (INT-35) or automatically when its first order is activated.</td></tr>
<tr><td>Account health</td><td>A 0-100 score on Customer 360 summarising open risks (overdue bills, urgent tickets, unverified identity…).</td></tr>
<tr><td>Account hierarchy</td><td>A customer organized as customer, billing aggregator, billing, service aggregator and service accounts; services are installed at service accounts and billed to billing accounts on a billing profile.</td></tr>
<tr><td>Activity (field service)</td><td>A unit of field work on a service request, created from a job template or described by hand.</td></tr>
<tr><td>Advance payment</td><td>The first period and one-time charges a prepaid consumer order pays before activation (INT-163).</td></tr>
<tr><td>Agent (built-in role)</td><td>A user who does day-to-day CRM work (runs intents) but cannot open Admin.</td></tr>
<tr><td>Agreement</td><td>The contract PDF attached to a quote when Sales Ops runs Match all; also a record in Billing → Agreements.</td></tr>
<tr><td>Alarm (network event)</td><td>A signal from network monitoring that equipment is down or degraded; correlated into incidents by Service Management.</td></tr>
<tr><td>Approval chain / rule</td><td>Admin-defined steps (positions) that must approve a discount band or a stage before a record proceeds.</td></tr>
<tr><td>Asset (installed asset)</td><td>A live service created by fulfilment for each new-connect order line, holding the frozen product definition, configuration and price. Changed only by asset-based change orders.</td></tr>
<tr><td>Audit trail / Audit Log</td><td>The record of every intent run; tamper-evident.</td></tr>
<tr><td>BIM</td><td>BRT Integration Manager — the way data enters BRT 360 from outside (file loads and interfaces).</td></tr>
<tr><td>Billing account / billing profile</td><td>Who pays, and how and where bills are produced for them.</td></tr>
<tr><td>BRT_ID</td><td>The permanent, keyed external identifier of every record (<code>PTY-</code>, <code>LEA-</code>, <code>OPP-</code>, <code>CMP-</code>, <code>PMI-</code>…).</td></tr>
<tr><td>BSD</td><td>The installation team that closes the installation work order once an order is approved.</td></tr>
<tr><td>Campaign</td><td>A marketing action with an audience, a channel and a message; responses become prospects and leads.</td></tr>
<tr><td>Catalog publication</td><td>A numbered release of the Product Master: product offerings to CRM, charge offers to Billing, service catalog entries to Provisioning.</td></tr>
<tr><td>Catalog sync</td><td>Keeping a connected downstream system (billing, service catalog, orchestrator, inventory) in step with the catalog, with cross-references.</td></tr>
<tr><td>CFS / RFS</td><td>Customer facing service (what the customer gets) / resource facing service (how the network delivers it), in the TM Forum SID.</td></tr>
<tr><td>Change order</td><td>An order that modifies, suspends, resumes, relocates, transfers, ports or terminates an installed asset; recorded as an upgrade or downgrade when the price changes.</td></tr>
<tr><td>COM / SOM / TOM</td><td>Customer, Service and Technical Order Management — the layers of a fulfilment pattern (billing registration; inventory actions; field work orders).</td></tr>
<tr><td>CPMO</td><td>Order control: approves new orders before fulfilment.</td></tr>
<tr><td>CSR Desk</td><td>The customer service representative's screen: find the caller, start an interaction, verify, act, wrap up.</td></tr>
<tr><td>Cross-reference</td><td>The link between a product, service or resource and its id and code in a connected system.</td></tr>
<tr><td>Custom intent (FLOW-nn)</td><td>An action defined by administrators in Flow Studio, invoked like a built-in intent.</td></tr>
<tr><td>Customer portal</td><td>The self-care site where customers see and change their services, bills and orders.</td></tr>
<tr><td>Data scope</td><td>How widely a user sees records: own, team, department, department tree, whole organization.</td></tr>
<tr><td>Entitlement</td><td>A contract or warranty that covers field work (otherwise the work is billable).</td></tr>
<tr><td>eTOM</td><td>TM Forum's business process framework; the consumer order journey follows its Order Handling elements.</td></tr>
<tr><td>Fallout</td><td>A failure in fulfilment, logged as a ticket and resolved before the order continues.</td></tr>
<tr><td>Feasibility</td><td>Whether the order can be delivered: for a fixed line, network coverage and capacity at the site; for mobile, eligibility, free numbers and SIM stock.</td></tr>
<tr><td>Functional Map</td><td>The administrator's picture of every intent and process and how they link.</td></tr>
<tr><td>Incident (INC-…)</td><td>An unplanned network outage in Service Management, with its root equipment, affected customers, tickets and messages.</td></tr>
<tr><td>Intent</td><td>A business action users run (INT-nn built-in, FLOW-nn custom).</td></tr>
<tr><td>Interaction</td><td>One contact with a customer on the CSR Desk — channel, reason, verification, actions, notes and outcome.</td></tr>
<tr><td>Lead</td><td>A prospect's interest in one or more products, waiting for qualification.</td></tr>
<tr><td>Lifecycle</td><td>The states a record moves through and the moves allowed between them.</td></tr>
<tr><td>Maintenance (CHG-…)</td><td>A planned network maintenance window; affected customers are told ahead, and alarms during it are suppressed.</td></tr>
<tr><td>Match all</td><td>Sales Ops' check of the customer's PO against the quote; a full match creates the order.</td></tr>
<tr><td>MSISDN / ICCID / IMSI</td><td>A mobile number / a SIM card's serial / the subscriber identity on the SIM.</td></tr>
<tr><td>MVNO / MVNE</td><td>Mobile virtual network operator / enabler — wholesale partners.</td></tr>
<tr><td>Opportunity</td><td>A qualified sales opportunity for a product, configured, checked for feasibility and quoted.</td></tr>
<tr><td>Pattern (fulfilment)</td><td>A COM/SOM/TOM orchestration for orders of a kind of service and payment; out-of-the-box patterns exist for fixed and mobile, prepaid and postpaid.</td></tr>
<tr><td>PONR</td><td>Point of no return — the status after which a quote or order can no longer be revised or cancelled.</td></tr>
<tr><td>Position</td><td>A job in the org chart; owns records and receives approvals and hand-overs.</td></tr>
<tr><td>Presales</td><td>The team that checks feasibility for configured B2B opportunities (and fixed-line consumer orders when routed to them).</td></tr>
<tr><td>Pricelist</td><td>Prices or a percentage adjustment applied to an account's quotes (Standard, Enterprise, Strategic…).</td></tr>
<tr><td>Process</td><td>An ordered chain of intents forming a business journey.</td></tr>
<tr><td>Process roles</td><td>The positions that receive the hand-overs of the B2B Sales-to-Order process.</td></tr>
<tr><td>Product Master</td><td>The governed, SID-based record of every product with its lifecycle, readiness, decomposition and publications.</td></tr>
<tr><td>Prospect</td><td>A potential customer (party) not yet converted to an account.</td></tr>
<tr><td>Quote</td><td>A priced offer for an opportunity; approved, proposed, accepted, then turned into an order.</td></tr>
<tr><td>Readiness</td><td>What CRM, Billing and Provisioning each still need before a product may reach them.</td></tr>
<tr><td>Recurring problem (PRB-…)</td><td>The cause behind repeated incidents on the same equipment, with its workaround and fix.</td></tr>
<tr><td>Rehearsal</td><td>Running an action with everything rolled back — Preview impact.</td></tr>
<tr><td>Role</td><td>A set of pages and intents assigned to users.</td></tr>
<tr><td>Service account</td><td>The account under which installed assets live; it names the billing account that pays.</td></tr>
<tr><td>Service credit</td><td>A credit flagged for customers whose service was down longer than the configured threshold.</td></tr>
<tr><td>SID</td><td>TM Forum's Information Framework — the data model the Product Master follows.</td></tr>
<tr><td>SLA clock</td><td>A timer on a record (for example ticket resolution) that fires an action on breach.</td></tr>
<tr><td>Tenant / organization</td><td>One customer organization on the platform; its data is isolated from every other.</td></tr>
<tr><td>Vanity number</td><td>A memorable mobile number (gold, silver… tier) offered at feasibility, with a one-time charge.</td></tr>
<tr><td>Viewer (built-in role)</td><td>A read-only user.</td></tr>
<tr><td>Work order</td><td>Installation, connectivity test and acceptance jobs closed by the field teams.</td></tr>
</tbody></table>
