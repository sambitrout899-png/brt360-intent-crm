"""Generated chapters: business processes (Part 3), test scenarios (Part 4) and the intent reference (Appendix A),
from the live intent catalog, functional map processes and lifecycle models of the build being documented."""
import json, html, re
from process_text import P

D = str(__import__("pathlib").Path(__file__).parent / "data") + "/"
CAT = json.load(open(D + "catalog.json"))
LC = json.load(open(D + "lifecycle_next.json"))
I = {i["code"]: i for i in CAT["intents"]}
CATS = {c["key"]: c["label"] for c in CAT["categories"]}
PROCS = CAT["processes"]
ENT = {"party": "Customer / Prospect", "lead": "Lead", "opportunity": "Opportunity", "quote": "Quote", "order": "Order", "ticket": "Ticket",
       "work_order": "Work order", "proposal": "Proposal", "product_offering": "Product", "@entity_type": "Any record (the type you choose)"}
ENT_SHORT = {"party": "Customer", "lead": "Lead", "opportunity": "Opportunity", "quote": "Quote", "order": "Order"}
E = lambda s: html.escape(str(s), quote=False)


def md_inline(s):
    s = E(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\*(.+?)\*", r"<i>\1</i>", s)
    return s


# transitions owned by each intent
TRANS = {}
for ent, m in LC["models"].items():
    for t in m["transitions"]:
        TRANS.setdefault(t["intent_type"] or "INT-31", []).append((ent, t["from_state"], t["to_state"], t["action"]))
NEXT = LC["next"]


def used_in(code):
    return [p["label"] for p in PROCS if code in p["steps"]]


SRC = {
    "@regions": "Choose from your regions.", "@offerings": "Choose a product from the catalog.", "@offerings_all": "Choose any product from the catalog.",
    "@segment_offerings": "Choose a product on sale to the customer's segment.", "@segment_offerings:B2C": "Choose a consumer (B2C) product.",
    "@price_lists": "Choose a pricelist.", "@users": "Choose a user.", "@positions": "Choose a position.", "@departments": "Choose a department.",
    "@service_accounts": "Choose one of the customer's service accounts.", "@billing_accounts": "Choose one of the customer's billing accounts.",
    "@billing_profiles": "Choose one of the customer's billing profiles.", "@entity_types": "Choose the record type.",
    "@record_types": "Choose a custom record type.", "@id_providers": "Choose the identity provider.", "@order_sites": "Choose one of the order's sites.",
    "@pages": "Choose a page.", "@relationships": "Choose the relationship.",
    "@journey_msisdns": "Choose one of the free numbers the feasibility check found.", "@journey_sims": "Choose a SIM from stock.",
    "@offering_attributes:pricing": "Set the product's pricing attributes (options that change the price).",
    "@offering_attributes:technical": "Set the product's technical attributes.",
}
TYPE = {"text": "Type the value.", "textarea": "Type the text.", "number": "Enter a number.", "money": "Enter an amount.", "percent": "Enter a percentage.",
        "boolean": "Tick to switch it on.", "date": "Pick a date.", "attributes": "Set the attribute values.",
        "products": "Pick one or more products from the catalog (search by name).", "list": "Enter one or more values, separated by commas.",
        "page": "Fill the fields of the page your administrator set up.", "design": "Describe the design.", "updates": "Enter the fields to change and their new values.",
        "transition": "Choose the move."}


def what(f, fields):
    parts = []
    if f["type"] == "record":
        rt = f.get("record_type") or ""
        parts.append("Pick the record of the type chosen above - type its name, number or BRT_ID." if rt == "@entity_type"
                     else f"Pick a {ENT.get(rt, rt or 'record')} record - type its name, number or BRT_ID.")
    elif f["type"] == "picklist" and f.get("values"):
        parts.append("Choose one of: " + ", ".join(f"<code>{E(v)}</code>" for v in f["values"][:14]) + (", …" if len(f["values"]) > 14 else "") + ".")
    elif f.get("source") and f["source"] in SRC:
        parts.append(SRC[f["source"]])
    else:
        parts.append(TYPE.get(f["type"], "Enter the value."))
    if f.get("help"):
        parts.append(E(f["help"]))
    if f.get("placeholder") and f["type"] not in ("record",):
        ph = re.sub(r"^e\.g\.\s*", "", f["placeholder"])
        parts.append(f"<i>Example:</i> {E(ph)}")
    if f.get("default") not in (None, "", []) and f["type"] != "boolean":
        parts.append(f"<i>Default:</i> {E(f['default'])}")
    sw = f.get("show_when") or {}
    if sw.get("field"):
        lab = next((x["label"] for x in fields if x["key"] == sw["field"]), sw["field"])
        parts.append(f"<i>Shown only when {E(lab)} is {E(', '.join(map(str, sw.get('in', []))))}.</i>")
    return "<br>".join(parts)


def field_table(it):
    if not it["fields"]:
        return "<p class='muted'>This action needs no input.</p>"
    rows = "".join(f"<tr><td>{E(f['label'])}<small>{E(f['key'])}</small></td><td>{'Required' if f['required'] else 'Optional'}</td>"
                   f"<td>{E(f['type'])}</td><td>{what(f, it['fields'])}</td></tr>" for f in it["fields"])
    return f'<table class="fields"><thead><tr><th style="width:27%">Field</th><th>Need</th><th>Type</th><th>What to enter</th></tr></thead><tbody>{rows}</tbody></table>'


def expected(code):
    t = TRANS.get(code, [])
    moves = "; ".join(f"{ENT_SHORT.get(e, e)} <code>{E(a)}</code> → <code>{E(b)}</code>" for e, a, b, _ in t if a != "*")
    out = "<b>Expected result.</b> The result panel shows <i>Done</i>"
    out += f"; {moves}" if moves else ""
    out += "; an entry is written to the Audit Log with who ran it, what was understood, each step and every record changed."
    return out


def whats_next(code):
    n = NEXT.get(code) or []
    n = [(c, w) for c, w in n if c in I]
    if not n:
        return ""
    return "<p class='expect'><b>What's next.</b> " + "; ".join(f"{E(I[c]['label'])} ({c}) - {E(w)}" for c, w in n) + ".</p>"


def procedure(code, n=None, process=None):
    it = I[code]
    req = sum(1 for f in it["fields"] if f["required"])
    ex = it["examples"][0] if it["examples"] else it["label"]
    title = (f"Step {n}: " if n else "") + f"{E(it['label'])} ({code})"
    target = ENT.get(it["target"] or "", CATS.get(it["category"], ""))
    used = used_in(code)
    roles = "Everyone with the Intent Command Bar, unless an administrator restricted it to roles or positions (<b>Admin → Intents</b>)"
    kv = (f'<table class="kv"><tbody><tr><td>Intent code</td><td><code>{code}</code></td></tr><tr><td>Area</td><td>{E(CATS.get(it["category"], it["category"]))}</td></tr>'
          f'<tr><td>Works on</td><td>{E(target)}</td></tr>' + (f'<tr><td>Used in</td><td>{E(", ".join(used))}</td></tr>' if used else "") +
          f'<tr><td>Who can run it</td><td>{roles}</td></tr></tbody></table>')
    by = (f"<li>Or, without typing: on the Intent Command Bar choose <b>All actions → By process → {E(process)}</b> and click the card <b>{E(it['label'])}</b>.</li>"
          if process else f"<li>Or, without typing: on the Intent Command Bar choose <b>All actions → By area → {E(CATS.get(it['category'], ''))}</b> and click the card <b>{E(it['label'])}</b>.</li>")
    need = ("The form needs no input." if not it["fields"] else
            f"Complete the form. {'The' if req else 'No field is required;'} {str(req) + (' required field is' if req == 1 else ' required fields are') + ' marked * and listed under <b>Still needed</b> until filled.' if req else 'fill what applies.'} Open <b>Optional details</b> for the rest. Use the table below for each field.")
    steps = (f'<ol class="steps"><li>Open the command bar: click <b>Ask BRT 360 or run an action…</b> in the header, or press <kbd>Ctrl</kbd>+<kbd>K</kbd> from any page.</li>'
             f'<li>Type the request in your own words and press <kbd>Enter</kbd>, for example: <span class="say">{E(ex)}</span>. The drawer opens <b>{E(it["label"])}</b> with every value it understood already filled in.</li>'
             f'{by}<li>{need}</li>'
             f'<li>Optional but recommended: click <b>Preview impact</b>. The action is rehearsed on your live data and everything is rolled back. Click <b>Close</b>.</li>'
             f'<li>Click <b>Run</b> and read the outcome (<i>Done</i>, <i>Needs your input</i>, <i>Not done</i> or <i>Done, but could not be verified</i>), the records it touched and <b>What\'s next</b>.</li></ol>')
    return (f'<div class="step"><h4 class="proc" id="int-{code}">{title}</h4><p>{E(it["description"])}</p>{kv}{steps}{field_table(it)}'
            f'<p class="expect">{expected(code)}</p>{whats_next(code)}</div>')


def flow(steps):
    parts = []
    for k, c in enumerate(steps, 1):
        cls = "s n" if int(c.split("-")[1]) >= 159 else "s"
        parts.append(f'<span class="{cls}">{k}. {E(I[c]["label"])}</span>')
    return '<div class="flow">' + '<span class="a">›</span>'.join(parts) + "</div>"


def state_table(steps):
    rows = []
    for c in steps:
        for e, a, b, act in TRANS.get(c, []):
            if a == "*":
                continue
            rows.append(f"<tr><td>{E(I[c]['label'])} ({c})</td><td>{ENT_SHORT.get(e, e)}</td><td><code>{a}</code></td><td><code>{b}</code></td></tr>")
    if not rows:
        return None
    return '<table class="plain"><thead><tr><th>Step</th><th>Record</th><th>From</th><th>To</th></tr></thead><tbody>' + "".join(dict.fromkeys(rows)) + "</tbody></table>"


NEW_PROCS = {"b2c_fixed_prepaid", "b2c_fixed_postpaid", "b2c_mobile_prepaid", "b2c_mobile_postpaid", "product_master"}
CHANGED_PROCS = {"b2c", "assurance", "b2b_sto", "inlife", "accounts", "fulfilment"}


def process_chapters():
    """[(title, eyebrow, html, sections, badge)]"""
    out = []
    for p in PROCS:
        t = P[p["key"]]
        secs = []
        h = []
        def sec(title, body):
            secs.append(title); h.append(("SEC", title, body))
        sec("Overview", f'<table class="kv"><tbody><tr><td>Process key</td><td><code>{p["key"]}</code> · {len(p["steps"])} steps</td></tr>'
                        f'<tr><td>Who is involved</td><td>{md_inline(t["who"])}</td></tr><tr><td>Before you begin</td><td>{md_inline(t["before"])}</td></tr></tbody></table>')
        sec("Process flow", flow(p["steps"]) + f'<p>On the Intent Command Bar choose <b>All actions → By process → {E(p["label"])}</b> to see these steps as numbered cards. '
            "Administrators can change the steps and the links between them in <b>Admin → Functional Map</b>; your organization's flow may therefore differ.</p>"
            + ('<p class="muted">Steps shaded lighter are intents added in this release.</p>' if any(int(c.split("-")[1]) >= 159 for c in p["steps"]) else ""))
        st = state_table(p["steps"])
        if st:
            sec("State changes in this process", st)
        if t.get("rules"):
            sec("Business rules to know", "<ul>" + "".join(f"<li>{md_inline(r)}</li>" for r in t["rules"]) + "</ul>")
        sec("Step-by-step procedures", "".join(procedure(c, k, p["label"]) for k, c in enumerate(p["steps"], 1)))
        badge = "new" if p["key"] in NEW_PROCS else ("upd" if p["key"] in CHANGED_PROCS else "")
        out.append(("Process: " + p["label"], md_inline(t["intro"]), h, badge, p["key"]))
    return out


def scenario_chapter():
    """Sections: one per process, a test table each."""
    secs = []
    for p in PROCS:
        key = re.sub(r"[^A-Z0-9]", "", p["key"].upper())[:9]
        rows = []
        for k, c in enumerate(p["steps"], 1):
            it = I[c]
            req = [f["label"] for f in it["fields"] if f["required"]]
            moves = "; ".join(f"{ENT_SHORT.get(e, e)} {a} → {b}" for e, a, b, _ in TRANS.get(c, []) if a != "*")
            exp = "Status Done" + (f"; {moves}" if moves else "; records created / updated as described") + "; audit entry written."
            neg = (f"Run without {req[0]}: <i>Needs your input</i>, nothing changed." if req else "Preview impact: nothing kept after rehearsal.")
            rows.append(f"<tr><td>TC-{key}-{k:02d}</td><td><b>{E(it['label'])}</b><br><code>{c}</code></td><td>"
                        + (f"<i>Required:</i> {E(', '.join(req))}<br>" if req else "") + f'<span class="say">{E(it["examples"][0])}</span></td><td>{exp}</td><td>{neg}</td></tr>')
        t = P[p["key"]]
        body = (f'<p><b>Objective.</b> Verify the {E(p["label"])} process end to end. <b>Preconditions.</b> {md_inline(t["before"])}</p>'
                '<table class="scen"><thead><tr><th>Case</th><th style="width:20%">Action</th><th style="width:26%">Input / example</th><th>Expected result</th><th style="width:19%">Negative check</th></tr></thead><tbody>'
                + "".join(rows) + "</tbody></table>")
        secs.append((f"TS-{key}: {p['label']}", body))
    return secs


def appendix_a():
    inproc = {c for p in PROCS for c in p["steps"]}
    secs = []
    rows = "".join(f"<tr><td style='white-space:nowrap'><a href='#int-{c}'>{c}</a></td><td>{E(i['label'])}{' <span class=\"badge\">New</span>' if int(c.split('-')[1]) >= 159 else ''}</td>"
                   f"<td>{E(CATS.get(i['category'], ''))}</td><td>{E(', '.join(used_in(c)) or '-')}</td></tr>"
                   for c, i in sorted(I.items(), key=lambda x: int(x[0].split('-')[1])))
    secs.append(("Summary of all intents", f"<p>Every built-in intent in this release ({len(I)} in all), with its area and the processes that use it. Intents used in a process are described step by step in that process's chapter in Part 3; the others follow below, by area.</p>"
                 f'<table class="plain"><thead><tr><th>Code</th><th>Intent</th><th>Area</th><th>Used in</th></tr></thead><tbody>{rows}</tbody></table>'))
    by = {}
    for c, i in I.items():
        if c not in inproc:
            by.setdefault(i["category"], []).append(c)
    for cat, codes in by.items():
        codes.sort(key=lambda x: int(x.split("-")[1]))
        secs.append((f"{CATS.get(cat, cat)} - intents outside the standard processes", "".join(procedure(c) for c in codes)))
    return secs


def lifecycle_tables():
    out = []
    for ent, label in [("party", "Customer / Prospect"), ("lead", "Lead"), ("opportunity", "Opportunity"), ("quote", "Quote"), ("order", "Order")]:
        m = LC["models"][ent]
        rows = "".join(f"<tr><td><code>{t['from_state']}</code></td><td><code>{t['to_state']}</code></td><td>{E(t['action'])}</td>"
                       f"<td>{E(I.get(t['intent_type'] or 'INT-31', {}).get('label', ''))} ({t['intent_type'] or 'INT-31'})</td></tr>" for t in m["transitions"])
        out.append(f"<h3>{label}</h3><p>States: " + ", ".join(f"<code>{s['code']}</code>" for s in m["states"]) + ".</p>"
                   f'<table class="plain"><thead><tr><th>From</th><th>To</th><th>Move</th><th>Done by</th></tr></thead><tbody>{rows}</tbody></table>')
    return "".join(out)
