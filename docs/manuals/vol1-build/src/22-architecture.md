---
title: Architecture
badge: new
---
The **Architecture** page (**Product & Governance → Architecture**, administrators only) shows the **AS-IS technical architecture** of your BRT 360 installation, read from the running platform — never drawn by hand, so it cannot drift from what is really there. It is useful for architecture reviews, audits and conversations with IT about how BRT 360 fits into the landscape.

![The AS-IS architecture picture, version 2.](figs/architecture.jpg)

## Reading the picture
The header shows the version (for example **v2**), the release and since when this version applies, and counts: **tables**, **modules**, **services**, **containers**, **intents**, **flows** and **outside systems**. The picture is drawn in horizontal layers:

| Layer | What it shows |
|---|---|
| Channels | Who uses BRT 360: agents, sales, operations and administrators in the web app; the same app on a phone; consumers and business contacts on the customer portal; systems calling the inbound API. |
| Edge | The web container that serves the app and routes each API path to its service. |
| Services | The containers that run the API, each with the business modules it hosts. |
| Workers | The background jobs beside them — flows and timers, the scheduler, queued messages. |
| Data | The system of record (every table), the cache and the nightly backup. |
| Observability | Metrics, alerts, dashboards and the probes. |
| Outside systems | The systems your organization talks to through the Integration Hub — simulated ones are marked *simulated* — and the AI model server. |

Lines show what talks to what. **Business modules** lists the modules and the service each runs in.

## Versions
The architecture's fingerprint — what is there and what talks to what — is versioned. The first picture is AS-IS **v1**; every time the architecture changes (a module, a service, a table, an outside system) the next picture is v2, v3 … with what changed. Open **Versions** to see each version and its changes.

▸ To export the picture

Click **⬇ SVG**. The file opens in any browser and scales without loss, for slides and documents.
