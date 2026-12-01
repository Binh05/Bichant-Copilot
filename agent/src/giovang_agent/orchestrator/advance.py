"""`advance(state, event)`: cửa duy nhất B gọi cho mọi sự kiện của một vụ.

B nạp `CaseState`, gọi `advance`, lưu `AgentResult.state`, đẩy `AgentResult.events` lên màn hình
"Đang xử lý". Hàm không đọc hay ghi database. Mọi lỗi model đều không làm hỏng lượt: vụ chuyển
sang nhập tay, kế hoạch mặc định vẫn có.
"""

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from pydantic import TypeAdapter

from ..config import model_for
from ..llm import Budget, LLMClient, LLMError
from ..llm.budget import default_budget
from ..narrative import analyze_narrative
from ..reader import CaseImage, CaseText, read_case
from ..schemas import (
    AgentEvent,
    AgentEventKind,
    AgentResult,
    Bank,
    CaseEvent,
    CaseState,
    CaseStatus,
    PlanDraft,
    PlanDraftItem,
    PlanItem,
    ReadStatus,
)
from ..tools import build_plan, is_fully_confirmed, merge_transactions, to_case_records
from ..tools._time import require_aware
from ..tools.money import is_in_case
from .loop import run_agent
from .safe_view import case_view
from .tools import Toolbox, urgency_of

_EVENT = TypeAdapter(CaseEvent)
AGENT_TRIGGERS = ("evidence_uploaded", "narrative_submitted", "question_answered")


def _draft_from_plan(plan: Sequence[PlanItem]) -> PlanDraft:
    """Giữ việc model đã đề xuất khi lượt này không lập lại kế hoạch (ví dụ model lỗi)."""
    items = []
    for item in plan:
        if item.source != "model":
            continue
        bank_part = item.id.split(":", 1)[1] if ":" in item.id else None
        bank = Bank(bank_part) if bank_part in Bank._value2member_map_ else None
        try:
            items.append(PlanDraftItem(code=item.code, title=item.title, detail=item.detail,
                                       urgency=urgency_of(item.priority), bank=bank))
        except ValueError:
            continue
    return PlanDraft(items=items[:12])


def _next_tx_number(state: CaseState) -> Callable[[], str]:
    used = {tx.id for tx in state.transactions}
    counter = [len(used)]

    def new_id() -> str:
        while True:
            counter[0] += 1
            candidate = f"tx-{counter[0]}"
            if candidate not in used:
                used.add(candidate)
                return candidate

    return new_id


def _status(state: CaseState) -> CaseStatus:
    if any(not q.answered and not q.skipped for q in state.questions):
        return CaseStatus.NEEDS_INPUT
    if not state.transactions:
        return CaseStatus.NEEDS_INPUT  # chưa đọc được giao dịch nào: nhập tay
    if not is_fully_confirmed(state.transactions):
        return CaseStatus.NEEDS_REVIEW
    return CaseStatus.READY


class _Log:
    def __init__(self, now: datetime, on_event: Callable[[AgentEvent], None] | None) -> None:
        self.now, self.on_event, self.events = now, on_event, []

    def __call__(self, kind: AgentEventKind, message: str, tool: str | None = None) -> None:
        event = AgentEvent(at=self.now, kind=kind, message=message[:500], tool=tool)
        self.events.append(event)
        if self.on_event is not None:
            self.on_event(event)


def _read_evidence(
    state: CaseState,
    evidence_ids: list[str],
    images: Sequence[CaseImage],
    texts: Sequence[CaseText],
    *,
    client: LLMClient | None,
    model: str,
    budget: Budget,
    now: datetime,
    log: _Log,
) -> None:
    wanted = set(evidence_ids)
    images = [i for i in images if i.image_id in wanted]
    texts = [t for t in texts if t.evidence_id in wanted]
    by_id = {e.id: e for e in state.evidence}
    log(AgentEventKind.STEP, f"Đang đọc {len(images) + len(texts)} chứng cứ")
    if client is None or not (images or texts):
        for eid in evidence_ids:
            if eid in by_id:
                by_id[eid].read_status = ReadStatus.FAILED
        log(AgentEventKind.WARNING, "Chưa đọc được chứng cứ, bạn nhập giao dịch bằng tay giúp mình nhé")
        return
    try:
        result = read_case(client, images, texts=texts, model=model, case_id=state.case_id, now=now, budget=budget)
    except LLMError as exc:
        for eid in evidence_ids:
            if eid in by_id:
                by_id[eid].read_status = ReadStatus.FAILED
        log(AgentEventKind.ERROR, f"Không đọc được chứng cứ ({exc.code}), bạn nhập giao dịch bằng tay giúp mình nhé",
            "read_case")
        return

    new_txs, contacts = to_case_records(result.reading, new_id=_next_tx_number(state))
    state.transactions = merge_transactions([*state.transactions, *new_txs])
    readable = {img.image_id: img for img in result.reading.images}
    unreadable = {w.split(":")[1] for w in result.warnings if w.startswith("image:")}
    for eid in evidence_ids:
        evidence = by_id.get(eid)
        if evidence is None:
            continue
        img = readable.get(eid)
        if eid in unreadable:
            evidence.read_status = ReadStatus.FAILED
        elif img is not None and not img.readable:
            evidence.read_status = ReadStatus.NOT_RELEVANT
        else:
            evidence.read_status = ReadStatus.OK
        evidence.doc_type = img.doc_type if img is not None else evidence.doc_type
        evidence.transaction_ids = [tx.id for tx in state.transactions if eid in tx.source_image_ids]
        evidence.contacts = [*evidence.contacts, *(c for c in contacts if c.value.source_image_id == eid)]
    counted = [tx for tx in new_txs if is_in_case(tx)]
    log(
        AgentEventKind.TOOL_RESULT,
        f"Tìm thấy {len(counted)} giao dịch và {len(new_txs) - len(counted)} dòng không liên quan",
        "read_case",
    )
    if unreadable:
        log(AgentEventKind.WARNING, f"{len(unreadable)} ảnh hỏng hoặc không đúng định dạng, bạn tải lại giúp mình")


def advance(
    state: CaseState,
    event: CaseEvent | dict[str, Any],
    *,
    now: datetime,
    client: LLMClient | None = None,
    images: Sequence[CaseImage] = (),
    texts: Sequence[CaseText] = (),
    narrative_text: str | None = None,
    budget: Budget | None = None,
    on_event: Callable[[AgentEvent], None] | None = None,
    reader_model: str | None = None,
    agent_model: str | None = None,
    agent_effort: str = "off",
) -> AgentResult:
    """Xử lý một sự kiện. `client=None` thì chỉ chạy phần code (kế hoạch mặc định, trạng thái).

    - `evidence_uploaded`: truyền `images`/`texts` của đúng các chứng cứ trong sự kiện.
    - `narrative_submitted`: truyền `narrative_text` (lời kể gốc, không lưu trong state).
    """
    require_aware(now)
    ev = _EVENT.validate_python(event) if isinstance(event, dict) else event
    state = state.model_copy(deep=True)
    log = _Log(now, on_event)
    budget = budget or default_budget()
    calls_before = budget.calls_for_case(state.case_id)

    if ev.type == "evidence_uploaded":
        _read_evidence(state, ev.evidence_ids, images, texts, client=client, model=reader_model or model_for("reader"),
                       budget=budget, now=now, log=log)
    elif ev.type == "narrative_submitted":
        if client is not None and narrative_text:
            log(AgentEventKind.STEP, "Đang đọc lời kể của bạn")
            try:
                state.narrative = analyze_narrative(client, narrative_text, model=reader_model or model_for("reader"),
                                                    case_id=state.case_id, budget=budget)
            except LLMError as exc:
                log(AgentEventKind.WARNING, f"Chưa phân tích được lời kể ({exc.code}), kế hoạch vẫn lập theo giao dịch")
    elif ev.type == "question_answered":
        for q in state.questions:
            if q.id == ev.question_id:
                q.answered, q.skipped = not ev.skipped, ev.skipped
    elif ev.type == "plan_item_toggled":
        for item in state.plan:
            if item.id == ev.item_id:
                item.done = ev.done

    toolbox = Toolbox(state=state, now=now, emit=log)
    if client is not None and ev.type in AGENT_TRIGGERS and state.transactions:
        log(AgentEventKind.STEP, "Agent đang xem lại vụ việc")
        try:
            run = run_agent(client, toolbox, trigger=ev.type, view=case_view(state, now=now),
                            model=agent_model or model_for("agent"), case_id=state.case_id, budget=budget,
                            effort=agent_effort)
            if run.stopped == "max_steps":
                log(AgentEventKind.WARNING, "Agent dừng vì đủ số bước tối đa")
        except LLMError as exc:
            log(AgentEventKind.ERROR, f"Agent gặp lỗi ({exc.code}), dùng kế hoạch mặc định", "agent")

    if not toolbox.plan_updated:
        # Hạn phải được tính lại theo giao dịch mới nhất; việc model đề xuất trước đó được giữ.
        state.plan = build_plan(state.transactions, now=now, draft=_draft_from_plan(state.plan), previous=state.plan)
    state.status = _status(state)
    state.model_calls += max(0, budget.calls_for_case(state.case_id) - calls_before)
    return AgentResult(state=state, events=log.events, new_questions=toolbox.new_questions)
