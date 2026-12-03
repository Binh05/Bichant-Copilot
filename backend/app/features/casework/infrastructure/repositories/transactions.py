from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import case, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.features.casework.domain.records import Transaction
from app.features.casework.domain.states import Direction
from app.features.casework.infrastructure.models.transactions import TransactionModel


def to_transaction(model: TransactionModel) -> Transaction:
    return Transaction(
        id=model.id,
        case_id=model.case_id,
        evidence_id=model.evidence_id,
        counterparty_entity_id=model.counterparty_entity_id,
        direction=Direction(model.direction),
        amount_vnd=model.amount_vnd,
        occurred_at=model.occurred_at,
        transaction_code=model.transaction_code,
        transaction_code_evidence_id=model.transaction_code_evidence_id,
        suggested_transaction_code=model.suggested_transaction_code,
        bank_name=model.bank_name,
        counterparty_name=model.counterparty_name,
        is_confirmed=model.is_confirmed,
        created_at=model.created_at,
        updated_at=model.updated_at,
        version=model.version,
    )


class SqlTransactionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_many(self, transactions: Sequence[Transaction]) -> None:
        if not transactions:
            return
        await self._session.execute(
            insert(TransactionModel),
            [
                {
                    "id": item.id,
                    "case_id": item.case_id,
                    "evidence_id": item.evidence_id,
                    "counterparty_entity_id": item.counterparty_entity_id,
                    "direction": item.direction.value,
                    "amount_vnd": item.amount_vnd,
                    "occurred_at": item.occurred_at,
                    "transaction_code": item.transaction_code,
                    "transaction_code_evidence_id": item.transaction_code_evidence_id,
                    "suggested_transaction_code": item.suggested_transaction_code,
                    "bank_name": item.bank_name,
                    "counterparty_name": item.counterparty_name,
                    "is_confirmed": item.is_confirmed,
                    "created_at": item.created_at,
                    "updated_at": item.updated_at,
                    "version": item.version,
                }
                for item in transactions
            ],
        )

    async def list(self, case_id: UUID) -> list[Transaction]:
        statement = (
            select(TransactionModel)
            .where(TransactionModel.case_id == case_id)
            .order_by(TransactionModel.occurred_at, TransactionModel.created_at, TransactionModel.id)
            .execution_options(populate_existing=True)
        )
        return [to_transaction(model) for model in (await self._session.execute(statement)).scalars()]

    async def get(self, case_id: UUID, transaction_id: UUID) -> Transaction | None:
        statement = (
            select(TransactionModel)
            .where(TransactionModel.case_id == case_id, TransactionModel.id == transaction_id)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_transaction(model)

    async def save(self, transaction: Transaction) -> Transaction:
        await self._session.execute(
            update(TransactionModel)
            .where(TransactionModel.id == transaction.id)
            .values(
                counterparty_entity_id=transaction.counterparty_entity_id,
                direction=transaction.direction.value,
                amount_vnd=transaction.amount_vnd,
                occurred_at=transaction.occurred_at,
                transaction_code=transaction.transaction_code,
                transaction_code_evidence_id=transaction.transaction_code_evidence_id,
                suggested_transaction_code=transaction.suggested_transaction_code,
                bank_name=transaction.bank_name,
                counterparty_name=transaction.counterparty_name,
                is_confirmed=transaction.is_confirmed,
            )
            .execution_options(synchronize_session=False)
        )
        refreshed = await self.get(transaction.case_id, transaction.id)
        if refreshed is None:
            raise LookupError("transaction disappeared during save")
        return refreshed

    async def delete_for_evidence(self, evidence_id: UUID) -> None:
        await self._session.execute(
            update(TransactionModel)
            .where(TransactionModel.transaction_code_evidence_id == evidence_id)
            .values(
                transaction_code=case(
                    (TransactionModel.is_confirmed, TransactionModel.transaction_code), else_=None
                ),
                transaction_code_evidence_id=None,
                suggested_transaction_code=None,
            )
            .execution_options(synchronize_session=False)
        )
        await self._session.execute(
            delete(TransactionModel)
            .where(TransactionModel.evidence_id == evidence_id)
            .execution_options(synchronize_session=False)
        )
