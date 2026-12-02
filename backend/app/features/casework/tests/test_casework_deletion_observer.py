import asyncio
import inspect
from datetime import timedelta
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application import delete_case, facade
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    error_code,
    ready_case,
)
from app.features.casework.tests.test_casework_deletion import patch_standalone
from app.features.casework.web.dependencies import (
    get_case_deletion_observer,
    ignore_case_deletion,
)


class RecordingObserver:
    def __init__(self, case: CaseClient, failure: BaseException | None = None) -> None:
        self.case = case
        self.failure = failure
        self.calls: list[tuple[UUID, ...]] = []
        self.cases_remaining_at_call: list[int] = []
        self.open_transactions_at_call: list[int] = []

    async def __call__(self, affected_entity_ids: tuple[UUID, ...]) -> None:
        self.calls.append(affected_entity_ids)
        self.cases_remaining_at_call.append(len(self.case.world.store.state.cases))
        self.open_transactions_at_call.append(self.case.world.store.open_transactions)
        if self.failure is not None:
            raise self.failure


def install(case: CaseClient, failure: BaseException | None = None) -> RecordingObserver:
    observer = RecordingObserver(case, failure)
    case.client.app.dependency_overrides[get_case_deletion_observer] = lambda: observer
    return observer


def linked_entity_ids(case: CaseClient) -> set[UUID]:
    return {link.entity_id for link in case.world.store.state.links}


def test_manual_delete_calls_observer_once_with_ids_after_commit() -> None:
    case = ready_case()
    expected = linked_entity_ids(case)
    assert expected
    observer = install(case)
    response = case.call("DELETE")
    assert response.status_code == 200
    body = assert_envelope(response)
    assert body["data"] == {"deleted": True}
    for entity_id in expected:
        assert str(entity_id) not in response.text
    assert len(observer.calls) == 1
    assert isinstance(observer.calls[0], tuple)
    assert set(observer.calls[0]) == expected
    assert observer.cases_remaining_at_call == [0]
    assert observer.open_transactions_at_call == [0]
    assert case.world.store.commits >= 1


def test_default_observer_is_a_noop_for_isolated_feature_use() -> None:
    assert get_case_deletion_observer() is ignore_case_deletion
    assert asyncio.run(ignore_case_deletion((UUID(int=1),))) is None
    case = ready_case()
    assert case.call("DELETE").status_code == 200


def test_observer_is_not_called_when_authentication_fails() -> None:
    case = ready_case()
    observer = install(case)
    missing = case.client.delete(case.path())
    assert missing.status_code == 401
    wrong = case.client.delete(case.path(), headers={"Authorization": "Bearer gv_case_wrong"})
    assert wrong.status_code == 404
    assert error_code(wrong) == "CASE_NOT_FOUND"
    assert observer.calls == []
    assert len(case.world.store.state.cases) == 1


def test_observer_is_not_called_for_unknown_or_repeated_delete() -> None:
    case = ready_case()
    observer = install(case)
    assert case.call("DELETE").status_code == 200
    again = case.call("DELETE")
    assert again.status_code == 404
    assert len(observer.calls) == 1


def test_observer_is_not_called_when_storage_delete_fails() -> None:
    case = ready_case()
    observer = install(case)
    case.world.storage.fail_delete = True
    response = case.call("DELETE")
    assert response.status_code == 503
    assert error_code(response) == "STORAGE_DELETE_FAILED"
    assert observer.calls == []
    assert len(case.world.store.state.cases) == 1
    case.world.storage.fail_delete = False
    assert case.call("DELETE").status_code == 200
    assert len(observer.calls) == 1


def test_observer_is_not_called_when_database_delete_fails() -> None:
    case = ready_case()
    observer = install(case)
    case.world.store.fail_on = "cases.delete"
    response = case.call("DELETE")
    assert response.status_code == 503
    assert error_code(response) == "DATABASE_UNAVAILABLE"
    assert observer.calls == []
    assert len(case.world.store.state.cases) == 1


def test_observer_app_exception_uses_the_global_envelope_after_the_delete_committed() -> None:
    case = ready_case()
    observer = install(case, AppException(ErrorCode.SERVICE_UNAVAILABLE))
    response = case.call("DELETE")
    assert response.status_code == 503
    assert error_code(response) == "SERVICE_UNAVAILABLE"
    assert assert_envelope(response)["data"] is None
    assert len(observer.calls) == 1
    assert case.world.store.state.cases == {}
    assert case.world.storage.objects == {}
    assert case.call("DELETE").status_code == 404


def test_unexpected_observer_failure_becomes_a_generic_internal_error() -> None:
    case = ready_case()
    install(case, RuntimeError("boom with 970412345678"))
    response = case.call("DELETE")
    assert response.status_code == 500
    assert error_code(response) == "INTERNAL_SERVER_ERROR"
    assert "970412345678" not in response.text and "boom" not in response.text


def test_expiry_paths_never_use_the_observer(monkeypatch) -> None:
    case = ready_case()
    expected = linked_entity_ids(case)
    observer = install(case)
    patch_standalone(monkeypatch, case.world)
    case.world.clock.advance(timedelta(hours=30))
    result = asyncio.run(facade.delete_expired_cases())
    assert result.deleted_count == 1
    assert set(result.affected_entity_ids) == expected
    assert observer.calls == []
    assert "observer" not in inspect.getsource(facade).lower()
    expiry_source = inspect.getsource(delete_case.delete_expired_cases)
    assert "observer" not in expiry_source.lower()


def test_purge_service_is_shared_and_casework_has_no_registry_dependency() -> None:
    manual = inspect.getsource(delete_case.delete_case)
    expiry = inspect.getsource(delete_case.delete_expired_cases)
    assert "purge_case(" in manual and "purge_case(" in expiry
    for module in (delete_case, facade):
        source = inspect.getsource(module)
        assert "risk_registry" not in source and "investigation" not in source
