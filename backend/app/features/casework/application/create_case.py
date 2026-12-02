from typing import Any

from pydantic import TypeAdapter

from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.core.security import hash_case_token
from app.features.casework.application.commands import (
    CreateCaseCommand,
    IdempotencyContext,
)
from app.features.casework.application.runtime import Runtime
from app.features.casework.application.views import CaseCreated, CaseSummary
from app.features.casework.domain.case_policy import (
    allowed_actions,
    validate_helper_info,
)
from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.records import Case
from app.features.casework.domain.states import CASE_TTL, CaseStatus

CREATED_STATUS_CODE = 201
_SUMMARY = TypeAdapter(CaseSummary)


def case_summary(case: Case) -> CaseSummary:
    return CaseSummary(
        id=case.id,
        status=case.status.value,
        reporter_role=case.reporter_role.value,
        expires_at=case.expires_at,
        allowed_actions=allowed_actions(case.status, has_evidence=False, can_confirm=False),
    )


def _helper_info(command: CreateCaseCommand) -> dict[str, Any] | None:
    try:
        return validate_helper_info(command.reporter_role, command.helper_info)
    except InvalidValue as exc:
        raise AppException(
            ErrorCode.VALIDATION_ERROR,
            details=[ErrorDetail(field="helper_info", code=exc.reason, message="Thông tin người hỗ trợ không hợp lệ.")],
        ) from exc


async def create_case(
    runtime: Runtime,
    command: CreateCaseCommand,
    idempotency: IdempotencyContext,
) -> CaseCreated:
    if not command.consent_accepted:
        raise AppException(ErrorCode.CONSENT_REQUIRED)
    helper_info = _helper_info(command)
    now = runtime.now()
    async with runtime.transaction() as repos:
        claim = await repos.idempotency.claim(
            principal=idempotency.principal,
            method=idempotency.method,
            path=idempotency.path,
            key=idempotency.key,
            payload=command.payload(),
        )
        if claim.replay is not None:
            raise AppException(ErrorCode.IDEMPOTENCY_KEY_REUSED)
        token = runtime.tokens.issue(runtime.new_nonce())
        case = Case(
            id=runtime.new_id(),
            status=CaseStatus.CREATED,
            reporter_role=command.reporter_role,
            helper_info=helper_info,
            incident_summary=None,
            incident_at=None,
            urgent_score=0,
            consent_version=command.consent_version,
            consented_at=now,
            created_at=now,
            updated_at=now,
            expires_at=now + CASE_TTL,
        )
        await repos.cases.add(case, hash_case_token(token))
        summary = case_summary(case)
        await repos.idempotency.record(
            claim,
            CREATED_STATUS_CODE,
            {"case": _SUMMARY.dump_python(summary, mode="json")},
        )
        return CaseCreated(case=summary, access_token=token)
