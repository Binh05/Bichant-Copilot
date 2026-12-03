from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.features.casework.infrastructure.models.base import CaseworkBase
from app.features.casework.infrastructure.models.cases import CaseModel
from app.features.casework.infrastructure.models.entities import EntityModel
from app.features.casework.infrastructure.models.evidence import EvidenceModel


class TransactionModel(CaseworkBase):
    __tablename__ = "transactions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    case_id: Mapped[UUID] = mapped_column(ForeignKey(CaseModel.id, ondelete="CASCADE"), nullable=False)
    evidence_id: Mapped[UUID | None] = mapped_column(ForeignKey(EvidenceModel.id, ondelete="SET NULL"))
    counterparty_entity_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(EntityModel.id, ondelete="SET NULL")
    )
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    amount_vnd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    transaction_code: Mapped[str | None] = mapped_column(Text)
    transaction_code_evidence_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(EvidenceModel.id, ondelete="SET NULL")
    )
    suggested_transaction_code: Mapped[str | None] = mapped_column(Text)
    bank_name: Mapped[str | None] = mapped_column(Text)
    counterparty_name: Mapped[str | None] = mapped_column(Text)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
