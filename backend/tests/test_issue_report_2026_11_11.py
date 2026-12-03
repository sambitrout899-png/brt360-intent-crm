"""The defects reported in issues_report_2026-11-11 - each replayed through the API as the person who hit it."""
from app.auth import hash_password
from app.models.auth import User, UserRole
from app.models.tenant import Tenant


def run(client, code, user_id=None, **entities):
    headers = {"X-Test-User-Id": str(user_id)} if user_id else {}
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}, headers=headers).json()


def say(client, text, user_id=None):
    headers = {"X-Test-User-Id": str(user_id)} if user_id else {}
    return client.post("/api/intents", json={"text": text}, headers=headers).json()


def _tenant_id(client):
    with client.TestSessionLocal() as db:
        return db.query(Tenant).filter(Tenant.slug == "default").one().id


def _user(client, email, role=UserRole.agent):
    with client.TestSessionLocal() as db:
        user = User(tenant_id=_tenant_id(client), email=email, password_hash=hash_password("password123"), name=email.split("@")[0], role=role)
        db.add(user)
        db.commit()
        return user.id


def _staff(client, position_name, *user_ids):
    position_id = next(p["id"] for p in client.get("/api/admin/positions").json() if p["name"] == position_name)
    assert client.put(f"/api/admin/positions/{position_id}/members", json={"user_ids": list(user_ids)}).status_code == 200
    return position_id


def _buttons(client, ref, user_id):
    out = client.post("/api/records/actions", json={"refs": [ref]}, headers={"X-Test-User-Id": str(user_id)}).json()
    return out.get(ref, [])


def _launch(client):
    say(client, "Launch a new bundle. name: Fiber 900, composition: Fiber500, segment: B2B-SMB, channel: B2B, price: 1000, discount: 0")


def _team(client):
    am, other_am, presales = _user(client, "am@issues.test"), _user(client, "am2@issues.test"), _user(client, "presales@issues.test")
    _staff(client, "Account Manager", am, other_am)
    _staff(client, "Presales", presales)
    return am, other_am, presales


def _deal(client, am, company="Issue Co"):
    body = say(client, f"Qualify this lead. company_name: {company}, source: referral, region: North", am)
    return body["result"]["opportunity_id"]


# ------------------------------------------------------------ CRM-BUG-018: an approved lead is a Qualified deal


def test_bug_018_approved_lead_shows_under_qualified(client):
    _launch(client)
    am, _, _ = _team(client)
    opp = _deal(client, am)
    # the deal starts at its first stage (tenants' state models and flows build on "draft"); its lead is qualified,
    # and the pipeline board shows a new deal under Qualified (PipelinePage boardStage)
    deal = client.get(f"/api/opportunities/{opp}").json()
    assert deal["stage"] == "draft"
    assert client.get(f"/api/leads/{deal['lead_id']}").json()["status"] == "qualified"


# ------------------------------------------------------------ CRM-BUG-009 / 022 / 010 / 021: whose deal it is


def test_bug_009_only_the_owner_works_the_deal(client):
    _launch(client)
    am, other_am, presales = _team(client)
    opp = _deal(client, am)
    mine = {b["intent"] for b in _buttons(client, f"opportunity:{opp}", am)}
    assert "INT-37" in mine and "INT-29" in mine  # configure, and Edit (CRM-BUG-021)
    assert _buttons(client, f"opportunity:{opp}", other_am) == []  # someone else's deal: no buttons
    refused = run(client, "INT-37", other_am, opportunity_id=opp, offering_name="Fiber 900",
                  pricing_attributes={"Bandwidth": "100 Mbps", "Contract term": "36 months"})
    assert refused["status"] != "executed" and "assigned to" in str(refused), refused
    assert run(client, "INT-37", am, opportunity_id=opp, offering_name="Fiber 900",
               pricing_attributes={"Bandwidth": "100 Mbps", "Contract term": "36 months"})["status"] == "executed"


def test_bug_022_feasibility_is_presales_not_the_account_manager(client):
    _launch(client)
    am, _, presales = _team(client)
    opp = _deal(client, am)
    run(client, "INT-37", am, opportunity_id=opp, offering_name="Fiber 900", pricing_attributes={"Bandwidth": "100 Mbps", "Contract term": "36 months"})
    sent = run(client, "INT-38", am, opportunity_id=opp, address="12 King Fahd Road")
    assert sent["result"]["stage"] == "in_feasibility", sent
    assert not any(b["intent"] == "INT-18" for b in _buttons(client, f"opportunity:{opp}", am))
    assert not any(a["code"] == "INT-18" for a in sent.get("next_actions") or [])
    assert run(client, "INT-18", am, opportunity_id=opp, decision="feasible")["status"] != "executed"
    assert any(b["intent"] == "INT-18" for b in _buttons(client, f"opportunity:{opp}", presales))
    passed = run(client, "INT-18", presales, opportunity_id=opp, decision="feasible", notes="ok")
    assert passed["result"]["stage"] == "feasible", passed
    assert any(b["intent"] == "INT-05" for b in _buttons(client, f"opportunity:{opp}", am))  # back with the AM


def test_bug_010_a_transferred_deal_comes_back_to_its_new_owner(client):
    _launch(client)
    am, other_am, presales = _team(client)
    opp = _deal(client, am)
    moved = run(client, "INT-32", None, entity_type="opportunity", entity_id=opp, to_user="am2@issues.test")
    assert moved["status"] == "executed", moved
    run(client, "INT-37", other_am, opportunity_id=opp, offering_name="Fiber 900", pricing_attributes={"Bandwidth": "100 Mbps", "Contract term": "36 months"})
    run(client, "INT-38", other_am, opportunity_id=opp, address="12 King Fahd Road")
    run(client, "INT-18", presales, opportunity_id=opp, decision="feasible", notes="ok")
    owner = client.get(f"/api/records/opportunity/{opp}").json()["owner_user"]
    assert owner and owner["id"] == other_am, owner


# ------------------------------------------------------------ CRM-BUG-008: an approver only decides


def test_bug_008_the_approver_only_sees_the_decision(client):
    _launch(client)
    am, _, _ = _team(client)
    director = _user(client, "board@issues.test")
    client.post("/api/admin/positions", json={"name": "Deal Board", "user_ids": [director], "data_scope": "org"})
    position = next(p["id"] for p in client.get("/api/admin/positions").json() if p["name"] == "Deal Board")
    assert client.post("/api/admin/approval-rules", json={"name": "Losing a deal", "kind": "record", "entity_type": "opportunity",
                                                          "trigger_state": "lost", "tiers": [{"position_id": position}]}).status_code == 201
    opp = _deal(client, am)
    asked = run(client, "INT-31", am, entity_type="opportunity", entity_id=opp, action="close_lost")
    assert asked["result"]["waiting_for"] == "Deal Board", asked
    labels = {b["label"]: b for b in _buttons(client, f"opportunity:{opp}", director)}
    assert labels and all(b["intent"] == "INT-36" for b in labels.values()), labels
    assert not any(b["intent"] in ("INT-31", "INT-37", "INT-58") for b in _buttons(client, f"opportunity:{opp}", am))


# ------------------------------------------------------------ CRM-FEAT-008: a closed deal reopens


def test_feat_008_reopen_a_lost_deal(client):
    _launch(client)
    am, _, _ = _team(client)
    opp = _deal(client, am)
    assert run(client, "INT-31", am, entity_type="opportunity", entity_id=opp, action="close_lost")["status"] == "executed"
    reopen = next(b for b in _buttons(client, f"opportunity:{opp}", am) if b["intent"] == "INT-31")
    # the button opens the form: it is ready to run as it is
    prepared = client.post("/api/intents/prepare", json={"intent_type": "INT-31", "entities": reopen["entities"]},
                           headers={"X-Test-User-Id": str(am)}).json()
    assert prepared["ready"], (prepared["blockers"], prepared.get("missing"))
    done = run(client, reopen["intent"], am, **reopen["entities"])
    assert done["status"] == "executed", done
    assert client.get(f"/api/opportunities/{opp}").json()["stage"] == "draft"


# ------------------------------------------------------------ CRM-BUG-024: the creator owns a new customer


def test_bug_024_a_new_prospect_has_an_owner(client):
    am, _, _ = _team(client)
    party = run(client, "INT-15", am, name="Owner Co", email="ops@owner.example.com")["result"]["party_id"]
    overview = client.get(f"/api/customers/{party}/overview").json()
    assert overview["facts"]["owner"] == "am", overview["facts"]
    # CRM-BUG-001: the prospect's page offers a credit check
    assert any(a["code"] == "INT-58" for a in overview["next_actions"]), overview["next_actions"]


# ------------------------------------------------------------ CRM-BUG-012: nothing pre-selected for a decision


def test_bug_012_decision_is_not_preselected(client):
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-17", "entities": {}}).json()
    decision = next(f for f in form["fields"] if f["key"] == "decision")
    assert decision.get("value") in (None, "") and decision.get("default") in (None, ""), decision


# ------------------------------------------------------------ CRM-BUG-013: Retire a product in the system test suite


def test_bug_013_retire_a_product_in_the_system_tests(client):
    from app.models.system_tests import SystemTestCase
    from app.orchestration import system_tests

    _launch(client)
    say(client, "Launch a new bundle. name: Fiber 950, composition: Fiber500, segment: B2B-SMB, channel: B2B, price: 1100, discount: 0")
    with client.TestSessionLocal() as db:
        admin = db.query(User).filter(User.role == UserRole.admin, User.tenant_id == _tenant_id(client)).first()
        suite = system_tests.generate(db, _tenant_id(client), admin)
        db.commit()
        cases = db.query(SystemTestCase).filter(SystemTestCase.suite_id == suite.id, SystemTestCase.target == "INT-03").all()
        assert cases, "no Retire a product cases"
        from app.crm_core import access_service

        run_row = system_tests.start_run(db, _tenant_id(client), admin, access_service.resolve(db, admin, None, None), suite, {})
        db.commit()
        results = {c.kind: system_tests.run_case(client.TestSessionLocal, run_row, c) for c in cases}
    outcomes = {k: (r[0], r[1], [(e.get("request"), (e.get("response") or {}).get("rationale")) for e in r[2]]) for k, r in results.items()}
    assert all(status == "passed" for status, *_ in outcomes.values()), outcomes
    with client.TestSessionLocal() as db:  # rolled back: both products still on sale
        from app.models.catalog import OfferingStatus, ProductOffering

        assert {o.name for o in db.query(ProductOffering).filter(ProductOffering.status == OfferingStatus.active)} >= {"Fiber 900", "Fiber 950"}


# ------------------------------------------------------------ CRM-BUG-019: the price follows the configuration


def test_bug_019_price_follows_the_configuration(client):
    _launch(client)
    am, _, _ = _team(client)
    opp = _deal(client, am)

    def price(**attrs):
        body = {"pricing_attributes": attrs, "opportunity_id": opp, "quantity": 1}
        return client.post("/api/catalog/configuration/Fiber 900/price", json=body, headers={"X-Test-User-Id": str(am)}).json()

    # no price impacts set: the price can't move - and the form is told so, instead of a price that silently stays
    slow, fast = price(Bandwidth="100 Mbps"), price(Bandwidth="1 Gbps")
    assert slow["configuration_priced"] is False and fast["configured_price"] == slow["configured_price"]
    # with price impacts (Product Modeller), each change of configuration re-prices
    assert say(client, "Design Fiber 900: Bandwidth: 100 Mbps +0, 500 Mbps +800, 1 Gbps +1500 required default 100 Mbps")["status"] == "executed"
    slow, fast = price(Bandwidth="100 Mbps"), price(Bandwidth="1 Gbps")
    assert slow["configuration_priced"] is True and fast["configured_price"] == slow["configured_price"] + 1500, (slow, fast)


# ------------------------------------------------------------ CRM-BUG-011: a postpaid mobile order needs no installation address


def test_bug_011_postpaid_mobile_order_without_an_address(client, monkeypatch):
    from tests.test_b2c_direct_order import one_step

    one_step(monkeypatch)  # the one-step order activates the line at once
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    party = run(client, "INT-41", name="Mobile Only", phone="98450 12345")["result"]["party_id"]
    body = run(client, "INT-104", party_id=party, products=[{"offering_name": "Postpaid 399", "quantity": 1}], order_channel="store")
    assert body["status"] == "executed", body
    assert "installation address" not in str(body).lower()
    # a broadband service still needs one
    say(client, "Launch a new bundle. name: Home Fiber 100, composition: Fiber100, segment: B2C, channel: B2C, price: 799, discount: 0")
    home = run(client, "INT-104", party_id=party, products=[{"offering_name": "Home Fiber 100", "quantity": 1}], order_channel="store")
    assert home["status"] != "executed" and "installation address" in str(home).lower(), home


# ------------------------------------------------------------ CRM-BUG-023: a Bangalore site gets its VLAN and port


def test_bug_023_bangalore_vlan_and_port(client):
    _launch(client)
    assert client.post("/api/inventory/sample").status_code == 200
    am, _, presales = _team(client)
    opp = _deal(client, am)
    # a Bangalore site in an area an exchange serves gets its VLAN and port
    served = client.get(f"/api/inventory/opportunities/{opp}", params={"address": "4 Indiranagar, Bengaluru"}).json()
    assert served["location"] == "BLR-EX-02", served
    checks = {c["resource_type"]: c for c in served["checks"]}
    assert all(checks[r]["available"] for r in ("vlan", "port") if r in checks), checks
    # one no exchange covers is not feasible (no port of another area is taken) - and the screen says why and what to do
    outside = client.get(f"/api/inventory/opportunities/{opp}", params={"address": "12 MG Road, Bengaluru"}).json()
    assert outside["location"] == "BLR" and not outside["feasible"]
    assert "isn't covered" in outside["coverage_hint"] and "koramangala" in outside["coverage_hint"], outside


# ------------------------------------------------------------ CRM-BUG-016 / 017 (in Testing): a B2C prospect's contact and ID proof


def test_bug_016_017_b2c_prospect_needs_contact_and_id(client):
    bare = run(client, "INT-15", name="Ravi Kumar", segment="B2C")
    assert bare["status"] != "executed" and "mobile number is mandatory" in str(bare).lower(), bare
    no_id = run(client, "INT-15", name="Ravi Kumar", segment="B2C", phone="98450 12345")
    assert no_id["status"] != "executed" and "id proof number is mandatory" in str(no_id).lower(), no_id
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-15", "entities": {"segment": "B2C", "name": "Ravi Kumar"}}).json()
    assert next(f for f in form["fields"] if f["key"] == "phone")["required"]  # marked * on the form (CRM-TASK-002)
    assert "phone" in form["missing"]
    ok = run(client, "INT-15", name="Ravi Kumar", segment="B2C", phone="98450 12345",
             details={"id_type": "Aadhaar", "id_number": "2345 6789 0123"})
    assert ok["status"] == "executed", ok
    bad_id = run(client, "INT-15", name="Ravi Kumar", segment="B2C", phone="98450 12346", details={"id_type": "PAN", "id_number": "12345"})
    assert bad_id["status"] != "executed" and "valid PAN" in str(bad_id), bad_id
    # a business prospect is unchanged
    assert run(client, "INT-15", name="Plain Co", segment="B2B")["status"] == "executed"


# ------------------------------------------------------------ CRM-BUG-015: an admin deletes a user


def test_bug_015_admin_deletes_a_user(client):
    fresh = client.post("/api/admin/users", json={"email": "gone@default.local", "password": "Long-Enough-Pass-2026!", "name": "Gone Soon"}).json()
    assert client.delete(f"/api/admin/users/{fresh['id']}").json()["outcome"] == "deleted"
    worked = _user(client, "worked@default.local")
    run(client, "INT-15", worked, name="Worked Co")
    out = client.delete(f"/api/admin/users/{worked}").json()
    assert out["outcome"] == "anonymised", out
    emails = [u["email"] for u in client.get("/api/admin/users").json()]
    assert "gone@default.local" not in emails and "worked@default.local" not in emails
    me = next(u for u in client.get("/api/admin/users").json() if u["role"] == "admin")
    assert client.delete(f"/api/admin/users/{me['id']}").status_code == 400  # not yourself / not the last admin
