from app.core.exceptions import AppException, ErrorCode
from app.features.risk_registry.application.appeal_reference import (
    read_appeal_reference,
)
from app.features.risk_registry.application.idempotent import run_idempotent
from app.features.risk_registry.application.mapping import to_receipt_dto
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import (
    AppealReceiptDto,
    RequestIdempotency,
    SubmitAppealCommand,
)
from app.features.risk_registry.domain.appeal_policy import new_open_appeal
from app.features.risk_registry.domain.errors import InvalidValue
from app.features.risk_registry.domain.flag_policy import was_ever_public
from app.features.risk_registry.domain.review_text import (
    normalize_email,
    normalize_statement,
)

CREATED_STATUS = 201


async def submit_appeal(
    runtime: Runtime,
    command: SubmitAppealCommand,
    idempotency: RequestIdempotency,
) -> AppealReceiptDto:
    try:
        email = normalize_email(command.contact_email)
        statement = normalize_statement(command.statement)
    except InvalidValue as violation:
        raise app_error(violation) from violation
    payload = {
        "appeal_reference": command.appeal_reference,
        "contact_email": email,
        "statement": statement,
    }

    async with runtime.transaction() as repos:

        async def produce() -> AppealReceiptDto:
            now = runtime.now()
            flag_id = read_appeal_reference(command.appeal_reference, now)
            flag = await repos.flags.get(flag_id, lock=False)
            if flag is None or not was_ever_public(flag):
                raise AppException(ErrorCode.APPEAL_REFERENCE_INVALID)
            appeal = new_open_appeal(
                appeal_id=runtime.new_id(),
                flag_id=flag.id,
                receipt=runtime.new_receipt(),
                contact_email=email,
                statement=statement,
                now=now,
            )
            await repos.appeals.add(appeal)
            return to_receipt_dto(appeal)

        return await run_idempotent(repos, idempotency, payload, AppealReceiptDto, CREATED_STATUS, produce)
