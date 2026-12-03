"""The Intent Command Bar catalog: built from the live system - every action, its phrasings, the agent's plans by
customer situation, questions, tasks, set-up commands, safety - as a PDF guide and an Excel workbook."""

import os
import time

from app.documents import read_xlsx
from app.intent_engine.intent_registry import BUILTIN
from app.models.auth import User
from app.orchestration import command_catalog


def test_the_catalog_covers_every_action_and_its_plans(client):
    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        start = time.time()
        data = command_catalog.build(db, 1, user)
        took = time.time() - start
    codes = {i["code"] for i in data["intents"]}
    assert len(codes) >= 150 and {"INT-05", "INT-137", "INT-11", "INT-90"} <= codes
    assert all(any(p["code"] == c for p in data["phrasings"]) for c in codes)  # every action has phrasings
    assert data["stats"]["phrasings"] > 1000
    # the agent's plan for a quote, by situation: Presales first for a configured opportunity
    quote = [c for c in data["situation_chains"] if c["code"] == "INT-05"]
    configured = next(c for c in quote if any("configured" in s for s in c["situations"]))
    assert configured["chain"] == ["INT-38", "INT-18", "INT-05"]
    roaming = next(c for c in data["situation_chains"] if c["code"] == "INT-140" and any("suspended" in s and "line" in s for s in c["situations"]))
    assert roaming["chain"][0] == "INT-143"
    assert any(q["family"] == "KPI" for q in data["questions"]) and data["glossary"]
    assert data["safety"] and data["unknown"] and data["chains"]
    print(f"\ncatalog: {data['stats']} built in {took:.1f}s")


def test_the_catalog_downloads_as_pdf_and_excel(client):
    pdf = client.get("/api/assistant/catalog", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-" and len(pdf.content) > 50_000
    xlsx = client.get("/api/assistant/catalog", params={"format": "xlsx"})
    assert xlsx.status_code == 200
    sheets = dict(read_xlsx(xlsx.content))
    assert {"Read me", "Actions", "Phrasings", "Agent plans", "Multi-step", "Questions", "Safety"} <= set(sheets)
    assert len(sheets["Actions"]) - 1 >= 150 and len(sheets["Phrasings"]) > 1000
    out = os.environ.get("BRT360_CATALOG_OUT")
    if out:  # write the two files somewhere to read them
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, "BRT360_Command_Bar_Catalog.pdf"), "wb").write(pdf.content)
        open(os.path.join(out, "BRT360_Command_Bar_Catalog.xlsx"), "wb").write(xlsx.content)
    assert client.get("/api/assistant/catalog", params={"format": "doc"}).status_code == 422
    assert len(BUILTIN) >= 150
