"""The requirements traceability matrix of a set of use cases (a BRD read into use cases): every requirement -
each main-flow step, alternate flow, business rule / data / notification / assignment / integration line and
acceptance criterion - traced to what implements it (the BRT action, the engine that builds it, or the change
still pending), the Functional Map process it lives in, and the test cases that prove it. As a PDF (house style,
the tenant's report brand) and an Excel workbook (matrix, coverage per use case, test cases)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app import documents

STATUS = {"brt": "Standard BRT", "in_use": "Configured", "delta": "Extended", "configure": "Configured by the engines",
          "new": "New action", "gap": "Pending change"}
LINE_KIND = {"business_rules": "Business rule", "data": "Data / screen", "notifications": "Notification", "assignment": "Assignment",
             "integrations": "Integration"}
HEADERS = ["Req ID", "Use case", "Requirement", "Type", "Process", "Implemented by", "Implementation", "Test cases", "Coverage"]


def _starts(title: str, text: str) -> bool:
    return bool(text) and title.lower().startswith(text[:60].lower())


def rows(s) -> list[dict[str, Any]]:
    """One row per requirement, in use-case order."""
    cases = json.loads(s.use_cases_json or "[]")
    tests = (json.loads(s.tests_json or "{}").get("manual")) or []
    out: list[dict[str, Any]] = []
    for c in cases:
        mine = [t for t in tests if t["use_case"] == c["id"]]
        m = c.get("mapping") or {}
        where = (m.get("process") or {}).get("label") or ""
        off = (c.get("switch") or {}).get("state") in ("off", "rolled_back")
        happy = [t["id"] for t in mine if t["kind"] == "happy path"]

        def add(req: str, text: str, kind: str, implemented: str, status: str, covering: list[str]) -> None:
            coverage = ("Switched off" if off else "Pending change" if status == "gap"
                        else "Covered" if covering else "Not covered")
            out.append({"id": req, "use_case": f"{c['id']} {c['title']}", "requirement": text, "type": kind, "process": where,
                        "implemented_by": implemented, "implementation": STATUS.get(status, status), "tests": covering, "coverage": coverage})

        for i, (step, st) in enumerate(zip(c.get("main_flow") or [], m.get("steps") or []), start=1):
            gap_tests = [t["id"] for t in mine if t["kind"] == "gap" and step["text"][:60].lower() in t["title"].lower()]
            implemented = f"{st['label']} ({st['intent']})" if st.get("intent") else st.get("how", "")
            add(f"{c['id']}-S{i:02d}", step["text"], "Main flow step", implemented, st["status"], gap_tests if st["status"] == "gap" else happy)
        alternates = [t for t in mine if t["kind"] == "alternate"]
        for i, alt in enumerate(c.get("alternate_flows") or [], start=1):
            add(f"{c['id']}-ALT{i:02d}", alt, "Alternate flow", "Main flow actions", "configure",
                [t["id"] for t in alternates if alt[:60].lower() in t["title"].lower()])
        for i, line in enumerate(m.get("lines") or [], start=1):
            covering = [t["id"] for t in mine if t["kind"] not in ("happy path", "alternate", "acceptance")
                        and (_starts(t["title"], line["text"]) or line["text"][:60].lower() in t["title"].lower())]
            engine = "Engineering change" if line["status"] == "gap" else "Process Builder engines"
            add(f"{c['id']}-R{i:02d}", line["text"], LINE_KIND.get(line["field"], line["field"]), engine, line["status"], covering)
        for i, crit in enumerate(c.get("acceptance") or [], start=1):
            add(f"{c['id']}-AC{i:02d}", crit, "Acceptance criterion", "The use case end to end", "configure",
                [t["id"] for t in mine if t["kind"] == "acceptance" and t["title"].startswith(f"Acceptance {i}:")])
    return out


# ---------------------------------------------------------------- a BRD's solution design (the AI architect)

_CHECK = {"stage": "Run the step and check the record moves to its stage", "rule": "Prepare a record on each side of the rule and carry out the step",
          "approval": "Raise a record that needs the approval and decide it", "notification": "Make the 'when' happen and check who is told",
          "field": "Open the page, fill the field, save", "screen": "Open the screen and check what it shows",
          "assignment": "Create a record the rule covers and check its owner", "integration": "Run the step and check the outside system's answer",
          "report": "Open the report and check its figures", "sla": "Let the time pass and check the escalation"}


def design_tests(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """One test case per requirement of a BRD's design, from what carries it - a requirement left as a gap is a
    pending-change test."""
    carriers = _carriers(analysis)
    gaps = {g.get("requirement") for g in analysis.get("gaps") or []}
    out = []
    for r in analysis.get("requirements") or []:
        by = carriers.get(r["id"], [])
        pending = r["id"] in gaps or not by
        out.append({"id": f"TC-{r['id']}-01", "requirement": r["id"], "title": ("PENDING CHANGE - " if pending else "") + r["text"][:90],
                    "kind": "gap" if pending else (r.get("kind") or "functional"),
                    "steps": [{"action": _CHECK.get(r.get("kind") or "", "Carry out the steps that meet it: " + "; ".join(by)), "expected": r["text"]}],
                    "expected": "Blocked until the change is delivered" if pending else r["text"], "priority": "Low" if pending else "High"})
    return out


def _carriers(analysis: dict[str, Any]) -> dict[str, list[str]]:
    by: dict[str, list[str]] = {}
    for s in analysis.get("steps") or []:
        for r in s.get("requirements") or []:
            by.setdefault(r, []).append(f"{s.get('label') or s['code']} ({s['code']})")
    for link in analysis.get("links") or []:
        for r in link.get("requirements") or []:
            by.setdefault(r, []).append(f"{link.get('from_label') or link['from']} → {link.get('to_label') or link['to']}")
    for p in analysis.get("pieces") or []:
        for r in p.get("requirements") or []:
            by.setdefault(r, []).append(f"{p.get('kind') or 'configuration'}: {p['text']}")
    return by


def design_rows(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    carriers = _carriers(analysis)
    fit = {f["requirement"]: f for f in analysis.get("fit") or []}
    gaps = {g.get("requirement"): g for g in analysis.get("gaps") or []}
    tests = {t["requirement"]: t["id"] for t in design_tests(analysis)}
    where = (analysis.get("placement") or {}).get("label") or analysis.get("name") or ""
    out = []
    for r in analysis.get("requirements") or []:
        status = "gap" if r["id"] in gaps else (fit.get(r["id"]) or {}).get("status") or ("configure" if carriers.get(r["id"]) else "gap")
        implemented = "; ".join(carriers.get(r["id"], [])) or (f"Engineering change: {gaps[r['id']]['need']}" if r["id"] in gaps else "-")
        out.append({"id": r["id"], "use_case": analysis.get("name") or "", "requirement": r["text"], "type": (r.get("kind") or "other").title(),
                    "process": where, "implemented_by": implemented,
                    "implementation": {"covered": "Standard BRT", "configure": "Configured", "gap": "Pending change"}.get(status, status),
                    "tests": [tests[r["id"]]] if r["id"] in tests else [],
                    "coverage": "Pending change" if status == "gap" else "Covered" if r["id"] in tests else "Not covered"})
    return out


class _Named:
    """A design read as a set, for the shared summary line."""

    def __init__(self, analysis: dict[str, Any]):
        self.name, self.status, self.version_id = analysis.get("name") or "Solution design", "designed", None


def design_pdf(db: Session, tenant_id: int, analysis: dict[str, Any]) -> bytes:
    from app import report_design

    matrix = design_rows(analysis)
    s = _Named(analysis)
    return documents.table_pdf(f"Traceability matrix - {s.name}", "BRD requirements → implementation → test cases", HEADERS,
                               [_cells(r) for r in matrix], _summary(s, coverage(matrix)), status_col=len(HEADERS) - 1,
                               widths=[0.05, 0.1, 0.24, 0.08, 0.1, 0.2, 0.08, 0.07, 0.08], brand=report_design.brand(db, tenant_id))


def design_xlsx(analysis: dict[str, Any]) -> bytes:
    matrix = design_rows(analysis)
    cov = coverage(matrix)
    tests = design_tests(analysis)
    return documents.xlsx([
        ("Traceability", [HEADERS, *[_cells(r) for r in matrix]]),
        ("Coverage", [["Requirements", "Covered", "Not covered", "Pending change", "Coverage %"],
                      [cov["total"], cov["covered"], cov["not_covered"], cov["pending"], cov["pct"]]]),
        ("Test cases", [["Test case", "Requirement", "Title", "Type", "Priority", "Action", "Expected"]]
         + [[t["id"], t["requirement"], t["title"], t["kind"], t["priority"], t["steps"][0]["action"], t["expected"]] for t in tests]),
    ])


def coverage(matrix: list[dict[str, Any]]) -> dict[str, Any]:
    by_case: dict[str, dict[str, int]] = {}
    for r in matrix:
        tally = by_case.setdefault(r["use_case"], {"Requirements": 0, "Covered": 0, "Not covered": 0, "Pending change": 0, "Switched off": 0})
        tally["Requirements"] += 1
        tally[r["coverage"]] += 1
    total = len(matrix)
    covered = sum(1 for r in matrix if r["coverage"] == "Covered")
    return {"total": total, "covered": covered, "pct": round(100 * covered / total) if total else 0,
            "not_covered": sum(1 for r in matrix if r["coverage"] == "Not covered"),
            "pending": sum(1 for r in matrix if r["coverage"] == "Pending change"), "by_case": by_case}


def _cells(r: dict[str, Any]) -> list[Any]:
    return [r["id"], r["use_case"], r["requirement"], r["type"], r["process"], r["implemented_by"], r["implementation"],
            ", ".join(r["tests"]) or "-", r["coverage"]]


def _summary(s, cov: dict[str, Any]) -> list[str]:
    return [f"{cov['total']} requirements · {cov['covered']} covered by test cases ({cov['pct']}%) · {cov['not_covered']} not covered"
            f" · {cov['pending']} pending a change",
            f"Use cases: {s.status}" + (f" · Functional Map version id {s.version_id}" if s.version_id else "")]


def pdf(db: Session, tenant_id: int, s) -> bytes:
    from app import report_design

    matrix = rows(s)
    cov = coverage(matrix)
    return documents.table_pdf(f"Traceability matrix - {s.name}", "Requirements → implementation → test cases", HEADERS,
                               [_cells(r) for r in matrix], _summary(s, cov), status_col=len(HEADERS) - 1,
                               widths=[0.07, 0.12, 0.22, 0.08, 0.1, 0.14, 0.09, 0.1, 0.08], brand=report_design.brand(db, tenant_id))


def xlsx(s) -> bytes:
    matrix = rows(s)
    cov = coverage(matrix)
    by_case = [["Use case", "Requirements", "Covered", "Not covered", "Pending change", "Switched off", "Coverage %"]]
    for name, t in cov["by_case"].items():
        by_case.append([name, t["Requirements"], t["Covered"], t["Not covered"], t["Pending change"], t["Switched off"],
                        round(100 * t["Covered"] / t["Requirements"]) if t["Requirements"] else 0])
    by_case.append(["All", cov["total"], cov["covered"], cov["not_covered"], cov["pending"], "", cov["pct"]])
    tests = (json.loads(s.tests_json or "{}").get("manual")) or []
    traced: dict[str, list[str]] = {}
    for r in matrix:
        for t in r["tests"]:
            traced.setdefault(t, []).append(r["id"])
    test_rows = [["Test case", "Use case", "Title", "Type", "Priority", "Automation", "Requirements it proves"]]
    test_rows += [[t["id"], t["use_case"], t["title"], t["kind"], t["priority"], t["automation"], ", ".join(traced.get(t["id"], [])) or "-"]
                  for t in tests]
    return documents.xlsx([("Traceability", [HEADERS, *[_cells(r) for r in matrix]]), ("Coverage", by_case), ("Test cases", test_rows)])
