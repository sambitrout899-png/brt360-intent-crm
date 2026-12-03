"""Writes blr_fwa_stock_load.json - the 5G / 4G fixed-wireless stock for the Bangalore store, in the inventory load
(reconcile) format: home routers (FWA CPE) and data SIMs. Load it with POST /api/inventory/reconcile (dry run first, then
with "apply": true) after the radio network (the NMS scan of BLR). Replace the serials / IMEIs / ICCIDs / IMSIs with your
real stock - these are placeholders in the right formats."""

import json
from pathlib import Path

items = [{"type": "store", "identifier": "BLR-STORE", "name": "Bangalore store", "parent": "BLR",
          "attributes": {"address": "Peenya Industrial Area, Bangalore"}}]
for n in range(1, 31):  # 5G home routers - self-installed by consumers, set up by a technician for businesses
    items.append({"type": "fwa_cpe", "identifier": f"FWA5G-BLR-{n:04d}", "parent": "BLR-STORE", "vendor": "ZTE", "model": "MC888 Pro 5G",
                  "serial": f"ZTE5G24{n:06d}", "attributes": {"imei": f"8644530{n:08d}", "technology": "5G"}})
for n in range(1, 11):  # 4G home routers - for the 4G-only cell sites (HAL / Murugeshpalya, Banashankari, Sarjapur Road)
    items.append({"type": "fwa_cpe", "identifier": f"FWA4G-BLR-{n:04d}", "parent": "BLR-STORE", "vendor": "Huawei", "model": "B535 4G",
                  "serial": f"HW4G24{n:06d}", "attributes": {"imei": f"8613210{n:08d}", "technology": "4G"}})
for n in range(1, 51):  # data SIMs - the router's SIM (ICCID as the identifier, its IMSI)
    items.append({"type": "sim", "identifier": f"89914459{n:011d}", "parent": "BLR-STORE", "attributes": {"imsi": f"40445900{n:07d}"}})

out = Path(__file__).with_name("blr_fwa_stock_load.json")
out.write_text(json.dumps({"source": "warehouse-stock", "items": items}, indent=2) + "\n", encoding="utf-8", newline="\n")
print(f"{out.name}: {len(items)} items")
