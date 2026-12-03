---
title: Product Catalog and Product Master
badge: new
---
The **Catalog** (**Product & Governance → Catalog**) is now the **Product Master**: one governed record of every product, following the TM Forum Information Framework (SID), designed, reviewed and published as numbered releases to CRM, Billing and Provisioning — each layer getting only what is ready for it. Nothing is ever deleted; every version and every lifecycle move is kept.

![The Product Catalog (Product Master) with its figures and the product list.](figs/pm_products.jpg)

## The Product Catalog page
At the top: **＋ New product**, **Product Modeller** (administrators; detailed modelling, see Volume 2) and **📡 Publish catalog**. The figures:

| Figure | Meaning |
|---|---|
| Products | Products in the master, and how many are launched, in design or in review. |
| In review | Waiting for approval. |
| Data quality | Average data quality score of the live products. |
| Out of sync | Products changed since they were last published. |
| Catalog release | The current release (`v1`, `PUB-0001`…) or *never published*. |
| Services | The service catalog: customer facing services (CFS), resource facing services (RFS) and resources. |

Below them: how many products are ready for **CRM**, **Billing** and **Provisioning**. Then the tabs **Products**, **Lifecycle board**, **Service catalog**, **Releases** and **🔄 Sync & cross-references**.

## Products
Search with **Find by name, code, line, category or tag…**, filter by SID type (**Every SID type**, Product Offering, Bundled Product Offering…) and by lifecycle (**Live, Concept, Design, In review, Approved, Launched, Retired, All**). Each row shows the data quality score, name, lifecycle, SID type, code, product line and description, monthly price and segment, the customer facing services it decomposes into, and three dots for its readiness for **CRM**, **Billing** and **Provisioning** (green = ready).

Click a product to open its drawer.

![A product's drawer: lifecycle stepper, readiness per layer and the master data.](figs/pm_drawer.jpg)

| Drawer tab | Contents |
|---|---|
| Overview | The lifecycle stepper (concept → design → review → approved → launched) and its action buttons; the data quality score; readiness for CRM, Billing and Provisioning with the version last sent to each; the **Master data** — SID type, product code, product line, family, category, brand, product manager, short description, description, marketing copy. |
| Commercial | The sales catalog view: price and segment, prices per pricelist, who may buy it, structure and catalog versions, product **Features** (selling points) and pictures; **✏️ Change price / segment**, **💰 Put on a pricelist**, **🧩 Design attributes (AI)**, **🏷️ Release the model**, **📦 Retire**. |
| Billing | Billing data — charge type, revenue type, billing frequency, proration, charge code, tax category, GL account, currency — and billing readiness. |
| Provisioning · SID | Provisioning data — service type, fulfilment pattern, activation system, lead time — and the decomposition: product → customer facing service → resource facing service → resource. |
| ✨ AI assistant | AI enrichment: proposals for each aspect with a reason, accepted one by one, and a data review. |
| Releases & history | Lifecycle history, publications, cross-references in connected systems and where each value came from. |

▸ To create a new product

1. Click **＋ New product**. Enter the name, product line (for example `broadband`), monthly price (for example `999`) and short description.
2. Save. The product starts as a **concept** in the Product Master (*Create or update a product master record*, INT-166). With a list price, the sales catalog gets its **draft** offering — on sale once the catalog is published to CRM.
3. Enrich it with AI, map its services and send it for review (below).

▸ To enrich a product with AI

1. Open the product and the **✨ AI assistant** tab.
2. Choose what to enrich — **Descriptions, Classification, Billing data, Provisioning data, Service decomposition, Data review** — and run it (*Enrich a product with AI*, INT-167).
3. Each proposal shows the current value, the proposed value and the reason; *fills a gap* marks an empty field. Tick the ones to keep and click **Save**. Only accepted values are written, each recording where it came from.

> [!NOTE] Without an AI model
> If no model answers (**Admin → AI**), the standard rules propose the values they can for that kind of product and say so (*these are the standard rules' values*).

▸ To map a product to its services

1. Open the product and **Provisioning · SID**.
2. Choose **Map to a customer facing service…**. Proposed links are marked *already mapped*, *new service*, *replaces* or *fills a gap*. Optionally set cardinality (at least / at most), a role and a condition (*Only when…*).
3. Save (*Map a product to its services*, INT-169). The decomposition shows product → CFS → RFS → resource.

## The catalog lifecycle
A product moves **concept → design → review → approved → launched → retired**. The **Lifecycle board** tab shows a column per stage with each product and its quality score.

![The Lifecycle board.](figs/pm_lifecycle.jpg)

▸ To move a product through its lifecycle

1. Open the product. The Overview shows the actions allowed now — for example **Submit for review**, **Approve**, **Send back** (with the reason), **Launch**, **Revise** (a launched product) or **Retire**.
2. Click the action, add a note if asked, and confirm. Each step runs *Move a product through its catalog lifecycle* (INT-170) and is kept in the history with who and why.
3. **Retire** asks for the replacement — the product its customers move to. Its record is kept as it was.

▸ To check a product's readiness

Open the product's Overview: CRM, Billing and Provisioning each show what still blocks them (for example *Short description*) and warnings. A blocker stops only that layer. The same is answered by typing {{say:Is Home Fiber 300 ready to publish?}} (*Check a product's catalog readiness*, INT-172).

## The service catalog
The **Service catalog** tab holds the specifications products decompose into, in three columns: **Customer facing services** (what the customer gets — Internet Access, Mobile Connectivity, IPTV), **Resource facing services** (how the network delivers it — GPON Access, 5G FWA Access, IMS Voice) and **Resources** (ONT, SIM, IP address, APN…). Each shows its code, technology and how many products use it.

![The service catalog loaded from the SID starter library.](figs/pm_services.jpg)

▸ To set up the service catalog

1. Click **Load the SID starter library** to add a reference set — fibre, 5G FWA, mobile, voice, TV, Wi-Fi and business VPN, each realised down to its resources — then shape it to your network.
2. To add a specification, click **+ Add** in its column: name, code, description, technology (for example *GPON, 5G NR, IMS*), realised by system (*OSS activation, IPAM*) and characteristics (for example *Speed: 100 Mbps|300 Mbps; Static IP: Yes|No*). Click **Define** (*Define a service or resource specification*, INT-168).
3. **Link** a specification to the layer below it (*Add…*).

## Publishing the catalog
A **publication** is one numbered catalog release. Each layer gets its own document: product offerings to **CRM** (the sales catalog goes live), charge offers to **Billing** and service catalog entries to **Provisioning**. Each layer gets only the products ready for it; the rest are listed with what they still need.

▸ To publish the catalog

1. Click **📡 Publish catalog**.
2. Choose the products (approved and launched products are offered) and the layers to publish to, and type release notes (for example *Festive season price plans*).
3. Review the preview: for each product and layer, whether it goes and why not.
4. Click **Publish** (*Publish the product catalog*, INT-171). The release appears under **Releases** with its number, version and status (*complete* or *partial*). **View document** shows what each layer received.

## Catalog sync and cross-references
The **🔄 Sync & cross-references** tab keeps downstream systems — billing, a provisioning / service catalog, a service orchestrator, a resource inventory — in step with the catalog: only what is new, changed or retired is sent, each record mapped to the system's fields and carrying its ids in the other systems.

![Sync & cross-references with a billing system connected.](figs/pm_sync.jpg)

Figures: **Connected systems**, **Cross-references** (records linked to their id over there), **Waiting to sync** (new, changed or retired) and **Failed**. Sub-tabs **Systems**, **Cross-references** and **Sync runs**.

| Template | Kind | Receives | Reached through |
|---|---|---|---|
| Billing - charge offers | billing | products | simulated |
| Provisioning - service catalog (TMF633) | provisioning | products, services | simulated |
| Service orchestrator | orchestration | services, resources (those products use) | simulated |
| Resource inventory (TMF634) | inventory | resources | simulated |
| BRT 360 Inventory | inventory | resources | built in: resources become Network Inventory item types |

*Simulated* is a stand-in that answers like the real system; every exchange is logged in **Admin → Integration Hub → Messages**. Pointing a system at the real one through an Integration Hub operation is an administrator's task (Volume 2).

▸ To connect a system

1. Click **🔌 Connect a system** and start from a template (or **✳️ From scratch**).
2. Choose what it receives, **When it syncs** (by hand, or with every catalog publication) and filters (product lines, SID types, technologies, *only services / resources products use*).
3. Review the **Field mapping** (each rule fills one of the system's fields from ours, with transforms and value maps) and use **▶ Try the mapping** to see our document next to what the system would get — nothing is sent or saved.
4. Save (*Connect a catalog sync system*, INT-173).

▸ To sync and reconcile

1. On the system's card, click **Sync** (or **Sync every system** at the top). Only records that are new (*create*), changed since they were last sent (*update*) or retired go; a product goes once it is ready for the layer the system is fed from. One record failing never stops the rest; it is retried by the next run. (*Sync the catalog with a system*, INT-174.)
2. Click **Reconcile** to compare what the system holds with the catalog — *in step*, *changed here*, *only there*, *missing there*, *never sent* — and cross-reference records that match by code or name, so nothing is created twice (*Reconcile and cross-reference the catalog*, INT-175).
3. To link one record by hand, use **Cross-reference a record by hand** on the **Cross-references** tab: our product, service or resource, its id and code there. **Unlink** removes it.
4. **Sync runs** lists every run with its counts (created, updated, retired, failed, blocked, unchanged) and details.

## Sales catalog actions
The **Commercial** tab keeps the classic sales catalog actions:

▸ To change a product's price or segment

1. Open the product, **Commercial**, and click **✏️ Change price / segment** (*Change a product*, INT-02).
2. Enter the new monthly price, segment or channel. Click **Run**. A new catalog version is created; the old one is kept.

▸ To put a product on a pricelist

Click **💰 Put on a pricelist** (*Add a product to a pricelist*, INT-43), choose the pricelist and the price or percentage, and click **Run**.

▸ To retire a product from sale

Use the lifecycle action **Retire** on the Overview (INT-170) — or **📦 Retire** on Commercial (*Retire a product*, INT-03) — and choose the replacement product for existing customers. If no migration path exists, the request is routed to human review.
