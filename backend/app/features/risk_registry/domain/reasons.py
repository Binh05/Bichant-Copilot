from collections.abc import Iterable
from enum import StrEnum

from app.features.risk_registry.domain.errors import InvalidValue, Reason

MIN_REPEATED_CASES = 2


class PublicReason(StrEnum):
    MULTIPLE_REPORTS = "MULTIPLE_REPORTS"
    SHARED_RECIPIENT_ACCOUNT = "SHARED_RECIPIENT_ACCOUNT"
    RECENT_REPORTS = "RECENT_REPORTS"
    REPEATED_TRANSFER_PATTERN = "REPEATED_TRANSFER_PATTERN"
    APPROVED_RISK_FLAG = "APPROVED_RISK_FLAG"


def parse_reason_codes(values: Iterable[object]) -> tuple[str, ...]:
    requested = list(values)
    if not requested:
        raise InvalidValue(Reason.REASON_CODES_INVALID)
    parsed: set[PublicReason] = set()
    for value in requested:
        if not isinstance(value, str) or value not in PublicReason.__members__:
            raise InvalidValue(Reason.REASON_CODES_INVALID)
        parsed.add(PublicReason(value))
    return tuple(reason.value for reason in PublicReason if reason in parsed)


def unsupported_reasons(
    codes: Iterable[str],
    supporting_case_count: int,
    recipient_case_count: int,
) -> tuple[str, ...]:
    failing: list[str] = []
    for code in codes:
        if code == PublicReason.MULTIPLE_REPORTS and supporting_case_count < MIN_REPEATED_CASES or code == PublicReason.SHARED_RECIPIENT_ACCOUNT and recipient_case_count < MIN_REPEATED_CASES:
            failing.append(code)
    return tuple(failing)


def public_reasons(
    stored: Iterable[str],
    supporting_case_count: int,
    recipient_case_count: int,
) -> tuple[str, ...]:
    known = {code for code in stored if code in PublicReason.__members__}
    failing = set(unsupported_reasons(known, supporting_case_count, recipient_case_count))
    kept = tuple(reason.value for reason in PublicReason if reason.value in known - failing)
    return kept or (PublicReason.APPROVED_RISK_FLAG.value,)
