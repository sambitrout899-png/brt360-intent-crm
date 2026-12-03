from test_post_order_scenarios import _installed, _product, say, invoke


def test_repro(client):
    asset_id, _, _ = _installed(client)
    _product(client, "Home Fiber Max", 800)
    changed = say(client, f"Change the product of asset {asset_id} to Home Fiber Max")
    done = invoke(client, "INT-108", order_id=changed["result"]["order_id"])
    print("WHY", done.get("rationale"))
