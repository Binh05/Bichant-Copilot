import asyncio
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from giovang_agent.llm import Budget, LLMClient, LLMError, default_budget
from giovang_agent.orchestrator import choose_questions
from giovang_agent.schemas import Bank, CaseState, Gap, Question
from giovang_agent.schemas import Evidence as AgentEvidence
from giovang_agent.schemas import Transaction as AgentTransaction
from giovang_agent.tools import askable_gaps, find_gaps
from pydantic import ValidationError

from app.features.casework.domain.gaps import (
    QuestionDraft,
    QuestionInputs,
    allows_upload,
    field_signature,
    template_question,
)
from app.features.casework.domain.records import (
    Evidence,
    ExtractedField,
    FollowUpQuestion,
    Transaction,
)
from app.features.casework.domain.states import (
    Direction,
    EvidenceType,
    FieldStatus,
    ProcessingStatus,
    QuestionAuthor,
    QuestionStatus,
    QuestionTarget,
)
from app.features.casework.infrastructure.agent_plan import agent_bank
from app.platform.llm.runner import agent_client, run_blocking

QUESTION_TIMEOUT_SECONDS: Final = 45.0
FALLBACK_LIMIT: Final = 2
RECIPIENT_KEY: Final = "recipient.account_number"
TEXT_MIME: Final = "text/plain"
MAX_DISPLAY_TEXT: Final = 500
TRANSACTION_REF: Final = re.compile(r"[A-Za-z0-9._-]{4,40}")
ACCOUNT_NUMBER: Final = re.compile(r"\d{6,19}")
TARGET_BY_FIELD: Final = {
    "amount_vnd": QuestionTarget.AMOUNT_VND,
    "occurred_at": QuestionTarget.OCCURRED_AT,
    "transaction_ref": QuestionTarget.TRANSACTION_CODE,
    "own_bank": QuestionTarget.BANK_NAME,
    "counterparty_account": QuestionTarget.COUNTERPARTY_ACCOUNT,
    "counterparty_bank": QuestionTarget.COUNTERPARTY_ACCOUNT,
    "direction": QuestionTarget.DIRECTION,
    "role": QuestionTarget.ROLE,
}
FIELD_BY_TARGET: Final = {
    QuestionTarget.AMOUNT_VND: "amount_vnd",
    QuestionTarget.OCCURRED_AT: "occurred_at",
    QuestionTarget.TRANSACTION_CODE: "transaction_ref",
    QuestionTarget.BANK_NAME: "own_bank",
    QuestionTarget.COUNTERPARTY_ACCOUNT: "counterparty_account",
    QuestionTarget.DIRECTION: "direction",
    QuestionTarget.ROLE: "role",
}
FALLBACK_ORDER: Final = (
    QuestionTarget.TRANSACTION_CODE,
    QuestionTarget.COUNTERPARTY_ACCOUNT,
    QuestionTarget.BANK_NAME,
    QuestionTarget.AMOUNT_VND,
    QuestionTarget.OCCURRED_AT,
    QuestionTarget.DIRECTION,
    QuestionTarget.ROLE,
)
READ_STATUS: Final = {
    ProcessingStatus.PENDING: "pending",
    ProcessingStatus.PROCESSING: "pending",
    ProcessingStatus.PROCESSED: "ok",
    ProcessingStatus.FAILED: "failed",
}

logger = logging.getLogger("app.casework")


@dataclass(frozen=True, slots=True)
class Recipient:
    account_number: str | None
    bank: Bank | None
    confirmed: bool


@dataclass(frozen=True, slots=True)
class AgentCase:
    state: CaseState
    transactions: Mapping[str, Transaction]


def _value(value: object, *, confirmed: bool, source: UUID | None) -> dict[str, Any]:
    return {
        "value": value,
        "confidence": "medium",
        "confirmed": confirmed,
        "source_image_id": str(source) if source else None,
    }


def _recipient(fields: Sequence[ExtractedField]) -> Recipient | None:
    candidates = [
        field for field in fields if field.field_key == RECIPIENT_KEY and field.status is not FieldStatus.REJECTED
    ]
    if len({field_signature(field) for field in candidates}) != 1:
        return None
    field = candidates[0]
    value = field.confirmed_value if field.status is FieldStatus.CONFIRMED else field.raw_value
    number = value.get("account_number") if isinstance(value, dict) else None
    if not isinstance(number, str) or not ACCOUNT_NUMBER.fullmatch(number):
        return Recipient(None, None, True)
    bank = agent_bank(value.get("bank_code")) if isinstance(value.get("bank_code"), str) else None
    return Recipient(number, bank, field.status is FieldStatus.CONFIRMED)


def _counterparty(transaction: Transaction, recipient: Recipient | None) -> dict[str, Any]:
    confirmed = transaction.is_confirmed
    if transaction.counterparty_entity_id is not None:
        known = _value(None, confirmed=True, source=None)
        return {"counterparty_account": known, "counterparty_bank": known}
    if transaction.direction is not Direction.OUTGOING or recipient is None:
        return {}
    sure = confirmed or recipient.confirmed or recipient.account_number is None
    return {
        "counterparty_account": _value(recipient.account_number, confirmed=sure, source=None),
        "counterparty_bank": _value(recipient.bank, confirmed=sure or recipient.bank is None, source=None),
    }


def _agent_transaction(transaction: Transaction, recipient: Recipient | None) -> AgentTransaction | None:
    confirmed = transaction.is_confirmed
    source = transaction.evidence_id
    outgoing = transaction.direction is Direction.OUTGOING
    code = transaction.transaction_code
    valid_code = code if code and TRANSACTION_REF.fullmatch(code) else None
    code_source = transaction.transaction_code_evidence_id or source
    sources = list(dict.fromkeys(str(item) for item in (source, transaction.transaction_code_evidence_id) if item))
    data: dict[str, Any] = {
        "id": str(transaction.id),
        "direction": _value("out" if outgoing else "in", confirmed=confirmed, source=source),
        "amount_vnd": _value(transaction.amount_vnd, confirmed=confirmed, source=source),
        "occurred_at": _value(transaction.occurred_at, confirmed=confirmed, source=source),
        "transaction_ref": _value(valid_code, confirmed=confirmed or bool(code and not valid_code), source=code_source),
        "own_bank": _value(agent_bank(transaction.bank_name), confirmed=confirmed, source=source),
        "role": _value("scam_transfer" if outgoing else "bait_received", confirmed=confirmed, source=source),
        "source_image_ids": sources,
        **_counterparty(transaction, recipient),
    }
    try:
        return AgentTransaction.model_validate(data)
    except ValidationError:
        return None


def _agent_evidence(item: Evidence) -> AgentEvidence | None:
    mime = TEXT_MIME if item.evidence_type is EvidenceType.TEXT else item.mime_type
    try:
        return AgentEvidence(
            id=str(item.id),
            kind=item.evidence_type.value,
            sha256=item.sha256.hex(),
            mime=mime,
            size_bytes=item.size_bytes,
            read_status=READ_STATUS[item.processing_status],
        )
    except ValidationError:
        return None


def _agent_question(question: FollowUpQuestion) -> Question:
    return Question(
        id=f"q-{question.sequence_no}",
        gap_code=question.gap_code or f"asked:{question.sequence_no}",
        field=FIELD_BY_TARGET.get(question.target_field) if question.target_field else None,
        transaction_ids=[str(item) for item in question.target_transaction_ids],
        text=question.question[:MAX_DISPLAY_TEXT],
        reason=question.reason[:MAX_DISPLAY_TEXT],
        allow_upload=question.allow_upload,
        asked_at=question.created_at,
        answered=question.status is QuestionStatus.ANSWERED,
        skipped=question.status is QuestionStatus.SKIPPED,
    )


def agent_case(inputs: QuestionInputs) -> AgentCase:
    recipient = _recipient(inputs.fields)
    rows = [(item, _agent_transaction(item, recipient)) for item in inputs.transactions]
    kept = [(item, row) for item, row in rows if row is not None]
    state = CaseState(
        case_id=str(inputs.case.id),
        created_at=inputs.case.created_at,
        consent_at=inputs.case.consented_at,
        evidence=[found for item in inputs.evidence if (found := _agent_evidence(item)) is not None],
        transactions=[row for _, row in kept],
        questions=[_agent_question(item) for item in inputs.questions],
    )
    return AgentCase(state=state, transactions={row.id: item for item, row in kept})


def _ai_draft(question: Question, transactions: Mapping[str, Transaction]) -> QuestionDraft | None:
    target = TARGET_BY_FIELD.get(question.field or "")
    if target is None or not question.transaction_ids:
        return None
    if not all(item in transactions for item in question.transaction_ids):
        return None
    return QuestionDraft(
        target_field=target,
        transaction_ids=tuple(transactions[item].id for item in question.transaction_ids),
        gap_code=question.gap_code,
        question=question.text,
        reason=question.reason,
        allow_upload=question.allow_upload and allows_upload(target),
        written_by=QuestionAuthor.AI,
    )


def fallback_drafts(gaps: Sequence[Gap], transactions: Mapping[str, Transaction]) -> tuple[QuestionDraft, ...]:
    candidates: list[tuple[Gap, QuestionTarget, Transaction]] = []
    for gap in gaps:
        target = TARGET_BY_FIELD.get(gap.field or "")
        if target is None or len(gap.transaction_ids) != 1 or gap.transaction_ids[0] not in transactions:
            continue
        candidates.append((gap, target, transactions[gap.transaction_ids[0]]))
    candidates.sort(
        key=lambda item: (
            -item[0].severity,
            item[2].direction is not Direction.OUTGOING,
            FALLBACK_ORDER.index(item[1]),
            item[2].occurred_at,
            item[0].code,
        )
    )
    drafts: list[QuestionDraft] = []
    seen: set[tuple[QuestionTarget, UUID]] = set()
    for gap, target, transaction in candidates:
        if (target, transaction.id) in seen or len(drafts) >= FALLBACK_LIMIT:
            continue
        seen.add((target, transaction.id))
        template = template_question(target, transaction.amount_vnd, transaction.occurred_at)
        drafts.append(
            QuestionDraft(
                target_field=target,
                transaction_ids=(transaction.id,),
                gap_code=gap.code,
                question=template.question,
                reason=template.reason,
                allow_upload=allows_upload(target),
                written_by=QuestionAuthor.RULES,
            )
        )
    return tuple(drafts)


def _question_timeout() -> float:
    return QUESTION_TIMEOUT_SECONDS


class LibraryQuestionChooser:
    def __init__(
        self,
        client_factory: Callable[[], LLMClient] = agent_client,
        budget_factory: Callable[[], Budget] = default_budget,
        timeout_seconds: Callable[[], float] = _question_timeout,
    ) -> None:
        self._client_factory = client_factory
        self._budget_factory = budget_factory
        self._timeout_seconds = timeout_seconds

    async def choose(self, inputs: QuestionInputs, *, now: datetime) -> tuple[QuestionDraft, ...]:
        case = agent_case(inputs)
        gaps = askable_gaps(find_gaps(case.state.transactions, case.state.evidence, now=now), case.state.questions)
        if not gaps:
            return ()
        try:
            async with asyncio.timeout(self._timeout_seconds()):
                chosen = await run_blocking(self._choose, case.state, now)
        except (TimeoutError, LLMError):
            logger.warning("Follow-up questions used templates because the model did not answer")
            return fallback_drafts(gaps, case.transactions)
        return tuple(draft for item in chosen if (draft := _ai_draft(item, case.transactions)) is not None)

    def _choose(self, state: CaseState, now: datetime) -> list[Question]:
        return choose_questions(state, now=now, client=self._client_factory(), budget=self._budget_factory())
