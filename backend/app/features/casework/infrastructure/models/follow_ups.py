from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    SmallInteger,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.features.casework.infrastructure.models.base import CaseworkBase
from app.features.casework.infrastructure.models.cases import CaseModel


class FollowUpQuestionModel(CaseworkBase):
    __tablename__ = "followup_questions"
    __table_args__ = (UniqueConstraint("case_id", "sequence_no"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    case_id: Mapped[UUID] = mapped_column(ForeignKey(CaseModel.id, ondelete="CASCADE"), nullable=False)
    sequence_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    target_field: Mapped[str | None] = mapped_column(Text)
    target_transaction_ids: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    gap_code: Mapped[str | None] = mapped_column(Text)
    allow_upload: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    written_by: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'rules'"))
