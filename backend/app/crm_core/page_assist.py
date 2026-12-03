"""The Page Designer's assistant: an admin's words -> page ops (crm_core/page_service.ops_on_layout applies them).

How a request is understood:
1. It is cut into steps - numbered or bulleted lists ("1- ... 2- ..."), lines, ";", sentences, "then", and "... and <verb> ...".
2. Each step is read with what the earlier steps set up: a section just added is where the next fields go ("add a section
   Customer Info; add a field Customer No ..."), "it" is the field just added or named.
3. Relationship words are resolved against the record's ER model - "the customer number of the lead" on an opportunity
   is Opportunity -> Lead -> Customer : BRT ID - by matching every word to a step of a join path or to the field.
4. The tenant's AI model, when there is one, is asked whenever the built-in reader leaves anything not understood; its
   answer is checked against the page and the ER model, and sent back once with the problems to fix.
5. Every plan is validated (fields, join paths, relations, sections, intents) before it is shown; what can't be done is
   said in words with the closest things that can. Questions ("what can I show from the lead?") are answered.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field as dc_field
from typing import Any

from sqlalchemy.orm import Session

# ---------------------------------------------------------------- words

_STOP = {"the", "a", "an", "of", "from", "on", "in", "its", "their", "his", "her", "s", "field", "fields", "value", "values", "to", "for",
         "this", "that", "it", "record", "records", "page", "show", "display", "shows", "displays", "bring", "pull", "with", "and", "me",
         "please", "also", "new", "as", "is", "be", "which", "whose", "our", "linked", "related", "parent", "via", "through", "get",
         "fetch", "add", "include", "put", "here", "there", "read", "only", "readonly", "copy", "same", "data", "info", "information",
         "details", "detail", "column", "showing", "shown", "displaying", "displayed", "taken", "over", "where", "whose", "who"}
_WORD_SYN = {"no": "number", "num": "number", "nr": "number", "nos": "number", "ref": "reference", "qty": "quantity", "amt": "amount",
             "mob": "mobile", "tel": "phone", "telephone": "phone", "addr": "address", "org": "company", "organisation": "company",
             "organization": "company", "cust": "customer", "acct": "account", "opp": "opportunity", "oppty": "opportunity",
             "deal": "opportunity", "quotation": "quote", "client": "customer", "gst": "gstin", "e": "", "mail": "email", "id": "id"}
_ENTITY_SYN = {"party": {"customer", "account", "prospect", "party", "company"}, "opportunity": {"opportunity"}, "lead": {"lead", "enquiry"},
               "quote": {"quote"}, "order": {"order"}, "billing_profile": {"billing", "profile"}, "address": {"address"},
               "premise": {"premise", "site"}, "contact": {"contact", "person"}, "ticket": {"ticket", "case", "complaint"},
               "work_order": {"work", "job"}, "asset": {"asset", "service", "subscription"}}
_GENERIC_ID = {"number", "id", "reference", "code", "identifier", "brt"}
_VERBS = r"(?:add|show|make|mark|put|move|hide|remove|drop|rename|list|include|set|create|display|place|lay|give|publish|insert|change|take|switch|bring|pull)"


def _word(w: str) -> str:
    w = _WORD_SYN.get(w, w)
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    return w


def tokens(text: Any) -> set[str]:
    t = re.sub(r"['’]s\b", " ", str(text or "").lower())
    t = re.sub(r"\(.*?\)", lambda m: " " + m.group(0)[1:-1] + " ", t)
    return {w for w in (_word(x) for x in re.split(r"[^a-z0-9#]+", t.replace("#", " number "))) if w and w not in _STOP}


def _field_tokens(f: dict[str, Any]) -> set[str]:
    out = tokens(f.get("label")) | tokens(str(f.get("key") or "").replace("_", " ").replace(".", " "))
    if f.get("key") in ("brt_id", "number"):
        out |= _GENERIC_ID
    return out


# ---------------------------------------------------------------- the ER model, resolved from words


def _paths(db: Session, tenant_id: int, entity_type: str, memo: dict) -> list[dict[str, Any]]:
    if "paths" not in memo:
        from app.crm_core import joined_fields

        try:
            memo["paths"] = joined_fields.explore(db, tenant_id, entity_type)["paths"]
        except Exception:  # noqa: BLE001 - a record with no relationships joins nothing
            memo["paths"] = []
    return memo["paths"]


def _relations(db: Session, tenant_id: int, entity_type: str, memo: dict) -> list[dict[str, Any]]:
    if "relations" not in memo:
        from app.crm_core import page_er

        try:
            memo["relations"] = page_er.relations(db, tenant_id, entity_type)
        except Exception:  # noqa: BLE001
            memo["relations"] = []
    return memo["relations"]


def _step_tokens(p: dict[str, Any]) -> tuple[set[str], set[str]]:
    steps: set[str] = set()
    for name in str(p.get("path_label") or "").split(" → "):
        steps |= tokens(name)
    for t in p.get("targets") or [p.get("target")]:
        steps |= _ENTITY_SYN.get(t, set()) | tokens(str(t).replace("_", " ").removeprefix("x "))
    last = tokens(p.get("target_label")) | _ENTITY_SYN.get(p.get("target"), set())
    return steps, last


def resolve_join(db: Session, tenant_id: int, entity_type: str, phrase: str, memo: dict) -> dict[str, Any] | None:
    """The best (path, field) for words like "the customer number of the lead": every word must name a step of the
    path or the field, at least one names a step. Returns {"via", "field", "label", "path_label", "score"} or None."""
    words = tokens(phrase)
    if not words:
        return None
    best: tuple[float, dict[str, Any]] | None = None
    for p in _paths(db, tenant_id, entity_type, memo):
        steps, last = _step_tokens(p)
        for f in p["fields"]:
            ft = _field_tokens(f)
            on_field = words & ft
            on_steps = words & steps
            if words - ft - steps or not on_steps:
                continue  # every word names the field or a record on the way, and at least one names a record
            if not (on_field - on_steps) and f["key"] not in ("name", "number"):
                continue  # "show the customer" = the customer's name; "source of the lead" = Lead source
            extras = [t for t in tokens(f["label"]) if t not in words and t not in _GENERIC_ID]
            score = 3 * len(on_field) + 2 * len(on_steps - on_field) + (1 if words & last else 0) - 0.5 * p["level"] - 0.3 * len(extras)
            score -= 2 if f["key"].startswith("sys_") or "." in f["key"] else 0
            score -= 2.5 * len(p.get("filled_by_users") or [])  # a link users fill in is often empty - the built-in path wins
            score += 0.5 if f["key"] == "brt_id" and on_field <= _GENERIC_ID else 0
            score += 1 if tokens(f["label"]) and tokens(f["label"]) <= words else 0
            if best is None or score > best[0]:
                best = (score, {"via": p["via"], "field": f["key"], "path_label": p["path_label"], "target_label": p["target_label"],
                                "field_label": f["label"], "label": f"{p['target_label']}: {f['label']}", "score": score})
    return best[1] if best else None


def _relation_of(db: Session, tenant_id: int, entity_type: str, ref: Any, memo: dict) -> dict[str, Any] | None:
    rels = _relations(db, tenant_id, entity_type, memo)
    text = str(ref or "").strip()
    found = next((r for r in rels if r["key"] == text), None)
    if found:
        return found
    words = tokens(text)
    scored = [(len(words & (tokens(r["label"]) | tokens(r["entity_label"]))), r) for r in rels]
    scored = [x for x in scored if x[0] and x[0] >= len(words) - 1]
    return max(scored, key=lambda x: x[0])[1] if scored else None


def _match_field(text: Any, fields: list[dict[str, Any]], extra: set[str] | None = None) -> str | None:
    """A field of the page by key, label or words (none when unsure)."""
    from app.crm_core import page_service

    raw = str(text or "").strip()
    if not raw:
        return None
    keys = {f["key"] for f in fields}
    if raw in keys or raw in (extra or set()):
        return raw
    found = page_service._find_field(raw, page_service._field_aliases(fields))
    if found and not found[1]:
        return found[0]
    words = tokens(raw)
    if not words:
        return None
    scored = sorted(((len(words & _field_tokens(f)) - 0.2 * len(_field_tokens(f) - words), f["key"]) for f in fields), reverse=True)
    if scored and scored[0][0] >= len(words) - 0.01 and (len(scored) == 1 or scored[1][0] < scored[0][0]):
        return scored[0][1]
    return None


def _section_of(title: Any, sections: list[str]) -> str | None:
    t = str(title or "").strip().lower()
    if not t:
        return None
    exact = next((s for s in sections if s.lower() == t), None)
    if exact:
        return exact
    words = tokens(t)
    hits = [s for s in sections if words and words <= tokens(s)] or [s for s in sections if tokens(s) and tokens(s) <= words]
    return hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------- reading the words


@dataclass
class _Ctx:
    section: str | None = None  # the section the last step added - where new fields go
    last: dict[str, Any] | None = None  # the op that last added / named a field ("make it mandatory")
    last_key: str | None = None
    sections: list[str] = dc_field(default_factory=list)


def split_steps(text: str) -> list[str]:
    t = str(text or "").replace("\r", "")
    t = re.sub(r"(?:^|(?<=\s))\(?\d{1,2}\s*[-.):]\s+(?=[A-Za-z\"“'])", "\n", t)  # 1- 2. 3) numbered steps
    t = re.sub(r"(?m)^\s*(?:[-*•●▪◦]|step\s+\d+\s*[:.-])\s*", "\n", t)
    parts = re.split(r"[;\n]+|(?<=[a-z0-9\"”')])\.\s+|\s*,?\s+(?:and\s+)?then\s+|\s*,?\s+after\s+that,?\s+|\s+also,?\s+(?=" + _VERBS + r"\b)",
                     t, flags=re.I)
    return [p.strip(" .,") for p in parts if p and p.strip(" .,")]


def _and_split(clause: str) -> list[str]:
    parts = re.split(r",?\s+and\s+(?=" + _VERBS + r"\b)|,\s+(?=" + _VERBS + r"\b)", clause, flags=re.I)
    return [p.strip(" .,") for p in parts if p.strip(" .,")]


_POLITE = re.compile(r"^(?:please|kindly|can you|could you|would you|i want(?: you)? to|i need(?: you)? to|i'd like(?: you)? to|we need to|let's|lets)\s+", re.I)
_Q = r"[\"“”'‘’]"


def _question(clause: str) -> bool:
    return clause.endswith("?") or bool(re.match(r"^(?:what|which|how|where|why|can i|could i|is there|are there|tell me|help)\b", clause, re.I))


def _answer(db: Session, tenant_id: int, entity_type: str, clause: str, fields: list[dict[str, Any]], memo: dict) -> str:
    from app.crm_core import page_service

    label = page_service.entity_label(db, tenant_id, entity_type)
    words = tokens(clause) - {"what", "which", "can", "how", "where", "why", "i", "there", "tell", "help", "do", "does", "have", "has",
                              "available", "possible", "use", "join", "relationship", "relation", "list"}
    paths = _paths(db, tenant_id, entity_type, memo)
    rels = _relations(db, tenant_id, entity_type, memo)
    for p in paths:
        steps, last = _step_tokens(p)
        if words and words & last and words - {"customer"} <= steps | last:
            names = [f["label"] for f in p["fields"] if not f["key"].startswith("sys_") and "." not in f["key"]]
            return f"From {p['path_label']} I can show: {', '.join(names[:40])}{' …' if len(names) > 40 else ''}."
    ups = ", ".join(p["path_label"] for p in paths[:12]) or "nothing above it"
    downs = ", ".join(r["label"] for r in rels[:12]) or "no lists yet"
    return (f"A {label} page can join fields from {ups} (up to {3} levels), list related {downs}, take new fields of any type, "
            "link fields to any record type, sections on tabs in 1-3 columns, buttons that run intents or flows, page events and roles. "
            "Ask e.g. “what can I show from the lead?”")


def _read_step(db: Session, tenant_id: int, entity_type: str, clause: str, fields: list[dict[str, Any]], layout: dict[str, Any],
               ctx: _Ctx, memo: dict) -> list[dict[str, Any]] | None:
    """One step's ops, or None when it isn't understood."""
    from app.crm_core import page_service

    c = _POLITE.sub("", clause.strip()).strip(" .")
    if not c:
        return []
    # a new section - and with what's in it
    if m := re.match(rf"^(?:add|create|insert|make|start)\s+(?:a\s+|an\s+|one\s+)?(?:new\s+)?(?:section|block|group|panel)\s+(?:called\s+|named\s+|titled\s+)?"
                     rf"{_Q}?(.+?){_Q}?(?:\s+(?:on|in|under)\s+(?:a\s+|the\s+)?(?:new\s+)?(?:tab\s+)?{_Q}?([^\"”']+?){_Q}?(?:\s+tab)?)?"
                     rf"(?:\s+(?:with|in)\s+(one|two|three|1|2|3)\s+columns?)?(?:\s*(?:,|with|having|containing)\s+(?:the\s+)?(?:fields?\s+)?(.+))?$", c, re.I):
        title = m.group(1).strip().strip("\"“”'").strip()
        title = title[:1].upper() + title[1:]
        op: dict[str, Any] = {"op": "add_section", "title": title}
        if m.group(2):
            op["tab"] = m.group(2).strip().title()
        if m.group(3):
            op["columns"] = {"one": 1, "two": 2, "three": 3}.get(m.group(3).lower(), m.group(3))
        ctx.section = title
        ctx.sections.append(title)
        out = [op]
        for part in re.split(r",\s*|\s+and\s+(?!(?:show|display|pull|bring|fetch)\w*\b)", m.group(4) or ""):
            part = part.strip()
            if not part:
                continue
            got = _read_step(db, tenant_id, entity_type, part if re.match(_VERBS + r"\b", part, re.I) else f"add {part}", fields, layout, ctx, memo)
            if got is None:
                return None
            out += got
        return out
    # a named field that shows something from a related record: add a field "Customer No" (and) show(ing) the customer number of the lead
    if m := re.match(rf"^(?:add|create|insert|put)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:(?:custom|joined|read-?only|derived)\s+)?(?:field|column|box)\s+"
                     rf"(?:called\s+|named\s+|labell?ed\s+)?{_Q}?(.+?){_Q}?\s*(?:,\s*|\s+)(?:and\s+|that\s+|which\s+|to\s+)?(?:will\s+|should\s+)?"
                     rf"(?:shows?|showing|displays?|displaying|pulls?|bring(?:s|ing)?|fetch(?:es|ing)?|gets?|reads?|holds?|with|from|=|comes?\s+from|"
                     rf"coming\s+from|is|being)\s+(.+)$", c, re.I):
        label, what = m.group(1).strip().strip("\"“”'"), m.group(2)
        hit = resolve_join(db, tenant_id, entity_type, what, memo)
        if hit:
            return [_joined(hit, label, ctx)]
        local = _match_field(what, fields)
        if local:
            return [_placed({"op": "show", "key": local, "section": None}, ctx)]
        return None
    # show the customer number of the lead as "Customer No"
    if m := re.match(rf"^(?:show|add|display|include|bring\s+in|pull\s+in|put)\s+(.+?)\s+(?:as|labell?ed|called|named)\s+{_Q}?(.+?){_Q}?$", c, re.I):
        hit = resolve_join(db, tenant_id, entity_type, m.group(1), memo)
        if hit and not _match_field(m.group(1), fields):
            return [_joined(hit, m.group(2).strip(), ctx)]
    # "it" = the field just added / named
    if m := re.match(r"^(?:make|mark|set|keep)\s+(?:it|this|that|this field|that field|them)\s+(.+)$", c, re.I):
        what = m.group(1).lower()
        if ctx.last is not None and ctx.last["op"].startswith("add_"):
            if re.search(r"mandatory|required|compulsory", what):
                ctx.last["mandatory"] = True
            elif re.search(r"read[- ]?only|locked", what):
                ctx.last["readonly"] = True
            elif re.search(r"optional", what):
                ctx.last["mandatory"] = False
            else:
                return None
            return []
        if ctx.last_key:
            c = f"make {ctx.last_key.replace('_', ' ')} {m.group(1)}"
    if m := re.match(r"^(?:move|put|place)\s+(?:it|this|that|them)\s+(?:to|in|into|under)\s+(?:the\s+)?(.+?)(?:\s+section)?$", c, re.I):
        if ctx.last is not None and ctx.last["op"].startswith("add_"):
            ctx.last["section"] = m.group(1).strip().title()
            return []
        if ctx.last_key:
            return [{"op": "move", "key": ctx.last_key, "section": m.group(1).strip().title()}]
    relational = page_service._relational_rule(db, tenant_id, entity_type, c, layout)
    if relational:
        out = [_placed(o, ctx) for o in relational]
        for o in out:
            if o["op"] == "add_joined_field":
                ctx.last, ctx.last_key = o, None
        return out
    element = page_service._element_rule(c)
    if element is not None:
        return [_placed(o, ctx) for o in element]
    # show / add / include <words> - a field of the page, else a field up the ER model
    if m := re.match(r"^(?:show|add|display|include|bring\s+in|pull\s+in|put)\s+(.+?)(?:\s+(?:in|on|under|into|to)\s+(?:the\s+)?([\w &/-]+?)\s+section)?$", c, re.I):
        phrase = m.group(1)
        if m.group(2):
            ctx.section = m.group(2).strip().title()
        if not re.match(r"^(?:a\s+|an\s+)?(?:new\s+)?(?:(?:mandatory|required|optional)\s+)?(?:field|button|text|note|section)\b", phrase, re.I) \
                and not _match_field(phrase, fields):
            got = _read_field_phrase(db, tenant_id, entity_type, phrase, fields, ctx, memo)
            if got is not None:
                return got
    ops = page_service._design_rules(c, fields)
    if not ops:
        return None
    if any(o["op"] == "add_field" and len(str(o.get("label") or "").split()) > 6 for o in ops):
        return None  # a sentence, not a field name
    out = [_placed(o, ctx) for o in ops]
    for o in out:
        if o["op"] == "add_field":
            ctx.last, ctx.last_key = o, None
        elif o.get("key"):
            ctx.last, ctx.last_key = None, o["key"]
    return out


def _read_field_phrase(db: Session, tenant_id: int, entity_type: str, phrase: str, fields: list[dict[str, Any]], ctx: _Ctx,
                       memo: dict) -> list[dict[str, Any]] | None:
    """"Email" / "the customer's segment" / "customer number of the lead" -> show it, or join it."""
    local = _match_field(phrase, fields)
    if local:
        ctx.last, ctx.last_key = None, local
        return [_placed({"op": "show", "key": local, "section": None}, ctx)]
    hit = resolve_join(db, tenant_id, entity_type, phrase, memo)
    if hit:
        return [_joined(hit, None, ctx)]
    return None


def _joined(hit: dict[str, Any], label: str | None, ctx: _Ctx) -> dict[str, Any]:
    op = {"op": "add_joined_field", "label": label or hit["label"], "via": hit["via"], "field": hit["field"], "section": ctx.section or "Related"}
    ctx.last, ctx.last_key = op, None
    return op


def _placed(o: dict[str, Any], ctx: _Ctx) -> dict[str, Any]:
    """New things go in the section the request just added."""
    if ctx.section and o.get("op") in ("add_field", "add_joined_field", "add_lookup_field", "add_related_list", "add_button", "add_text", "show") \
            and not o.get("section"):
        o["section"] = ctx.section
    return o


# ---------------------------------------------------------------- checking a plan


_FIELD_OPS = ("show", "hide", "mandatory", "optional", "readonly", "rename", "move", "help", "remove")


def validate(db: Session, tenant_id: int, entity_type: str, segment: str | None, ops: list[dict[str, Any]], layout: dict[str, Any],
             fields: list[dict[str, Any]], memo: dict, strict: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """The ops that can be made (corrected where the intent is clear) and, in words, the ones that can't.
    `strict` (a model's answer): a field op naming no field is a problem, not a new field."""
    from app.crm_core import custom_record_service, joined_fields, page_service

    ok: list[dict[str, Any]] = []
    problems: list[str] = []
    sections = [s["title"] for s in layout.get("sections") or [] if isinstance(s, dict) and s.get("title")]
    added: set[str] = set()
    for o in ops:
        kind = o["op"]
        try:
            if kind in _FIELD_OPS:
                key = _match_field(o.get("key") or o.get("label"), fields, added)
                if key is None and kind in ("show", "mandatory", "move"):
                    hit = resolve_join(db, tenant_id, entity_type, str(o.get("key") or o.get("label") or "").replace("_", " "), memo)
                    if hit and strict:
                        o = {"op": "add_joined_field", "label": hit["label"], "via": hit["via"], "field": hit["field"],
                             "section": o.get("section") or "Related"}
                        kind = o["op"]
                    elif strict:
                        problems.append(f"There is no field '{o.get('key')}' on this page{_did_you_mean(o.get('key'), fields)}")
                        continue
                    else:
                        ok.append(o)  # a field the page doesn't have yet - ops_on_layout creates it
                        continue
                elif key is None:
                    problems.append(f"There is no field '{o.get('key')}' to {kind.replace('_', ' ')}{_did_you_mean(o.get('key'), fields)}")
                    continue
                else:
                    o = {**o, "key": key}
            if kind == "add_field":
                # a "new" field the record already has (same key, or the very same name) is shown instead
                same = next((f for f in fields if f["key"] == o.get("key") or (tokens(o.get("label")) and tokens(o.get("label")) == tokens(f["label"]))), None)
                if same is not None and not same.get("joined"):
                    ok.append({"op": "show", "key": same["key"], "section": o.get("section")})
                    if not o.get("mandatory"):
                        continue
                    o = {"op": "mandatory", "key": same["key"]}
                else:
                    added.add(str(o.get("key") or ""))
            elif kind == "add_joined_field":
                try:
                    spec = joined_fields.make_spec(db, tenant_id, entity_type, o.get("via") or [], o.get("field") or "")
                    o = {**o, "via": spec["via"], "field": spec["field"], "label": o.get("label") or spec["label"]}
                except ValueError as exc:
                    hit = resolve_join(db, tenant_id, entity_type, " ".join([*map(str, o.get("via") or []), str(o.get("field") or ""),
                                                                            str(o.get("label") or "")]).replace("_", " "), memo)
                    if hit is None:
                        problems.append(f"Can't show {o.get('field')} from {' → '.join(map(str, o.get('via') or [])) or 'a related record'}: {exc}")
                        continue
                    o = {**o, "via": hit["via"], "field": hit["field"], "label": o.get("label") or hit["label"]}
                added.add(re.sub(r"[^a-z0-9]+", "_", str(o["label"]).lower()).strip("_"))
            elif kind == "add_related_list":
                rel = _relation_of(db, tenant_id, entity_type, o.get("relation") or o.get("title"), memo)
                if rel is None:
                    names = ", ".join(r["label"] for r in _relations(db, tenant_id, entity_type, memo)[:10]) or "none"
                    problems.append(f"No related records '{o.get('relation') or o.get('title')}' - this record can list: {names}")
                    continue
                cols = []
                for c in o.get("columns") or []:
                    k = _match_field(c, rel["fields"])
                    if k and k not in cols:
                        cols.append(k)
                o = {**o, "relation": rel["key"], "title": o.get("title") or rel["label"], "columns": cols}
            elif kind == "add_lookup_field":
                try:
                    o = {**o, "target": custom_record_service.check_target(db, tenant_id, o.get("target") or o.get("points_to"))}
                except ValueError as exc:
                    problems.append(str(exc))
                    continue
            elif kind in ("add_button", "on_event"):
                try:
                    page_service._intent_code(db, tenant_id, o.get("intent") or o.get("flow"))
                except ValueError as exc:
                    problems.append(str(exc))
                    continue
            elif kind == "add_section":
                sections.append(str(o.get("title") or "More details"))
            elif kind in ("set_tab", "set_columns", "rename_section"):
                ref = o.get("section") if kind != "rename_section" else o.get("title")
                found = _section_of(ref, sections)
                if found is None:
                    problems.append(f"There is no section '{ref}' - sections: {', '.join(sections) or 'none'}")
                    continue
                o = {**o, ("section" if kind != "rename_section" else "title"): found}
                if kind == "rename_section" and o.get("to"):
                    sections.append(str(o["to"]))
        except Exception as exc:  # noqa: BLE001 - one odd op never spoils the plan
            problems.append(f"{kind.replace('_', ' ')}: {exc}")
            continue
        ok.append(o)
    return ok, problems


def _did_you_mean(ref: Any, fields: list[dict[str, Any]]) -> str:
    words = tokens(str(ref or "").replace("_", " "))
    near = [f["label"] for f in sorted(fields, key=lambda f: -len(words & _field_tokens(f))) if words & _field_tokens(f)][:4]
    return f" - did you mean {', '.join(near)}?" if near else ""


def _hint(db: Session, tenant_id: int, entity_type: str, clause: str, fields: list[dict[str, Any]], memo: dict) -> str:
    words = tokens(clause) - {"add", "make", "new", "section", "mandatory", "optional"}
    near = [f["label"] for f in fields if words & _field_tokens(f)][:3]
    for p in _paths(db, tenant_id, entity_type, memo):
        steps, _ = _step_tokens(p)
        if words & steps:
            near += [f"{p['path_label']}: {f['label']}" for f in p["fields"] if words & _field_tokens(f) and not f["key"].startswith("sys_")][:2]
    return f" Closest: {'; '.join(near[:5])}." if near else ""


# ---------------------------------------------------------------- the model


_AI_RULES = """
How to answer well:
- Do EVERY numbered / separate request. Order matters: add a section before the fields that go in it, and give those fields "section".
- A value from a related record (parent, grandparent ...) is ALWAYS add_joined_field with "via" = the link keys exactly as listed under
  "Joinable" and "field" = that record's field key. Never add a plain field for it. "Customer number / customer no / customer ref"
  of a customer is its BRT ID (field brt_id). Give it the admin's label when one is said ("a field Customer No that shows ...").
- A list of child records is add_related_list with a relation key listed under "Related lists".
- Use existing field keys for fields already on the record; add_field only for genuinely new data people will type in.
- If something truly can't be done, leave it out and say why in "reply" (one or two sentences), naming the closest thing that can.
Example - on an opportunity: "1- Add a new section Customer Info 2- Add a field Customer No and show the customer number of the lead" ->
{"ops": [{"op": "add_section", "title": "Customer Info"},
 {"op": "add_joined_field", "label": "Customer No", "via": ["lead_id", "party_id"], "field": "brt_id", "section": "Customer Info"}],
 "reply": "Added the Customer Info section with Customer No - the BRT ID of the lead's customer."}"""


def _er_for_ai(db: Session, tenant_id: int, entity_type: str, memo: dict) -> str:
    from app.crm_core import custom_record_service

    lines = ["Joinable (via keys -> record (path): field keys=labels):"]
    for p in _paths(db, tenant_id, entity_type, memo)[:25]:
        names = [f"{f['key']}={f['label']}" for f in p["fields"] if not f["key"].startswith("sys_") and "." not in f["key"]]
        warn = f" [AVOID unless asked: {p['note']}]" if p.get("note") else ""
        lines.append(f"- {p['via']} -> {p['target']} ({p['path_label']}){warn}: " + ", ".join(names[:80]))
    lines.append("Related lists (relation key: record (cardinality): field keys):")
    for r in _relations(db, tenant_id, entity_type, memo)[:25]:
        lines.append(f"- {r['key']}: {r['label']} ({r['cardinality']}): " + ", ".join(f["key"] for f in r["fields"][:30]))
    try:
        lines.append("Record types a link field can point to: " + ", ".join(o["value"] for o in custom_record_service.entity_options(db, tenant_id)))
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(lines)


def _ask_model(db: Session, tenant_id: int, target: Any, entity_type: str, current: dict[str, Any], fields: list[dict[str, Any]],
               instruction: str, history: str, memo: dict, previous: list[dict[str, Any]] | None = None,
               problems: list[str] | None = None) -> tuple[list[dict[str, Any]], str]:
    from app.crm_core import llm, page_service

    listing = "\n".join(f"- {f['key']}: {f['label']} ({f['data_type']})" for f in fields)
    sections = [{"title": s.get("title"), "columns": s.get("columns", 2), "tab": s.get("tab"),
                 "items": [f.get("key") if f.get("kind") not in page_service.ELEMENT_KINDS
                           else f"{f.get('kind')}: {f.get('label') or f.get('title') or f.get('text')}" for f in s.get("fields") or []]}
                for s in current["layout"].get("sections") or []]
    context = json.dumps({"record": page_service.entity_label(db, tenant_id, entity_type), "page": current.get("name"), "sections": sections,
                          "role_ids": current.get("role_ids"), "events": current.get("events")})
    fix = ""
    if previous is not None:
        fix = (f"\nYour previous answer: {json.dumps({'ops': previous})[:3000]}\nThese parts could not be done: "
               + "; ".join(problems or []) + "\nAnswer again with the corrected complete ops.")
    answer = llm.chat_json(target, page_service._DESIGN_PROMPT + _AI_RULES,
                           f"Fields of this record:\n{listing}\n{page_service._runnable_listing(db, tenant_id)}\n{_er_for_ai(db, tenant_id, entity_type, memo)}\n"
                           f"Current page: {context}\n\n{history}Instruction: {instruction}{fix}")
    ops = page_service.normalize_ops(answer.get("ops") if isinstance(answer, dict) else answer)
    reply = answer.get("reply") if isinstance(answer, dict) else ""
    return ops, (reply if isinstance(reply, str) else "")[:600]


# ---------------------------------------------------------------- the plan


def plan(db: Session, tenant_id: int, entity_type: str, segment: str | None, instruction: str, current: dict[str, Any],
         fields: list[dict[str, Any]], conversation: list[dict[str, str]] | None = None) -> dict[str, Any]:
    from app.crm_core import llm, page_service

    memo: dict = {}
    layout = current["layout"]
    ctx = _Ctx(sections=[s["title"] for s in layout.get("sections") or [] if isinstance(s, dict) and s.get("title")])
    ops: list[dict[str, Any]] = []
    unknown: list[str] = []
    answers: list[str] = []
    for step in split_steps(instruction):
        if _question(step):
            answers.append(_answer(db, tenant_id, entity_type, step, fields, memo))
            continue
        got = _read_step(db, tenant_id, entity_type, step, fields, layout, ctx, memo)
        if got is None and len(parts := _and_split(step)) > 1:
            got = []
            for part in parts:
                one = _read_step(db, tenant_id, entity_type, part, fields, layout, ctx, memo)
                if one is None:
                    unknown.append(part)
                else:
                    got += one
        if got is None:
            unknown.append(step)
        else:
            ops += got
    ops = page_service.normalize_ops(ops)
    ops, problems = validate(db, tenant_id, entity_type, segment, ops, layout, fields, memo)
    engine, reply = "rules", ""

    target = llm.resolve(db, tenant_id) if (unknown or problems or not ops) and not (answers and not unknown and not ops) else None
    if target is not None:
        history = "".join(f"{t.get('role', 'user')}: {str(t.get('text') or '')[:400]}\n" for t in (conversation or [])[-8:])
        history = f"Conversation so far:\n{history}\n" if history else ""
        try:
            ai_ops, ai_reply = _ask_model(db, tenant_id, target, entity_type, current, fields, instruction, history, memo)
            ai_ok, ai_problems = validate(db, tenant_id, entity_type, segment, ai_ops, layout, fields, memo, strict=True)
            if ai_problems:
                again, again_reply = _ask_model(db, tenant_id, target, entity_type, current, fields, instruction, history, memo, ai_ops, ai_problems)
                again_ok, again_problems = validate(db, tenant_id, entity_type, segment, again, layout, fields, memo, strict=True)
                if len(again_ok) >= len(ai_ok) and len(again_problems) <= len(ai_problems):
                    ai_ok, ai_problems, ai_reply = again_ok, again_problems, again_reply or ai_reply
            # the model's plan wins when it gets more done (or as much, with fewer things left undone)
            if ai_ok and (len(ai_ok) > len(ops) or len(ai_problems) < len(problems) + len(unknown)):
                ops, problems, unknown, engine, reply = ai_ok, ai_problems, [], "ai", ai_reply
        except Exception:  # noqa: BLE001 - the model is a help, never a failure
            pass

    notes = []
    if unknown:
        notes.append("I didn't understand: " + "; ".join(f"“{u}”{_hint(db, tenant_id, entity_type, u, fields, memo)}" for u in unknown))
    if problems:
        notes.append("Can't do: " + "; ".join(problems))
    if not reply:
        if ops:
            reply = f"Here's what I'll change ({len(ops)}) - untick anything you don't want:"
        elif not answers:
            reply = ("I couldn't turn that into a change. Say each change on its own line, e.g. “add a section Customer Info”, "
                     "“add a field Customer No showing the customer number of the lead”, “list the related quotes with status”, "
                     "“put Billing on a Finance tab”, “make GSTIN mandatory”, “add a button Credit check that runs INT-75” - "
                     "or ask “what can I show from the lead?”")
    reply = "\n".join([*answers, reply, *notes]).strip()
    return {"ops": ops, "engine": engine, "reply": reply, "preview": page_service.describe_page_ops(ops, fields),
            "problems": problems, "not_understood": unknown}
