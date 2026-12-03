"""Sending one message to a customer over email, SMS or WhatsApp - the providers behind them.

    send(channel, to, subject, body) -> Sent(status, provider, ref, detail)

status is "sent" (the provider took it), "simulated" (that channel's provider is off - recorded, nothing left the
server), or "failed" (the provider refused, or couldn't be reached; detail says why). Inside a rehearsal or a
system test (outbound_guard.simulation) nothing is ever sent.

  email     SMTP - NOTIFY_EMAIL=smtp and the SMTP_* settings (the same account platform notifications use)
  sms       NOTIFY_SMS = off | twilio | webhook
  whatsapp  NOTIFY_WHATSAPP = off | twilio | meta | webhook   (meta = the WhatsApp Cloud API; outside the customer's
            24-hour window WhatsApp only takes an approved template - META_WHATSAPP_TEMPLATE, one body parameter)

Phone numbers go out in E.164 (+<country><number>); a 10-digit number is taken as Indian (+91), the platform's
home market - contact_format checks numbers when they are saved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings
from app.outbound_guard import simulating

TIMEOUT = 15.0
_EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}$")


@dataclass
class Sent:
    status: str
    provider: str = ""
    ref: str = ""
    detail: str = ""


def e164(phone: str | None) -> str:
    digits = re.sub(r"[^\d+]", "", str(phone or ""))
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("+"):
        return digits if 8 <= len(digits) <= 16 else ""
    digits = digits.lstrip("0")
    if len(digits) == 10:
        return "+91" + digits
    if len(digits) == 12 and digits.startswith("91"):
        return "+" + digits
    return ""


def valid_email(value: str | None) -> bool:
    return bool(_EMAIL.match(str(value or "").strip()))


def provider_of(channel: str) -> str:
    s = get_settings()
    if channel == "email":
        return "smtp" if s.notify_email == "smtp" else "off"
    if channel == "sms":
        return s.notify_sms if s.notify_sms in ("twilio", "webhook") else "off"
    if channel == "whatsapp":
        return s.notify_whatsapp if s.notify_whatsapp in ("twilio", "meta", "webhook") else "off"
    return "off"


def status() -> dict[str, dict[str, Any]]:
    """Which provider each channel goes out through, and whether it is set up enough to work."""
    s = get_settings()
    ready = {
        "smtp": bool(s.smtp_host),
        "twilio": bool(s.twilio_account_sid and s.twilio_auth_token),
        "meta": bool(s.meta_whatsapp_token and s.meta_whatsapp_phone_id),
        "webhook": bool(s.notify_webhook_url),
        "off": True,
    }
    out = {}
    for channel in ("email", "sms", "whatsapp"):
        p = provider_of(channel)
        out[channel] = {"provider": p, "live": p != "off", "ready": ready.get(p, False),
                        "note": "recorded only - nothing is sent until a provider is set" if p == "off"
                        else ("set up" if ready.get(p) else f"{p} is chosen but its settings are missing")}
    return out


def send(channel: str, to: str, subject: str, body: str) -> Sent:
    provider = provider_of(channel)
    if simulating():
        return Sent("simulated", provider, "", "a rehearsal - nothing leaves the platform")
    if provider == "off":
        return Sent("simulated", "off", "", f"{channel} delivery is off - would go to {to}")
    try:
        if channel == "email":
            return _smtp(to, subject, body)
        number = e164(to)
        if not number:
            return Sent("failed", provider, "", f"'{to}' is not a phone number that can be reached")
        if provider == "twilio":
            return _twilio(channel, number, body)
        if provider == "meta":
            return _meta(number, body)
        if provider == "webhook":
            return _webhook(channel, number, subject, body)
    except Exception as exc:  # noqa: BLE001 - recorded on the notification; the next message goes on
        return Sent("failed", provider, "", f"{type(exc).__name__}: {exc}"[:480])
    return Sent("failed", provider, "", f"no way to send {channel}")


def _smtp(to: str, subject: str, body: str) -> Sent:
    from app.crm_core.notification_delivery import _send_email

    if not valid_email(to):
        return Sent("failed", "smtp", "", f"'{to}' is not an email address")
    _send_email([to], subject, body)
    return Sent("sent", "smtp", "", to)


def _twilio(channel: str, number: str, body: str) -> Sent:
    s = get_settings()
    sender = s.twilio_whatsapp_from if channel == "whatsapp" else s.twilio_sms_from
    if not (s.twilio_account_sid and s.twilio_auth_token and sender):
        return Sent("failed", "twilio", "", "Twilio account, token or sender number is missing")
    data = {"To": f"whatsapp:{number}" if channel == "whatsapp" else number, "Body": body}
    if sender.startswith("MG") and channel == "sms":
        data["MessagingServiceSid"] = sender
    else:
        data["From"] = f"whatsapp:{sender}" if channel == "whatsapp" else sender
    with httpx.Client(timeout=TIMEOUT, trust_env=False) as client:
        r = client.post(f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Messages.json", data=data,
                        auth=(s.twilio_account_sid, s.twilio_auth_token))
    if r.status_code >= 300:
        return Sent("failed", "twilio", "", f"Twilio said {r.status_code}: {r.text[:300]}")
    return Sent("sent", "twilio", str(r.json().get("sid", "")), number)


def _meta(number: str, body: str) -> Sent:
    s = get_settings()
    to = number.lstrip("+")
    if s.meta_whatsapp_template:
        payload: dict[str, Any] = {"messaging_product": "whatsapp", "to": to, "type": "template",
                                   "template": {"name": s.meta_whatsapp_template, "language": {"code": "en"},
                                                "components": [{"type": "body", "parameters": [{"type": "text", "text": body[:1000]}]}]}}
    else:
        payload = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": body[:4000]}}
    with httpx.Client(timeout=TIMEOUT, trust_env=False) as client:
        r = client.post(f"https://graph.facebook.com/v19.0/{s.meta_whatsapp_phone_id}/messages", json=payload,
                        headers={"Authorization": f"Bearer {s.meta_whatsapp_token}"})
    if r.status_code >= 300:
        return Sent("failed", "meta", "", f"WhatsApp said {r.status_code}: {r.text[:300]}")
    ids = (r.json().get("messages") or [{}])
    return Sent("sent", "meta", str(ids[0].get("id", "")), number)


def _webhook(channel: str, number: str, subject: str, body: str) -> Sent:
    s = get_settings()
    headers = {"Authorization": f"Bearer {s.notify_webhook_token}"} if s.notify_webhook_token else {}
    with httpx.Client(timeout=TIMEOUT, trust_env=False, follow_redirects=False) as client:
        r = client.post(s.notify_webhook_url, json={"channel": channel, "to": number, "subject": subject, "body": body}, headers=headers)
    if r.status_code >= 300:
        return Sent("failed", "webhook", "", f"the gateway said {r.status_code}: {r.text[:300]}")
    ref = ""
    try:
        ref = str((r.json() or {}).get("id") or "")
    except ValueError:
        pass
    return Sent("sent", "webhook", ref, number)
