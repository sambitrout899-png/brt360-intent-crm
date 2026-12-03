"""The AS-IS technical architecture, read from the running platform - never drawn by hand, so it can't drift:

  channels      who uses BRT 360 (the web app, the customer portal, systems calling the inbound API)
  edge          the web container (nginx) that serves the app and routes each /api path to its service
  services      the containers that run the API (app/services/*), each with the business modules it hosts
                (app/boundaries.py) and the background workers beside it
  data          PostgreSQL (every table), Redis (cache, rate limits), the nightly backup
  observability Prometheus, Alertmanager, Grafana, the probes
  outside       the systems the tenant talks to through the Integration Hub (its connections - simulated ones
                marked so) and the AI model server

Its fingerprint (what is there and what talks to what) is versioned: the first picture is AS-IS v1, and every time
the architecture changes - a module, a service, a table, an outside system - the next picture is v2, v3 ... with
what changed. CONTAINERS mirrors deploy/compose/docker-compose.yml (a test keeps them in step)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

# deploy/compose/docker-compose.yml - (name, layer, what it is, the service module it runs)
CONTAINERS: list[dict[str, str]] = [
    {"id": "web", "layer": "edge", "name": "web (nginx)", "what": "Serves the app, routes /api to the services, TLS"},
    {"id": "api", "layer": "services", "name": "api · core", "service": "core", "what": "Sign-in, CRM, Customer 360, orders, fulfilment, inventory, billing"},
    {"id": "bim", "layer": "services", "name": "bim", "service": "bim", "what": "Bulk data, Integration Hub, gateway"},
    {"id": "product", "layer": "services", "name": "product", "service": "product", "what": "Catalog, Product Modeller, pricing"},
    {"id": "metadata", "layer": "services", "name": "metadata", "service": "metadata", "what": "Pages, fields, record types, approvals"},
    {"id": "intent", "layer": "services", "name": "intent", "service": "intent", "what": "Intent engine, assistant, agent"},
    {"id": "flow", "layer": "services", "name": "flow", "service": "flow", "what": "Flow Studio, Process Builder, Functional Map"},
    {"id": "notification", "layer": "services", "name": "notification", "service": "notification", "what": "Notices, messages, email / SMS"},
    {"id": "ai-gateway", "layer": "services", "name": "ai-gateway", "service": "ai_gateway", "what": "One door to the AI models, redaction"},
    {"id": "training", "layer": "services", "name": "training", "service": "training", "what": "Learning management"},
    {"id": "materials", "layer": "services", "name": "materials", "service": "materials", "what": "Material Management: stock, warehouses, purchasing"},
    {"id": "worker", "layer": "workers", "name": "worker", "what": "Core background jobs"},
    {"id": "flow-worker", "layer": "workers", "name": "flow-worker", "what": "Flow waits, timers"},
    {"id": "notification-worker", "layer": "workers", "name": "notification-worker", "what": "Sends queued messages"},
    {"id": "training-worker", "layer": "workers", "name": "training-worker", "what": "Learning jobs"},
    {"id": "migrate", "layer": "workers", "name": "migrate", "what": "Database migrations on deploy"},
    {"id": "postgres", "layer": "data", "name": "PostgreSQL 16", "what": "System of record"},
    {"id": "redis", "layer": "data", "name": "Redis 7", "what": "Cache, rate limits, locks"},
    {"id": "backup", "layer": "data", "name": "backup", "what": "Nightly database dumps"},
    {"id": "prometheus", "layer": "observability", "name": "Prometheus", "what": "Metrics"},
    {"id": "alertmanager", "layer": "observability", "name": "Alertmanager", "what": "Alerts"},
    {"id": "grafana", "layer": "observability", "name": "Grafana", "what": "Dashboards"},
    {"id": "blackbox", "layer": "observability", "name": "Blackbox", "what": "Probes the public URLs"},
    {"id": "node-exporter", "layer": "observability", "name": "Node exporter", "what": "Host metrics"},
]
LAYERS = [("channels", "Channels"), ("edge", "Edge"), ("services", "Services"), ("workers", "Workers"), ("data", "Data"),
          ("observability", "Observability"), ("outside", "Outside systems")]
_WORKER_OF = {"worker": "api", "flow-worker": "flow", "notification-worker": "notification", "training-worker": "training", "migrate": "postgres"}


def _hosted() -> dict[str, list[str]]:
    """Each service: the business modules its routes belong to (app/boundaries.py)."""
    import importlib

    from app import boundaries

    out: dict[str, list[str]] = {}
    for svc in ("core", "bim", "product", "metadata", "intent", "flow", "notification", "training"):
        try:
            mod = importlib.import_module(f"app.services.{svc}")
            routers = mod.routers() if hasattr(mod, "routers") else []
        except Exception:  # noqa: BLE001 - a service that can't be read is shown without its modules
            routers = []
        names = set()
        for r in routers:
            for route in getattr(r, "routes", []):
                owner = getattr(getattr(route, "endpoint", None), "__module__", "")
                m = boundaries.module_of(owner) if owner else None
                if m and m not in ("chassis", "assembly"):
                    names.add(m)
        out[svc] = sorted(names)
    out["ai_gateway"] = ["ai"]
    return out


def picture(db: Session, tenant_id: int) -> dict[str, Any]:
    """The architecture as it is now: nodes by layer, the links between them, the module map and the numbers."""
    from app import boundaries
    from app.db import Base
    from app.models.integration_hub import HubClient, HubConnection

    hosted = _hosted()
    nodes: list[dict[str, Any]] = [
        {"id": "ch-web", "layer": "channels", "name": "Web app", "what": "Agents, sales, operations, admins (browser)"},
        {"id": "ch-mobile", "layer": "channels", "name": "Mobile web", "what": "The same app on a phone"},
        {"id": "ch-portal", "layer": "channels", "name": "Customer portal", "what": "Consumers register, businesses sign in"},
    ]
    clients = db.query(HubClient).filter(HubClient.tenant_id == tenant_id, HubClient.is_active.is_(True)).count()
    if clients:
        nodes.append({"id": "ch-api", "layer": "channels", "name": "Inbound API clients", "what": f"{clients} system(s) calling BRT 360 (REST / SOAP)"})
    for c in CONTAINERS:
        node = {**c}
        if c.get("service"):
            node["modules"] = hosted.get(c["service"], [])
        nodes.append(node)
    for conn in db.query(HubConnection).filter(HubConnection.tenant_id == tenant_id).order_by(HubConnection.code):
        simulated = conn.code.startswith("stub_")
        nodes.append({"id": f"ext-{conn.code}", "layer": "outside", "name": conn.name.replace(" - simulated", ""),
                      "what": conn.base_url.replace("https://", ""), "simulated": simulated, "active": bool(conn.is_active)})
    from app.crm_core import llm

    model = None
    try:
        model = llm.resolve(db, tenant_id)
    except Exception:  # noqa: BLE001
        model = None
    nodes.append({"id": "ext-llm", "layer": "outside", "name": "AI model server", "what": getattr(model, "label", None) or "not set up",
                  "active": model is not None})

    links: list[dict[str, str]] = []
    add = lambda a, b, how: links.append({"from": a, "to": b, "how": how})  # noqa: E731
    for ch in ("ch-web", "ch-mobile", "ch-portal"):
        add(ch, "web", "HTTPS")
    if clients:
        add("ch-api", "web", "REST / SOAP")
    for c in CONTAINERS:
        if c["layer"] == "services":
            add("web", c["id"], "/api routes")
            add(c["id"], "postgres", "SQL")
            add(c["id"], "redis", "cache")
            if c["id"] not in ("ai-gateway",):
                add("prometheus", c["id"], "scrape")
    for w, parent in _WORKER_OF.items():
        add(w, parent, "jobs" if parent != "postgres" else "migrates")
    add("backup", "postgres", "dump")
    add("alertmanager", "prometheus", "alerts")
    add("grafana", "prometheus", "queries")
    add("blackbox", "web", "probes")
    for n in nodes:
        if n["layer"] == "outside" and n["id"] != "ext-llm":
            add("api", n["id"], "Integration Hub")
    add("ai-gateway", "ext-llm", "LLM")
    add("intent", "ai-gateway", "AI")

    modules = [{"name": m.name, "uses": list(m.uses)} for m in boundaries.MODULES if m.name not in ("chassis", "assembly")]
    from app import capabilities
    from app.models.flows import FlowDefinition

    stats = {"tables": len(Base.metadata.tables), "modules": len(modules), "services": sum(1 for c in CONTAINERS if c["layer"] == "services"),
             "containers": len(CONTAINERS), "intents": len(capabilities.intent_codes()),
             "flows": db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tenant_id, FlowDefinition.is_active.is_(True)).count(),
             "outside_systems": sum(1 for n in nodes if n["layer"] == "outside")}
    return {"layers": [{"id": k, "label": v} for k, v in LAYERS], "nodes": nodes, "links": links, "modules": modules, "stats": stats}


def _shape(pic: dict[str, Any]) -> dict[str, Any]:
    """What makes it a different architecture (not the live counts): the elements, the modules and what they use."""
    return {"nodes": sorted(f"{n['layer']}:{n['id']}:{','.join(n.get('modules') or [])}" for n in pic["nodes"]),
            "modules": sorted(f"{m['name']}>{','.join(sorted(m['uses']))}" for m in pic["modules"]),
            "tables": pic["stats"]["tables"]}


def current(db: Session, tenant_id: int) -> dict[str, Any]:
    """The picture with its version: the same architecture keeps its number, a changed one gets the next, with what changed."""
    from app.models.architecture import ArchitectureVersion
    from app.timeutils import utcnow

    pic = picture(db, tenant_id)
    shape = _shape(pic)
    fingerprint = hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()[:16]
    latest = (db.query(ArchitectureVersion).filter(ArchitectureVersion.tenant_id == tenant_id)
              .order_by(ArchitectureVersion.number.desc()).first())
    if latest is None or latest.fingerprint != fingerprint:
        before = json.loads(latest.shape_json) if latest else None
        latest = ArchitectureVersion(tenant_id=tenant_id, number=(latest.number + 1) if latest else 1, fingerprint=fingerprint,
                                     shape_json=json.dumps(shape), changes_json=json.dumps(_changes(before, shape)), created_at=utcnow())
        db.add(latest)
        db.flush()
    history = [{"version": f"v{v.number}", "at": v.created_at.isoformat(timespec="seconds"), "changes": json.loads(v.changes_json or "[]")}
               for v in db.query(ArchitectureVersion).filter(ArchitectureVersion.tenant_id == tenant_id)
               .order_by(ArchitectureVersion.number.desc()).limit(20)]
    from app.config import get_settings

    release = getattr(get_settings(), "brt_version", None) or __import__("os").environ.get("BRT_VERSION") or "local"
    return {**pic, "version": f"v{latest.number}", "fingerprint": fingerprint, "since": latest.created_at.isoformat(timespec="seconds"),
            "release": release, "history": history}


def _changes(before: dict[str, Any] | None, after: dict[str, Any]) -> list[str]:
    if before is None:
        return ["First picture of the architecture"]
    out = []
    name = lambda key: key.split(":")[1]  # noqa: E731
    old, new = {name(k): k for k in before["nodes"]}, {name(k): k for k in after["nodes"]}
    out += [f"Added {k}" for k in sorted(set(new) - set(old))]
    out += [f"Removed {k}" for k in sorted(set(old) - set(new))]
    out += [f"{k}: modules changed" for k in sorted(set(old) & set(new)) if old[k] != new[k]]
    om, nm = {m.split(">")[0]: m for m in before["modules"]}, {m.split(">")[0]: m for m in after["modules"]}
    out += [f"Module {k} added" for k in sorted(set(nm) - set(om))] + [f"Module {k} removed" for k in sorted(set(om) - set(nm))]
    out += [f"Module {k} now uses {nm[k].split('>')[1] or 'nothing'}" for k in sorted(set(om) & set(nm)) if om[k] != nm[k]]
    if before.get("tables") != after.get("tables"):
        out.append(f"Tables: {before.get('tables')} → {after.get('tables')}")
    return out or ["Changed"]
