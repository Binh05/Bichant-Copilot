from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.features.risk_registry.infrastructure.models.base import RiskRegistryBase
from app.features.risk_registry.infrastructure.models.risk_flags import RiskFlagModel


class AppealModel(RiskRegistryBase):
    __tablename__ = "appeals"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    risk_flag_id: Mapped[UUID] = mapped_column(
        ForeignKey(RiskFlagModel.id, ondelete="CASCADE"), nullable=False
    )
    receipt: Mapped[str] = mapped_column(Text, nullable=False)
    contact_email: Mapped[str] = mapped_column(Text, nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
