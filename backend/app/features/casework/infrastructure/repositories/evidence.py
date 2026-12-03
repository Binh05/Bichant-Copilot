from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.reader_notes import ReaderNote
from app.features.casework.domain.records import Evidence
from app.features.casework.domain.states import EvidenceType, ProcessingStatus
from app.features.casework.infrastructure.models.evidence import EvidenceModel


def note_payload(note: ReaderNote) -> dict[str, Any]:
    return {"kind": note.kind, "amount_vnd": note.amount_vnd}


def note_value(payload: dict[str, Any]) -> ReaderNote:
    return ReaderNote(kind=str(payload["kind"]), amount_vnd=payload.get("amount_vnd"))


def to_evidence(model: EvidenceModel) -> Evidence:
    return Evidence(
        id=model.id,
        case_id=model.case_id,
        evidence_type=EvidenceType(model.evidence_type),
        original_filename=model.original_filename,
        mime_type=model.mime_type,
        size_bytes=model.size_bytes,
        sha256=bytes(model.sha256),
        storage_key=model.storage_key,
        content_text=model.content_text,
        processing_status=ProcessingStatus(model.processing_status),
        error_code=model.error_code,
        created_at=model.created_at,
        reader_notes=tuple(note_value(payload) for payload in model.reader_notes),
    )


class SqlEvidenceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, evidence: Evidence) -> None:
        await self._session.execute(
            insert(EvidenceModel).values(
                id=evidence.id,
                case_id=evidence.case_id,
                evidence_type=evidence.evidence_type.value,
                original_filename=evidence.original_filename,
                mime_type=evidence.mime_type,
                size_bytes=evidence.size_bytes,
                sha256=evidence.sha256,
                storage_key=evidence.storage_key,
                content_text=evidence.content_text,
                processing_status=evidence.processing_status.value,
                error_code=evidence.error_code,
                created_at=evidence.created_at,
                reader_notes=[note_payload(note) for note in evidence.reader_notes],
            )
        )

    async def list(self, case_id: UUID) -> list[Evidence]:
        statement = (
            select(EvidenceModel)
            .where(EvidenceModel.case_id == case_id)
            .order_by(EvidenceModel.created_at, EvidenceModel.id)
            .execution_options(populate_existing=True)
        )
        return [to_evidence(model) for model in (await self._session.execute(statement)).scalars()]

    async def get(self, case_id: UUID, evidence_id: UUID) -> Evidence | None:
        statement = (
            select(EvidenceModel)
            .where(EvidenceModel.case_id == case_id, EvidenceModel.id == evidence_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_evidence(model)

    async def set_processing(
        self,
        evidence_id: UUID,
        status: ProcessingStatus,
        error_code: str | None,
    ) -> None:
        await self._session.execute(
            update(EvidenceModel)
            .where(EvidenceModel.id == evidence_id)
            .values(processing_status=status.value, error_code=error_code)
            .execution_options(synchronize_session=False)
        )

    async def set_reader_notes(self, evidence_id: UUID, notes: Sequence[ReaderNote]) -> None:
        await self._session.execute(
            update(EvidenceModel)
            .where(EvidenceModel.id == evidence_id)
            .values(reader_notes=[note_payload(note) for note in notes])
            .execution_options(synchronize_session=False)
        )

    async def delete(self, evidence_id: UUID) -> None:
        await self._session.execute(
            delete(EvidenceModel)
            .where(EvidenceModel.id == evidence_id)
            .execution_options(synchronize_session=False)
        )

    async def storage_keys(self, case_id: UUID) -> list[str]:
        statement = select(EvidenceModel.storage_key).where(
            EvidenceModel.case_id == case_id,
            EvidenceModel.storage_key.is_not(None),
        )
        return list((await self._session.execute(statement)).scalars())
