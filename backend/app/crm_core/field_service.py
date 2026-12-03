"""Field technician matching (INT-12) - HLD Layer 3.

Only the engineers on the roster (crm_core/fs_roster.py: users holding the field engineer position / role) are
matched. One with the skill and in the region first, then one with the skill anywhere; an engineer whose skills
aren't recorded yet counts as able to do the job, after those who have the skill."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models.assurance import Technician


def match_technician(db: Session, tenant_id: int, required_skill: str, region: str) -> Technician | None:
    from app.crm_core import fs_roster

    roster = fs_roster.active(db, tenant_id).filter(Technician.status == "available").order_by(Technician.name).all()
    skill = (required_skill or "").strip().lower()
    with_skill = [t for t in roster if skill and skill in (t.skills or "").lower()]
    unrecorded = [t for t in roster if not (t.skills or "").strip()]
    for group in (with_skill, unrecorded):
        same_region = [t for t in group if t.region == region]
        if same_region:
            return same_region[0]
        if group:
            return group[0]
    return None
