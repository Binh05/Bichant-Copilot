from datetime import datetime

from app.features.risk_registry.application.appeal_reference import (
    issue_appeal_reference,
)
from app.features.risk_registry.application.runtime import Runtime
from app.features.risk_registry.application.violations import app_error
from app.features.risk_registry.contracts import AccountRiskCheckDto
from app.features.risk_registry.domain.errors import InvalidValue
from app.features.risk_registry.domain.normalization import account_identity
from app.features.risk_registry.domain.public_warning import (
    DECISION_NO_MATCH,
    DECISION_WARN,
    NO_MATCH_DISCLAIMER,
    NO_MATCH_MESSAGE,
    UNKNOWN_RISK_LEVEL,
    WARN_DISCLAIMER,
    WARN_MESSAGE,
)
from app.features.risk_registry.domain.reasons import public_reasons
from app.features.risk_registry.domain.records import RiskFlag


def fingerprint_account(runtime: Runtime, account_number: object, bank_code: object) -> bytes:
    try:
        identity = account_identity(account_number, bank_code)
    except InvalidValue as violation:
        raise app_error(violation) from violation
    return runtime.fingerprint(identity.normalized)


def no_match(checked_at: datetime) -> AccountRiskCheckDto:
    return AccountRiskCheckDto(
        match=False,
        risk_level=UNKNOWN_RISK_LEVEL,
        decision=DECISION_NO_MATCH,
        reason_codes=(),
        message=NO_MATCH_MESSAGE,
        appeal_reference=None,
        checked_at=checked_at,
        disclaimer=NO_MATCH_DISCLAIMER,
    )


def warning(flag: RiskFlag, reasons: tuple[str, ...], checked_at: datetime) -> AccountRiskCheckDto:
    return AccountRiskCheckDto(
        match=True,
        risk_level=flag.risk_level.value,
        decision=DECISION_WARN,
        reason_codes=reasons,
        message=WARN_MESSAGE,
        appeal_reference=issue_appeal_reference(flag.id, flag.expires_at, checked_at),
        checked_at=checked_at,
        disclaimer=WARN_DISCLAIMER,
    )


async def check_account(runtime: Runtime, account_number: str, bank_code: str) -> AccountRiskCheckDto:
    fingerprint = fingerprint_account(runtime, account_number, bank_code)
    del account_number, bank_code
    checked_at = runtime.now().replace(microsecond=0)
    support = await runtime.support.find_bank_account(fingerprint)
    del fingerprint
    if support is None or support.supporting_case_count <= 0:
        return no_match(checked_at)
    async with runtime.transaction() as repos:
        flag = await repos.flags.latest_public(support.entity_id, checked_at)
    if flag is None:
        return no_match(checked_at)
    reasons = public_reasons(flag.reason_codes, support.supporting_case_count, support.recipient_case_count)
    return warning(flag, reasons, checked_at)
