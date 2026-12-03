"""Who changed which master-data value, from what to what (crm_core/master_data.py).

Master data - prospects and customers, their contacts, billing profiles,
addresses and premises - can be corrected by an administrator in place, field
by field. Every save is kept here, so a correction is never silent.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow


class MasterDataChange(Base):
    __tablename__ = "master_data_changes"
    __table_args__ = (Index("ix_master_data_changes_record", "tenant_id", "entity_type", "entity_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    entity_type: Mapped[str] = mapped_column(String(30))  # party / contact / billing_profile / address / premise
    entity_id: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    changes_json: Mapped[str] = mapped_column(Text)  # {"field": {"label": ..., "from": ..., "to": ...}}
    reason: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
