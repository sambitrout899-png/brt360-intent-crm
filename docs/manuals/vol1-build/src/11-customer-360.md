---
title: Customer 360
badge: upd
---
**Customer 360** (**Customers & Sales → Customer 360**) shows every account and prospect with their services, orders, billing and service requests in one place.

![Customer 360: the account list on the left and the account workspace for a consumer account.](figs/c360_overview.jpg)

## The account list

| Control | Use |
|---|---|
| Search accounts | Type part of a name, number or BRT_ID. |
| All / Accounts / Prospects / Attention | Filter by type; **Attention** shows customers with open risks or pending actions. |
| All segments / B2B / B2C | Filter by segment. |
| List entries | Name, segment, Account or Prospect, number of services and monthly revenue. A small number badge counts open items. |

**Add prospect** (top right) starts *Add a prospect* (INT-15). **Configure page** (administrators) opens the Configure 360 studio, which sets what this page shows (see Volume 2); the label v0, v1… is the published version. The CSR Desk and Service Management open Customer 360 directly on a customer (**Open 360**).

## The account workspace
Selecting an account opens its workspace:

- **Header** — name, Account or Prospect, segment (B2B/B2C), account number, BRT_ID, *Customer since*, owner, price list and billing account link; contact email and phone; an **Account health** score out of 100.
- **Action buttons** — for example **Run a credit check**, **Verify their identity**, **Change an installed asset**, and **More actions ▾** (**Edit account**, **Assign account** and every other intent that fits this customer).
- **Tabs** — Overview, Services & network, Orders, Sales, Billing, Requests, Profile, Hierarchy, Activity. A number on a tab counts its open items.

| Tab | Contents |
|---|---|
| Overview | Account figures (monthly recurring revenue, pipeline value, open tickets, account balance), **Needs attention** (for example *Identity not verified* with **Verify**), a preview of **Services** (**Manage →**) and **Orders** (**View all →**), service requests and recent activity. |
| Services & network | **Network** — the customer's network services, services at risk and the network elements they use (from Network Inventory), with **Open a proactive ticket** for a service at risk. **Service accounts & installed assets** — Customer → Service account → Installed asset; search, filter by service account and status (Active, Suspended, Decommissioned). Select an asset to see its read-only installed configuration, technical configuration, product options, number portability, prices, asset version, linked orders and its network path, and to change it. |
| Orders | Every order across service accounts with search. |
| Sales | The customer's leads, opportunities and quotes. |
| Billing | Billed revenue, invoices by status, the billing account, bill profiles, bills and linked payments, and billing actions. |
| Requests | Service requests (tickets) with details and diagnosis; **+ New request**. |
| Profile | Customer details (**Edit details**), identity verification history, **Customer portal sign-ins** (business customers) and the customer journey. |
| Hierarchy | The account hierarchy with billing accounts, billing profiles and the services installed at each account (below). |
| Activity | Everything that happened on the account. |

## The account hierarchy and billing profiles
A business customer can be organized as a hierarchy of accounts, each with a class:

| Account class | What it is |
|---|---|
| Customer | The top account — or a subsidiary under another customer. |
| Billing aggregator | Groups billing accounts (for example a head office paying for its regions). |
| Billing account | Is billed: holds the billing account ledger and its **billing profiles** (how and where bills are produced). |
| Service aggregator | Groups service accounts. |
| Service account | Where services are installed. Each service names the billing account that pays for it and the billing profile it is billed on. |

A customer with no child accounts is *flat*: it is its own billing and service account — every B2C customer, and every customer before the hierarchy is used.

![The Hierarchy tab of a customer with no child accounts yet.](figs/c360_hierarchy.jpg)

▸ To build an account hierarchy

1. Open the customer and the **Hierarchy** tab.
2. Click **+ Child account**. *Set up the account hierarchy* (INT-72) opens with the parent filled in; choose the account class (*service* is preselected — change it to billing, billing aggregator, service aggregator or customer as needed), give the account's name and click **Run**. Repeat for each account.
3. On a billing account, add **Billing profiles** with *Set up a billing profile* (INT-74). Until one exists, services billed there use the default profile made on the first bill.
4. Use **Expand all** / **Collapse** to read the tree. Each billing account shows its balance and flags (*primary*, *in collections*, *blocked*); each service account lists **Services installed here** and who pays for them.

When an order is placed for a customer with a hierarchy, the order names the service account, the billing account and the billing profile; the installed services are billed on that profile.

## Common procedures
▸ To find a customer

1. Open **Customer 360**.
2. Type part of the name, account number or BRT_ID in **Search accounts**.
3. Optionally narrow with **Accounts / Prospects** and the segment list.
4. Click the customer.

▸ To add a prospect from Customer 360

1. Click **Add prospect**. The *Add a prospect* (INT-15) form opens.
2. Enter **Company or person name** (required). Open **Optional details** to give segment (B2B/B2C), email, phone and the fields of your organization's prospect page.
3. Click **Run**. The new prospect appears in the list and opens. For a consumer who is ordering now, use *Place a B2C order* (INT-104) next — see Part 3, B2C New Connect.

▸ To change an installed service (asset)

1. Open the customer and the **Services & network** tab (or click **Change an installed asset**).
2. Select the asset in the list.
3. Under **Change this asset**, choose the operation (modify, suspend, resume, disconnect, terminate, relocation, customer transfer, number portability) and click **Create change order →** — or **Quote this change** to price it first (INT-114). For a business customer, a change with a commercial impact goes through a change quote.
4. Fill the change form (new configuration, due date, destination site for a relocation, receiving account for a transfer, number and donor operator for portability) and click **Run**.
5. A change order is created and recorded as an *upgrade* or *downgrade* when the monthly price changes. The asset is unchanged until the change order is fulfilled. Use Revise or Cancel on an open change if needed; **Full history** shows every revision.

> [!CAUTION] One open change per asset
> Only one submitted change may be open on an asset; the page says *An asset-based order is in progress on this service*. A change with a later due date is queued behind it and fulfilled after it. Nothing can be queued after a disconnect, a product change or a relocation.

▸ To give a business contact a portal sign-in

1. Open the business customer and the **Profile** tab.
2. Under **Customer portal sign-ins**, click **+ Portal sign-in**, enter the **Contact name** and **Contact email**, and click **Issue**.
3. The one-time password is shown **only now** — hand it over offline. At first sign-in the contact replaces it with their own password.
4. Use **Reset** to issue a new one-time password, or **Disable** to stop the sign-in. Consumers register themselves on the portal (see *The Customer Portal*).

▸ To log a service request for the customer

1. Open the customer. Click **+ New request** on **Requests** (or log it from the Overview).
2. Complete *Log a complaint* (INT-10): describe the problem; the category and priority are worked out for you.
3. Click **Run**. The ticket appears under **Requests** and on the Tickets tab of Service Management.

▸ To verify the customer's identity

1. Open the customer and click **Verify their identity** (or **Verify** under *Needs attention*).
2. Choose the verification provider and enter the ID details (*Verify customer identity*, INT-13).
3. Click **Run**. The result is kept in the identity verification history (**Profile** tab).
