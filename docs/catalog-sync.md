# Catalog sync - keeping billing, provisioning, orchestration and inventory in step

Catalog → **🔄 Sync & cross-references**. Code: `backend/app/crm_core/catalog_sync.py`; intents INT-173 (connect),
INT-174 (sync), INT-175 (reconcile / cross-reference).

## Connect a system (INT-173)

Start from a template or from scratch:

| Template | Kind | Receives | Reached through |
|---|---|---|---|
| Billing - charge offers | billing | products | simulated |
| Provisioning - service catalog (TMF633) | provisioning | products, services | simulated |
| Service orchestrator | orchestration | services, resources (only those products use) | simulated |
| Resource inventory (TMF634) | inventory | resources | simulated |
| BRT 360 Inventory | inventory | resources | built in: resources become Inventory item types |

- **Reached through**:
  - *simulated*: a stand-in that answers like the real system. Every exchange is logged in Admin → Integration Hub → Messages.
  - *Integration Hub operation*: the real system. You set up the operation's URL, auth, retries and sync / queued mode in the Hub.
  - *BRT 360 Inventory*: built in, no setup needed.
- **When it syncs**: by hand, or *with every catalog publication*. With every publication, the system gets the products that publication released to the layer it is fed from (billing → Billing; the others → Provisioning), plus the services and resources those products decompose into.
- **Filters**: product lines, SID types, technologies, and "only services / resources products use".

## Mapping

Mapping rules are kept per record kind (product / service / resource). Each rule fills one of the system's fields:

```json
{"product": [
  {"target": "taxCode",  "source": "taxCategory", "map": {"telecom_services_standard": "GST18"}},
  {"target": "Offer.Code", "source": "productCode"},
  {"target": "sourceSystem", "value": "BRT360"},
  {"target": "Vendor", "source": "vendorCode", "default": "V-001", "required": true}
]}
```

- The source can be a path into our document, for example `customerFacingServices.0.code`. A target with dots, such as `Offer.Code`, is a nested field.
- Transforms: trim, upper, lower, title, digits, number, integer, boolean, date, string, join.
- When a rule renames a field, the old name is not sent. With **Send unmapped fields** on, every field no rule names goes as it is. With it off, only the mapped fields go.
- If a required field is missing, that record is held back and the rest still go.
- **Try the mapping** runs an unsaved mapping against real records and shows our document next to what the system would get.

## Cross-references

A cross-reference records that one of our products, services or resources is a particular record in another system. It holds:
- the record's id and code in that system
- a checksum of what was last sent
- a status: *linked*; *sent* (queued and waiting for the system's id); *manual*; *failed*; or *retired*

Every document sent carries `externalIds`: the record's ids in the other connected systems, down through its whole decomposition. For example, a billing system gets the product's id in the service catalog, and a service catalog entry gets each service's id in the orchestrator.

## Sync (INT-174)

A sync sends only records that are new (*create*), changed since they were last sent (*update*) or retired (*retire*):
- A product goes only once it is ready for the layer the system is fed from.
- Hub delivery sends one call per record: `{action, entityType, externalId, code, name, syncId, document}`. The id in the reply (*Id in its answer*) becomes the cross-reference. A queued (async) call leaves the record as *sent* until the next reconciliation.
- If one record fails, the others still go. The failed record stays *failed* with its error and is retried by the next run.
- A run sends at most 200 records. The rest go with the next run.

## Reconcile (INT-175)

A reconciliation compares what the system holds with the catalog. Each record comes out as one of:
- *in step*
- *changed here*
- *only there*
- *missing there*
- *never sent*

Records that match by code or name are cross-referenced (*cross-referenced now*), so the next sync updates them rather than creating a second copy. Run a reconciliation **before the first sync** to a system that already has data.

Where the list of held records comes from:
- **Hub systems**: the *pull operation*, using the items / id / code paths you configure.
- **BRT 360 Inventory**: its item types.
- **Simulated systems**: whatever they were sent.

You can also link or unlink a single record by hand. An external id can belong to only one record.
