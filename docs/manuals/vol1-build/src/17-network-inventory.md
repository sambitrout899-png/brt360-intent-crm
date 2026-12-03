---
title: Network Inventory
---
**Network Inventory** (**Operations → Network Inventory**) records locations, equipment, logical resources (numbers, SIMs, IP subnets, ports) and customer services — what Fulfilment allocates from, what a consumer order reserves, and what an outage takes down in Service Management. If nothing is recorded yet, Fulfilment uses the answers of the integrated inventory system; **Load a sample fibre network** creates demonstration data.

![Network Inventory overview with the data health checks.](figs/inventory.jpg)

## Tabs

| Tab | Contents |
|---|---|
| Overview | Data health (complete, current, placed, unique), counts of locations, equipment, logical resources in use and services; data health checks (required attributes filled, verified in the last 90 days, equipment placed, serial numbers unique, reservations within time, pools below threshold, services on equipment that is up); capacity, pools and locations. |
| Explore | Search (identifier, name, serial, BRT_ID), filter by type, lifecycle and place; **+ Item**, **+ Receive**. Selecting an item shows its attributes (with where each value came from), what it holds, relationships and **💥 Impact** (what it would take down). |
| Pools | Number ranges (including vanity tiers), formatted sequences and IP subnets, per location or shared by every location; **Create pool**. |
| Item types | The kinds of equipment, places and logical resources and their attributes; **+ New item type**, or describe one and **✨** AI drafts the type. Resources defined in the Product Master's service catalog can become item types through catalog sync. |
| Reconcile | Compare a full scan from the network with what is recorded; what is recorded but not reported is flagged — never deleted. Dry run first, then **Apply**. |

## Common procedures
▸ To see what an outage would affect

1. Open **Explore** and search the equipment.
2. Select it and click **💥 Impact**. The list shows every service and customer that depends on it — the same analysis Service Management runs when the equipment raises an alarm.

▸ To change an item's lifecycle for maintenance

1. Select the item in **Explore**.
2. Change its operational status; enter **Why** (needed for maintenance on what services use).
3. Save. Services on equipment that is not up are flagged in the data health checks. For maintenance customers should hear about, schedule it in Service Management instead.

▸ To ask about the network in plain English

Click **✨ Ask** and type, for example, {{say:free GPON ports at BLR-EX-01}} or {{say:which services run on BLR-EX-01-OLT-01?}}.
