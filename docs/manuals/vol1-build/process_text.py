# Hand-written parts of each Part 3 process chapter. Steps, state changes, fields and examples are generated from
# the live intent catalog; this file holds the purpose, who is involved, prerequisites and the rules to know.
P = {
"b2b_sto": dict(
 intro="The complete business-to-business journey from a new prospect to a live, billed service: lead, qualification, product configuration, presales feasibility, quote and discount approval, proposal, the customer's purchase order, Sales Ops' match, order approval and the three field work orders (installation, connectivity test, acceptance).",
 who="Account Manager (steps 1-4, 7, 9-12), Presales (5-6), approvers (8), Sales Ops Head (13), CPMO / order control (14), Installation team - BSD (15-17). Hand-overs follow **Admin → Process Roles**.",
 before="The B2B products are on sale in the Catalog; the customer's pricelist exists; feasibility check types are configured (otherwise only address validation runs); approval rules for discounts are set.",
 rules=[
  "Each hand-over (to Presales, to Sales Ops, to CPMO, to the installation team) assigns the record to the position set in **Admin → Process Roles**; the record then appears in that position's **My Work**.",
  "A lead now starts with **Generate a lead** (INT-46): the products the prospect is interested in are chosen on the lead and are carried to the opportunity and its quote - they are shown, not picked again.",
  "A quote whose discount falls in an approval band (for example 10-20% → Regional Sign-off) waits for that position before it is approved.",
  "Once a quote is approved it is past its point of no return: use **New quote revision** (INT-30) rather than Revise a quote.",
  "**Generate the proposal** (INT-109) builds the proposal document from the approved quote before it is sent with **Send a proposal** (INT-22).",
  "**Match all** (INT-40) creates the order and its agreement PDF only when the PO matches the quote in full; otherwise it reports the differences.",
  "When the acceptance letter closes the last work order (INT-28), billing starts, an installed asset is created for each line and the prospect becomes an account.",
 ]),
"b2c": dict(
 intro="The standard consumer journey, now run as a guided order journey that follows eTOM Order Handling stage by stage: the order is raised, configured, checked for feasibility, its resources reserved, paid in advance where the product is prepaid, activated through the fulfilment pattern for its kind of service, the SIM shipped when it was sold remotely, and installed and tested for a fixed line. There is no lead, opportunity, quote or presales step for a consumer.",
 who="Contact-centre, retail or online agent (steps 1-6, 10, 16-17); the discount approver (7); Presales only for fixed-line orders the Functional Map sends to them (INT-159); logistics (13); the installation team (14-15).",
 before="B2C products on sale; the **Order journey** switch on B2C New Connect in **Admin → Functional Map** (on by default - off returns to the one-step order); fulfilment patterns for fixed and mobile, prepaid and postpaid (**Admin → Fulfillment** - out-of-the-box patterns are provided); for mobile, number pools and SIM stock in Network Inventory; identity providers if identity checks are used.",
 rules=[
  "**Place a B2C order** (INT-104) only raises the order and its lines - nothing is checked or submitted yet. Each later stage is its own step, shown on the order as the journey's progress.",
  "**Configure the consumer order** (INT-160) sets the attributes, the discount, the SIM type (mobile) or prepaid / postpaid (fixed line). A discount covered by the approval setup waits for **Approve or reject** (INT-36).",
  "**Check order feasibility** (INT-161) checks the site and the network serving it for a fixed line, and for mobile the eligibility, the free numbers (vanity - platinum, gold, silver, with a one-time charge - and standard) and SIM stock. A fixed-line order may be routed to Presales (INT-159).",
  "**Reserve resources** (INT-162) takes the number (MSISDN) and the SIM (ICCID / IMSI) from Inventory for mobile, or the port, ONT and IP at the site for a fixed line. A vanity number adds its one-time charge.",
  "A prepaid order is paid before activation - **Take the advance payment** (INT-163) collects the first period and one-time charges. A postpaid order has its credit authorised when that stage is reached.",
  "**Activate the consumer order** (INT-164) submits the order to the fulfilment pattern for its kind of service and payment. **Ship the SIM** (INT-165) applies only to a physical SIM sold on a remote channel; in a store the SIM is handed over.",
  "Lead, opportunity, quote and presales intents are refused for B2C customers, with a pointer to INT-104. Orders may arrive on any channel; **Log an order interaction** (INT-105) adds a touch on another channel to the same order's timeline.",
 ]),
"b2c_fixed_prepaid": dict(
 intro="The eTOM journey for a consumer fixed line (broadband, voice, TV) paid in advance: the same guided order journey as B2C New Connect, narrowed to the steps a prepaid fixed-line order goes through - including the advance payment before activation, and installation and test at the customer's premises.",
 who="Contact-centre or retail agent; discount approver; Presales when the Functional Map routes fixed-line orders to them; installation team.",
 before="A prepaid fixed-line B2C product on sale; the fixed prepaid fulfilment pattern (**Admin → Fulfillment**); network resources at the site recorded in Network Inventory (or the integrated inventory answering).",
 rules=[
  "Feasibility is checked at the installation address: the site, the network serving it and free capacity.",
  "The advance payment (INT-163) must be taken before **Activate the consumer order** (INT-164) is allowed.",
  "Activation runs the fixed prepaid fulfilment pattern: installation (INT-26) and connectivity test (INT-27) complete the order; the installed asset is created and billing starts.",
 ]),
"b2c_fixed_postpaid": dict(
 intro="The eTOM journey for a consumer fixed line billed in arrears: as the prepaid journey, but with no advance payment - the credit is authorised when that stage is reached - and the first bill follows activation.",
 who="Contact-centre or retail agent; discount approver; Presales when routed; installation team.",
 before="A postpaid fixed-line B2C product on sale; the fixed postpaid fulfilment pattern; network resources at the site.",
 rules=[
  "There is no advance-payment step; the order's credit authorisation is decided at the payment stage of the journey.",
  "Installation (INT-26) and connectivity test (INT-27) complete the order; billing starts from activation.",
 ]),
"b2c_mobile_prepaid": dict(
 intro="The eTOM journey for a consumer prepaid mobile line: configure the plan and SIM type, check number feasibility and choose the number, reserve the number and SIM, take the first recharge in advance, activate on the network and ship the SIM when it was sold remotely.",
 who="Retail, contact-centre or online agent; discount approver; logistics for remote sales.",
 before="Prepaid mobile plans in the catalog (**Mobile Subscribers → Plans & packs**); number pools and SIM stock (or eSIM) in Network Inventory; the mobile prepaid fulfilment pattern.",
 rules=[
  "**Check order feasibility** (INT-161) lists the free numbers to choose from; a vanity number carries a one-time charge that is added when it is reserved (INT-162).",
  "The advance payment (INT-163) covers the first period and one-time charges and must be taken before activation.",
  "Activation (INT-164) takes the reserved number and SIM and activates them on the network. A physical SIM sold on a remote channel is shipped with **Ship the SIM** (INT-165); eSIMs and in-store sales skip this step.",
 ]),
"b2c_mobile_postpaid": dict(
 intro="The eTOM journey for a consumer postpaid mobile line: as the prepaid mobile journey, but without the advance payment - the credit is authorised at the payment stage and usage is billed each cycle.",
 who="Retail, contact-centre or online agent; discount approver; logistics for remote sales.",
 before="Postpaid mobile plans in the catalog; number pools and SIM stock; the mobile postpaid fulfilment pattern; deposit and credit-limit rules if used.",
 rules=[
  "There is no advance payment; a deposit or credit limit may apply to the line (see Postpaid Mobile).",
  "Activation (INT-164) takes the reserved number and SIM; a physical SIM sold remotely is shipped (INT-165).",
 ]),
"l2q": dict(
 intro="The classic lead-to-quote cycle for existing accounts: qualify a lead, add products, configure with AI, price and revise quotes, override a price with a reason, approve, cancel and apply pricelists.",
 who="Account Manager; approvers for discounted or overridden quotes.",
 before="Products on sale and pricelists set up.",
 rules=[
  "**Qualify a lead** (INT-04) registers a company as a qualified lead and opens an opportunity in one step.",
  "Revising a quote before approval changes it in place (INT-19); after approval use **New quote revision** (INT-30), which supersedes the approved quote.",
  "**Override the quote price** (INT-116) records a negotiated price with its reason; the quote then shows *Negotiated from …* and may need approval.",
 ]),
"order_capture": dict(
 intro="Building, checking and submitting a sales order line by line: line items, discounts and promotions, availability, shipping, tax, payment, credit check, verification, submission, holds, cancellation, revisions, follow-on orders, delivery and returns.",
 who="Order entry / sales operations; approvers for discounts above the threshold.",
 before="**Admin → Order Management** configured (tax, shipping methods, promotions, credit limits) - **Load starter setup** adds a working default.",
 rules=[
  "Order Management discounts above the configured threshold wait for approval before submission (**Admin → Approvals**, Order discount approval).",
  "A submitted order can be changed only by **Revise a submitted order** (a supplemental order); a fulfilled order by a follow-on order.",
 ]),
"fulfilment": dict(
 intro="Moving an approved order through fulfilment: approval, the fulfilment pattern, installation, connectivity test and acceptance work orders, multi-site provisioning, provider allocation, fallout handling and activation that creates installed assets and starts billing.",
 who="Order control (CPMO), installation team (BSD), field engineers, fulfilment operations.",
 before="Field engineers set up; fulfilment patterns in **Admin → Fulfillment** - out-of-the-box patterns now exist for each kind of service (fixed, mobile) and payment type (prepaid, postpaid).",
 rules=[
  "With an active fulfilment pattern, an approved order is decomposed into billing registration (COM), technical actions to inventory (SOM) and field work orders (TOM). The pattern is chosen by the order's service and payment type.",
  "A failure in fulfilment is logged as fallout (**Service Management → Tickets**, Order fallout) and resolved with **Resolve a fulfillment fallout** (INT-118); the order then carries on.",
  "Installed services are billed on the billing profile the order names; in an account hierarchy the service account's billing account pays.",
 ]),
"inlife": dict(
 intro="Changing live services: upgrade / downgrade, configuration changes, suspension, cancellation, termination and resumption - through asset-based change orders.",
 who="Account managers, contact-centre agents (also from the CSR Desk and the customer portal).",
 before="The customer has installed assets (live services).",
 rules=[
  "Every change creates a distinct change order on the asset; the asset is unchanged until the change order is fulfilled. Only one open change per asset; a later-dated change is queued behind it.",
  "Each change records whether it is an **upgrade** or a **downgrade** (the monthly price goes up or down), which drives approvals, early-exit charges and reporting.",
  "For a business customer, a change with a commercial impact goes through the quote process (a change quote) before the change order is created.",
 ]),
"bulk": dict(
 intro="Placing and following many orders at once from a file, each row running the single-order process to fulfilment, assets and billing (see the chapter Bulk Orders).",
 who="Sales operations, back office.",
 before="The products, quotes or assets referenced in the file exist.",
 rules=["Every row runs as the person who submitted the request, with their position and data scope.",
        "A row that fails stops only itself; the others carry on, and failed rows can be retried."]),
"custom_records": dict(
 intro="Working with the organization's own record types (Site Survey, Contract …): create, update, move, assign, link, find and delete - and, for administrators, design new types.",
 who="Anyone allowed by the record type's settings; administrators design types.",
 before="At least one record type exists (**Admin → Record Types**).",
 rules=["These intents appear only once a custom record type exists.",
        "Custom fields can carry business rules - text length, character type, number range - checked whenever the record is saved."]),
"assurance": dict(
 intro="Service Management - customer tickets and network outages handled together. A network alarm (or a report from the field) becomes an incident by itself; the customers it affects are found from inventory and service addresses; a network ticket and one ticket per affected customer are raised for the CSR team; and every affected customer is told on the channel that suits them, from the first notice to the all-clear. Planned maintenance is announced ahead. Individual complaints are diagnosed, dispatched and resolved as before.",
 who="Network operations (NOC) for alarms, incidents and maintenance; the CSR team for customer tickets; field service for dispatch; contact centre for complaints and surveys.",
 before="Network Inventory populated (equipment, and where possible the services on it) or customers' service addresses recorded; **Service Management → Settings** reviewed (alarm policy, CSR and NOC teams, message stages and channels); message providers configured on the server for real sending (otherwise messages are recorded as *simulated*).",
 rules=[
  "The same alarm again only counts up; a *clear* closes it; an alarm on equipment inside a running maintenance window is suppressed.",
  "An alarm joins the open incident it belongs to - on equipment that incident already took down, or upstream of it (then the incident's root moves up) - otherwise a critical or major alarm raises a new incident (INC-…). A burst of minor alarms in one place (a storm) raises a degraded-service incident.",
  "Each new incident is triaged (cause, severity, a customer-friendly summary, an ETA from how long similar incidents took) by the AI model, or by the rules when no model answers.",
  "One network (parent) ticket goes to the network operations team and one child ticket per affected customer to the CSR team, up to the ticket cap; a customer's own open ticket is linked instead of a second one.",
  "Customers are told at each stage enabled in Settings (advance, reminder, started, update, resolved, cancelled, extended), at most the configured number of messages per incident, never closer than the minimum gap, and in quiet hours only what is urgent (a business customer's outage when that option is on).",
  "Resolving the incident resolves its customer tickets (when that option is on) and flags a service credit for customers down longer than the credit threshold.",
  "Repeated incidents on the same equipment within the configured days open a recurring problem (PRB-…) by themselves.",
  "Ticket priority and SLA tier drive the ticket-resolution SLA clock; breaches escalate according to **Admin → SLA Policies**.",
 ]),
"accounts": dict(
 intro="Setting up and maintaining a customer's accounts: the account hierarchy (customer, billing aggregator, billing, service aggregator, service accounts), contacts, profiles, addresses, friends & family lists, billing profiles, related sites and partners, and agreements.",
 who="Account managers, back office.",
 before="The customer exists.",
 rules=[
  "A customer with no child accounts is *flat*: it is its own billing and service account, as every B2C customer is.",
  "In a hierarchy, each service account names the billing account that pays for its services and the billing profile they are billed on; orders and installed services carry that billing profile.",
  "Admins can correct master data in place; every correction is kept with who made it and the old value.",
 ]),
"billing": dict(
 intro="Bill to cash: bill runs, bill explanations, payments, adjustments, payment arrangements, disputes, duplicate bills, collections and credit alerts.",
 who="Billing and collections staff; supervisors for credits and arrangements above the limits.",
 before="Billing profiles exist; **Admin → Communications** policy set (due days, grace, late fees, credit and arrangement limits).",
 rules=["Agents may credit up to the configured amount and percentage; larger credits and write-offs wait for a supervisor.",
        "Overdue bills enter collections after the grace days and follow the collections ladder (for example reminder, late fee, suspension)."]),
"fraud": dict(
 intro="Detecting and working fraud on usage: fraud checks over call records, alerts with the evidence (international and premium-rate calls, usage spikes), actions on the line and the thresholds that raise alerts.",
 who="Fraud analysts.", before="Default fraud thresholds set (**Admin → Communications**).",
 rules=["Alerts are raised when usage crosses the thresholds set with **Change fraud thresholds** (INT-76); each alert shows the call records behind it."]),
"prepaid": dict(
 intro="Running prepaid mobile lines after activation: recharges, packs, balance and usage, usage charging, emergency credit, balance transfer, plan changes, roaming and line status.",
 who="Retail agents, contact centre, the customer on the portal.",
 before="Mobile plans and packs in the catalog; SIM stock or eSIM; number ranges.",
 rules=["Recharging first recovers any emergency credit, then extends validity.",
        "Prepaid packs are paid from the wallet; postpaid packs go on the bill."]),
"postpaid": dict(
 intro="Running postpaid mobile lines: deposits, spend limits, packs, shared plans, usage charging, plan changes, prepaid/postpaid switches, roaming and line status.",
 who="Retail agents, business sales, contact centre.", before="Postpaid plans in the catalog.",
 rules=["Postpaid packs and usage go on the line's next bill; a spend limit (bill-shock control) bars outgoing usage at the limit until the next cycle."]),
"sim_lifecycle": dict(
 intro="Caring for SIMs and numbers: identity check, SIM swap, number change, barring, asset changes and line status.",
 who="Contact centre, retail.", before="Live mobile lines.",
 rules=["A SIM swap or number change for a caller requires a verified identity (on the CSR Desk these actions are locked until the caller is verified)."]),
"wholesale": dict(
 intro="Wholesale partners - MVNO, MVNE, resellers and dealers: onboarding, voucher batches, lines on the partner's account, recharges and settlements.",
 who="Wholesale managers.", before="Partner agreements.",
 rules=["Voucher PINs can be downloaded once; after that only blocking and unblocking is possible."]),
"product": dict(
 intro="Product lifecycle from the sales catalog: launch, change and retire products; design attributes; pricelists; releases of product models.",
 who="Product managers (often administrators).", before="-",
 rules=["Detailed modelling (attributes, child products, rules, price formulas) is in Volume 2, Product Modeller.",
        "A product can also start in the Product Master (see Product Master (SID)); its draft offering goes on sale once the catalog is published to CRM."]),
"product_master": dict(
 intro="The governed record of every product, following the TM Forum SID: define the service catalog (customer facing services, resource facing services, resources), create and enrich the product master record, map the product down to the services and resources that realise it, check its readiness for each layer, move it through its catalog lifecycle, publish a numbered catalog release - product offerings to CRM, charge offers to Billing, the service catalog to Provisioning - and keep connected downstream systems in step.",
 who="Product data stewards and product managers; approvers for the review step; integration owners for sync systems.",
 before="Products in the sales catalog (each automatically has a master record) or new ones created here; optionally the SID starter library (**Catalog → Service catalog → Load the SID starter library**); an AI model in **Admin → AI** for AI enrichment (otherwise the standard rules propose what they can).",
 rules=[
  "The catalog lifecycle is concept → design → review → approved → launched → retired. Each move (INT-170) is kept with who made it and why; a launched product can be revised and republished.",
  "Readiness is checked per layer: what CRM, Billing and Provisioning each need. A blocker stops only that layer - a product can go to CRM while it still lacks provisioning data.",
  "A publication (INT-171) is one numbered release. Each layer receives only the products ready for it; the rest are listed with what they still need.",
  "AI enrichment proposes values with a reason for each; only accepted proposals are written, and every value records where it came from.",
  "Sync (INT-174) sends only what is new, changed since it was last sent, or retired; one record failing never stops the rest. Reconcile (INT-175) cross-references records that match by code or name so nothing is created twice.",
 ]),
"workspace": dict(
 intro="General record and workspace actions available on any record: update a record, move it, assign it, configure Customer 360, sync inventory check types, customize a page and decide approvals.",
 who="Everyone (per role); administrators for workspace setup.", before="-",
 rules=["A move that belongs to a business action (for example Send to Presales) opens that action instead of a plain stage move."]),
}
