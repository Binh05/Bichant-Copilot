from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from typing import Any, Final
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.casework.application.access import open_case, require_state
from app.features.casework.application.ports import Repositories
from app.features.casework.application.review_state import refresh_review_state
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import ReporterView
from app.features.casework.domain.case_policy import REVIEW_STATES, UPLOAD_STATES
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import validate_confirmed_value
from app.features.casework.domain.gaps import REPORTER_FIELD_KEYS, VIETNAM_TIME
from app.features.casework.domain.records import Case, ExtractedField
from app.features.casework.domain.states import FieldStatus

DATE_FIELDS: Final = ("date_of_birth", "id_issued_on")
INVALID_MESSAGE: Final = "Giá trị không hợp lệ."


def _detail(name: str, code: str) -> ErrorDetail:
    return ErrorDetail(field=name, code=code, message=INVALID_MESSAGE)


def _date_problems(values: Mapping[str, Any], today: date) -> list[ErrorDetail]:
    problems = [
        _detail(name, "DATE_IN_FUTURE")
        for name in DATE_FIELDS
        if name in values and date.fromisoformat(values[name]) > today
    ]
    born, issued = values.get("date_of_birth"), values.get("id_issued_on")
    if born and issued and issued < born:
        problems.append(_detail("id_issued_on", "DATE_BEFORE_BIRTH"))
    return problems


def normalize_reporter(details: Mapping[str, Any], today: date) -> dict[str, Any]:
    values: dict[str, Any] = {}
    problems: list[ErrorDetail] = []
    for name, key in REPORTER_FIELD_KEYS.items():
        raw = details.get(name)
        if raw is None:
            continue
        try:
            values[name] = validate_confirmed_value(key, raw)
        except InvalidValue as exc:
            problems.append(_detail(name, exc.reason))
    problems.extend(_date_problems(values, today))
    if problems:
        raise AppException(ErrorCode.FIELD_VALUE_INVALID, details=problems)
    return values


async def _store(runtime: Runtime, repos: Repositories, case: Case, values: Mapping[str, Any]) -> None:
    now = runtime.now()
    fields = await repos.fields.list(case.id)
    added: list[ExtractedField] = []
    for name, key in REPORTER_FIELD_KEYS.items():
        current = [field for field in fields if field.field_key == key and field.status is not FieldStatus.REJECTED]
        value = values.get(name)
        unchanged = (
            value is not None
            and len(current) == 1
            and current[0].status is FieldStatus.CONFIRMED
            and current[0].confirmed_value == value
        )
        if unchanged:
            continue
        for field in current:
            await repos.fields.save(replace(field, status=FieldStatus.REJECTED, confirmed_value=None, confirmed_at=None))
        if value is None:
            continue
        added.append(
            ExtractedField(
                id=runtime.new_id(),
                case_id=case.id,
                evidence_id=None,
                field_key=key,
                raw_value=value,
                confidence=None,
                status=FieldStatus.CONFIRMED,
                confirmed_value=value,
                confirmed_at=now,
                created_at=now,
                updated_at=now,
                version=1,
            )
        )
    await repos.fields.add_many(added)


async def save_reporter(
    runtime: Runtime,
    case_id: UUID,
    token: str,
    details: Mapping[str, Any],
) -> ReporterView:
    values = normalize_reporter(details, runtime.now().astimezone(VIETNAM_TIME).date())
    async with runtime.transaction() as repos:
        case = await open_case(repos, case_id, token, runtime.now())
        require_state(case, UPLOAD_STATES)
        await _store(runtime, repos, case, values)
        if case.status in REVIEW_STATES:
            await refresh_review_state(runtime, repos, case)
        return ReporterView(
            full_name=values["full_name"],
            phone=values["phone"],
            address=values.get("address"),
            date_of_birth=values.get("date_of_birth"),
            id_number=values.get("id_number"),
            id_issued_on=values.get("id_issued_on"),
            id_issued_by=values.get("id_issued_by"),
        )
