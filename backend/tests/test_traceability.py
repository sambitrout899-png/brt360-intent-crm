"""The requirements traceability matrix of a BRD's use cases: every requirement (step, alternate flow, rule /
data / integration line, acceptance criterion) traced to what implements it and the test cases that prove it -
on screen, as a PDF and as an Excel workbook."""

from app.documents import read_xlsx
from tests.test_use_cases import DOC, UC, _docx, _upload


def test_every_requirement_is_traced_to_its_implementation_and_tests(client):
    out = _upload(client, "deals.docx", _docx(DOC)).json()
    before = client.get(f"{UC}/{out['id']}/traceability").json()
    assert before["coverage"]["covered"] == 0 and before["coverage"]["total"] > 0  # no tests yet - nothing proven
    client.post(f"{UC}/{out['id']}/commit", json={})
    client.post(f"{UC}/{out['id']}/tests")

    matrix = client.get(f"{UC}/{out['id']}/traceability").json()
    rows = {r["id"]: r for r in matrix["rows"]}
    assert {"UC-01-S01", "UC-01-S02", "UC-01-S03", "UC-01-ALT01", "UC-01-AC01"} <= set(rows)
    feasibility = rows["UC-01-S01"]
    assert feasibility["implemented_by"].endswith("(INT-18)") and feasibility["process"] == "B2B Sales to Order"
    assert "TC-UC-01-01" in feasibility["tests"] and feasibility["coverage"] == "Covered"
    rule = next(r for r in matrix["rows"] if r["type"] == "Business rule")
    assert len(rule["tests"]) == 2  # either side of the 25% limit
    erp = next(r for r in matrix["rows"] if r["type"] == "Integration")
    assert erp["coverage"] == "Pending change" and erp["implemented_by"] == "Engineering change"
    assert rows["UC-01-AC01"]["tests"] and rows["UC-01-ALT01"]["tests"]
    assert matrix["coverage"]["pct"] > 50

    pdf = client.get(f"{UC}/{out['id']}/traceability.pdf")
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-" and "traceability-" in pdf.headers["content-disposition"]
    book = client.get(f"{UC}/{out['id']}/traceability.xlsx")
    assert book.status_code == 200 and book.content[:2] == b"PK"
    sheets = dict(read_xlsx(book.content))
    assert list(sheets) == ["Traceability", "Coverage", "Test cases"]
    assert sheets["Traceability"][0][0] == "Req ID" and any(r[0] == "UC-01-S01" for r in sheets["Traceability"])
    proven = {r[0]: r[-1] for r in sheets["Test cases"][1:]}
    assert "UC-01-S01" in proven["TC-UC-01-01"]  # each test case says which requirements it proves
    assert client.get(f"{UC}/{out['id']}/traceability.doc").status_code == 404


def test_a_brd_design_has_its_matrix_too(client):
    from app.orchestration import traceability
    from tests.test_process_architect import _design

    analysis = _design()
    rows = {r["id"]: r for r in traceability.design_rows(analysis)}
    assert rows["R1"]["implemented_by"].startswith("approval:") and rows["R1"]["tests"] == ["TC-R1-01"] and rows["R1"]["coverage"] == "Covered"
    assert rows["R2"]["coverage"] == "Covered" and "INT-18" in rows["R2"]["implemented_by"]
    assert rows["R5"]["coverage"] == "Pending change" and rows["R5"]["implemented_by"].startswith("Engineering change")
    tests = {t["requirement"]: t for t in traceability.design_tests(analysis)}
    assert tests["R5"]["title"].startswith("PENDING CHANGE") and tests["R4"]["steps"][0]["action"].startswith("Open the page")
    for fmt, magic in (("pdf", b"%PDF-"), ("xlsx", b"PK")):
        got = client.post(f"/api/process-builder/architect/traceability.{fmt}", json={"analysis": analysis})
        assert got.status_code == 200 and got.content[: len(magic)] == magic, got.text[:200]
