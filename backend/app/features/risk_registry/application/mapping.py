from app.features.risk_registry.contracts import (
    AppealDto,
    AppealReceiptDto,
    RiskFlagDto,
)
from app.features.risk_registry.domain.etag import format_etag
from app.features.risk_registry.domain.records import Appeal, RiskFlag


def to_flag_dto(flag: RiskFlag) -> RiskFlagDto:
    return RiskFlagDto(
        flag_id=flag.id,
        entity_id=flag.entity_id,
        risk_level=flag.risk_level.value,
        reason_codes=flag.reason_codes,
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
        etag=format_etag(flag.version),
    )


def to_appeal_dto(appeal: Appeal) -> AppealDto:
    return AppealDto(
        appeal_id=appeal.id,
        risk_flag_id=appeal.risk_flag_id,
        receipt=appeal.receipt,
        contact_email=appeal.contact_email,
        statement=appeal.statement,
        status=appeal.status.value,
        resolution_note=appeal.resolution_note,
        created_at=appeal.created_at,
        updated_at=appeal.updated_at,
        resolved_at=appeal.resolved_at,
        version=appeal.version,
        etag=format_etag(appeal.version),
    )


def to_receipt_dto(appeal: Appeal) -> AppealReceiptDto:
    return AppealReceiptDto(
        appeal_id=appeal.id,
        receipt=appeal.receipt,
        status=appeal.status.value,
        created_at=appeal.created_at,
    )
