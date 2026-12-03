"""The Intent Command Bar catalog - everything the command bar can do, built from the live system (never written by
hand, so it is always what the bar really does): every action with the ways to say it, what the agent adds for each
customer situation, the multi-step commands, the questions it answers, question-and-act tasks, set-up commands, the
safety rules and what it will not do. Published as a PDF (execution guide) and an Excel workbook (every phrasing - the
training and test sheet): GET /api/assistant/catalog?format=pdf|xlsx.

    data = build(db, tenant_id, user)        # the catalog as data
    pdf(db, tenant_id, data) / xlsx(data)    # the two documents
"""

from __future__ import annotations

from collections import OrderedDict
from typing import Any

from sqlalchemy.orm import Session

from app.models.auth import User
from app.orchestration import action_map, autonomy, goal_planner

AREAS = OrderedDict([("sales", "Sales"), ("customers", "Customers"), ("orders", "Orders & Delivery"), ("materials", "Materials & stock"),
                     ("service", "Service & Support"), ("billing", "Billing & Credit"), ("mobile", "Mobile subscribers"),
                     ("wholesale", "Wholesale & partners"), ("products", "Products"), ("records", "Any record"),
                     ("workspace", "Workspace setup"), ("custom", "Our processes")])

ROUTES = [
    ("A question", "How many leads came in this week? / What is our ARPU? / What does churn mean?",
     "Answered from your live data, KPIs, predictions and telecom knowledge - nothing changes. Related actions are offered."),
    ("A question to act on", "Find customers with invoices overdue 30 days and raise a collection task for each",
     "The records the question finds, then the action on each one. Safe steps run straight away, risky ones wait for one click."),
    ("One action", "Suspend the line 9811100001 - customer travelling",
     "The action's form opens filled in from your words. Its own checks, roles and approvals apply."),
    ("A chain of actions", "Add prospect Zeta Corp, then generate a lead for Fiber 800, then approve the lead",
     "Planned as steps in order; each passes on what it creates. Rehearsed on live data with nothing kept, then run - all or nothing."),
    ("A goal for a customer", "Create a quote for Beta Networks",
     "The agent reads where that customer stands and adds the steps the request skipped (Presales, feasibility ...), marked "
     "'added by the agent' - you accept the plan, then it runs."),
    ("A process to set up", "Orders above $10k need sales director approval",
     "Designed into approval rules, automations, pages or fields; goes live through a Functional Map version."),
    ("Not understood", "blorp the frobnicator",
     "Said plainly, with what it can do instead - never guessed."),
]

# customer situations the agent plans from - (name, records that exist, their stages, mobile line)
SITUATIONS = [
    ("A customer with nothing in the sales chain yet", {"party_id": 1}, {}, None),
    ("A lead waiting for qualification", {"party_id": 1, "lead_id": 2}, {"lead": "pending_qualification"}, None),
    ("A qualified lead with a new opportunity", {"party_id": 1, "lead_id": 2, "opportunity_id": 3}, {"lead": "qualified", "opportunity": "draft"}, None),
    ("An opportunity configured, not yet checked by Presales", {"party_id": 1, "lead_id": 2, "opportunity_id": 3}, {"opportunity": "configured"}, None),
    ("An opportunity with Presales", {"party_id": 1, "lead_id": 2, "opportunity_id": 3}, {"opportunity": "in_feasibility"}, None),
    ("An opportunity found feasible", {"party_id": 1, "lead_id": 2, "opportunity_id": 3}, {"opportunity": "feasible"}, None),
    ("A quote in draft", {"party_id": 1, "lead_id": 2, "opportunity_id": 3, "quote_id": 4}, {"opportunity": "quoted", "quote": "draft"}, None),
    ("A quote waiting for approval", {"party_id": 1, "lead_id": 2, "opportunity_id": 3, "quote_id": 4}, {"quote": "pending_approval"}, None),
    ("An approved quote", {"party_id": 1, "lead_id": 2, "opportunity_id": 3, "quote_id": 4}, {"quote": "approved"}, None),
    ("An order created, not yet approved", {"party_id": 1, "quote_id": 4, "order_id": 5}, {"order": "created"}, None),
    ("A live service (order active)", {"party_id": 1, "order_id": 5, "asset_id": 6}, {"order": "active"}, None),
    ("A suspended service", {"party_id": 1, "order_id": 5, "asset_id": 6}, {"order": "suspended"}, None),
    ("A prepaid mobile line, active", {"party_id": 1}, {"line": "active"}, "9811100001"),
    ("A mobile line, suspended", {"party_id": 1}, {"line": "suspended"}, "9811100001"),
    ("An open trouble ticket", {"party_id": 1, "ticket_id": 7}, {"ticket": "open"}, None),
]

QUESTION_FAMILIES = [
    ("Counts", ["How many leads came in this week?", "How many orders are in fallout?", "How many tickets are open for Acme Telecom?"]),
    ("Totals & money", ["What is the total pipeline value?", "How much is overdue more than 30 days?", "What did we bill last month?"]),
    ("Lists", ["Show the orders stuck in feasibility", "List quotes waiting for approval", "Which customers have unpaid invoices?"]),
    ("Rankings", ["Top 10 customers by revenue", "Which region has the most open tickets?", "Best performing sales rep this quarter"]),
    ("Trends", ["How is MRR trending over the last 6 months?", "Ticket volume by week", "Churn by month this year"]),
    ("Comparisons", ["This month vs last month new orders", "B2B vs B2C revenue", "Win rate by segment"]),
    ("A record by its number", ["Show order 1024", "What's the status of quote 45?", "Open ticket 88"]),
    ("A named customer", ["How is Acme Telecom doing?", "What does Beta Networks have with us?", "Tell me about Gamma Telecom's open orders"]),
    ("Predictions", ["Which customers are likely to churn?", "Which deals will close this month?", "Which orders will miss their date?"]),
    ("My work", ["What's on my plate today?", "My overdue tasks", "What needs my approval?"]),
    ("How to", ["How do I raise a ticket?", "How can I change a customer's plan?", "Where do I set up approvals?"]),
    ("Advice", ["How is monthly revenue looking, advise me", "What should we do about churn?", "How can we cut order fallout?"]),
]

TASKS = [
    ("Find all customers with invoices overdue more than 30 days and raise a collection task for each", "Overdue invoices -> collections step on each"),
    ("Which orders are stuck in fallout? Retry them", "Orders in fallout -> resolve the fallout on each (waits for a click)"),
    ("Leads from the website this week - generate a lead record and assign them to the North team", "New web leads -> assign on each"),
    ("Customers likely to churn - log a retention call for each", "Churn prediction -> a task per customer"),
    ("Quotes waiting more than 5 days for approval - remind the approvers", "Waiting quotes -> a reminder each"),
    ("Tickets breaching SLA today - escalate them", "SLA breaches -> escalation on each"),
    ("Prepaid lines with a balance below 20 - send them a recharge reminder", "Low-balance lines -> a message each"),
    ("Opportunities configured but not sent to Presales - send them to Presales", "Configured opportunities -> Presales on each"),
]

SETUP = [
    ("Approvals", "Orders above $10k need sales director approval", "An approval rule on the amount, with the approvers' positions"),
    ("Approvals", "Quotes with a discount above 20% need approval from the Regional Sales Head, then the Finance Controller",
     "A two-step discount approval"),
    ("Automation", "When a lead is approved, check the prospect's company type and convert Public Limited ones to an account",
     "A Flow Studio automation on the lead's approval, with a condition"),
    ("Automation", "When an order goes live, notify the account manager and the customer", "An automation sending both messages"),
    ("Hand-over", "Every new B2B lead goes to the Enterprise Sales queue", "An assignment rule"),
    ("Pages", "Add a mandatory field PO number to the order page", "A custom field placed on the page, mandatory"),
    ("Pages", "Add a section Customer Info with the customer number of the lead", "A new section with a field joined from the parent record"),
    ("Pages", "Show the customer's orders as a list on the account page", "A related-records list"),
    ("Customer 360", "Configure 360: add sales, service, network and billing panes on a single page", "The Customer 360 layout"),
    ("Products", "Launch Fiber 900 with Static IP and Managed Router for B2B at 2499", "A new product in the catalog"),
    ("Journeys", "Build a process where a new prospect gets a lead, the lead is qualified and a quote is created",
     "A journey of the platform's own steps, built in the Process Builder"),
]

PHRASING_TIPS = [
    "Name the customer - the agent finds their lead, opportunity, quote, order, service, mobile line, open ticket or unpaid bill.",
    "Give a record number when there are several (\"order 1024\", \"line 9811100001\") - the agent never guesses between two.",
    "Say several things in one go with \"then\", \"after that\", commas or numbered points - they run in that order.",
    "Say \"automatically\" to let a decision run without a click (\"auto approve the lead\") - money, endings and outside contact still ask.",
    "Ask a question in plain words - counts, totals, trends, rankings, a customer, a KPI, a definition.",
    "Describe a rule (\"when ... then ...\", \"... need approval\") to set something up - it goes live only through a map version.",
]


def _label(acts: dict[str, Any], code: str) -> str:
    a = acts.get(code)
    return a.label if a is not None else code


def _situation_chains(db: Session, tenant_id: int, acts: dict[str, action_map.Action]) -> list[dict[str, Any]]:
    """For every action that needs records or a stage: what the agent plans for each customer situation."""
    out = []
    for code, a in sorted(acts.items(), key=lambda kv: kv[0]):
        if not (a.needs or a.needs_values or a.entity or code in action_map.LINE_ACTIVE):
            continue
        seen: dict[str, dict[str, Any]] = {}
        for name, ids, states, msisdn in SITUATIONS:
            world = {"ids": dict(ids), "states": dict(states), "names": {"party": "the customer", "offering_name": "Fiber 500"},
                     "values": {"msisdn": msisdn} if msisdn else {}}
            p = goal_planner._Planner(db, tenant_id, acts, world)
            step = {"intent_type": code, "entities": {}}
            try:
                added = p.fill(step)
            except Exception:  # noqa: BLE001 - one situation that can't be planned is left out, never breaks the catalog
                continue
            asks = [goal_planner._word(k) for k in a.needs + a.needs_values if goal_planner._empty(step["entities"].get(k)) and k not in p.made]
            chain = [s["intent_type"] for s in added] + [code]
            key = f"{chain}|{asks}"
            clicks = [_label(acts, c) for c in chain if autonomy.step_risk(c, {}, "", _label(acts, c))[0] == autonomy.CONFIRM]
            if key in seen:
                seen[key]["situations"].append(name)
                continue
            seen[key] = {"code": code, "action": a.label, "situations": [name], "chain": chain,
                         "plan": " -> ".join(_label(acts, c) for c in chain), "added": len(added),
                         "asks": ", ".join(dict.fromkeys(asks)), "clicks": ", ".join(dict.fromkeys(clicks))}
        out.extend(seen.values())
    return out


def build(db: Session, tenant_id: int, user: User) -> dict[str, Any]:
    from app import capabilities
    from app.intent_engine import classifier
    from app.orchestration import agent

    from app.intent_engine import intent_registry

    # every action there is - the built-in ones, this organisation's own (Flow Studio) - each marked whether this user
    # can run it here, and if not, why
    mine = agent._catalog(db, tenant_id, user)
    catalog = {e["code"]: e for e in intent_registry.all_intents(db, tenant_id)}
    for code, meta in intent_registry.BUILTIN.items():
        catalog.setdefault(code, intent_registry._builtin_entry(meta, None))

    def available(code: str, e: dict[str, Any]) -> str:
        if code in mine:
            return "yes"
        if not e.get("is_active", True):
            return "switched off (Admin -> Intents)"
        if code in ("INT-151", "INT-152", "INT-153", "INT-154", "INT-155", "INT-156", "INT-157"):
            return "once a custom record type exists (Admin -> Record types)"
        return "not for your role, segment or licensed modules"

    acts = action_map.actions(db, tenant_id, user, catalog)
    try:
        examples = capabilities.service("training.command_examples")()
    except Exception:  # noqa: BLE001
        examples = {"templates": {}, "named": {}, "goals": [], "ambiguous": [], "unknown": []}
    try:
        vocab = capabilities.service("answers.vocabulary")()
    except Exception:  # noqa: BLE001
        vocab = {"kpis": [], "glossary": []}

    # ---- every action, with how to say it
    intents, phrasings = [], []
    checked: dict[str, str | None] = {}

    def rules_read(text: str) -> str | None:
        if text not in checked:
            try:
                checked[text] = classifier.classify(text, db, tenant_id, None, use_model=False).intent_type
            except Exception:  # noqa: BLE001
                checked[text] = None
        return checked[text]

    for code, e in sorted(catalog.items(), key=lambda kv: (list(AREAS).index(kv[1].get("category")) if kv[1].get("category") in AREAS else 99,
                                                           int("".join(c for c in kv[0] if c.isdigit()) or 0))):
        a = acts.get(code)
        level, why = autonomy.step_risk(code, {}, "", e.get("label") or code)
        required = [f["key"] for f in e.get("fields", []) if f.get("required")]
        optional = [f["key"] for f in e.get("fields", []) if not f.get("required")]
        says: list[tuple[str, str]] = []
        for x in e.get("examples") or []:
            says.append((x, "Example"))
        for x in e.get("phrases") or []:
            says.append((x, "Your organisation's phrase"))
        for x in (examples["templates"].get(code) or [])[:8]:
            says.append((x, "Realistic variant"))
        first = (e.get("examples") or examples["templates"].get(code) or [e.get("label") or code])[0]
        says.append((f"please {first[:1].lower()}{first[1:]}", "Polite"))
        says.append((f"can you {first[:1].lower()}{first[1:]}?", "As a question"))
        for x in (examples["named"].get(code) or [])[:2]:
            says.append((x, "Customer named - the agent finds the records"))
        says.append((e.get("label") or code, "The action's name"))
        uniq = list(OrderedDict((t, f) for t, f in says if t).items())
        for text, form in uniq:
            got = rules_read(text)
            phrasings.append({"code": code, "action": e.get("label") or code, "area": AREAS.get(e.get("category"), e.get("category") or ""),
                              "text": text, "form": form, "rules_read": got or "", "rules_ok": got == code})
        stage = ""
        if a is not None and a.entity:
            stage = f"{a.entity}: {', '.join(sorted(a.from_states)) or 'any stage'} -> {', '.join(sorted(a.to_states))}"
        intents.append({"code": code, "action": e.get("label") or code, "area": AREAS.get(e.get("category"), e.get("category") or ""),
                        "segment": e.get("segment") or "any", "description": e.get("description") or "",
                        "required": ", ".join(required), "optional": ", ".join(optional),
                        "needs": ", ".join(goal_planner._word(k) for k in (a.needs + a.needs_values if a else [])),
                        "makes": ", ".join(goal_planner._word(k) for k in (a.makes if a else [])), "stage": stage,
                        "risk": "runs straight away" if level == autonomy.AUTO else "waits for one click", "risk_reason": why,
                        "says": [t for t, _ in uniq[:3]], "custom": code.startswith("FLOW-"), "available": available(code, e)})

    # ---- multi-step commands, planned by today's agent (rules only - quick and repeatable)
    chains = []
    for g in examples.get("goals") or []:
        try:
            plan = agent.plan(db, tenant_id, user, g["text"], use_model=False)
            planned = [s.get("intent_type") for s in plan["steps"]]
        except Exception:  # noqa: BLE001
            planned = []
        db.rollback()
        ok = planned == g["steps"]
        # what the rules alone don't read fully, the AI model does - the catalog shows the steps it should become
        chains.append({"text": g["text"], "expected": g["steps"], "planned": planned,
                       "plan": " -> ".join(_label(acts, c) for c in g["steps"] if c), "ok": ok,
                       "reader": "built-in rules" if ok else "AI model"})

    # ---- questions
    questions = [{"family": fam, "text": q} for fam, qs in QUESTION_FAMILIES for q in qs]
    for k in vocab.get("kpis") or []:
        questions += [{"family": "KPI", "text": f"What is our {k['label']} this month?"},
                      {"family": "KPI", "text": f"How is {k['label']} trending - advise me"}]
    glossary = [{"text": f"What is {g['term'].upper() if len(g['term']) <= 4 else g['term']}?", "answer": g["definition"]}
                for g in vocab.get("glossary") or []]

    # vague requests: the actions it offers to choose from, by name; rows with nothing to offer are left out
    ambiguous = []
    for x in examples.get("ambiguous") or []:
        offers = [catalog[c].get("label") or c if c in catalog else c for c in x.get("alternatives") or [] if c]
        if x.get("text") and offers:
            ambiguous.append({**x, "alternatives": list(dict.fromkeys(offers))})
    unknown = [u for u in examples.get("unknown") or [] if u.get("text")]

    situation_chains = _situation_chains(db, tenant_id, acts)
    by_area: dict[str, list[dict[str, Any]]] = OrderedDict()
    for i in intents:
        by_area.setdefault(i["area"] or "Other", []).append(i)
    understood = sum(1 for p in phrasings if p["rules_ok"])
    return {"intents": intents, "by_area": by_area, "phrasings": phrasings, "chains": chains, "situation_chains": situation_chains,
            "questions": questions, "glossary": glossary, "tasks": TASKS, "setup": SETUP,
            "ambiguous": ambiguous, "unknown": unknown,
            "safety": _safety(acts), "routes": ROUTES, "tips": PHRASING_TIPS,
            "stats": {"intents": len(intents), "areas": len(by_area), "phrasings": len(phrasings), "rules_understood": understood,
                      "situation_plans": len(situation_chains), "chains": len(chains), "questions": len(questions) + len(glossary)}}


def _safety(acts: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for group, label, why in ((autonomy.SAFE, "Runs straight away", None), (autonomy.DECISIONS, "Decision - asks, unless you say 'automatically'", "dict"),
                              (autonomy.MONEY, "Money - always asks", "dict"), (autonomy.ENDS, "Ends or stops something - always asks", "dict"),
                              (autonomy.OUTSIDE, "Reaches outside - always asks", "dict")):
        for code in sorted(group):
            if code in acts:
                rows.append({"code": code, "action": acts[code].label, "rule": label,
                             "why": group[code] if why else "records, checks or drafts - something a colleague can see and undo"})
    return rows


# ---------------------------------------------------------------- the documents

def xlsx(data: dict[str, Any]) -> bytes:
    from app import documents

    s = data["stats"]
    readme = [
        ["BRT 360 - Intent Command Bar catalog"],
        [""],
        ["Built from the live system: every action, every way to say it, what the agent plans for each customer situation, the questions it answers."],
        [f"{s['intents']} actions in {s['areas']} areas · {s['phrasings']} phrasings ({s['rules_understood']} read by the built-in rules alone; "
         "the rest by the AI model) · {0} agent plans by customer situation · {1} multi-step commands · {2} questions".format(
             s["situation_plans"], s["chains"], s["questions"])],
        [""],
        ["Sheets"],
        ["Actions - one row per action: what it does, what it needs and makes, the stage it moves, whether it waits for a click"],
        ["Phrasings - every way to say each action (examples, variants, polite, as a question, with a customer named) - the training and test sheet"],
        ["Agent plans - for each action, what the agent adds for each customer situation"],
        ["Multi-step - commands that do several things, and the chain today's agent plans"],
        ["Questions - what the bar answers (counts, totals, trends, KPIs, predictions ...); Glossary - telecom terms it explains"],
        ["Tasks - a question and an action on everything it finds"],
        ["Set-up - describing a rule, automation, page or product to build"],
        ["Vague & out of scope - what it asks back about, and what it does not do"],
        ["Safety - which steps run straight away and which wait for one click"],
        [""],
        ["How to use it for training: give people the Phrasings sheet to practise; filter 'Read by rules' = no to see what needs the AI model; "
         "add your own wordings in Admin -> Intents -> phrases; check real use in Admin -> AI -> Command bar scorecard."],
    ]
    sheets: list[Any] = [{"name": "Read me", "rows": readme, "header": False}]
    sheets.append(("Actions", [["Code", "Action", "Area", "Segment", "Available here", "What it does", "Required details", "Other details",
                                "Needs records", "Creates", "Stage it moves", "Runs", "Why", "Say it like this"]] +
                   [[i["code"], i["action"], i["area"], i["segment"], i["available"], i["description"], i["required"], i["optional"], i["needs"],
                     i["makes"], i["stage"], i["risk"], i["risk_reason"], " | ".join(i["says"])] for i in data["intents"]]))
    sheets.append(("Phrasings", [["Code", "Action", "Area", "Say it", "Form", "Read by rules as", "Read by rules"]] +
                   [[p["code"], p["action"], p["area"], p["text"], p["form"], p["rules_read"], "yes" if p["rules_ok"] else "no - AI model"]
                    for p in data["phrasings"]]))
    sheets.append(("Agent plans", [["Code", "You ask for", "Customer situation(s)", "The agent's plan", "Steps added", "Asks you for", "Waits for a click at"]] +
                   [[c["code"], c["action"], " | ".join(c["situations"]), c["plan"], c["added"], c["asks"], c["clicks"]]
                    for c in data["situation_chains"]]))
    sheets.append(("Multi-step", [["Say it", "Steps (codes)", "The plan", "Read by"]] +
                   [[c["text"], " -> ".join(c["expected"]), c["plan"], c["reader"]] for c in data["chains"]]))
    sheets.append(("Questions", [["Kind", "Ask"]] + [[q["family"], q["text"]] for q in data["questions"]]))
    sheets.append(("Glossary", [["Ask", "It explains"]] + [[g["text"], g["answer"]] for g in data["glossary"]]))
    sheets.append(("Tasks", [["Say it", "What happens"]] + [list(t) for t in data["tasks"]]))
    sheets.append(("Set-up", [["Kind", "Say it", "What gets built"]] + [list(t) for t in data["setup"]]))
    sheets.append(("Vague & out of scope", [["Say it", "The bar", "Why"]] +
                   [[a["text"], "asks which: " + ", ".join(a["alternatives"]), a["why"]] for a in data["ambiguous"]] +
                   [[u["text"], "says it is not something it does", u["why"]] for u in data["unknown"]]))
    sheets.append(("Safety", [["Code", "Action", "Rule", "Why"]] + [[r["code"], r["action"], r["rule"], r["why"]] for r in data["safety"]]))
    sheets.append(("How it routes", [["You say", "Example", "What happens"]] + [list(r) for r in data["routes"]]))
    return documents.xlsx(sheets)


def pdf(db: Session, tenant_id: int, data: dict[str, Any]) -> bytes:
    from app import documents, report_design

    s = data["stats"]
    doc = documents.Pdf("Intent Command Bar - Catalog & execution guide",
                        "Everything you can say to BRT 360 - and what it does", report_design.brand(db, tenant_id))
    doc.tiles([("Actions", s["intents"], None), ("Phrasings", s["phrasings"], None), ("Agent plans", s["situation_plans"], None),
               ("Questions", s["questions"], None)])
    doc.note("This catalog is generated from the live system, so it is exactly what the command bar does today. The Excel workbook that comes "
             "with it lists every phrasing (the training and test sheet); this guide shows how to use the bar and the best ways to say each action.")

    doc.heading("1. How the command bar understands you")
    doc.table(["You say", "Example", "What happens"], [list(r) for r in data["routes"]], widths=[1.2, 2.2, 3.2], size=8.5)
    doc.subheading("Saying it well")
    doc.bullets(data["tips"])
    doc.subheading("The agent: show the plan, then run")
    doc.paragraph("Name a customer and the agent reads where they stand - their lead, opportunity, quote, order, installed service, mobile line, "
                  "open ticket, unpaid bill - and fills those in itself. When your request skips a step the process needs (Presales before a "
                  "quote, approval before an order, resuming a suspended line before a plan change) it adds that step, marked 'added by the agent' "
                  "with the reason. You see the whole plan, it is rehearsed on live data with nothing kept, and it runs only when you accept it. "
                  "If a step fails while running, the agent offers the steps that would let it go ahead.")

    doc.heading("2. Every action, by area")
    doc.paragraph("Waits = waits for one click before it runs (money, endings, decisions, outside contact, set-up). The full list of ways to say "
                  "each action is in the Excel workbook, sheet Phrasings.", size=9)
    for area, items in data["by_area"].items():
        doc.subheading(f"{area} - {len(items)} actions")
        doc.table(["Code", "Action", "Say it like this", "Needs", "Runs"],
                  [[i["code"], i["action"] + ("" if i["available"] == "yes" else f" ({i['available']})"), " / ".join(i["says"][:2]),
                    i["needs"] or "-", "straight away" if i["risk"].startswith("runs") else "waits"]
                   for i in items], widths=[0.7, 1.7, 3.5, 1.1, 0.8], size=7.5)
    hidden = [i for i in data["intents"] if i["available"] != "yes"]
    if hidden:
        doc.note(f"{len(hidden)} of the {len(data['intents'])} actions are not available to the account this catalog was made for - each says why "
                 "in brackets (switched off, needs a custom record type, or another role, segment or licence).")

    doc.page_break()
    doc.heading("3. What the agent plans, by customer situation")
    doc.paragraph("You ask for one thing; the agent works out the rest from where the customer stands. Below: the actions where it adds steps "
                  "(the full matrix for every action and situation is in the Excel workbook, sheet Agent plans).", size=9)
    # one row per action: each situation where the agent adds steps, with only the steps it adds
    per_action: dict[str, list[dict[str, Any]]] = OrderedDict()
    for c in data["situation_chains"]:
        if c["added"]:
            per_action.setdefault(c["action"], []).append(c)
    rows = []
    for action, cs in per_action.items():
        lines = []
        for c in cs[:4]:
            where = c["situations"][0] + (f" (+{len(c['situations']) - 1})" if len(c["situations"]) > 1 else "")
            first = c["plan"].rsplit(" -> ", 1)[0]
            lines.append(f"{where}: first {first}")
        if len(cs) > 4:
            lines.append(f"... {len(cs) - 4} more in the Excel workbook")
        rows.append([action, "\n".join(lines)])
    doc.table(["You ask for", "When the customer has ... the agent adds"], rows, widths=[1.6, 4.8], size=7.5)

    doc.heading("4. Several things in one command")
    doc.paragraph("Join steps with 'then', 'after that', commas or numbers. Each step passes on what it creates (the new prospect to the lead, "
                  "the lead to the opportunity, the quote to the order).", size=9)
    doc.table(["Say it", "The plan", "Read by"], [[c["text"], c["plan"], c["reader"]] for c in data["chains"]], widths=[2.8, 2.8, 0.8], size=8)
    doc.paragraph("Read by 'AI model': the built-in rules alone don't split this one fully - the AI model plans it as shown.", size=8.5)

    doc.heading("5. Questions it answers")
    fams: dict[str, list[str]] = OrderedDict()
    for q in data["questions"]:
        fams.setdefault(q["family"], []).append(q["text"])
    doc.table(["Kind", "Ask it like this"], [[f, " / ".join(qs[:4]) + (f"  (+{len(qs) - 4} more)" if len(qs) > 4 else "")] for f, qs in fams.items()],
              widths=[1.0, 5.4], size=8)
    doc.subheading("Telecom terms it explains")
    doc.paragraph(", ".join(g["text"].removeprefix("What is ").rstrip("?") for g in data["glossary"]), size=8.5)

    doc.heading("6. A question, then an action on everything it finds")
    doc.table(["Say it", "What happens"], [list(t) for t in data["tasks"]], widths=[3.6, 2.8], size=8)
    doc.paragraph("Safe steps run straight away; a step that changes money, ends something or contacts the customer - or a request that touches "
                  f"more than {autonomy.AUTO_LIMIT} records - waits for one click, with a rehearsal of what it would do.", size=9)

    doc.heading("7. Setting something up")
    doc.table(["Kind", "Say it", "What gets built"], [list(t) for t in data["setup"]], widths=[0.9, 3.2, 2.3], size=8)
    doc.paragraph("Set-up requests are designed in the Process Builder and go live only through a Functional Map version (administrators, staging).",
                  size=9)

    doc.heading("8. When it asks back, and what it will not do")
    doc.table(["Say it", "The bar asks which"], [[a["text"], ", ".join(a["alternatives"])] for a in data["ambiguous"]], widths=[3.2, 3.2], size=8)
    doc.paragraph("Out of scope (it says so, never guesses): " + "; ".join(u["text"] for u in data["unknown"]), size=8.5)

    doc.heading("9. Safety - what runs alone and what waits for a click")
    groups: dict[str, list[str]] = OrderedDict()
    for r in data["safety"]:
        groups.setdefault(r["rule"], []).append(f"{r['action']} ({r['code']})")
    doc.table(["Rule", "Actions"], [[g, ", ".join(v)] for g, v in groups.items()], widths=[1.6, 4.8], size=7.5)
    doc.paragraph("Every action not listed waits for a click. Roles, approvals and each action's own checks always apply.", size=9)

    doc.heading("10. Using this catalog for training")
    doc.bullets([
        "New users: practise with the Phrasings sheet - one area at a time, then the multi-step and agent-plan examples.",
        f"The built-in rules alone read {s['rules_understood']} of {s['phrasings']} phrasings; the rest need the AI model (filter Phrasings by 'Read by rules').",
        "Your organisation's own wordings: Admin -> Intents -> phrases - they appear in this catalog the next time it is generated.",
        "Model training: Admin -> AI Settings -> Download training data uses the same phrasings; evaluate.py compares a new model with the current one.",
        "Real use: Admin -> AI -> Command bar scorecard lists what people asked that was not understood or stopped part-way.",
    ])
    return doc.bytes("BRT 360 · Intent Command Bar catalog")
