import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Final

from giovang_agent.llm import Budget, LLMClient, default_budget
from giovang_agent.orchestrator import advance
from giovang_agent.schemas import (
    BANK_NAMES,
    AgentEventKind,
    AgentResult,
    Bank,
    CaseState,
    PlanItem,
    SourceRef,
)
from giovang_agent.schemas import Transaction as AgentTransaction
from giovang_agent.tools import build_plan
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.exceptions import AppException, ErrorCode
from app.core.responses import ErrorDetail
from app.features.casework.domain.action_plan import (
    ActionDraft,
    NarrativePlan,
    PlannedBy,
    SourceRefValue,
)
from app.features.casework.domain.records import Case, Transaction
from app.features.casework.domain.states import Direction
from app.platform.llm.runner import agent_client, run_blocking

GROUP_BASE: Final = {1: 90, 2: 60, 3: 30}
GROUP_FLOOR: Final = {1: 80, 2: 50, 3: 0}
CLAIMED_RECEIPT_MARKER_ID: Final = "claimed-receipt"
BANK_BY_NAME: Final = {name.casefold(): bank for bank, name in BANK_NAMES.items()}
NARRATIVE_EVENT: Final = "narrative_submitted"
TIMEOUT_ACTIVITY: Final = "AI chưa trả lời kịp, Giờ Vàng dùng kế hoạch mặc định."

logger = logging.getLogger("app.casework")


def agent_bank(name: str | None) -> Bank | None:
    text = (name or "").strip()
    if not text:
        return None
    try:
        return Bank(text.upper())
    except ValueError:
        return BANK_BY_NAME.get(text.casefold(), Bank.OTHER)


def _confirmed(value: object) -> dict[str, object]:
    return {"value": value, "confidence": "high", "confirmed": True}


def _unsupported_transaction() -> AppException:
    return AppException(
        ErrorCode.FIELD_VALUE_INVALID,
        details=[
            ErrorDetail(
                field="transaction",
                code="VALUE_OUT_OF_RANGE",
                message="Giao dịch có giá trị nằm ngoài phạm vi hỗ trợ.",
            )
        ],
    )


def _agent_transaction(transaction: Transaction) -> AgentTransaction:
    outgoing = transaction.direction is Direction.OUTGOING
    try:
        return AgentTransaction.model_validate(
            {
                "id": str(transaction.id),
                "direction": _confirmed("out" if outgoing else "in"),
                "amount_vnd": _confirmed(transaction.amount_vnd),
                "occurred_at": _confirmed(transaction.occurred_at),
                "own_bank": _confirmed(agent_bank(transaction.bank_name)),
                "role": _confirmed("scam_transfer" if outgoing else "bait_received"),
            }
        )
    except ValidationError as exc:
        raise _unsupported_transaction() from exc


def _claimed_receipt_marker() -> AgentTransaction:
    return AgentTransaction.model_validate(
        {
            "id": CLAIMED_RECEIPT_MARKER_ID,
            "role": _confirmed("unrelated"),
            "reader_doubts": [{"reason": "claimed_receipt"}],
        }
    )


def agent_transactions(
    transactions: Sequence[Transaction],
    *,
    claimed_receipt: bool,
) -> list[AgentTransaction]:
    rows = [_agent_transaction(item) for item in transactions if item.is_confirmed]
    if claimed_receipt:
        rows.append(_claimed_receipt_marker())
    return rows


def _source(reference: SourceRef) -> SourceRefValue:
    return SourceRefValue(
        org=reference.org,
        label=reference.label,
        title=reference.title,
        url=reference.url,
        published=reference.published,
    )


def drafts_from_plan(items: Sequence[PlanItem]) -> list[ActionDraft]:
    used = dict.fromkeys(GROUP_BASE, 0)
    drafts: list[ActionDraft] = []
    for item in items:
        rank = used[item.priority]
        used[item.priority] = rank + 1
        drafts.append(
            ActionDraft(
                rule_code=item.id,
                title=item.title,
                instructions=item.detail,
                priority=max(GROUP_BASE[item.priority] - rank, GROUP_FLOOR[item.priority]),
                due_at=item.due_at,
                sources=tuple(_source(reference) for reference in item.sources),
            )
        )
    return drafts


def planned_by(result: AgentResult) -> PlannedBy:
    failed = any(event.kind is AgentEventKind.ERROR for event in result.events)
    return "rules" if failed or result.state.narrative is None else "ai"


def _agent_timeout() -> float:
    return get_settings().ai_agent_timeout_seconds


class LibraryActionPlanner:
    def __init__(
        self,
        client_factory: Callable[[], LLMClient] = agent_client,
        budget_factory: Callable[[], Budget] = default_budget,
        timeout_seconds: Callable[[], float] = _agent_timeout,
    ) -> None:
        self._client_factory = client_factory
        self._budget_factory = budget_factory
        self._timeout_seconds = timeout_seconds

    def default_plan(
        self,
        transactions: Sequence[Transaction],
        *,
        claimed_receipt: bool,
        now: datetime,
    ) -> list[ActionDraft]:
        rows = agent_transactions(transactions, claimed_receipt=claimed_receipt)
        return drafts_from_plan(build_plan(rows, now=now))

    async def narrative_plan(
        self,
        case: Case,
        transactions: Sequence[Transaction],
        *,
        claimed_receipt: bool,
        story: str,
        now: datetime,
    ) -> NarrativePlan:
        rows = agent_transactions(transactions, claimed_receipt=claimed_receipt)
        try:
            async with asyncio.timeout(self._timeout_seconds()):
                return await run_blocking(self._advance, case, rows, story, now)
        except TimeoutError:
            logger.warning("Narrative planning timed out, default plan used")
            return NarrativePlan(
                drafts=tuple(drafts_from_plan(build_plan(rows, now=now))),
                activity=(TIMEOUT_ACTIVITY,),
                planned_by="rules",
            )

    def _advance(
        self,
        case: Case,
        rows: list[AgentTransaction],
        story: str,
        now: datetime,
    ) -> NarrativePlan:
        state = CaseState(
            case_id=str(case.id),
            created_at=case.created_at,
            consent_at=case.consented_at,
            transactions=rows,
        )
        result = advance(
            state,
            {"type": NARRATIVE_EVENT},
            now=now,
            client=self._client_factory(),
            narrative_text=story,
            budget=self._budget_factory(),
        )
        plan = NarrativePlan(
            drafts=tuple(drafts_from_plan(result.state.plan)),
            activity=tuple(event.message for event in result.events),
            planned_by=planned_by(result),
        )
        if plan.planned_by == "rules":
            logger.warning("Narrative planning used the default plan because the model did not answer")
        return plan
