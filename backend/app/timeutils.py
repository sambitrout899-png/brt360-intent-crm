"""Single source of truth for "now" timestamps.

Returns a naive UTC datetime (not timezone-aware) - this matches every
DateTime column in the schema (none declared with timezone=True) and avoids
SQLite's lack of real timezone-aware storage causing naive/aware comparison
bugs elsewhere. datetime.utcnow() itself is deprecated as of Python 3.12+;
this is the non-deprecated equivalent.
"""

from __future__ import annotations

import datetime as _dt
import re
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
MONTH_WORD = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"


def _month_end(y: int, m: int) -> _dt.date:
    return _dt.date(y + (m == 12), m % 12 + 1, 1) - _dt.timedelta(days=1)


def named_period(text: str, today: _dt.date) -> tuple[str | None, str | None, str | None]:
    """The calendar period a question names outright, as (from, to, how it was said) - ISO dates, either end open:
    "between Jan and Mar 2026", "from October to December", "in October", "during Sept 2025", "since March",
    "in 2025", "since 2024". Relative words ("last month", "this year") are left to the caller."""
    low = text.lower()
    m = re.search(rf"\b(?:between|from)\s+{MONTH_WORD}(?:\s+(\d{{4}}))?\s+(?:and|to|till|until|-)\s+{MONTH_WORD}(?:\s+(\d{{4}}))?", low)
    if m:
        y2 = int(m.group(4) or today.year)
        y1 = int(m.group(2) or y2)
        a, b = _dt.date(y1, _MONTHS[m.group(1)[:3]], 1), _month_end(y2, _MONTHS[m.group(3)[:3]])
        if a > b:  # "from November to February": across the new year
            a = a.replace(year=a.year - 1)
        return a.isoformat(), b.isoformat(), f"{m.group(1).title()} to {m.group(3).title()} {y2}"
    m = re.search(rf"\b(in|during|for|of|since)\s+(?:the\s+month\s+of\s+)?{MONTH_WORD}(?:\s+(\d{{4}}))?\b", low)
    if m and not (m.group(2) == "may" and not m.group(3) and m.group(1) in ("for", "of")):  # "for may" is too often the verb
        mn = _MONTHS[m.group(2)[:3]]
        y = int(m.group(3) or (today.year if mn <= today.month else today.year - 1))
        if m.group(1) == "since":
            return _dt.date(y, mn, 1).isoformat(), None, f"since {m.group(2).title()} {y}"
        return _dt.date(y, mn, 1).isoformat(), _month_end(y, mn).isoformat(), f"{m.group(2).title()} {y}"
    m = re.search(r"\b(in|during|for|since)\s+(20\d\d)\b", low)
    if m:
        y = int(m.group(2))
        if m.group(1) == "since":
            return _dt.date(y, 1, 1).isoformat(), None, f"since {y}"
        return _dt.date(y, 1, 1).isoformat(), _dt.date(y, 12, 31).isoformat(), str(y)
    return None, None, None
