"""System fields - what the platform keeps about a record, never typed in.

A principle that holds everywhere a value can be edited (pages, the record panel, Master data, Update this
record, flows, the API): system fields are shown, never edited - for every role and position, administrators
included. They are the record's identity and bookkeeping: its ids and BRT ID, which tenant owns it, when and by
whom it was created or changed, its version, and the timestamps its processes stamp ("validated_at",
"matched_at" ...). Business fields - a name, a phone, a status changed through the record's actions - are not
system fields; their own rules decide who changes them and how.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

# the record's identity and bookkeeping
NAMES = frozenset({
    "id", "tenant_id", "brt_id", "number", "record_number", "created_at", "updated_at", "modified_at", "deleted_at",
    "created_by", "created_by_id", "created_by_user_id", "updated_by", "updated_by_id", "modified_by", "modified_by_id",
    "version", "revision_number", "integration_id", "external_ref", "source_system", "password_hash",
})
# a timestamp a process stamps: validated_at, matched_at, activated_at ...
_STAMP = re.compile(r"_at$")


def _bare(key: Any) -> str:
    """'profile.created_at' -> 'created_at'; 'Created At' -> 'created_at'."""
    return str(key or "").strip().lower().replace(" ", "_").rsplit(".", 1)[-1]


def is_system(key: Any) -> bool:
    bare = _bare(key)
    return bare in NAMES or bool(_STAMP.search(bare))


def system_keys(keys: Iterable[Any]) -> list[str]:
    return [str(k) for k in keys if is_system(k)]


def refuse(keys: Iterable[Any], what: str = "the record") -> None:
    """Raises ValueError when any of these is a system field - nobody types those in, whatever their role."""
    found = system_keys(keys)
    if found:
        raise ValueError(f"{', '.join(found)} {'is a system field' if len(found) == 1 else 'are system fields'} of {what} - "
                         "shown, never edited (the platform keeps it)")
