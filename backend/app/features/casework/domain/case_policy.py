from typing import Any

from app.features.casework.domain.errors import InvalidValue
from app.features.casework.domain.field_schemas import bounded_text, optional_text
from app.features.casework.domain.states import CaseStatus, ReporterRole

UPLOAD_STATES = frozenset(
    {
        CaseStatus.CREATED,
        CaseStatus.PROCESSING,
        CaseStatus.NEEDS_REVIEW,
        CaseStatus.NEEDS_FOLLOWUP,
        CaseStatus.READY,
    }
)
PROCESS_STATES = UPLOAD_STATES
EDIT_STATES = frozenset(
    {
        CaseStatus.PROCESSING,
        CaseStatus.NEEDS_REVIEW,
        CaseStatus.NEEDS_FOLLOWUP,
        CaseStatus.READY,
    }
)
REVIEW_STATES = frozenset({CaseStatus.NEEDS_REVIEW, CaseStatus.NEEDS_FOLLOWUP})
CONFIRM_STATES = frozenset({CaseStatus.NEEDS_REVIEW})
DOCUMENT_STATES = frozenset({CaseStatus.READY})
ACTION_STATES = frozenset(
    {
        CaseStatus.PROCESSING,
        CaseStatus.NEEDS_REVIEW,
        CaseStatus.NEEDS_FOLLOWUP,
        CaseStatus.READY,
    }
)
_REOPENED_BY_CHANGE = frozenset({CaseStatus.NEEDS_REVIEW, CaseStatus.NEEDS_FOLLOWUP, CaseStatus.READY})


def status_after_change(status: CaseStatus) -> CaseStatus:
    return CaseStatus.PROCESSING if status in _REOPENED_BY_CHANGE else status


def status_after_edit(status: CaseStatus) -> CaseStatus:
    return CaseStatus.PROCESSING if status is CaseStatus.READY else status


def allowed_actions(
    status: CaseStatus,
    *,
    has_evidence: bool,
    can_confirm: bool,
) -> tuple[str, ...]:
    start = ("start_processing",) if has_evidence else ()
    match status:
        case CaseStatus.CREATED:
            return ("upload_evidence", *start, "delete_case")
        case CaseStatus.PROCESSING:
            return ("upload_evidence", *start, "review_fields", "delete_case")
        case CaseStatus.NEEDS_FOLLOWUP:
            return ("answer_follow_up", "review_fields", "upload_evidence", "delete_case")
        case CaseStatus.NEEDS_REVIEW:
            confirm = ("confirm_case",) if can_confirm else ()
            return ("review_fields", *confirm, "upload_evidence", "delete_case")
        case CaseStatus.READY:
            return (
                "view_timeline",
                "review_fields",
                "manage_action_items",
                "generate_documents",
                "upload_evidence",
                "delete_case",
            )
        case _:
            return ("delete_case",)


def validate_helper_info(role: ReporterRole, info: dict[str, Any] | None) -> dict[str, Any] | None:
    if role is ReporterRole.VICTIM:
        if info is not None:
            raise InvalidValue("HELPER_INFO_NOT_ALLOWED")
        return None
    if info is None:
        raise InvalidValue("HELPER_INFO_REQUIRED")
    if not set(info) <= {"name", "relationship", "contact"}:
        raise InvalidValue("HELPER_INFO_INVALID")
    cleaned: dict[str, Any] = {
        "name": bounded_text(info.get("name"), 200),
        "relationship": bounded_text(info.get("relationship"), 100),
    }
    contact = optional_text(info.get("contact"), 200)
    if contact is not None:
        cleaned["contact"] = contact
    return cleaned
