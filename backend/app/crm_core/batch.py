"""Reading for a whole list at once - the cure for "one query per row" (N+1).

A list screen of 3 000 quotes used to send ~27 000 queries; each helper here
reads what every row needs in a few queries, keyed by the row's id, so a list
costs a fixed number of queries however long it is. IN lists are sent in
chunks (databases cap the number of parameters in one statement).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from typing import Any

CHUNK = 900


def chunks(ids: Iterable[Any], size: int = CHUNK) -> Iterator[list[Any]]:
    seq = list(dict.fromkeys(i for i in ids if i is not None))
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def rows(query, column, ids: Iterable[Any]) -> list[Any]:
    """query.filter(column IN ids), in chunks."""
    out: list[Any] = []
    for part in chunks(ids):
        out.extend(query.filter(column.in_(part)).all())
    return out


def grouped(query, column, ids: Iterable[Any], key) -> dict[Any, list[Any]]:
    """{key(row): [rows]} for column IN ids - the query's order kept within each group."""
    out: dict[Any, list[Any]] = defaultdict(list)
    for r in rows(query, column, ids):
        out[key(r)].append(r)
    return out


def first(query, column, ids: Iterable[Any], key) -> dict[Any, Any]:
    """{key(row): the first row} for column IN ids."""
    out: dict[Any, Any] = {}
    for r in rows(query, column, ids):
        out.setdefault(key(r), r)
    return out
