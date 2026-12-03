"""The autopilot - a business question and what to do about it, in one sentence, carried out record by record.

    "Customers at high risk of churning: open a retention ticket for each"
    "Send a duplicate bill to every customer with overdue invoices"
    "Which leads were created this week? Assign them to the North sales team"

1. Read. The request is split into the QUESTION (which records) and the ACTION (what to do to each one):
   by the rules first ("<question>: <action>", "for each <records>, <action>", "<action> for all <records>",
   "find <records> and <action>"), else by the tenant's AI model - our own first, the external model for what it
   can't read (llm.chat_json_smart).
2. Find. The question goes to the answer engine (answers.targets): every record it is about - the churn model's
   customers, a data query's rows, deals likely to win - read with what this user may see.
3. Plan. The action is planned once by the agent (rules, then the model) as if the first record were on screen;
   then each record gets its own copy of the steps with its own ids.
4. Decide. The autonomy policy (orchestration/autonomy.py) marks every step: safe steps on up to AUTO_LIMIT
   records run straight away; anything that costs money, ends something, decides, reaches outside, or touches
   more records waits for one click - with a rehearsal of the first records to show what it would do.
5. Run. Each record runs as its own all-or-nothing chain (agent.run), so one record that can't go ahead never
   stops the others; the report says what happened to each.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.auth import User

MAX_RUN = 200  # records one request may act on; more is a bulk job
REHEARSE = 3  # records a rehearsal tries

_VERBS = (r"(?:send|e-?mail|notify|remind|message|text|sms|call|open|raise|create|log|add|assign|hand\s+(?:over|off)|give|offer|apply|"
          r"schedule|book|follow\s+up|generate|escalate|suspend|close|resolve|approve|reject|cancel|update|move|tag|flag|run|check|verify|"
          r"qualify|convert|diagnose|dispatch|set\s+up|register|record|attach|configure|quote|prepare|start|contact|reach\s+out|"
          r"recommend|propose|pitch|upsell|retain|re-?engage|chase|collect|bill|credit|discount|renew|reassign|transfer)")
_PRONOUNS = re.compile(r"\s*\b(?:for|to|on|with|against|from|of)\s+(?:each|every|all)(?:\s+(?:one|of\s+them|of\s+those|of\s+these|customers?|records?))?\b"
                       r"|\s*\b(?:for|to|on|with|of)\s+(?:them|those|these|it)\b|\s*\b(?:each|all)\s+of\s+them\b|\s+them\b|\s+each\b", re.I)
_FOR_EACH = re.compile(r"^\s*(?:please\s+)?(?:for|to|on)\s+(?:each|every|all)\s+(?:(?:of\s+)?(?:the|our|my)\s+)?(?P<q>.+?)\s*[,:;]\s*(?P<a>.+)$", re.I)
_FIND_AND = re.compile(rf"^\s*(?:please\s+)?(?:find|list|show(?:\s+me)?|get|pull(?:\s+up)?|take|pick|look\s+up|identify|select)\s+(?P<q>.+?)\s*,?\s+"
                       rf"(?:and|then|and\s+then)\s+(?:please\s+)?(?P<a>{_VERBS}\b.+)$", re.I)
_ACT_ON_ALL = re.compile(rf"^\s*(?:please\s+)?(?P<a>{_VERBS}\b.+?)\s+(?:to|for|on|with|against|from)\s+(?:all|every|each)\s+"
                         r"(?:(?:of\s+)?(?:the|our|my)\s+)?(?P<q>.+)$", re.I)
_ASK_THEN = re.compile(rf"^(?P<q>.+?)(?:\?|:|\s+[-–—]+\s+|\.\s+|;)\s*(?:and\s+)?(?:then\s+)?(?:please\s+)?(?P<a>{_VERBS}\b.+)$", re.I)
_STARTS_WITH_VERB = re.compile(rf"^\s*(?:please\s+)?(?:auto(?:matically)?[\s-]*)?{_VERBS}\b", re.I)
_ASKED = re.compile(r"^\s*(?:which|what|who|whose|how\s+many|list|show|find|give\s+me|get|display)\b", re.I)
# words that say the action is about a set of records - the model is asked only when one is there
_SET_WORDS = re.compile(r"\b(?:all|every|each|whose|who\s+(?:have|has|are|is)|with\s+(?:an?\s+)?(?:overdue|open|unpaid|pending|expired|expiring|no)|"
                        r"at[\s-]+risk|likely\s+to|inactive|overdue|unpaid)\b", re.I)
# a request to set up how work is done (a process, a workflow, steps to skip) - never a set of records to act on now
_DESIGNS_A_PROCESS = re.compile(r"\b(?:build|set\s*up|setup|create|design|define|configure|automate|implement|introduce)\b[^.]{0,40}"
                                r"\b(?:process|workflow|automation|journey|variant)\b|\bvanilla\s+(?:steps?|process)\b|\bskip\b[^.]{0,40}\bsteps?\b", re.I)
_RECORD_TYPES = {"trouble_ticket": "ticket"}  # the answer engine's record type -> the intents' id field

_SPLIT_PROMPT = (
    "You read requests to a telecom CRM. Some ask to act on a SET of records chosen by a business question, e.g. "
    "'customers with overdue invoices: send a reminder to each'. Split such a request into the question that lists the records and the "
    "action to do to each one. JSON only: {\"task\": true|false, \"question\": \"<a question that lists the records, e.g. Which customers "
    "have overdue invoices?>\", \"action\": \"<what to do to ONE record, without naming the set, e.g. Send a duplicate bill>\"}. "
    "task=false when it is a plain question, or one action on one named record."
)


def _question(q: str) -> str:
    q = q.strip(" ,.;:-")
    q = re.sub(r"^(?:the|our|my)\s+", "", q, flags=re.I)
    if _ASKED.match(q):
        return q if q.endswith("?") else q + "?"
    return f"Show me {q}?"


def _action(a: str) -> str:
    a = _PRONOUNS.sub("", a.strip()).strip(" ,.;:-")
    return re.sub(r"\s{2,}", " ", a)


def split(text: str) -> tuple[str, str] | None:
    """(question, action) by the rules, or None."""
    text = " ".join((text or "").split())
    for pattern in (_FOR_EACH, _FIND_AND, _ACT_ON_ALL, _ASK_THEN):
        m = pattern.match(text)
        if m is None:
            continue
        q, a = m.group("q"), m.group("a")
        if _STARTS_WITH_VERB.match(q) or len(q.split()) < 2 or len(_action(a)) < 3:
            continue  # "Create a prospect - add a lead": a chain of actions, not a question and an action
        return _question(q), _action(a)
    return None


def _split_by_model(db: Session, tenant_id: int, text: str) -> tuple[str, str, str] | None:
    if not (_SET_WORDS.search(text) and re.search(rf"\b{_VERBS}\b", text, re.I)):
        return None
    from app.crm_core import llm

    def usable(p: dict[str, Any]) -> bool:
        return p.get("task") is True and len(str(p.get("question") or "")) > 5 and len(str(p.get("action") or "")) > 2

    try:
        answer, target = llm.chat_json_smart(db, tenant_id, _SPLIT_PROMPT, text, check=usable, max_tokens=300)
    except llm.LlmUnavailable:
        return None
    return _question(str(answer["question"])), _action(str(answer["action"])), target.label


def _target(record: dict[str, Any]) -> dict[str, Any]:
    kind = _RECORD_TYPES.get(record["type"], record["type"])
    ids = {f"{kind}_id": record["id"]}
    if kind == "party":
        ids["party_id"] = record["id"]
    elif isinstance(record.get("party_id"), int):
        ids["party_id"] = record["party_id"]
    if kind == "invoice":
        ids["invoice"] = record["id"]
    return {"type": kind, "id": record["id"], "title": record.get("title") or f"#{record['id']}", "subtitle": record.get("subtitle") or "",
            "ids": ids, **({"offer": record["offer"]} if record.get("offer") else {})}


def _target_keys(kind: str) -> set[str]:
    return {f"{kind}_id", "party_id", "invoice", "entity_type", "entity_id"}


def read(db: Session, tenant_id: int, user: User, text: str, context: dict | None = None) -> dict[str, Any] | None:
    """The task a request describes - question, records, planned steps and whether they may run alone - or None
    when it isn't a question-and-action request."""
    if context and context.get("entity_id"):
        return None  # a record on screen: "close it" is about that one record
    if _DESIGNS_A_PROCESS.search(text or ""):
        return None  # "build a process that for B2B prospects - create a quote ...": the Process Builder's, not records to act on
    parts = split(text)
    read_by = "rules"
    if parts is None:
        by_model = _split_by_model(db, tenant_id, text)
        if by_model is None:
            return None
        parts, read_by = by_model[:2], by_model[2]
    question, action = parts
    from app import capabilities

    answered = capabilities.service("answers.targets")(db, tenant_id, user, question)
    if answered is None or answered.get("insight", {}).get("records") is None:
        return None  # not a question about records (a count, a KPI) - nothing to act on one by one
    insight = answered["insight"]
    found = [_target(r) for r in insight["records"] if isinstance(r.get("id"), int)]
    found = list({(t["type"], t["id"]): t for t in found}.values())
    task: dict[str, Any] = {"request": text, "question": question, "action": action, "read_by": read_by, "insight": insight,
                            "total": len(found), "targets": found[:MAX_RUN], "capped": len(found) > MAX_RUN, "max_run": MAX_RUN}
    from app.orchestration import agent, autonomy

    if not found:
        task.update(steps=[], risk={"level": autonomy.AUTO, "reasons": [], "auto_limit": autonomy.AUTO_LIMIT},
                    why=f"{insight['answer']} Nothing to {action[0].lower() + action[1:]} - no records match.")
        return task
    first = found[0]
    plan = agent.plan(db, tenant_id, user, action, {"entity_type": first["type"], "entity_id": first["id"]})
    steps = [s for s in plan["steps"]]
    keys = _target_keys(first["type"])
    for s in steps:  # the plan was made for the first record - its ids are each record's own when it runs
        s["entities"] = {k: v for k, v in (s.get("entities") or {}).items()
                         if not (k in keys and v in (first["id"], first["ids"].get(k), first["type"]))}
    task["steps"] = steps
    task["planner"] = plan.get("planner")
    task["risk"] = autonomy.annotate(steps, targets=len(task["targets"]))
    unclear = [s for s in steps if not s.get("intent_type")]
    n = len(task["targets"])
    what = " then ".join(s["label"] for s in steps if s.get("intent_type")) or "nothing I can run"
    task["runnable"] = bool(steps) and not unclear
    task["auto"] = task["runnable"] and task["risk"]["level"] == autonomy.AUTO
    if unclear:
        tail = f" I couldn't place “{unclear[0]['text'] or action}” as one of your actions - say which action to use."
    elif task["auto"]:
        tail = " Every step is safe, so it runs straight away."
    else:
        tail = " It waits for your OK: " + "; ".join(task["risk"]["reasons"][:3]) + "."
    task["why"] = f"{insight['answer']} For each of the {n} {'record' if n == 1 else 'records'}: {what}.{tail}"
    return task


def _steps_for(steps: list[dict[str, Any]], target: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for s in copy.deepcopy(steps):
        fields = set(s.get("fields") or []) | set(s.get("required") or [])
        entities = dict(s.get("entities") or {})
        for key, value in target["ids"].items():
            if key in fields and entities.get(key) in (None, "", [], {}):
                entities[key] = value
        if {"entity_type", "entity_id"} <= fields and entities.get("entity_id") in (None, ""):
            entities["entity_type"], entities["entity_id"] = target["type"], target["id"]
        if target.get("offer") and "offering_name" in fields and not entities.get("offering_name"):
            entities["offering_name"] = target["offer"]  # "offer each customer their next best offer"
        if target["type"] == "party" and "company_name" in fields and not entities.get("company_name") and not entities.get("party_id"):
            entities["company_name"] = target["title"]  # actions that name the customer instead of taking its id
        if "description" in (s.get("required") or []) and not entities.get("description"):
            entities["description"] = f"{s.get('text') or s.get('label') or ''} - {target['title']}".strip(" -")
        out.append({"intent_type": s.get("intent_type"), "entities": entities, "text": s.get("text") or ""})
    return out


def run(db: Session, tenant_id: int, user: User, access, task: dict[str, Any], mode: str = "rehearse", confirmed: bool = False) -> dict[str, Any]:
    """Runs (or rehearses, on the first REHEARSE records) the task's steps for each record - each record its own
    all-or-nothing chain. A plan the policy says waits for a click runs only with confirmed=True."""
    from app.orchestration import agent, autonomy

    steps = [dict(s) for s in task.get("steps") or []]
    targets = [t for t in task.get("targets") or [] if isinstance(t, dict) and isinstance(t.get("id"), int)][:MAX_RUN]
    if not steps or not targets:
        return {"status": "nothing", "mode": mode, "message": "Nothing to do.", "results": [], "done": 0, "failed": 0}
    # the policy is the server's own reading of these steps, never the page's
    planned = agent.annotate(db, tenant_id, [{"intent_type": s.get("intent_type"), "entities": s.get("entities") or {}, "text": s.get("text") or ""}
                                             for s in steps], None)
    risk = autonomy.annotate(planned, targets=len(targets))
    if mode == "execute" and risk["level"] != autonomy.AUTO and not confirmed:
        return {"status": "needs_confirmation", "mode": mode, "risk": risk, "results": [], "done": 0, "failed": 0,
                "message": "This needs your OK first: " + "; ".join(risk["reasons"][:3]) + "."}
    chosen = targets[:REHEARSE] if mode == "rehearse" else targets
    results = []
    for t in chosen:
        t = {**t, "ids": t.get("ids") or _target({"type": t["type"], "id": t["id"]})["ids"]}
        try:
            out = agent.run(db, tenant_id, user, access, _steps_for(planned, t), mode, {"entity_type": t["type"], "entity_id": t["id"]}, goal="")
        except Exception as exc:  # noqa: BLE001 - one record that breaks must not stop the others
            db.rollback()
            results.append({"target": {k: t[k] for k in ("type", "id", "title")}, "status": "failed", "message": f"Couldn't run: {exc}"})
            continue
        results.append({"target": {k: t[k] for k in ("type", "id", "title")}, "status": out["status"], "message": out["message"],
                        "steps": out["steps"], "headline": (out.get("impact") or {}).get("headline")})
    ok = sum(r["status"] in ("done", "rehearsed") for r in results)
    failed = len(results) - ok
    if mode == "rehearse":
        message = (f"Rehearsed on {len(results)} of {len(targets)} records - nothing was kept. {ok} went through"
                   + (f", {failed} would stop (see why below)." if failed else "."))
    else:
        message = f"Done for {ok} of {len(targets)} records." + (f" {failed} couldn't go ahead - see why below; nothing was changed for those." if failed else "")
    return {"status": ("rehearsed" if mode == "rehearse" else "done") if not failed else ("partial" if ok else "failed"), "mode": mode,
            "message": message, "results": results, "done": ok, "failed": failed, "risk": risk, "total": len(targets)}
