"""Every read the Service Management page makes answers on a fresh organization (nothing reported yet) and after
an incident - for an administrator and for an agent holding the page."""

from tests.test_service_ops import alarm, network

READS = ["/overview", "/outages?status=open&kind=", "/outages?status=&kind=planned", "/events?status=", "/problems",
         "/notifications?status=", "/settings", "/channels"]


def test_every_read_answers_on_an_empty_organization(client):
    for path in READS:
        r = client.get(f"/api/service-ops{path}")
        assert r.status_code == 200, (path, r.status_code, r.text[:300])


def test_every_read_answers_with_an_incident(client):
    network(client)
    number = alarm(client, node="BLR-EX-01-OLT-01", severity="critical", event_type="node_down")["outage_number"]
    for path in [*READS, f"/outages/{number}", f"/outages/{number}/preview?stage="]:
        r = client.get(f"/api/service-ops{path}")
        assert r.status_code == 200, (path, r.status_code, r.text[:300])
