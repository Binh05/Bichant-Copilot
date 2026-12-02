from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.records import ExtractedField
from app.features.casework.domain.states import FieldStatus
from app.features.casework.infrastructure.models.fields import ExtractedFieldModel


def to_field(model: ExtractedFieldModel) -> ExtractedField:
    return ExtractedField(
        id=model.id,
        case_id=model.case_id,
        evidence_id=model.evidence_id,
        field_key=model.field_key,
        raw_value=model.raw_value,
        confidence=None if model.confidence is None else float(model.confidence),
        status=FieldStatus(model.status),
        confirmed_value=model.confirmed_value,
        confirmed_at=model.confirmed_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        version=model.version,
    )


class SqlFieldRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, fields: Sequence[ExtractedField]) -> None:
        if not fields:
            return
        await self._session.execute(
            insert(ExtractedFieldModel),
            [
                {
                    "id": field.id,
                    "case_id": field.case_id,
                    "evidence_id": field.evidence_id,
                    "field_key": field.field_key,
                    "raw_value": field.raw_value,
                    "confidence": None if field.confidence is None else Decimal(str(field.confidence)),
                    "status": field.status.value,
                    "confirmed_value": field.confirmed_value,
                    "confirmed_at": field.confirmed_at,
                    "created_at": field.created_at,
                    "updated_at": field.updated_at,
                    "version": field.version,
                }
                for field in fields
            ],
        )

    async def list(self, case_id: UUID) -> list[ExtractedField]:
        statement = (
            select(ExtractedFieldModel)
            .where(ExtractedFieldModel.case_id == case_id)
            .order_by(ExtractedFieldModel.created_at, ExtractedFieldModel.field_key, ExtractedFieldModel.id)
            .execution_options(populate_existing=True)
        )
        return [to_field(model) for model in (await self._session.execute(statement)).scalars()]

    async def get(self, case_id: UUID, field_id: UUID) -> ExtractedField | None:
        statement = (
            select(ExtractedFieldModel)
            .where(ExtractedFieldModel.case_id == case_id, ExtractedFieldModel.id == field_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_field(model)

    async def save(self, field: ExtractedField) -> ExtractedField:
        await self._session.execute(
            update(ExtractedFieldModel)
            .where(ExtractedFieldModel.id == field.id)
            .values(
                status=field.status.value,
                confirmed_value=field.confirmed_value,
                confirmed_at=field.confirmed_at,
            )
            .execution_options(synchronize_session=False)
        )
        refreshed = await self.get(field.case_id, field.id)
        if refreshed is None:
            raise LookupError("extracted field disappeared during save")
        return refreshed
