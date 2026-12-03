"""Flow Studio's integration assistant: say in plain words what a step should send where, and it sets up the rest.

suggest() reads the words ("register the prospect in billing and wait for the acknowledgement") and returns:
- the operation to call, ranked against every switched-on outbound operation (with why), or - when none fits - a
  ready-to-create one on the system the words name (a simulated one when no real system is connected);
- whether the step should wait for the reply;
- what to send: each field the receiving system expects (the operation's contract, else what the words name),
  mapped to the flow's own fields, each with how sure it is;
- what comes back, as {{reply.*}} the steps after it can use.

The tenant's AI model, when there is one, makes the choice and the mapping; what it says is checked against the real
operations and fields (a code or a field that doesn't exist is dropped), and the rules below fill any gap - so
the answer is always usable, with or without a model.

create_operation() adds the proposed operation, ready to pick.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.integration import stub_systems
from app.models.integration_hub import HubConnection, HubOperation

log = logging.getLogger(__name__)

_STOP = {"the", "and", "with", "this", "that", "from", "into", "send", "publish", "system", "platform", "their", "then", "when", "after",
         "for", "our", "its", "will", "would", "should", "flow", "step", "api", "call", "to", "of", "a", "an", "it", "is", "be", "wait", "reply",
         "receive", "acknowledgement", "acknowledgment", "response", "confirmation", "get", "back", "answer"}
_NOUNS = {"customer", "prospect", "party", "account", "order", "lead", "quote", "opportunity", "deal", "ticket", "record", "service", "the"}
# what a word in a field name means, as the flow's own fields name it
_MEANS = {"id": ["id"], "number": ["brt_id", "number", "account_number", "customer_number"], "ref": ["brt_id", "id"], "reference": ["brt_id", "id"],
          "name": ["name", "company_name", "full_name"], "email": ["email", "email_address"], "phone": ["phone", "mobile", "msisdn"],
          "mobile": ["mobile", "phone", "msisdn"], "msisdn": ["msisdn", "mobile", "phone"], "segment": ["segment", "party_type", "customer_type"],
          "type": ["party_type", "type"], "status": ["state", "status"], "address": ["address", "billing_address", "site_address"],
          "tax": ["gstin", "tax_id", "pan"], "gstin": ["gstin"], "pan": ["pan"], "currency": ["currency"], "plan": ["plan", "product", "offering"],
          "total": ["total_price", "total", "amount"], "amount": ["total_price", "amount", "total"], "date": ["created_at", "date"],
          "to": ["email", "mobile", "phone"], "message": ["message", "description"], "quantity": ["quantity", "qty"], "item": ["product", "item", "name"],
          "sim": ["sim", "iccid"], "site": ["site", "premise", "address"]}
_REPLY_WORDS = re.compile(r"\b(?:wait\w*|receiv\w*|acknowledg\w*|ack|reply|replies|response|respond\w*|confirm\w*|answer\w*|get\s+back|return\w*)\b", re.I)
_SEND_ONLY = re.compile(r"\b(?:fire\s+and\s+forget|no\s+(?:reply|response)|don'?t\s+wait|without\s+waiting|just\s+send)\b", re.I)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9]{1,}", (text or "").lower()) if w not in _STOP]


def contract(op: HubOperation) -> list[dict[str, Any]] | None:
    """What an operation expects to receive: the ready-made ones' declared fields, else the {{payload.x}} its body names."""
    spec = stub_systems.REQUEST_FIELDS.get(op.code)
    if spec:
        return [{"key": f.rstrip("*"), "required": f.endswith("*")} for f in spec]
    names = re.findall(r"\{\{\s*payload\.([A-Za-z_][\w]*)", op.body_template or "")
    if names:
        return [{"key": n, "required": True} for n in dict.fromkeys(names)]
    return None


def reply_fields(op: HubOperation, conn: HubConnection | None) -> list[dict[str, str]]:
    """What the steps after it can use: {{reply.<name>}}."""
    try:
        rules = json.loads(op.reply_mapping_json) if (op.reply_mapping_json or "").strip() else None
    except ValueError:
        rules = None
    if isinstance(rules, dict) and rules:
        return [{"name": k, "from": str(v), "use": f"{{{{reply.{k}}}}}"} for k, v in rules.items()]
    if stub_systems.is_simulated(conn):
        return [{"name": k, "from": what, "use": f"{{{{reply.{k}}}}}"} for k, what in stub_systems.ACK_FIELDS.items()]
    return [{"name": "(the whole reply)", "from": "as the system sends it", "use": "{{reply}}"}]


def _ops(db: Session, tenant_id: int) -> list[tuple[HubOperation, HubConnection]]:
    conns = {c.id: c for c in db.query(HubConnection).filter(HubConnection.tenant_id == tenant_id, HubConnection.is_active.is_(True))}
    return [(o, conns[o.connection_id]) for o in db.query(HubOperation).filter(HubOperation.tenant_id == tenant_id, HubOperation.is_active.is_(True))
            .order_by(HubOperation.code) if o.connection_id in conns]


def _score(text: str, op: HubOperation, conn: HubConnection) -> tuple[int, list[str]]:
    words = set(_words(text))
    hay_op = f"{op.code} {op.name} {op.description}".lower().replace("_", " ")
    hay_sys = f"{conn.name} {conn.code}".lower().replace("_", " ")
    score, why = 0, []
    for w in sorted(words):
        stem = w[:5] if len(w) > 5 else w
        if re.search(rf"\b{re.escape(stem)}", hay_sys):
            score += 3
            why.append(f"“{w}” is the system")
        elif re.search(rf"\b{re.escape(stem)}", hay_op):
            score += 1
            why.append(f"“{w}” is what it does")
    # the system the words point at, through the simulated systems' vocabulary
    for code, vocab in stub_systems.SYSTEM_WORDS.items():
        if code == conn.code and words & set(vocab):
            score += 2
            why.append(f"{conn.name.split(' - ')[0]} handles “{sorted(words & set(vocab))[0]}”")
    return score, why[:3]


def _field(key: str, fields: list[dict[str, Any]]) -> tuple[str | None, str, str]:
    """A field the receiving system expects -> (the flow's field path, how sure: high | medium | low, why)."""
    paths = {f["path"]: f for f in fields}
    tokens = [t for t in key.lower().split("_") if t]
    attr = [t for t in tokens if t not in _NOUNS] or tokens[-1:] or [key.lower()]
    joined = "_".join(attr)
    for prefix in ("record.", "flow.inputs.parameters.", "entities.", "trigger.output.", "customer."):
        if f"{prefix}{key}" in paths:
            return f"{prefix}{key}", "high", "same name"
        if f"{prefix}{joined}" in paths:
            return f"{prefix}{joined}", "high", "same name"
    for word in [joined, *attr]:
        for alias in _MEANS.get(word, []):
            for prefix in ("record.", "flow.inputs.parameters.", "entities.", "customer."):
                if f"{prefix}{alias}" in paths:
                    label = paths[f"{prefix}{alias}"].get("label") or alias
                    return f"{prefix}{alias}", "high" if word == joined else "medium", f"“{key}” means {label}"
    for f in fields:  # a field whose label says it
        label = str(f.get("label") or "").lower()
        if attr and all(re.search(rf"\b{re.escape(t)}", label) for t in attr):
            return f["path"], "medium", f"its label is “{f.get('label')}”"
    return None, "low", "no field of this flow matches - choose one"


def _from_words(text: str, fields: list[dict[str, Any]]) -> dict[str, str]:
    """What the words say to send ("the prospect id and number") - the built-in reader of Describe the flow."""
    from app.orchestration import flow_ai

    # "register / create / activate X in billing" says what is sent as much as "send X to billing"
    m = flow_ai._API_CLAUSE.search(text or "") or flow_ai._API_CLAUSE.search(
        re.sub(r"\b(?:register|create|open|activate|provision|add|enter|record|log|raise)\b", "send", text or "", flags=re.I))
    what = re.split(flow_ai._API_VERBS, m.group("what"), flags=re.I)[-1] if m else ""
    return flow_ai._payload(what, fields) if what.strip() else {}


def _system_for(text: str, conns: list[HubConnection]) -> tuple[str | None, HubConnection | None]:
    """The system the words name: a real connection whose name says it, else the simulated system for it."""
    words = set(_words(text))
    real = [c for c in conns if not stub_systems.is_simulated(c)]
    for c in real:
        if words & set(_words(c.name)):
            return c.code, c
    for code, vocab in stub_systems.SYSTEM_WORDS.items():
        if words & set(vocab):
            return code, next((c for c in conns if c.code == code), None)
    return None, None


def _proposal(text: str, waits: bool, conns: list[HubConnection], payload_keys: list[str]) -> dict[str, Any] | None:
    system_code, conn = _system_for(text, conns)
    if system_code is None:
        return None
    system_name = conn.name if conn is not None else f"{stub_systems.SYSTEMS[system_code]['name']} - simulated" if system_code in stub_systems.SYSTEMS else system_code
    verb = next((v for v in ("register", "create", "publish", "update", "activate", "provision", "send", "sync", "notify", "issue", "start")
                 if re.search(rf"\b{v}", text or "", re.I)), "send")
    noun = next((n for n in ("prospect", "customer", "party", "account", "order", "service", "subscriber", "equipment", "message", "lead", "quote")
                 if re.search(rf"\b{n}", text or "", re.I)), "record")
    prefix = re.sub(r"[^A-Z]", "", system_code.replace("stub_", "").upper())[:12] or "EXT"
    code = f"{prefix}_{verb.upper()}_{noun.upper()}"[:60]
    return {"code": code, "name": f"{verb.capitalize()} the {noun} in {system_name.split(' - ')[0]}"[:150],
            "description": (text or "")[:300], "connection_code": system_code, "connection_id": conn.id if conn else None,
            "system": system_name, "method": "POST", "path": f"/{noun}s" if noun != "record" else "/records",
            "pattern": "request_reply" if waits else "request_only", "simulated": system_code in stub_systems.SYSTEMS,
            "fields": payload_keys}


def _ask_model(db: Session, tenant_id: int, text: str, ops: list[dict[str, Any]], fields: list[dict[str, Any]],
               expected: list[str] | None) -> dict[str, Any] | None:
    from app.crm_core import llm

    target = llm.resolve(db, tenant_id)
    if target is None:
        return None
    system = ("You set up one integration step of a business process flow. Answer JSON only: "
              '{"operation": "<a code from operations or empty>", "waits": true|false, "mapping": {"<field the system receives>": "<a flow field path>"}}. '
              "Choose the operation whose system and purpose fit the description; empty when none fits. waits = the description expects an "
              "acknowledgement, reply or confirmation. Mapping keys: the operation's expected fields when given, else short snake_case names "
              "for what the description says to send. Mapping values: ONLY paths from fields.")
    prompt = json.dumps({"description": text, "operations": ops[:40], "expected_fields": expected,
                         "fields": [{"path": f["path"], "label": f.get("label")} for f in fields[:250]]})
    try:
        return llm.chat_json(target, system, prompt)
    except Exception as exc:  # noqa: BLE001 - the rules answer instead
        log.info("Integration assistant: model not used (%s)", type(exc).__name__)
        return None


def suggest(db: Session, tenant_id: int, text: str, fields: list[dict[str, Any]], waits: bool | None = None,
            operation: str | None = None) -> dict[str, Any]:
    text = (text or "").strip()
    pairs = _ops(db, tenant_id)
    if waits is None:
        waits = bool(_REPLY_WORDS.search(text)) and not _SEND_ONLY.search(text)
    notes: list[str] = []
    ranked = []
    for op, conn in pairs:
        score, why = _score(text, op, conn)
        if op.code == (operation or "").strip().upper():
            score += 1
        ranked.append((score, op, conn, why))
    ranked.sort(key=lambda r: (-r[0], r[1].code))
    usable = [r for r in ranked if not waits or r[1].pattern == "request_reply"]
    best = usable[0] if usable and usable[0][0] > 0 else None

    by_code = {op.code: (op, conn) for _, op, conn, _ in ranked}
    model = _ask_model(db, tenant_id, text, [{"code": op.code, "name": op.name, "system": conn.name, "description": (op.description or "")[:160],
                                              "pattern": op.pattern, "expects": [c["key"] for c in contract(op) or []]} for _, op, conn, _ in ranked],
                       fields, [c["key"] for c in contract(best[1]) or []] if best else None) if text else None
    source = "rules"
    if isinstance(model, dict):
        code = str(model.get("operation") or "").strip().upper()
        if code in by_code and (not waits or by_code[code][0].pattern == "request_reply" or model.get("waits") is False):
            op, conn = by_code[code]
            best = next(r for r in ranked if r[1].code == code)
            source = "ai"
        if isinstance(model.get("waits"), bool):
            waits = model["waits"] if best is None or best[1].pattern == "request_reply" else False
    op, conn = (best[1], best[2]) if best else (None, None)

    # what to send: the system's contract when it has one, else what the words name
    said = _from_words(text, fields)
    expected = contract(op) if op is not None else None
    model_map = model.get("mapping") if isinstance(model, dict) and isinstance(model.get("mapping"), dict) else {}
    known = {f["path"] for f in fields}
    mapping = []
    keys = [(c["key"], c["required"]) for c in expected] if expected else [(k, True) for k in said] or [(k, True) for k in model_map]
    mentioned = set(_words(" ".join(said))) | set(_words(text))
    for key, required in keys:
        path, sure, why = _field(key, fields)
        hinted = str(model_map.get(key) or "").strip().removeprefix("{{").removesuffix("}}").strip()
        if hinted in known and hinted != path:
            path, sure, why = hinted, "high" if path is None else "medium", "the AI matched it" if path is None else f"the AI matched it ({why})"
        if key in said and path is None:
            path = said[key].strip("{}")  # the words named it - keep what Describe the flow would send
            sure, why = ("medium" if path in known else "low"), "from your description"
        if not required and path is None:
            continue  # an optional field with nothing to fill it: left out
        # an optional field is offered; it is sent when the words asked for it (or the model mapped it)
        include = required or bool((set(_words(key)) - _NOUNS) & mentioned) or key in model_map
        mapping.append({"key": key, "path": path, "required": required, "include": include, "confidence": sure, "why": why,
                        "label": next((f.get("label") for f in fields if f["path"] == path), None)})
    payload = {m["key"]: "{{" + m["path"] + "}}" for m in mapping if m["path"] and m["include"]}
    missing = [m["key"] for m in mapping if m["required"] and not m["path"]]
    if missing:
        notes.append(f"Choose what to send as {', '.join(missing)} - nothing in this flow obviously matches.")

    proposal = None
    if op is None:
        proposal = _proposal(text, waits, [c for c in {c.id: c for _, _, c, _ in ranked}.values()] or
                             db.query(HubConnection).filter(HubConnection.tenant_id == tenant_id).all(), list(payload) or list(said))
        if proposal is None:
            notes.append("Say which system it goes to (billing, network, ERP, warehouse …) - or connect it under Admin → Integration Hub.")
        else:
            notes.append(f"No operation does this yet - create “{proposal['name']}” on {proposal['system']} with one click.")
            if not payload and said:
                payload = said
                mapping = [{"key": k, "path": v.strip("{}"), "required": True, "include": True, "confidence": "medium" if v.strip("{}") in known else "low",
                            "why": "from your description", "label": None} for k, v in said.items()]
    elif waits and op.pattern != "request_reply":
        waits = False
        notes.append(f"{op.code} doesn't send anything back - the step sends and carries on.")

    return {
        "source": source, "waits": bool(waits), "step_type": "call_api_wait" if waits else "call_api",
        "operation": op.code if op else None,
        "operation_detail": {"code": op.code, "name": op.name, "system": conn.name, "pattern": op.pattern, "mode": op.mode,
                             "simulated": stub_systems.is_simulated(conn), "description": op.description} if op else None,
        "candidates": [{"code": o.code, "name": o.name, "system": c.name, "pattern": o.pattern, "score": s, "why": w,
                        "fits_wait": not waits or o.pattern == "request_reply"} for s, o, c, w in ranked[:6]],
        "mapping": mapping, "payload": payload, "reply": reply_fields(op, conn) if op is not None and waits else [],
        "label": _label(text, op, conn, payload, waits), "proposal": proposal, "notes": notes,
    }


def _label(text: str, op: HubOperation | None, conn: HubConnection | None, payload: dict[str, Any], waits: bool) -> str:
    things = ", ".join(k.replace("_", " ") for k in list(payload)[:3]) or "the record"
    where = conn.name.split(" - ")[0] if conn is not None else "the outside system"
    return f"Send {things} to {where}" + (" and wait for the reply" if waits else "")


def create_operation(db: Session, tenant_id: int, proposal: dict[str, Any]) -> dict[str, Any]:
    """Adds the operation the assistant proposed. Raises ValueError with a reason people can act on."""
    code = re.sub(r"[^A-Z0-9_]", "_", str(proposal.get("code") or "").strip().upper())[:60]
    if not code:
        raise ValueError("The operation needs a code")
    taken = {c for (c,) in db.query(HubOperation.code).filter(HubOperation.tenant_id == tenant_id)}
    base, n = code, 2
    while code in taken:
        code, n = f"{base[:56]}_{n}", n + 1
    conn = None
    if proposal.get("connection_id"):
        conn = db.get(HubConnection, int(proposal["connection_id"]))
        if conn is None or conn.tenant_id != tenant_id:
            raise ValueError("That system is not connected")
    elif proposal.get("connection_code") in stub_systems.SYSTEMS:
        conn = stub_systems._connection(db, tenant_id, proposal["connection_code"])
    if conn is None:
        raise ValueError("Choose which system the operation goes to")
    pattern = proposal.get("pattern") if proposal.get("pattern") in ("request_reply", "request_only") else "request_reply"
    path = str(proposal.get("path") or "/").strip()[:500]
    op = HubOperation(tenant_id=tenant_id, connection_id=conn.id, code=code, name=str(proposal.get("name") or code)[:150],
                      description=str(proposal.get("description") or "")[:2000] + (" (made by the Flow Studio integration assistant)"),
                      protocol="rest", method=str(proposal.get("method") or "POST").upper()[:10], path=path if path.startswith(("/", "http")) else f"/{path}",
                      pattern=pattern, mode="sync", reply_via="response", is_active=True)
    db.add(op)
    db.flush()
    return {"id": op.id, "code": op.code, "name": op.name, "pattern": op.pattern, "mode": op.mode, "system": conn.name,
            "connection": conn.code, "simulated": stub_systems.is_simulated(conn)}
