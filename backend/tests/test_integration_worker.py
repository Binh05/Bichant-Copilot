import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app import worker
from app.core.exceptions import AppException, ErrorCode
from app.features.casework.api import ExpiredCaseDeletion, OrphanEntityDeletion
from app.features.risk_registry.api import (
    RiskFlagCursor,
    RiskFlagDto,
    RiskFlagPage,
    RiskReconciliationDto,
)
from app.platform.scheduler.jobs import run_jobs_once


def make_flag(entity_id: UUID) -> RiskFlagDto:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return RiskFlagDto(
        flag_id=uuid4(),
        entity_id=entity_id,
        risk_level="high",
        reason_codes=("MULTIPLE_REPORTS",),
        supporting_case_count=2,
        status="approved",
        approved_by="staff-demo",
        approved_at=now,
        expires_at=None,
        review_note=None,
        reviewed_by=None,
        reviewed_at=None,
        created_at=now,
        updated_at=now,
        version=1,
        etag='"1"',
    )


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    def install(
        self,
        monkeypatch: pytest.MonkeyPatch,
        deletion: ExpiredCaseDeletion | AppException,
        orphans: tuple[UUID, ...] = (),
    ) -> None:
        async def delete_expired() -> ExpiredCaseDeletion:
            self.calls.append(("delete", None))
            if isinstance(deletion, AppException):
                raise deletion
            return deletion

        async def reconcile(entity_ids: object) -> RiskReconciliationDto:
            self.calls.append(("reconcile", tuple(entity_ids)))
            return RiskReconciliationDto(revoked_flag_ids=(), orphan_entity_ids=orphans)

        async def delete_orphans(entity_ids: object) -> OrphanEntityDeletion:
            self.calls.append(("orphans", tuple(entity_ids)))
            return OrphanEntityDeletion(
                deleted_entity_ids=tuple(entity_ids),
                skipped_entity_ids=(),
                deleted_count=len(tuple(entity_ids)),
            )

        monkeypatch.setattr(worker, "delete_expired_cases", delete_expired)
        monkeypatch.setattr(worker, "reconcile_deleted_entities", reconcile)
        monkeypatch.setattr(worker, "delete_orphan_entities", delete_orphans)


def test_jobs_are_direct_periodic_calls_in_cleanup_reconcile_purge_order() -> None:
    assert [job.name for job in worker.build_jobs()] == [
        "expired_case_cleanup",
        "risk_flag_reconcile",
        "idempotency_purge",
    ]


def test_expiry_job_deletes_then_reconciles_affected_entities(monkeypatch: pytest.MonkeyPatch) -> None:
    affected = (uuid4(), uuid4())
    recorder = Recorder()
    recorder.install(monkeypatch, ExpiredCaseDeletion(deleted_count=2, failed_count=0, affected_entity_ids=affected))
    assert asyncio.run(worker.delete_expired_case_data()) == 2
    assert recorder.calls == [("delete", None), ("reconcile", affected)]


def test_expiry_job_deletes_orphans_after_reconcile_in_that_order(monkeypatch: pytest.MonkeyPatch) -> None:
    affected = (uuid4(), uuid4(), uuid4())
    orphans = affected[:2]
    recorder = Recorder()
    recorder.install(
        monkeypatch,
        ExpiredCaseDeletion(deleted_count=3, failed_count=0, affected_entity_ids=affected),
        orphans=orphans,
    )
    assert asyncio.run(worker.delete_expired_case_data()) == 3
    assert recorder.calls == [("delete", None), ("reconcile", affected), ("orphans", orphans)]


def test_expiry_job_skips_orphan_deletion_when_reconcile_finds_no_orphans(monkeypatch: pytest.MonkeyPatch) -> None:
    affected = (uuid4(),)
    recorder = Recorder()
    recorder.install(monkeypatch, ExpiredCaseDeletion(deleted_count=1, failed_count=0, affected_entity_ids=affected))
    assert asyncio.run(worker.delete_expired_case_data()) == 1
    assert recorder.calls == [("delete", None), ("reconcile", affected)]


def test_expiry_job_skips_reconcile_and_orphans_when_nothing_was_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = Recorder()
    recorder.install(monkeypatch, ExpiredCaseDeletion(deleted_count=0, failed_count=0, affected_entity_ids=()))
    assert asyncio.run(worker.delete_expired_case_data()) == 0
    assert recorder.calls == [("delete", None)]


def test_orphan_deletion_does_not_run_when_reconcile_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def reconcile(entity_ids: object) -> RiskReconciliationDto:
        calls.append("reconcile")
        raise AppException(ErrorCode.SERVICE_UNAVAILABLE)

    async def delete_orphans(entity_ids: object) -> OrphanEntityDeletion:
        calls.append("orphans")
        raise AssertionError("orphan deletion must not run")

    monkeypatch.setattr(worker, "reconcile_deleted_entities", reconcile)
    monkeypatch.setattr(worker, "delete_orphan_entities", delete_orphans)
    with pytest.raises(AppException) as raised:
        asyncio.run(worker.reconcile_deleted_entity_support((uuid4(),)))
    assert raised.value.code == ErrorCode.SERVICE_UNAVAILABLE
    assert calls == ["reconcile"]


def test_orphan_deletion_unexpected_error_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def reconcile(entity_ids: object) -> RiskReconciliationDto:
        return RiskReconciliationDto(revoked_flag_ids=(), orphan_entity_ids=(uuid4(),))

    async def delete_orphans(entity_ids: object) -> OrphanEntityDeletion:
        raise RuntimeError("provider detail")

    monkeypatch.setattr(worker, "reconcile_deleted_entities", reconcile)
    monkeypatch.setattr(worker, "delete_orphan_entities", delete_orphans)
    with pytest.raises(RuntimeError):
        asyncio.run(worker.reconcile_deleted_entity_support((uuid4(),)))


def test_reconcile_support_logs_only_counts(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = (uuid4(), uuid4())
    recorder = Recorder()
    recorder.install(monkeypatch, ExpiredCaseDeletion(deleted_count=0, failed_count=0, affected_entity_ids=()), ids[:1])
    with caplog.at_level(logging.INFO, logger="app.worker"):
        asyncio.run(worker.reconcile_deleted_entity_support(ids))
    record = caplog.records[-1]
    assert (record.entity_count, record.revoked_flag_count, record.orphan_deleted_count) == (2, 0, 1)
    assert all(str(entity_id) not in caplog.text for entity_id in ids)


def test_partial_storage_failure_is_logged_and_deleted_entities_still_reconcile(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    affected = (uuid4(),)
    recorder = Recorder()
    recorder.install(monkeypatch, ExpiredCaseDeletion(deleted_count=1, failed_count=2, affected_entity_ids=affected))
    with caplog.at_level(logging.ERROR, logger="app.worker"):
        assert asyncio.run(worker.delete_expired_case_data()) == 1
    assert recorder.calls == [("delete", None), ("reconcile", affected)]
    failure = caplog.records[-1]
    assert failure.failed_count == 2
    assert failure.deleted_total == 1


def test_storage_failure_in_scheduler_is_logged_and_does_not_block_later_jobs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    recorder = Recorder()
    recorder.install(monkeypatch, AppException(ErrorCode.STORAGE_DELETE_FAILED))
    ran: list[str] = []

    async def purge() -> int:
        ran.append("purge")
        return 4

    monkeypatch.setattr(worker, "purge_idempotency_records", purge)

    async def no_flags() -> int:
        return 0

    monkeypatch.setattr(worker, "reconcile_approved_flags", no_flags)
    with caplog.at_level(logging.ERROR, logger="app.scheduler"):
        results = asyncio.run(run_jobs_once(worker.build_jobs()))
    assert results == {"expired_case_cleanup": 0, "risk_flag_reconcile": 0, "idempotency_purge": 4}
    assert recorder.calls == [("delete", None)]
    assert ran == ["purge"]
    assert caplog.records[-1].error_code == "STORAGE_DELETE_FAILED"
    assert caplog.records[-1].job == "expired_case_cleanup"


def test_unexpected_job_error_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken() -> ExpiredCaseDeletion:
        raise RuntimeError("provider detail")

    monkeypatch.setattr(worker, "delete_expired_cases", broken)
    with pytest.raises(RuntimeError):
        asyncio.run(run_jobs_once(worker.build_jobs()))


def test_flag_sweep_pages_through_approved_flags_and_reports_revocations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_entities = [uuid4() for _ in range(2)]
    second_entities = [uuid4()]
    cursor = RiskFlagCursor(created_at=datetime(2026, 1, 1, tzinfo=UTC), flag_id=uuid4())
    requests: list[tuple[str | None, int, RiskFlagCursor | None]] = []
    reconciled: list[tuple[UUID, ...]] = []

    async def list_flags(status: str | None = None, risk_level: str | None = None, limit: int = 25, after=None):
        requests.append((status, limit, after))
        if after is None:
            return RiskFlagPage(items=tuple(make_flag(entity) for entity in first_entities), next_cursor=cursor)
        return RiskFlagPage(items=tuple(make_flag(entity) for entity in second_entities), next_cursor=None)

    async def reconcile(entity_ids: object) -> RiskReconciliationDto:
        reconciled.append(tuple(entity_ids))
        return RiskReconciliationDto(revoked_flag_ids=(uuid4(),), orphan_entity_ids=())

    monkeypatch.setattr(worker, "list_risk_flags", list_flags)
    monkeypatch.setattr(worker, "reconcile_deleted_entities", reconcile)
    assert asyncio.run(worker.reconcile_approved_flags()) == 1
    assert requests == [("approved", worker.FLAG_PAGE_SIZE, None), ("approved", worker.FLAG_PAGE_SIZE, cursor)]
    assert reconciled == [(*first_entities, *second_entities)]


def test_flag_sweep_passes_orphan_ids_to_orphan_deletion_after_reconcile(monkeypatch: pytest.MonkeyPatch) -> None:
    entity_id = uuid4()
    orphan = uuid4()
    calls: list[tuple[str, tuple[UUID, ...]]] = []

    async def list_flags(status: str | None = None, risk_level: str | None = None, limit: int = 25, after=None):
        return RiskFlagPage(items=(make_flag(entity_id),), next_cursor=None)

    async def reconcile(entity_ids: object) -> RiskReconciliationDto:
        calls.append(("reconcile", tuple(entity_ids)))
        return RiskReconciliationDto(revoked_flag_ids=(uuid4(), uuid4()), orphan_entity_ids=(orphan,))

    async def delete_orphans(entity_ids: object) -> OrphanEntityDeletion:
        calls.append(("orphans", tuple(entity_ids)))
        return OrphanEntityDeletion(deleted_entity_ids=(orphan,), skipped_entity_ids=(), deleted_count=1)

    monkeypatch.setattr(worker, "list_risk_flags", list_flags)
    monkeypatch.setattr(worker, "reconcile_deleted_entities", reconcile)
    monkeypatch.setattr(worker, "delete_orphan_entities", delete_orphans)
    assert asyncio.run(worker.reconcile_approved_flags()) == 2
    assert calls == [("reconcile", (entity_id,)), ("orphans", (orphan,))]


def test_flag_sweep_does_nothing_without_approved_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    async def list_flags(status: str | None = None, risk_level: str | None = None, limit: int = 25, after=None):
        return RiskFlagPage(items=(), next_cursor=None)

    async def reconcile(entity_ids: object) -> RiskReconciliationDto:
        raise AssertionError("reconcile must not run")

    async def delete_orphans(entity_ids: object) -> OrphanEntityDeletion:
        raise AssertionError("orphan deletion must not run")

    monkeypatch.setattr(worker, "list_risk_flags", list_flags)
    monkeypatch.setattr(worker, "reconcile_deleted_entities", reconcile)
    monkeypatch.setattr(worker, "delete_orphan_entities", delete_orphans)
    assert asyncio.run(worker.reconcile_approved_flags()) == 0
