"""Service Management intents (crm_core/svcops_service.py does the work, orchestration/actions_svcops.py builds the steps).

  INT-176 Report a network alarm or outage - from monitoring (an NMS posting through the Integration Hub's inbound API)
          or a person: deduplicated, correlated into the open incident it belongs to, or raised as a new incident that
          is triaged, its impact found, CSR tickets raised and the affected customers told
  INT-177 Schedule planned maintenance - the window, what is worked on; customers are told ahead, reminded, told when
          it starts, if it overruns and when it is done; alarms from the work are suppressed
  INT-178 Update a network incident or maintenance - status (investigating, identified, monitoring, resolved / started,
          completed, cancelled), a new ETA, the cause, equipment to add, a note for customers
  INT-179 Notify the affected customers - a stage's messages now (or a preview), on the channels the policy picks or one
          chosen by hand

Recognised by phrase rules before any model runs (the trained model's prompt stays unchanged).
"""
from __future__ import annotations

import re
from typing import Any

CODES = ("INT-176", "INT-177", "INT-178", "INT-179")

SPECS: dict[str, tuple[str, str, str, str, str | None, list[str], list[str]]] = {
    "INT-176": ("Report a network alarm or outage",
                "Something in the network is down or degraded - an alarm from monitoring or a report from the field. The same "
                "alarm again only counts up; a clear closes it; inside planned maintenance it is suppressed; otherwise it joins "
                "the open incident it belongs to (on equipment that incident already took down, or upstream of it - then the root "
                "moves) or raises a new one: triaged by AI, impact found from inventory and service addresses, a network ticket "
                "and CSR tickets per affected customer raised, customers told by email / SMS / WhatsApp.",
                "service", "🚨", None,
                ["node", "region", "event_type", "severity", "message", "service_type", "alarm_source", "alarm_id"],
                ["The Koramangala exchange BLR-EX-01 is down", "Fibre cut at BLR-CAB-17", "Report an outage in Indiranagar - mobile service"]),
    "INT-177": ("Schedule planned maintenance",
                "Planned work on the network (CHG-...): when it starts and ends and what is worked on. The customers it affects "
                "are found and told ahead (email), reminded shortly before (SMS / WhatsApp), told when it starts, if it runs "
                "late and when it is done; alarms from the equipment during the window don't raise incidents.",
                "service", "🛠️", None,
                ["node", "region", "starts_at", "ends_at", "outage_title", "description", "service_type", "notify"],
                ["Schedule maintenance on BLR-EX-01 tomorrow 02:00 to 04:00", "Planned maintenance in Koramangala on 2026-11-30 01:00 to 03:00"]),
    "INT-178": ("Update a network incident",
                "Moves an incident (INC-...) or maintenance (CHG-...) on: investigating, cause identified, monitoring, resolved / "
                "started, completed, cancelled - or gives a new ETA, the cause, more equipment, a note. Customers are told what "
                "matters to them (a new ETA, the all-clear); resolving closes the tickets it raised and flags service credits.",
                "service", "📣", None,
                ["outage_number", "outage_status", "eta", "cause", "note", "public", "add_items", "severity"],
                ["Resolve INC-000012 - fibre spliced", "ETA for INC-000003 is 17:30", "Cause of INC-000003 is a power failure"]),
    "INT-179": ("Notify the affected customers",
                "Sends a stage of an incident's or maintenance's messages to its affected customers now - each on the channel "
                "that reaches them best (or one chosen), in quiet hours only what is urgent - or previews what would go.",
                "service", "✉️", None,
                ["outage_number", "notify_stage", "notify_channel", "preview"],
                ["Notify the customers affected by INC-000003", "Send the all-clear for INC-000003 by SMS"]),
}
LABELS: dict[str, str] = {code: spec[0] for code, spec in SPECS.items()}

LIB: dict[str, dict[str, Any]] = {
    "node": {"label": "Equipment", "placeholder": "e.g. BLR-EX-01, BLR-CAB-17, an OLT or cell site",
             "help": "Inventory items (identifier or name), separated by commas - what is down or worked on"},
    "region": {"label": "Area", "placeholder": "e.g. Koramangala, 560034", "help": "Where, when no equipment is named - customers whose address is there"},
    "event_type": {"label": "What happened", "type": "picklist", "default": None,
                   "values": ["node_down", "link_down", "fibre_cut", "power", "high_latency", "packet_loss", "degraded", "outage", "alarm"]},
    "severity": {"label": "Severity", "type": "picklist", "default": None, "values": ["critical", "major", "minor", "warning", "clear"],
                 "help": "critical / major raise an incident by themselves; clear closes the alarm"},
    "message": {"label": "Details", "type": "textarea"},
    "service_type": {"label": "Service affected", "type": "picklist", "default": None, "values": ["broadband", "mobile", "voice", "tv"]},
    "alarm_source": {"label": "Reported by", "placeholder": "e.g. NMS, field engineer", "default": None},
    "alarm_id": {"label": "Alarm id", "help": "The monitoring system's own id - the same id again only counts up"},
    "starts_at": {"label": "Starts", "placeholder": "e.g. 2026-11-30 02:00, tomorrow 02:00", "help": "Local time"},
    "ends_at": {"label": "Ends", "placeholder": "e.g. 2026-11-30 04:00", "help": "Local time"},
    "outage_title": {"label": "Title", "help": "Blank = written for you"},
    "description": {"label": "Description", "type": "textarea"},
    "notify": {"label": "Tell the affected customers", "type": "boolean", "default": True},
    "outage_number": {"label": "Incident / maintenance", "placeholder": "e.g. INC-000012 or CHG-000004"},
    "outage_status": {"label": "Status", "type": "picklist", "default": None,
                      "values": ["investigating", "identified", "monitoring", "resolved", "in_progress", "completed", "cancelled"]},
    "eta": {"label": "Expected back", "placeholder": "e.g. 17:30, tomorrow 09:00", "help": "Local time"},
    "cause": {"label": "Cause", "placeholder": "e.g. fibre cut by road works"},
    "note": {"label": "Note", "type": "textarea"},
    "public": {"label": "Customers hear the note", "type": "boolean", "default": False},
    "add_items": {"label": "Also affected", "placeholder": "e.g. BLR-EX-02-OLT-01", "help": "More inventory items - impact is found again"},
    "notify_stage": {"label": "Message", "type": "picklist", "default": None,
                     "values": ["started", "update", "resolved", "advance", "reminder", "extended", "cancelled"],
                     "help": "Blank = the one that fits the incident's status"},
    "notify_channel": {"label": "Only by", "type": "picklist", "default": None, "values": ["email", "sms", "whatsapp"],
                       "help": "Blank = the channel that reaches each customer best"},
    "preview": {"label": "Preview only", "type": "boolean", "default": False},
}
OVERRIDES: dict[tuple[str, str], dict[str, Any]] = {
    **{(code, key): LIB[key] for code, spec in SPECS.items() for key in spec[5] if key in LIB},
    ("INT-176", "severity"): {**LIB["severity"], "help": "Blank = critical when it is down, minor when it is degraded"},
}
REQUIRED: dict[str, list[str]] = {"INT-176": [], "INT-177": ["starts_at", "ends_at"], "INT-178": ["outage_number"], "INT-179": ["outage_number"]}


def missing(code: str, entities: dict[str, Any]) -> list[str]:
    if code in ("INT-176", "INT-177") and not (entities.get("node") or entities.get("region")):
        return ["node or region"]
    if code == "INT-178" and not any(entities.get(k) not in (None, "") for k in ("outage_status", "eta", "cause", "note", "add_items", "severity")):
        return ["outage_status or eta or cause or note"]
    return []


_NUMBER = r"\b(INC|CHG)[-\s]?(\d{1,6})\b"
_NET = (r"(?:network|exchange|olt|cell\s*site|cell\s*tower|tower|node|cabinet|splitter|backbone|core\s+router|router|switch|link|"
        r"fib(?:re|er)|radio\s+site|gnodeb|enodeb|bts|pop|data\s*cent(?:er|re)|[A-Z]{2,}[A-Z0-9]*(?:-[A-Z0-9]+)+)")
_NOT_BILLING = r"^(?!.*\b(?:credit\s+note|adjust\w*|bill(?:ing)?|refund|complain\w*|compensat\w*|invoice)\b)"
RULES: list[tuple[str, re.Pattern]] = [
    ("INT-179", re.compile(r"\b(?:notify|tell|inform|message|alert|text|email|whatsapp|send\s+(?:the\s+)?(?:all[\s-]?clear|update|notice))\b"
                           r"[^.]{0,50}\b(?:affected\s+)?customers?\b[^.]{0,60}(?:\b(?:outage|incident|maintenance)\b|" + _NUMBER + ")"
                           r"|\b(?:notify|inform)\b[^.]{0,30}" + _NUMBER + r"|\bsend\s+the\s+all[\s-]?clear\b", re.I)),
    ("INT-178", re.compile(r"(?:\b(?:resolve|close|cancel|update|acknowledge|ack|complete|start|extend|reopen|eta|cause|monitor\w*|"
                           r"investigat\w*|identified|fixed|restored|back\s+by|add)\b[^.]{0,60}" + _NUMBER + "|" + _NUMBER +
                           r"[^.]{0,60}\b(?:is|was|resolved|fixed|restored|eta|cause|cancel\w*|complete\w*|started|monitor\w*|investigat\w*|"
                           r"identified|back|due|delayed|extended)\b)", re.I)),
    ("INT-177", re.compile(r"\b(?:schedule|plan|book|announce)\w*\b[^.]{0,40}\b(?:maintenance|downtime|outage|upgrade\s+window|change\s+window|works?)\b"
                           r"|\bplanned\s+(?:maintenance|outage|downtime|works?)\b|\bmaintenance\s+window\b", re.I)),
    ("INT-176", re.compile(_NOT_BILLING + r"(?:.*\b(?:report|raise|declare|log|open)\s+(?:an?\s+|the\s+)?(?:network\s+)?(?:outage|alarm|incident|major\s+incident)\b"
                           r"|.*\b" + _NET + r"\b[^.]{0,40}\b(?:is|are|went|has\s+gone|have\s+gone|gone|has\s+been)\s+(?:completely\s+)?(?:down|offline|unreachable|degraded)\b"
                           r"|.*\b(?:outage|fib(?:re|er)\s+cut|power\s+(?:failure|cut|outage)|link\s+down|node\s+down|mass\s+outage)\b[^.]{0,40}\b(?:at|on|in|across)\b"
                           r"|.*\b(?:alarm|clear(?:ed)?)\b[^.]{0,30}\b(?:on|at|for)\s+" + _NET + r")", re.I)),
]


def _number(text: str) -> str | None:
    m = re.search(_NUMBER, text, re.I)
    return f"{m.group(1).upper()}-{int(m.group(2)):06d}" if m else None


def _nodes(text: str) -> list[str]:
    found = [m for m in re.findall(r"\b([A-Z]{2,}[A-Z0-9]*(?:[-/][A-Z0-9]+)+)\b", text) if not re.fullmatch(r"(?:INC|CHG|PRB|TT)-\d+", m)]
    return list(dict.fromkeys(found))


_WHEN = (r"(?:(?:today|tomorrow|tonight|(?:on\s+)?(?:mon|tue|wed|thu|fri|sat|sun)\w*)\s+(?:at\s+)?)?"
         r"(?:\d{4}-\d{2}-\d{2}[ T])?\d{1,2}(?::\d{2})?\s*(?:am|pm)?")


def _window(text: str) -> tuple[str | None, str | None]:
    """'tomorrow 02:00 to 04:00', 'from 2026-11-30 01:00 until 2026-11-30 03:30', 'tonight 1am-3am', 'on Sunday 2am to 5am'."""
    day = re.search(r"\b(today|tomorrow|tonight|(?:mon|tue|wed|thu|fri|sat|sun)\w*day|\d{4}-\d{2}-\d{2})\b", text, re.I)
    m = re.search(r"(?:from\s+|at\s+|starting\s+)?(" + _WHEN + r")\s*(?:to|until|till|-|–|and)\s*(" + _WHEN + r")\b", text, re.I)
    if not m:
        return None, None
    start, end = m.group(1).strip(), m.group(2).strip()
    prefix = day.group(1) if day else ""
    if prefix and prefix.lower() not in start.lower() and not re.match(r"\d{4}-", start):
        start = f"{prefix} {start}"
    if not re.search(r"today|tomorrow|tonight|day\b|\d{4}-", end, re.I):
        date_part = re.match(r"((?:today|tomorrow|tonight|\w+day|\d{4}-\d{2}-\d{2})[ T]?)", start, re.I)
        if date_part:
            end = f"{date_part.group(1).strip()} {end}"
    return start, end


def extract(code: str, text: str, fields: dict[str, Any], loose: dict[str, Any]) -> dict[str, Any]:
    e: dict[str, Any] = {k: fields[k] for k in SPECS[code][5] if fields.get(k) not in (None, "")}
    t = " ".join(text.split())
    low = t.lower()
    if code in ("INT-178", "INT-179") and "outage_number" not in e and (n := _number(t)):
        e["outage_number"] = n
    if code in ("INT-176", "INT-177"):
        nodes = _nodes(t)
        if nodes and "node" not in e:
            e["node"] = ", ".join(nodes)
        if "region" not in e and not nodes:
            if m := re.search(r"\b(?:in|at|across|around|for)\s+(?:the\s+)?([A-Z][\w]*(?:\s+[A-Z0-9][\w]*){0,3}|\d{6})\b", t):
                place = m.group(1)
                if not re.fullmatch(r"(?:INC|CHG|The|A|An|Our|Mobile|Broadband)", place):
                    e["region"] = place
        if "service_type" not in e:
            if re.search(r"\b(?:mobile|cell|4g|5g|lte|signal|calls?|sms)\b", low):
                e["service_type"] = "mobile"
            elif re.search(r"\b(?:broadband|fib(?:re|er)|internet|ftth|wi-?fi|olt|ont)\b", low):
                e["service_type"] = "broadband"
            elif re.search(r"\b(?:iptv|tv)\b", low):
                e["service_type"] = "tv"
    if code == "INT-176":
        if "event_type" not in e:
            for et, words in (("fibre_cut", r"fib(?:re|er)\s*(?:cut|break)|cable\s+cut"), ("power", r"power|mains|battery"),
                              ("high_latency", r"latency|slow"), ("packet_loss", r"packet\s+loss"), ("link_down", r"link\s+down"),
                              ("degraded", r"degraded|intermittent|flapping"), ("node_down", r"\bdown\b|offline|unreachable")):
                if re.search(words, low):
                    e["event_type"] = et
                    break
            else:
                e["event_type"] = "outage"
        if "severity" not in e:
            if re.search(r"\b(?:clear(?:ed)?|back\s+up|restored)\b", low):
                e["severity"] = "clear"
            elif re.search(r"\b(?:degraded|intermittent|slow|latency|packet\s+loss|flapping|minor)\b", low):
                e["severity"] = "minor"
            else:
                e["severity"] = "critical"
        if "message" not in e:
            e["message"] = t[:500]
        e.setdefault("alarm_source", "intent")
    if code == "INT-177":
        start, end = _window(t)
        if start and "starts_at" not in e:
            e["starts_at"] = start
        if end and "ends_at" not in e:
            e["ends_at"] = end
        if "description" not in e and (m := re.search(r"\b(?:for|to)\s+((?:upgrade|replace|swap|install|migrat|repair|splic|clean)\w*\b.+?)(?:\s+(?:from|on|tomorrow|today|tonight)\b|$)", t, re.I)):
            e["description"] = m.group(1)[:500]
    if code == "INT-178":
        if "outage_status" not in e:
            for status, words in (("cancelled", r"\bcancel"), ("completed", r"\bcomplet|\bfinished\b|\bdone\b"), ("in_progress", r"\b(?:start(?:ed)?|begun|begin)\b"),
                                  ("resolved", r"\bresolv|\bfixed\b|\brestored\b|\bclose\b|\bback\s+(?:up|online|to\s+normal)\b"),
                                  ("monitoring", r"\bmonitor"), ("identified", r"\bidentified\b|\bfound\s+the\s+cause\b"),
                                  ("investigating", r"\binvestigat|\back(?:nowledge)?\b|\breopen")):
                if re.search(words, low):
                    e["outage_status"] = status
                    break
        if "eta" not in e and (m := re.search(r"\b(?:eta|back\s+by|fixed\s+by|restored\s+by|expected\s+(?:by|at)|due\s+(?:by|at)|until)(?:\s+(?:for|of)\s+\S+)?\s*(?:is|:|of|=|now)?\s*(?:now\s+)?("
                                              + _WHEN + r")", t, re.I)):
            e["eta"] = m.group(1).strip()
            if e.get("outage_status") == "resolved" and re.search(r"back\s+by|fixed\s+by|restored\s+by", low):
                e.pop("outage_status")
        if "cause" not in e and (m := re.search(r"\b(?:cause(?:\s+of\s+\S+)?\s+(?:is|was)|due\s+to|because\s+of|caused\s+by)\s+(?:an?\s+|the\s+)?(.+?)(?:[.;]|\s+-\s|$)", t, re.I)):
            e["cause"] = m.group(1).strip()[:300]
        if "note" not in e and (m := re.search(r"(?:\s[-–—]\s|:\s|\bnote\b\s*)(.+)$", t)):
            e["note"] = m.group(1).strip()[:1000]
        if "public" not in e and re.search(r"\b(?:tell|inform|let)\b[^.]{0,20}\bcustomers?\b|\bpublic\b", low):
            e["public"] = True
        if "add_items" not in e and (m := re.search(r"\badd\s+(.+?)\s+to\b", t, re.I)):
            e["add_items"] = ", ".join(_nodes(m.group(1))) or m.group(1)
    if code == "INT-179":
        if "notify_stage" not in e:
            for stage, words in (("resolved", r"all[\s-]?clear|resolved|fixed|back\s+to\s+normal"), ("advance", r"\badvance|\bahead\b"),
                                 ("reminder", r"\bremind"), ("cancelled", r"\bcancel"), ("extended", r"\bextend|overrun|running\s+late"),
                                 ("update", r"\bupdate|\beta\b|progress"), ("started", r"\bstarted\b|\bstarting\b")):
                if re.search(words, low):
                    e["notify_stage"] = stage
                    break
        if "notify_channel" not in e and (m := re.search(r"\b(?:by|over|via|on)\s+(sms|text|whatsapp|e-?mail)\b", low)):
            e["notify_channel"] = {"text": "sms", "e-mail": "email"}.get(m.group(1), m.group(1))
        if "preview" not in e and re.search(r"\bpreview|\bwhat\s+would\b|\bdry\s+run\b", low):
            e["preview"] = True
    return e


NEXT: dict[str, list[tuple[str, str]]] = {
    "INT-176": [("INT-178", "Give an ETA or the cause"), ("INT-179", "Notify the affected customers")],
    "INT-177": [("INT-179", "Preview the customer notice"), ("INT-178", "Start or cancel it")],
    "INT-178": [("INT-179", "Tell the customers"), ("INT-178", "Update it again")],
    "INT-179": [("INT-178", "Update the incident")],
}

TRAINING: list[tuple[str, list[tuple[str, dict[str, Any]]]]] = [
    ("INT-176", [("The exchange BLR-EX-01 is down", {"node": "BLR-EX-01", "event_type": "node_down", "severity": "critical"}),
                 ("Fibre cut at BLR-CAB-17", {"node": "BLR-CAB-17", "event_type": "fibre_cut", "severity": "critical"}),
                 ("Report an outage in Indiranagar for mobile", {"region": "Indiranagar", "service_type": "mobile"})]),
    ("INT-177", [("Schedule maintenance on BLR-EX-01 tomorrow 02:00 to 04:00", {"node": "BLR-EX-01", "starts_at": "tomorrow 02:00", "ends_at": "tomorrow 04:00"})]),
    ("INT-178", [("Resolve INC-000012 - fibre spliced", {"outage_number": "INC-000012", "outage_status": "resolved", "note": "fibre spliced"}),
                 ("ETA for INC-000003 is 17:30", {"outage_number": "INC-000003", "eta": "17:30"})]),
    ("INT-179", [("Notify the customers affected by INC-000003", {"outage_number": "INC-000003"}),
                 ("Send the all-clear for INC-000003 by SMS", {"outage_number": "INC-000003", "notify_stage": "resolved", "notify_channel": "sms"})]),
]
FLOW_FIELDS: dict[str, list[str]] = {code: list(spec[5]) for code, spec in SPECS.items()}
RESULTS: dict[str, dict[str, list[str]]] = {
    "INT-176": {"action": ["raised", "correlated", "duplicate", "suppressed", "watch", "cleared", "nothing_to_clear"], "outage_number": [],
                "customers": [], "tickets": []},
    "INT-177": {"outage_number": [], "status": ["scheduled", "in_progress"], "customers": []},
    "INT-178": {"outage_number": [], "status": [], "changed": []},
    "INT-179": {"outage_number": [], "stage": [], "queued": [], "scheduled": []},
}
