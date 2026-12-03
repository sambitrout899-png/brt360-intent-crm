"""Basic format checks for the details people type in - one rule for every place they are saved (adding a prospect or
consumer, editing the account, page fields, custom fields, bulk loads, users) and for the forms that ask for them.
frontend/src/formats.ts mirrors these rules so a form can say what's wrong while you type; the server still decides.

- email: name@domain.tld - no spaces, one @, no "..", domain labels of letters/digits/hyphens, a 2+ letter ending,
  at most 254 characters (64 before the @).
- phone: an optional leading "+", then digits with spaces, dashes, dots or brackets between them; 7 to 15 digits
  (E.164 allows at most 15); not one digit repeated ("0000000000"). A +91 number has a 10-digit national number.
- mobile: a phone number that, unless it is international (+ and a country code other than 91), is an Indian mobile:
  10 digits starting 6-9, optionally after +91 / 91 / 0. A consumer's (B2C) phone is their mobile number.
- Indian identifiers (when the country is India or not given): PIN code, GSTIN, PAN, CIN; and Aadhaar, IFSC,
  passport, voter ID and driving licence numbers; elsewhere a postal code is 3-10 letters/digits.
- website, date of birth (a real date, not in the future, under 120 years ago), person's names (letters only).

Values are stored as typed, trimmed."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

_PHONE_CHARS = re.compile(r"^\+?\(?[0-9][0-9 ().-]*[0-9]$")
_EMAIL_LOCAL = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
_EMAIL_DOMAIN = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")
_PERSON_NAME = re.compile(r"^[^\W\d_]+(?:[ .'\-]+[^\W\d_]+)*\.?$")
PHONE_HINT = "a phone number of 7 to 15 digits, e.g. +91 98450 12345"
MOBILE_HINT = "a 10-digit mobile number starting with 6, 7, 8 or 9 (e.g. 98450 12345), or an international number starting with +"

# name -> (pattern, what it must be). Also the named formats of page validation rules ("PAN must be a valid PAN").
FORMATS: dict[str, tuple[str, str]] = {
    "gstin": (r"^(?:0[1-9]|[1-3][0-9]|9[79])[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", "a valid 15-character GSTIN"),
    "pan": (r"^[A-Z]{5}[0-9]{4}[A-Z]$", "a valid PAN (e.g. ABCDE1234F)"),
    "cin": (r"^[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$", "a valid 21-character CIN"),
    "pincode": (r"^[1-9][0-9]{5}$", "a valid 6-digit PIN code"),
    "postal": (r"^[A-Z0-9][A-Z0-9 -]{1,8}[A-Z0-9]$", "a valid postal code (3 to 10 letters or digits)"),
    "mobile": (r"^(\+91[ -]?)?[6-9][0-9]{9}$", "a valid 10-digit mobile number"),
    "aadhaar": (r"^[2-9][0-9]{11}$", "a valid 12-digit Aadhaar number"),
    "email": (r"^[^@\s]+@[^@\s]+\.[^@\s]+$", "a valid email address"),
    "website": (r"^(https?://)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(:[0-9]{1,5})?([/?#][^\s]*)?$", "a valid website address"),
    "ifsc": (r"^[A-Z]{4}0[A-Z0-9]{6}$", "a valid IFSC code (e.g. SBIN0001234)"),
    "passport": (r"^[A-Z][0-9]{7}$", "a valid passport number (a letter and 7 digits, e.g. K1234567)"),
    "voter_id": (r"^[A-Z]{3}[0-9]{7}$", "a valid voter ID (3 letters and 7 digits, e.g. ABC1234567)"),
    "driving_licence": (r"^[A-Z]{2}[0-9]{13}$", "a valid driving licence number (e.g. KA01 20110012345)"),
}
# formats whose value is compared without spaces/dashes and in capitals
_COMPACT = {"gstin", "pan", "cin", "pincode", "aadhaar", "ifsc", "passport", "voter_id", "driving_licence"}
_INDIA_ONLY = {"gstin", "pan", "cin", "pincode"}

# a field's key -> the check it gets
_KEY_KINDS: dict[str, str] = {
    "email": "email", "contact_email": "email", "billing_email": "email", "alternate_email": "email",
    "phone": "phone", "contact_phone": "phone", "alternate_phone": "phone", "landline": "phone", "office_phone": "phone",
    "mobile": "mobile", "mobile_number": "mobile", "msisdn": "msisdn", "whatsapp": "mobile", "whatsapp_number": "mobile",
    "contact_mobile": "mobile", "alternate_mobile": "mobile",
    "postal_code": "postal_code", "pincode": "postal_code", "pin_code": "postal_code", "zip": "postal_code", "zip_code": "postal_code",
    "tax_id": "gstin", "gstin": "gstin", "gst_number": "gstin", "gst": "gstin",
    "pan": "pan", "pan_number": "pan",
    "registration_number": "cin", "cin": "cin",
    "aadhaar": "aadhaar", "aadhaar_number": "aadhaar",
    "ifsc": "ifsc", "ifsc_code": "ifsc",
    "website": "website", "web_site": "website",
    "date_of_birth": "dob", "dob": "dob", "birth_date": "dob",
    "first_name": "person_name", "last_name": "person_name", "middle_name": "person_name", "contact_name": "person_name",
    "id_number": "id_number", "name": "name",
}
_LABELS = {"tax_id": "GSTIN", "gstin": "GSTIN", "pan": "PAN", "cin": "CIN", "registration_number": "Company registration no. (CIN)",
           "ifsc": "IFSC", "ifsc_code": "IFSC", "postal_code": "PIN code", "pincode": "PIN code", "pin_code": "PIN code",
           "msisdn": "Mobile number (MSISDN)", "id_number": "ID proof number", "dob": "Date of birth"}
_ID_TYPES = {"aadhaar": "aadhaar", "pan": "pan", "passport": "passport", "voter id": "voter_id", "voter_id": "voter_id",
             "epic": "voter_id", "driving licence": "driving_licence", "driving license": "driving_licence",
             "driving_licence": "driving_licence", "dl": "driving_licence"}


def _text(value: Any) -> str:
    return str(value if value is not None else "").strip()


def is_india(country: Any) -> bool:
    """India - or no country given (the default market)."""
    return _text(country).lower() in ("", "india", "in", "ind", "bharat", "+91", "91")


def phone_problem(value: Any) -> str | None:
    """Why this isn't a phone number - or None when it is (or is blank)."""
    text = _text(value)
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if not _PHONE_CHARS.match(text) or text.count("+") > 1:
        return f"must be {PHONE_HINT} - only digits, spaces, dashes, brackets and a leading +"
    if not 7 <= len(digits) <= 15:
        return f"must be {PHONE_HINT} (it has {len(digits)} digits)"
    if len(set(digits)) == 1:
        return "is not a real phone number"
    national = _indian_national(text, digits)
    if national is not None and (len(national) != 10 or national[0] == "0"):
        return "must have 10 digits after +91, e.g. +91 98450 12345"
    return None


def _indian_national(text: str, digits: str) -> str | None:
    """The national number of a number written with +91 / 0091 - None when it isn't written that way."""
    if text.startswith("+91"):
        national = digits[2:]
    elif digits.startswith("0091"):
        national = digits[4:]
    else:
        return None
    return national[1:] if len(national) == 11 and national.startswith("0") else national


def mobile_problem(value: Any) -> str | None:
    """A phone number that is an Indian mobile (10 digits from 6-9) unless written as an international number."""
    problem = phone_problem(value)
    text = _text(value)
    if problem or not text:
        return problem
    digits = re.sub(r"\D", "", text)
    national = _indian_national(text, digits)
    if national is None:
        if text.startswith("+") or digits.startswith("00"):
            return None  # another country's number
        national = digits[2:] if len(digits) == 12 and digits.startswith("91") else digits[1:] if len(digits) == 11 and digits.startswith("0") else digits
    if len(national) != 10 or national[0] not in "6789":
        return f"must be {MOBILE_HINT}"
    return None


def email_problem(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    local, at, domain = text.rpartition("@")
    if (not at or len(text) > 254 or len(local) > 64 or not _EMAIL_LOCAL.match(local) or not _EMAIL_DOMAIN.match(domain)):
        return "must be an email address, e.g. name@company.com"
    return None


def format_problem(name: str, value: Any) -> str | None:
    """A named format (FORMATS) - 'must be a valid PAN (e.g. ABCDE1234F)' or None."""
    pattern, what = FORMATS[name]
    text = _text(value)
    if not text:
        return None
    if name in _COMPACT:
        text = re.sub(r"[\s-]", "", text).upper()
    elif name == "postal":
        text = text.upper()
    flags = re.I if name in ("email", "website") else 0
    if not re.fullmatch(pattern, text, flags):
        return f"must be {what}"
    if name == "aadhaar" and len(set(text)) == 1:
        return f"must be {what}"
    return None


def dob_problem(value: Any, today: dt.date | None = None) -> str | None:
    text = _text(value)
    if not text:
        return None
    try:
        born = dt.date.fromisoformat(text[:10])
    except ValueError:
        return "must be a date (YYYY-MM-DD)"
    today = today or dt.date.today()
    if born > today:
        return "cannot be in the future"
    if (today - born).days > 120 * 366:
        return "is more than 120 years ago"
    return None


def person_name_problem(value: Any) -> str | None:
    text = _text(value)
    if text and not _PERSON_NAME.match(text):
        return "must contain only letters, spaces, dots, apostrophes and hyphens"
    if len(text) > 100:
        return "is too long (at most 100 characters)"
    return None


def name_problem(value: Any) -> str | None:
    """A record's name - something readable, not just symbols."""
    text = _text(value)
    if text and not re.search(r"[^\W_]", text):
        return "must contain letters or digits"
    if len(text) > 200:
        return "is too long (at most 200 characters)"
    return None


def kind_for(key: str, context: dict[str, Any] | None = None) -> str | None:
    """The check a field gets from its key (and the record around it: its segment, country, ID type)."""
    context = context or {}
    key = str(key).strip().lower()
    kind = _KEY_KINDS.get(key)
    if kind is None:
        if key.endswith("_email"):
            kind = "email"
        elif key.endswith("_msisdn"):
            kind = "msisdn"
        elif key.endswith("_mobile"):
            kind = "mobile"
        elif key.endswith("_phone"):
            kind = "phone"
    if kind == "phone" and key == "phone" and str(context.get("segment") or "").upper() == "B2C":
        return "mobile"  # a consumer's phone is their mobile number
    if kind == "postal_code":
        return "pincode" if is_india(context.get("country")) else "postal"
    if kind in _INDIA_ONLY and not is_india(context.get("country")):
        return None
    if kind == "id_number":
        return _ID_TYPES.get(_text(context.get("id_type")).lower())
    return kind


def problem(kind: str, value: Any) -> str | None:
    if kind == "email":
        return email_problem(value)
    if kind == "phone":
        return phone_problem(value)
    if kind == "mobile":
        return mobile_problem(value)
    if kind == "msisdn":  # country code + number, often written without the +: Indian ones must be mobiles
        digits = re.sub(r"\D", "", _text(value))
        if len(digits) == 10 or (len(digits) == 12 and digits.startswith("91")) or _text(value).startswith("+91"):
            return mobile_problem(value)
        return phone_problem(value)
    if kind == "dob":
        return dob_problem(value)
    if kind == "person_name":
        return person_name_problem(value)
    if kind == "name":
        return name_problem(value)
    if kind in FORMATS:
        return format_problem(kind, value)
    return None


def check(values: dict[str, Any], keys: tuple[str, ...] | None = None, labels: dict[str, str] | None = None,
          context: dict[str, Any] | None = None, segment: str | None = None) -> list[str]:
    """The problems with the details among `values` ("Phone must be ...") - every key with a known format, or only
    `keys`. `context`: the rest of the record (segment, country, id_type) when `values` is only part of it."""
    ctx = {**(context or {}), **values}
    if segment:
        ctx["segment"] = segment
    out = []
    for key in (keys if keys is not None else tuple(values)):
        if key not in values or values[key] is None or isinstance(values[key], (dict, list, bool)):
            continue
        kind = kind_for(key, ctx)
        if kind is None and keys is not None:  # asked for explicitly: guess from the name
            kind = "mobile" if "mobile" in key else "phone" if "phone" in key else "email" if "email" in key else None
        found = problem(kind, values[key]) if kind else None
        if found:
            out.append(f"{(labels or {}).get(key) or _LABELS.get(key) or key.replace('_', ' ').capitalize()} {found}")
    phone, alternate = (re.sub(r"\D", "", _text(ctx.get(k)))[-10:] for k in ("phone", "alternate_phone"))
    if phone and phone == alternate and "alternate_phone" in values:
        out.append(f"{(labels or {}).get('alternate_phone') or 'Alternate phone'} must be different from the main number")
    return out


def clean(values: dict[str, Any], keys: tuple[str, ...] | None = None, labels: dict[str, str] | None = None,
          context: dict[str, Any] | None = None, segment: str | None = None) -> None:
    """Raise ValueError when a detail is malformed."""
    problems = check(values, keys, labels, context, segment)
    if problems:
        raise ValueError("; ".join(problems))
