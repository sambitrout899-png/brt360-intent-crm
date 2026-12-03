"""Lists stay fast however long they get: each list endpoint reads what its rows
show in a fixed number of queries (no query per row - "N+1"), answers a page
when asked (?limit=, the total in X-Total-Count), and is gzipped.

The budgets are per request, with a demo history loaded; a list that starts
asking per row again blows through them at once."""

import pytest
from sqlalchemy import event

# endpoint -> most SQL statements one request may send (with ~100 customers' history it is a few dozen at most)
BUDGETS = {
    "/api/quotes": 45,
    "/api/orders": 170,  # each product's design is read once per product, not per order
    "/api/customers": 25,
    "/api/parties": 20,
    "/api/leads": 20,
    "/api/opportunities": 25,
    "/api/tickets": 20,
    "/api/work-orders": 20,
    "/api/billing-accounts": 20,
    "/api/dashboard/summary": 30,
    "/api/order-management/orders": 25,
}


@pytest.fixture()
def seeded(client):
    from app.analytics import demo_data
    from app.models.auth import User

    with client.TestSessionLocal() as db:
        tid = db.query(User).first().tenant_id
        made = demo_data.seed_history(db, tid, customers=100, months=12, seed=7)
    assert made.get("seeded"), made
    return client


def _count(client):
    bind = client.TestSessionLocal.kw["bind"]
    seen = {"n": 0}

    def on(*_a, **_k):
        seen["n"] += 1

    event.listen(bind, "before_cursor_execute", on)
    return seen, lambda: event.remove(bind, "before_cursor_execute", on)


def test_every_list_reads_its_rows_in_a_fixed_number_of_queries(seeded):
    client = seeded
    rows = {}
    for path, budget in BUDGETS.items():
        client.get(path)  # first use of a path may warm caches
        seen, stop = _count(client)
        try:
            out = client.get(path)
        finally:
            stop()
        assert out.status_code == 200, (path, out.text[:300])
        body = out.json()
        rows[path] = len(body) if isinstance(body, (list, dict)) else 0
        assert seen["n"] <= budget, f"{path}: {seen['n']} queries for {rows[path]} rows (budget {budget}) - a query per row again?"
    assert rows["/api/quotes"] > 50 and rows["/api/orders"] > 20  # the budgets were tested against real lists


def test_record_buttons_for_a_page_of_records_are_read_together(seeded):
    from app.models.crm import Quote
    from app.models.orders import Order

    client = seeded
    with client.TestSessionLocal() as db:
        refs = [f"order:{i}" for (i,) in db.query(Order.id).limit(40)] + [f"quote:{i}" for (i,) in db.query(Quote.id).limit(40)]
    client.post("/api/records/actions", json={"refs": refs})
    seen, stop = _count(client)
    try:
        out = client.post("/api/records/actions", json={"refs": refs})
    finally:
        stop()
    assert out.status_code == 200 and len(out.json()) == len(refs)
    assert seen["n"] <= 4 * len(refs), f"{seen['n']} queries for {len(refs)} records' buttons"


def test_a_page_comes_with_the_total_and_responses_are_compressed(seeded):
    client = seeded
    first = client.get("/api/quotes?limit=10")
    total = int(first.headers["X-Total-Count"])
    assert len(first.json()) == 10 and total > 10
    second = client.get("/api/quotes?limit=10&offset=10")
    assert not {q["id"] for q in first.json()} & {q["id"] for q in second.json()}
    everything = client.get("/api/quotes")
    assert len(everything.json()) == total and "X-Total-Count" not in everything.headers  # no limit: the whole list, as before
    assert everything.headers.get("content-encoding") == "gzip"
    picker = client.get("/api/parties?q=&limit=5")
    assert len(picker.json()) == 5


def test_a_list_and_its_single_record_say_the_same(seeded):
    """The batched list builds each row exactly as the one-record endpoint does."""
    client = seeded
    for path in ("/api/quotes", "/api/orders", "/api/opportunities", "/api/leads"):
        rows = client.get(f"{path}?limit=15").json()
        for row in rows[:15]:
            one = client.get(f"{path}/{row['id']}").json()
            assert one == row, (path, row["id"])
