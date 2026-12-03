"""Page versions - the Page Designer works on a draft; users get the published version (models/pages.py PageVersion).

  draft      one per page: the designer's every save goes here, nothing changes for users. It starts from the page
             as it is live (or from a version put back into it).
  publish    the draft goes live: the live page (PageLayout - what record screens and Promote to production read)
             becomes the draft's layout, name, description and on/off; a new published version is kept with a note
             of what changed, the one before is retired. In a change-control workspace, publishing saves the page into
             the workspace instead - it goes live with the workspace's release (change_control.PageAdapter).
  versions   every published version, newest first; any one can be compared with another or the draft, and put back
             into the draft to publish again (a rollback is "restore v3, publish").
  record_live  a live change made some other way (INT-103 from the command bar, a release, a promotion) is recorded as
             a published version too, so the history is complete.

Fields themselves (custom field definitions) are shared by every page of the record and are not versioned here -
a page version holds where they are placed and how they behave on the page.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.pages import PageLayout, PageVersion
from app.timeutils import utcnow


def _layout(raw: str | None) -> dict[str, Any]:
    try:
        out = json.loads(raw or "{}")
    except (TypeError, ValueError):
        out = {}
    out.setdefault("sections", [])
    return out


def _page(db: Session, tenant_id: int, key: str) -> dict[str, Any]:
    from app.crm_core import page_service

    found = page_service.page_by_key(db, tenant_id, key)
    if found is None:
        raise LookupError(f"No page '{key}'")
    return found


def _row(db: Session, tenant_id: int, key: str) -> PageLayout | None:
    return db.query(PageLayout).filter(PageLayout.tenant_id == tenant_id, PageLayout.page_key == key).first()


def _draft_row(db: Session, tenant_id: int, key: str) -> PageVersion | None:
    return db.query(PageVersion).filter(PageVersion.tenant_id == tenant_id, PageVersion.page_key == key, PageVersion.status == "draft").first()


def _published(db: Session, tenant_id: int, key: str) -> PageVersion | None:
    return db.query(PageVersion).filter(PageVersion.tenant_id == tenant_id, PageVersion.page_key == key, PageVersion.status == "published").first()


def _next_number(db: Session, tenant_id: int, key: str) -> int:
    return (db.query(func.max(PageVersion.number)).filter(PageVersion.tenant_id == tenant_id, PageVersion.page_key == key).scalar() or 0) + 1


def version_out(v: PageVersion, with_layout: bool = False) -> dict[str, Any]:
    from app.models.auth import User

    out = {"number": v.number, "status": v.status, "name": v.name, "description": v.description, "is_active": v.is_active, "note": v.note,
           "source": v.source, "based_on": v.based_on, "created_at": v.created_at, "updated_at": v.updated_at, "published_at": v.published_at,
           "fields": sum(1 for s in _layout(v.layout_json)["sections"] for f in s["fields"] if f.get("kind") not in ("button", "text", "related")),
           "sections": len(_layout(v.layout_json)["sections"])}
    out["published_by"] = v.published_by
    if with_layout:
        out["layout"] = _layout(v.layout_json)
    return out


# ---------------------------------------------------------------- the draft


def draft(db: Session, tenant_id: int, key: str) -> dict[str, Any]:
    """The page as the designer edits it: the draft when there is one, else the live page (no draft yet)."""
    live = _page(db, tenant_id, key)
    row = _draft_row(db, tenant_id, key)
    published = _published(db, tenant_id, key)
    base = {"page": live, "draft": None, "live_version": published.number if published else None,
            "has_draft": row is not None, "versions": versions(db, tenant_id, key)}
    if row is None:
        return base
    from app.crm_core import page_service

    layout = page_service.reconcile(db, tenant_id, live["entity_type"], live["segment"], _layout(row.layout_json))
    base["draft"] = {**live, "name": row.name, "description": row.description, "is_active": row.is_active, "layout": layout,
                     "role_ids": layout.get("role_ids") or [], "events": layout.get("events") or {}, "based_on": row.based_on,
                     "updated_at": row.updated_at}
    return base


def save_draft(db: Session, tenant_id: int, key: str, layout: dict[str, Any], user_id: int | None = None, name: str | None = None,
               description: str | None = None, is_active: bool | None = None, source: str = "designer") -> dict[str, Any]:
    """The designer's save: checked like a live save, kept in the draft - nobody sees it until it is published."""
    from app.crm_core import page_service

    live = _page(db, tenant_id, key)
    clean = page_service._clean_layout(db, tenant_id, live["entity_type"], live["segment"], layout)
    row = _draft_row(db, tenant_id, key)
    if row is None:
        published = _published(db, tenant_id, key)
        row = PageVersion(tenant_id=tenant_id, page_key=key, number=0, status="draft", entity_type=live["entity_type"], segment=live["segment"],
                          name=live["name"], description=live.get("description") or "", is_active=live["is_active"], source=source,
                          based_on=published.number if published else None, created_by=user_id, created_at=utcnow())
        db.add(row)
    row.layout_json = json.dumps(clean)
    if name is not None and name.strip():
        row.name = name.strip()[:150]
    if description is not None:
        row.description = description
    if is_active is not None:
        row.is_active = bool(is_active)
    row.updated_at = utcnow()
    db.flush()
    return draft(db, tenant_id, key)


def discard(db: Session, tenant_id: int, key: str) -> dict[str, Any]:
    row = _draft_row(db, tenant_id, key)
    if row is not None:
        db.delete(row)
        db.flush()
    return draft(db, tenant_id, key)


def apply_ops(db: Session, tenant_id: int, key: str, ops: list[dict[str, Any]], user_id: int | None = None,
              note: str = "") -> dict[str, Any]:
    """The assistant's changes, applied to the draft (made from the live page when there is none). A "publish" op
    publishes it afterwards."""
    from app.crm_core import page_service

    current = draft(db, tenant_id, key)
    shown = current["draft"] or current["page"]
    ops = list(ops or [])
    publish_too = any(o.get("op") == "publish" for o in ops)
    layout, activate, meta = page_service.ops_on_layout(db, tenant_id, shown["entity_type"], shown["segment"], shown["layout"],
                                                        [o for o in ops if o.get("op") != "publish"])
    out = save_draft(db, tenant_id, key, layout, user_id, meta.get("name"), meta.get("description"), activate, source="ai")
    if publish_too:
        out = publish(db, tenant_id, key, note or "Published by the assistant", user_id, source="ai")["state"]
    return out


# ---------------------------------------------------------------- publishing


def _changes_note(db: Session, tenant_id: int, key: str, before: dict[str, Any] | None, after: dict[str, Any]) -> str:
    lines = diff_layouts(db, tenant_id, key, before, after)
    return ("; ".join(l["text"] for l in lines[:6]) + (f" (+{len(lines) - 6} more)" if len(lines) > 6 else ""))[:300] if lines else "No changes"


def _baseline(db: Session, tenant_id: int, key: str, user_id: int | None) -> PageVersion | None:
    """A page that was live before versions existed gets its first version as it is now - so a publish can be undone."""
    if db.query(PageVersion.id).filter(PageVersion.tenant_id == tenant_id, PageVersion.page_key == key, PageVersion.status != "draft").first():
        return _published(db, tenant_id, key)
    live = _page(db, tenant_id, key)
    v = PageVersion(tenant_id=tenant_id, page_key=key, number=_next_number(db, tenant_id, key), status="published", entity_type=live["entity_type"],
                    segment=live["segment"], name=live["name"], description=live.get("description") or "", is_active=live["is_active"],
                    layout_json=json.dumps(live["layout"]), note="As it was before versions" if live["customized"] else "The standard layout",
                    source="baseline", created_by=user_id, created_at=utcnow(), published_at=utcnow())
    db.add(v)
    db.flush()
    return v


def _make_published(db: Session, tenant_id: int, key: str, live: dict[str, Any], note: str, source: str, user_id: int | None,
                    based_on: int | None) -> PageVersion:
    for old in db.query(PageVersion).filter(PageVersion.tenant_id == tenant_id, PageVersion.page_key == key, PageVersion.status == "published"):
        old.status = "retired"
    v = PageVersion(tenant_id=tenant_id, page_key=key, number=_next_number(db, tenant_id, key), status="published", entity_type=live["entity_type"],
                    segment=live["segment"], name=live["name"], description=live.get("description") or "", is_active=live["is_active"],
                    layout_json=json.dumps(live["layout"]), note=note[:300], source=source, based_on=based_on, created_by=user_id,
                    created_at=utcnow(), published_by=user_id, published_at=utcnow())
    db.add(v)
    db.flush()
    return v


def publish(db: Session, tenant_id: int, key: str, note: str = "", user_id: int | None = None, source: str = "designer") -> dict[str, Any]:
    """The draft goes live - all of it or nothing."""
    from app.crm_core import page_service

    row = _draft_row(db, tenant_id, key)
    if row is None:
        raise ValueError("There is nothing to publish - the page has no draft (change it first)")
    live_before = _page(db, tenant_id, key)
    before = _baseline(db, tenant_id, key, user_id)
    layout = _layout(row.layout_json)
    auto_note = _changes_note(db, tenant_id, key, live_before["layout"], layout)
    page_service.save_page(db, tenant_id, row.entity_type, row.segment, layout, key, row.name, row.description)
    live_row = _row(db, tenant_id, key)
    if live_row is not None and live_row.is_active != row.is_active:
        live_row.is_active = row.is_active
        db.flush()
    based_on = row.based_on
    db.delete(row)
    db.flush()
    live = _page(db, tenant_id, key)
    v = _make_published(db, tenant_id, key, live, (note.strip() + " - " if note.strip() else "") + auto_note, source, user_id, based_on)
    behind = before is not None and based_on is not None and before.number != based_on
    return {"version": version_out(v), "state": draft(db, tenant_id, key),
            "warning": f"The draft started from v{based_on}, but v{before.number} was published since - its changes were replaced" if behind else None}


def record_live(db: Session, tenant_id: int, key: str, note: str, source: str = "intent", user_id: int | None = None) -> PageVersion | None:
    """A live change made outside the designer's publish (an intent, a release, a promotion) - kept as a version."""
    try:
        live = _page(db, tenant_id, key)
    except LookupError:
        return None
    current = _published(db, tenant_id, key)
    if current is not None and _layout(current.layout_json) == live["layout"] and current.name == live["name"] and current.is_active == live["is_active"]:
        return current
    return _make_published(db, tenant_id, key, live, note, source, user_id, current.number if current else None)


# ---------------------------------------------------------------- history


def versions(db: Session, tenant_id: int, key: str) -> list[dict[str, Any]]:
    rows = db.query(PageVersion).filter(PageVersion.tenant_id == tenant_id, PageVersion.page_key == key, PageVersion.status != "draft") \
        .order_by(PageVersion.number.desc()).limit(100)
    return [version_out(v) for v in rows]


def get_version(db: Session, tenant_id: int, key: str, number: int) -> PageVersion:
    v = db.query(PageVersion).filter(PageVersion.tenant_id == tenant_id, PageVersion.page_key == key, PageVersion.number == number,
                                     PageVersion.status != "draft").first()
    if v is None:
        raise LookupError(f"No version {number} of this page")
    return v


def restore(db: Session, tenant_id: int, key: str, number: int, user_id: int | None = None) -> dict[str, Any]:
    """A version back in the draft - publish it to make it live again."""
    v = get_version(db, tenant_id, key, number)
    out = save_draft(db, tenant_id, key, _layout(v.layout_json), user_id, v.name, v.description, v.is_active)
    row = _draft_row(db, tenant_id, key)
    row.based_on, row.source = v.number, "restore"
    db.flush()
    return out


def _side(db: Session, tenant_id: int, key: str, ref: str) -> dict[str, Any] | None:
    if ref == "draft":
        row = _draft_row(db, tenant_id, key)
        return _layout(row.layout_json) if row is not None else None
    if ref == "live":
        return _page(db, tenant_id, key)["layout"]
    return _layout(get_version(db, tenant_id, key, int(ref)).layout_json)


def diff(db: Session, tenant_id: int, key: str, before: str = "live", after: str = "draft") -> dict[str, Any]:
    a, b = _side(db, tenant_id, key, before), _side(db, tenant_id, key, after)
    if b is None:
        b = a
    return {"before": before, "after": after, "changes": diff_layouts(db, tenant_id, key, a, b)}


def _items(layout: dict[str, Any] | None) -> dict[str, tuple[str, dict[str, Any]]]:
    out = {}
    for s in (layout or {}).get("sections") or []:
        for f in s.get("fields") or []:
            out[f.get("key") or f"{f.get('kind')}:{f.get('id')}"] = (s.get("title") or "", f)
    return out


def diff_layouts(db: Session, tenant_id: int, key: str, before: dict[str, Any] | None, after: dict[str, Any]) -> list[dict[str, Any]]:
    """What differs between two layouts, in words - {"kind": added|removed|changed|moved|section|page, "text"}."""
    from app.crm_core import page_service

    try:
        live = _page(db, tenant_id, key)
        labels = {f["key"]: f["label"] for f in page_service.catalog(db, tenant_id, live["entity_type"], live["segment"])}
    except LookupError:
        labels = {}

    def name(k: str, f: dict[str, Any]) -> str:
        if f.get("kind") == "button":
            return f"button “{f.get('label')}”"
        if f.get("kind") == "text":
            return f"text “{str(f.get('text') or '')[:30]}”"
        if f.get("kind") == "related":
            return f"list “{f.get('title')}”"
        return f.get("label") or labels.get(k, k)

    a, b = _items(before), _items(after)
    out: list[dict[str, Any]] = []
    sa = [s.get("title") for s in (before or {}).get("sections") or []]
    sb = [s.get("title") for s in after.get("sections") or []]
    for t in sb:
        if t not in sa:
            out.append({"kind": "section", "text": f"New section {t}"})
    for t in sa:
        if t not in sb:
            out.append({"kind": "section", "text": f"Section {t} removed"})
    if [t for t in sa if t in sb] != [t for t in sb if t in sa]:
        out.append({"kind": "section", "text": "Sections reordered"})
    sec_a = {s.get("title"): s for s in (before or {}).get("sections") or []}
    for s in after.get("sections") or []:
        old = sec_a.get(s.get("title"))
        if old is None:
            continue
        if (old.get("columns") or 2) != (s.get("columns") or 2):
            out.append({"kind": "section", "text": f"{s.get('title')}: {old.get('columns') or 2} → {s.get('columns') or 2} columns"})
        if (old.get("tab") or "") != (s.get("tab") or ""):
            out.append({"kind": "section", "text": f"{s.get('title')} moved to the tab {s.get('tab')}" if s.get("tab") else f"{s.get('title')} taken off its tab"})
    for k, (sec, f) in b.items():
        if k not in a:
            out.append({"kind": "added", "text": f"Added {name(k, f)} to {sec}"})
            continue
        osec, of = a[k]
        if osec != sec:
            out.append({"kind": "moved", "text": f"{name(k, f)} moved from {osec} to {sec}"})
        flags = []
        for flag, words in (("mandatory", ("mandatory", "optional")), ("hidden", ("hidden", "shown")), ("readonly", ("read-only", "editable"))):
            if bool(of.get(flag)) != bool(f.get(flag)):
                flags.append(words[0] if f.get(flag) else words[1])
        if (of.get("label") or "") != (f.get("label") or ""):
            flags.append(f"labelled “{f.get('label') or labels.get(k, k)}”")
        if (of.get("help") or "") != (f.get("help") or ""):
            flags.append("new help text")
        if f.get("kind") in ("button", "related") and {x: of.get(x) for x in ("intent", "columns", "limit", "title", "style")} != \
                {x: f.get(x) for x in ("intent", "columns", "limit", "title", "style")}:
            flags.append("settings changed")
        if flags:
            out.append({"kind": "changed", "text": f"{name(k, f)}: {', '.join(flags)}"})
    for k, (sec, f) in a.items():
        if k not in b:
            out.append({"kind": "removed", "text": f"Removed {name(k, f)} from {sec}"})
    for part, words in (("role_ids", "Roles that get the page changed"), ("events", "Page events changed"), ("hidden_actions", "Record buttons shown changed")):
        if ((before or {}).get(part) or None) != (after.get(part) or None):
            out.append({"kind": "page", "text": words})
    return out
