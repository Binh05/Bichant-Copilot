from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, insert, or_, select, text, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException, ErrorCode
from app.features.risk_registry.domain.records import FlagStatus, RiskFlag, RiskLevel
from app.features.risk_registry.infrastructure.models.risk_flags import RiskFlagModel

_ENTITY_LOCK_SQL = text("SELECT pg_advisory_xact_lock(:lock_key)")
_ENTITY_LOCK_NAMESPACE = 0x52_46_45_4E


def to_flag(model: RiskFlagModel) -> RiskFlag:
    return RiskFlag(
        id=model.id,
        entity_id=model.entity_id,
        risk_level=RiskLevel(model.risk_level),
        reason_codes=tuple(model.reason_codes),
        supporting_case_count=model.supporting_case_count,
        status=FlagStatus(model.status),
        approved_by=model.approved_by,
        approved_at=model.approved_at,
        expires_at=model.expires_at,
        review_note=model.review_note,
        reviewed_by=model.reviewed_by,
        reviewed_at=model.reviewed_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
        version=model.version,
    )


def entity_lock_key(entity_id: UUID) -> int:
    return int.from_bytes(entity_id.bytes[:8], "big", signed=True) ^ _ENTITY_LOCK_NAMESPACE


class SqlFlagRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, flag: RiskFlag) -> None:
        await self._session.execute(
            insert(RiskFlagModel).values(
                id=flag.id,
                entity_id=flag.entity_id,
                risk_level=flag.risk_level.value,
                reason_codes=list(flag.reason_codes),
                supporting_case_count=flag.supporting_case_count,
                status=flag.status.value,
                approved_by=flag.approved_by,
                approved_at=flag.approved_at,
                expires_at=flag.expires_at,
                review_note=flag.review_note,
                reviewed_by=flag.reviewed_by,
                reviewed_at=flag.reviewed_at,
                created_at=flag.created_at,
                updated_at=flag.updated_at,
                version=flag.version,
            )
        )

    async def get(self, flag_id: UUID, *, lock: bool) -> RiskFlag | None:
        statement = (
            select(RiskFlagModel)
            .where(RiskFlagModel.id == flag_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            statement = statement.with_for_update()
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_flag(model)

    async def save(self, flag: RiskFlag) -> RiskFlag:
        result = await self._session.execute(
            update(RiskFlagModel)
            .where(RiskFlagModel.id == flag.id, RiskFlagModel.version == flag.version)
            .values(
                status=flag.status.value,
                supporting_case_count=flag.supporting_case_count,
                approved_by=flag.approved_by,
                approved_at=flag.approved_at,
                review_note=flag.review_note,
                reviewed_by=flag.reviewed_by,
                reviewed_at=flag.reviewed_at,
            )
            .returning(RiskFlagModel.version, RiskFlagModel.updated_at)
            .execution_options(synchronize_session=False)
        )
        row = result.first()
        if row is None:
            raise AppException(ErrorCode.STALE_RESOURCE)
        return replace(flag, version=row.version, updated_at=row.updated_at)

    async def lock_entity(self, entity_id: UUID) -> None:
        await self._session.execute(_ENTITY_LOCK_SQL, {"lock_key": entity_lock_key(entity_id)})

    async def active_for_entity(self, entity_id: UUID, now: datetime) -> RiskFlag | None:
        statement = (
            select(RiskFlagModel)
            .where(
                RiskFlagModel.entity_id == entity_id,
                or_(
                    RiskFlagModel.status == FlagStatus.PENDING.value,
                    and_(
                        RiskFlagModel.status == FlagStatus.APPROVED.value,
                        or_(RiskFlagModel.expires_at.is_(None), RiskFlagModel.expires_at > now),
                    ),
                ),
            )
            .order_by(RiskFlagModel.created_at.desc(), RiskFlagModel.id.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_flag(model)

    async def latest_public(self, entity_id: UUID, now: datetime) -> RiskFlag | None:
        statement = (
            select(RiskFlagModel)
            .where(
                RiskFlagModel.entity_id == entity_id,
                RiskFlagModel.status == FlagStatus.APPROVED.value,
                or_(RiskFlagModel.expires_at.is_(None), RiskFlagModel.expires_at > now),
            )
            .order_by(RiskFlagModel.approved_at.desc(), RiskFlagModel.id.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
        model = (await self._session.execute(statement)).scalar_one_or_none()
        return None if model is None else to_flag(model)

    async def approved_for_entities(self, entity_ids: Sequence[UUID]) -> list[RiskFlag]:
        if not entity_ids:
            return []
        statement = (
            select(RiskFlagModel)
            .where(
                RiskFlagModel.entity_id.in_(list(entity_ids)),
                RiskFlagModel.status == FlagStatus.APPROVED.value,
            )
            .order_by(RiskFlagModel.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return [to_flag(model) for model in (await self._session.execute(statement)).scalars()]

    async def entity_ids_with_flags(self, entity_ids: Sequence[UUID]) -> set[UUID]:
        if not entity_ids:
            return set()
        statement = select(RiskFlagModel.entity_id).where(RiskFlagModel.entity_id.in_(list(entity_ids))).distinct()
        return set((await self._session.execute(statement)).scalars())

    async def list(
        self,
        status: FlagStatus | None,
        risk_level: RiskLevel | None,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[RiskFlag]:
        statement = select(RiskFlagModel).execution_options(populate_existing=True)
        if status is not None:
            statement = statement.where(RiskFlagModel.status == status.value)
        if risk_level is not None:
            statement = statement.where(RiskFlagModel.risk_level == risk_level.value)
        if after is not None:
            statement = statement.where(
                tuple_(RiskFlagModel.created_at, RiskFlagModel.id) < tuple_(after[0], after[1])
            )
        statement = statement.order_by(RiskFlagModel.created_at.desc(), RiskFlagModel.id.desc()).limit(limit)
        return [to_flag(model) for model in (await self._session.execute(statement)).scalars()]
