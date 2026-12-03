from __future__ import annotations

from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.records import GeneratedDocument
from app.features.casework.domain.states import DocumentType
from app.features.casework.infrastructure.models.documents import GeneratedDocumentModel


def to_document(model: GeneratedDocumentModel) -> GeneratedDocument:
    return GeneratedDocument(
        id=model.id,
        case_id=model.case_id,
        document_type=DocumentType(model.document_type),
        bank_name=model.bank_name,
        storage_key=model.storage_key,
        input_snapshot=model.input_snapshot,
        snapshot_sha256=bytes(model.snapshot_sha256),
        created_at=model.created_at,
    )


class SqlDocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, document: GeneratedDocument) -> None:
        await self._session.execute(
            insert(GeneratedDocumentModel).values(
                id=document.id,
                case_id=document.case_id,
                document_type=document.document_type.value,
                bank_name=document.bank_name,
                storage_key=document.storage_key,
                input_snapshot=document.input_snapshot,
                snapshot_sha256=document.snapshot_sha256,
                created_at=document.created_at,
            )
        )

    async def list(self, case_id: UUID) -> list[GeneratedDocument]:
        statement = (
            select(GeneratedDocumentModel)
            .where(GeneratedDocumentModel.case_id == case_id)
            .order_by(GeneratedDocumentModel.created_at, GeneratedDocumentModel.id)
            .execution_options(populate_existing=True)
        )
        return [to_document(model) for model in (await self._session.execute(statement)).scalars()]

    async def get(self, case_id: UUID, document_id: UUID) -> GeneratedDocument | None:
        statement = (
            select(GeneratedDocumentModel)
            .where(GeneratedDocumentModel.case_id == case_id, GeneratedDocumentModel.id == document_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_document(model)

    async def find(
        self,
        case_id: UUID,
        document_type: str,
        bank_name: str | None,
        snapshot_sha256: bytes,
    ) -> GeneratedDocument | None:
        statement = (
            select(GeneratedDocumentModel)
            .where(
                GeneratedDocumentModel.case_id == case_id,
                GeneratedDocumentModel.document_type == document_type,
                GeneratedDocumentModel.bank_name.is_not_distinct_from(bank_name),
                GeneratedDocumentModel.snapshot_sha256 == snapshot_sha256,
            )
            .limit(1)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_document(model)

    async def storage_keys(self, case_id: UUID) -> list[str]:
        statement = select(GeneratedDocumentModel.storage_key).where(
            GeneratedDocumentModel.case_id == case_id
        )
        return list((await self._session.execute(statement)).scalars())
