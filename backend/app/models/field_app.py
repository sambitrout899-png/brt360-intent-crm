"""The mobile app for sales executives and field delivery agents (crm_core/field_app.py).

submissions  each entry the phone sent (a new lead, a visit, a job update, a job closed) under the phone's own reference,
             with what it answered - a phone that was offline sends its queue again when it is back, and an entry already
             saved is answered from here instead of being saved twice.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow


class FieldAppSubmission(Base):
    __tablename__ = "field_app_submissions"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "client_ref", name="uq_field_app_submission"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)
    client_ref: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(40))
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
