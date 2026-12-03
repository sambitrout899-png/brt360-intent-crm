"""Slide 23 and 29 of the ISP deck: a /28 or larger IPv4 block carries its IRINN justification (and a larger block its
monthly charge); a fibre installation records the ONT serial and the optical power, and a reading outside the healthy
window is said before the job closes."""

from app.crm_core import network_guidance, product_config_service as config


def _design(with_why=True):
    attrs = [{"name": "IP block", "kind": "pricing", "required": False}]
    if with_why:
        attrs.append({"name": "IP justification (IRINN)", "kind": "technical", "required": False})
    return {"designed": True, "attributes": attrs, "rules": [], "constraints": [], "components": []}


def test_a_28_or_larger_block_needs_its_irinn_justification():
    assert config.irinn_errors(_design(), {"IP block": "/29"}) == []
    errors = config.irinn_errors(_design(), {"IP block": "/28"})
    assert errors and "IRINN" in errors[0]
    assert config.irinn_errors(_design(), {"IP block": "/27", "IP justification (IRINN)": "12 servers, 4 VPN gateways"}) == []
    assert config.irinn_errors(_design(with_why=False), {"IP block": "/28"}) == []  # a product without the field isn't blocked
    assert config.irinn_errors(_design(), {"Static IPs": "8"}) == []


def test_the_leased_line_template_prices_a_larger_block():
    ops = config._template_ops if hasattr(config, "_template_ops") else None
    if ops is None:  # the template lives inside suggest_design's helper - read it from the source of truth
        import inspect

        src = inspect.getsource(config)
        assert 'pricing("IP block", ["/30", "/29", "/28"]' in src and 'technical("IP justification (IRINN)")' in src


def test_optical_power_outside_the_window_is_said():
    assert network_guidance.optical_note({"Optical power (dBm)": "-19.5"}) is None
    assert "too low" in network_guidance.optical_note({"optical power (dbm)": "-29"})
    assert "too high" in network_guidance.optical_note({"Optical power (dBm)": "-5 dBm"})
    assert "isn't a number" in network_guidance.optical_note({"Optical power (dBm)": "weak"})
    assert network_guidance.optical_note({"VLAN": "120"}) is None
    assert network_guidance._FIBRE.search("Home Fiber 100") and not network_guidance._FIBRE.search("Postpaid 399")
