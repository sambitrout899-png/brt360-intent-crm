---
title: Bulk Orders
---
**Bulk Orders** (**Operations → Bulk Orders**) places many orders at once. Each row runs the full single-order process — intent by intent, as you — through to fulfilment, installed services and billing. Rows that can't run are kept on the request as invalid; the others go ahead.

![Bulk Orders: requests and their progress.](figs/bulk.jpg)

## Processes

| Process | Each row runs | Required columns |
|---|---|---|
| B2C new connect | INT-41 Add a consumer → INT-104 Place a B2C order → INT-25 Approve the order → INT-117 Send to Fulfillment | `products` + `party_id` or `customer_name` |
| B2B quote to order | INT-24 Create the order → INT-25 → INT-117 | `quote_id` (approved and accepted) |
| Mobile lines | INT-41 / INT-15 (new customer) → INT-136 Activate mobile lines | `offering_name` + `party_id` or `customer_name` |
| Asset changes | INT-107 Change an asset → INT-117 or INT-108 | `asset_id`, `asset_operation` |

Optional columns include `email`, `phone`, `installation_address`, `order_channel`, `payment_method` (B2C); `segment`, `quantity`, `sim_type`, `msisdn`, `iccid`, `initial_recharge`, `deposit`, `credit_limit`, `wholesale_partner` (mobile); `offering_name`, `pricing_attributes`, `technical_attributes`, `port_number`, `donor_operator`, `target_site`, `due_date`, `waive_penalty` (asset changes).

## Uploading and following a bulk order
▸ To upload a bulk order

1. Click **📤 Upload a bulk order (CSV)**.
2. Choose the **Process**. The columns it uses are listed (required ones marked *).
3. If you need a template, click **⬇ Excel template** or **CSV template**, fill it and save.
4. Drop the file onto the drop area (or choose a file), or paste the rows instead. Excel (.xlsx — its first sheet) or CSV with a header row, up to 5 MB and 5,000 rows. CSV may be UTF-8 or Windows-1252, separated by comma, semicolon, tab or pipe.
5. Optional: a **Name** (defaults to the file name); values every row shares (`name=value; ...`), for example `order_channel=store; products=Home Fiber 100`.
6. Choose whether to **Approve each order along the way** (on by default) and **Send orders to Fulfillment**.
7. Click **Check**. The preview shows how many rows are ready, why others cannot run, required columns the file lacks and columns it does not use.
8. Click **Create and start** — or **Save as draft** and start it later with **Start**.

> [!NOTE] Column names
> Headers are matched ignoring case, spaces and punctuation, and common names are understood: Customer → `customer_name`, Product → `products`, Plan → `offering_name`, Address → `installation_address`, E-mail → `email`, Qty → `quantity`. Attribute columns take `name=value; ...`.

▸ To follow and finish a bulk request

1. Open the request. Figures show **Rows, Completed, In progress, Failed / invalid**.
2. Each row shows its **Stage** — *invalid, queued, ordering, discount approval, Presales check, order approval, ready for approval, ready for fulfilment, in fulfilment, fallout, completed, failed, cancelled* — with its orders, assets, steps and **Where / why**.
3. The scheduler moves rows along every minute (25 new rows per request per pass). Click **Process now** for an immediate pass.
4. Click **Retry failed** to queue rows that never made an order again; **Cancel queued** stops rows not yet started.
5. Download results: **CSV**, **Excel** or **📄 PDF report**.
