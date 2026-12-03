"""`advance(state, event)`: cửa duy nhất B gọi cho mọi sự kiện của một vụ.

B nạp `CaseState`, gọi `advance`, lưu `AgentResult.state`, đẩy `AgentResult.events` lên màn hình
"Đang xử lý". Hàm không đọc hay ghi database. Mọi lỗi model đều không làm hỏng lượt: vụ chuyển
sang nhập tay, kế hoạch mặc định vẫn có.
"""

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from pydantic import TypeAdapter

from ..config import model_for
from ..llm import Budget, LLMClient, LLMError
from ..llm.budget import default_budget
from ..narrative import analyze_narrative
from ..reader import CaseImage, CaseText, read_case
from ..schemas import (
    EXTRACTED_TX_FIELDS,
    MAX_IMAGES_PER_CASE,
    AgentEvent,
    AgentEventKind,
    AgentResult,
    Bank,
    CaseEvent,
    CaseState,
    CaseStatus,
    Confidence,
    Direction,
    DocType,
    DoubtReason,
    Extracted,
    PlanDraft,
    PlanDraftItem,
    PlanItem,
    ReadStatus,
    Transaction,
)
from ..tools import (
    build_plan,
    find_duplicate_images,
    format_vnd,
    is_fully_confirmed,
    merge_transactions,
    to_case_records,
)
from ..tools._time import require_aware
from ..tools.money import is_in_case
from .loop import run_agent
from .safe_view import case_view
from .tools import Toolbox, plan_card_applies, urgency_of

_EVENT = TypeAdapter(CaseEvent)
AGENT_TRIGGERS = ("evidence_uploaded", "narrative_submitted", "question_answered")


def _draft_from_plan(plan: Sequence[PlanItem]) -> PlanDraft:
    """Giữ việc model đã đề xuất khi lượt này không lập lại kế hoạch (ví dụ model lỗi)."""
    items = []
    for item in plan:
        if item.source != "model" or not item.card_id:
            continue
        try:
            items.append(PlanDraftItem(card=item.card_id, urgency=urgency_of(item.priority)))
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


def _fill_from(existing: Transaction, new: Transaction, new_ids: set[str]) -> Transaction:
    """Bổ sung bản ghi cũ bằng lần đọc mới. Không đụng trường người dùng đã xác nhận hay đã có giá trị."""
    updates: dict = {}
    source = next((i for i in new.source_image_ids if i in new_ids), None)
    for name in EXTRACTED_TX_FIELDS:
        old, fresh = getattr(existing, name), getattr(new, name)
        if not old.confirmed and old.value is None and fresh.value is not None:
            # Giá trị mới chỉ có nhờ ảnh mới: đặt ảnh đó cạnh trường trên màn xác nhận.
            updates[name] = fresh.model_copy(update={"source_image_id": source or fresh.source_image_id})
    unconfirmed = {n for n in EXTRACTED_TX_FIELDS if not getattr(existing, n).confirmed}
    # Lần đọc mới nhìn cả vụ nên nghi ngờ của nó thay nghi ngờ cũ, trừ trường đã xác nhận.
    updates["reader_doubts"] = [d for d in new.reader_doubts if (d.field or "role") in unconfirmed]
    updates["source_image_ids"] = list(dict.fromkeys([*existing.source_image_ids,
                                                      *(i for i in new.source_image_ids if i in new_ids)]))
    return existing.model_copy(update=updates)


MATCH_TIME_TOLERANCE = timedelta(minutes=10)


def _match_distance(existing: Transaction, new: Transaction, old_ids: set[str]) -> timedelta | None:
    """Bộ đọc đặt cùng một giao dịch lên ảnh cũ và ảnh mới: khớp qua ảnh cũ chung, cùng chiều, cùng số tiền,
    giờ gần nhau. Trả về độ lệch giờ (càng nhỏ càng khớp), hoặc None khi không phải cùng giao dịch."""
    shared = set(existing.source_image_ids) & set(new.source_image_ids) & old_ids
    if not shared or existing.direction.value != new.direction.value:
        return None
    if existing.amount_vnd.value != new.amount_vnd.value:
        return None
    for name in ("transaction_ref", "own_bank", "counterparty_account", "counterparty_bank"):
        old_value = getattr(existing, name).value
        new_value = getattr(new, name).value
        if old_value is not None and new_value is not None and str(old_value).casefold() != str(new_value).casefold():
            return None
    a, b = existing.occurred_at.value, new.occurred_at.value
    if a is None or b is None:
        return MATCH_TIME_TOLERANCE  # khớp được nhưng kém hơn mọi cặp có giờ
    gap = abs(a - b)
    return gap if gap <= MATCH_TIME_TOLERANCE else None


def _reconcile(state: CaseState, records: list[Transaction], new_ids: set[str]) -> tuple[int, int]:
    """Đưa lần đọc cả vụ vào trạng thái. Trả về (số giao dịch mới, số giao dịch được bổ sung)."""
    # Ảnh đã đọc: trạng thái tốt, hoặc đã sinh ra giao dịch (kể cả khi trạng thái chưa được cập nhật).
    already_read = {e.id for e in state.evidence if e.read_status in (ReadStatus.OK, ReadStatus.NOT_RELEVANT)}
    already_read |= {s for tx in state.transactions for s in tx.source_image_ids}
    already_read -= new_ids
    new_id = _next_tx_number(state)
    added, filled = 0, 0
    used: set[int] = set()  # mỗi giao dịch cũ chỉ được khớp một lần trong một lần đọc
    for record in records:
        sources = set(record.source_image_ids)
        if sources and sources <= already_read:
            continue  # chỉ nằm trên ảnh đã đọc: đã có trong vụ
        candidates = [
            (distance, i)
            for i, tx in enumerate(state.transactions)
            if i not in used and (distance := _match_distance(tx, record, already_read)) is not None
        ]
        candidates.sort()
        match = candidates[0][1] if candidates and (len(candidates) == 1 or candidates[0][0] < candidates[1][0]) else None
        if match is not None:
            used.add(match)
        if match is None:
            state.transactions.append(record.model_copy(update={"id": new_id()}))
            added += 1
        else:
            state.transactions[match] = _fill_from(state.transactions[match], record, new_ids)
            filled += 1
    state.transactions = merge_transactions(state.transactions)
    return added, filled


def _fill_own_bank(state: CaseState) -> None:
    """Nạn nhân khai đúng một ngân hàng trên form: điền vào các lần chuyển đi chưa có ngân hàng."""
    banks = {a.bank for a in state.victim.own_accounts}
    if len(banks) != 1:
        return
    bank = banks.pop()
    filled = []
    for tx in state.transactions:
        if is_in_case(tx) and tx.direction.value == Direction.OUT and tx.own_bank.value is None \
                and not tx.own_bank.confirmed:
            filled.append(tx.model_copy(update={"own_bank": Extracted[Bank](
                value=bank, confidence=Confidence.HIGH, source_image_id=None, confirmed=True)}))
        else:
            filled.append(tx)
    state.transactions = filled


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
    """Đọc lại cả vụ (mọi ảnh B truyền vào) để model tự nối ảnh mới với giao dịch đã có."""
    new_ids = set(evidence_ids)
    known = {e.id for e in state.evidence}
    images = [i for i in images if i.image_id in known | new_ids]
    texts = [t for t in texts if t.evidence_id in known | new_ids]
    by_id = {e.id: e for e in state.evidence}
    new_count = sum(1 for i in images if i.image_id in new_ids) + sum(1 for t in texts if t.evidence_id in new_ids)
    log(AgentEventKind.STEP, f"Đang đọc {new_count} chứng cứ mới")

    def failed(message: str, kind: AgentEventKind = AgentEventKind.WARNING) -> None:
        for eid in evidence_ids:
            if eid in by_id:
                by_id[eid].read_status = ReadStatus.FAILED
        log(kind, message, "read_case" if kind == AgentEventKind.ERROR else None)

    if client is None or not new_count:
        failed("Chưa đọc được chứng cứ, bạn nhập giao dịch bằng tay giúp mình nhé")
        return
    try:
        result = read_case(client, images, texts=texts, model=model, case_id=state.case_id, now=now, budget=budget)
    except LLMError as exc:
        failed(f"Không đọc được chứng cứ ({exc.code}), bạn nhập giao dịch bằng tay giúp mình nhé", AgentEventKind.ERROR)
        return
    except ValueError:
        failed(f"Mỗi vụ đọc tối đa {MAX_IMAGES_PER_CASE} ảnh, bạn bớt ảnh trùng hoặc không liên quan giúp mình nhé",
               AgentEventKind.ERROR)
        return

    temp_ids = iter(range(1, 10_000))
    records, contacts = to_case_records(result.reading, new_id=lambda: f"read-{next(temp_ids)}")
    added, filled = _reconcile(state, records, new_ids)
    _fill_own_bank(state)
    readable = {img.image_id: img for img in result.reading.images}
    unreadable = {w.split(":")[1] for w in result.warnings if w.startswith("image:")}
    missing = set(result.missing_evidence_ids)
    sent = [i.image_id for i in images] + [t.evidence_id for t in texts]
    for eid in sent:
        evidence = by_id.get(eid)
        if evidence is None:
            continue
        if eid not in new_ids and evidence.read_status in (ReadStatus.OK, ReadStatus.NOT_RELEVANT):
            continue  # ảnh cũ đã đọc tốt: giữ kết quả cũ
        img = readable.get(eid)
        if eid in unreadable or eid in missing:
            evidence.read_status = ReadStatus.FAILED
        elif img is not None and not img.readable:
            evidence.read_status = ReadStatus.NOT_RELEVANT
        else:
            evidence.read_status = ReadStatus.OK
        evidence.doc_type = img.doc_type if img is not None else evidence.doc_type
        evidence.contacts = [*evidence.contacts, *(c for c in contacts if c.value.source_image_id == eid
                                                   and c not in evidence.contacts)]
    for evidence in state.evidence:
        evidence.transaction_ids = [tx.id for tx in state.transactions if evidence.id in tx.source_image_ids]
    new_txs = state.transactions[-added:] if added else []
    in_case = sum(1 for tx in new_txs if is_in_case(tx))
    message = f"Tìm thấy {in_case} giao dịch và {added - in_case} dòng không liên quan"
    if filled:
        message += f", bổ sung {filled} giao dịch đã có"
    if not added and not filled and not new_ids <= (unreadable | missing):
        if any(e.doc_type is DocType.CHAT for e in state.evidence if e.id in new_ids):
            message = "Đã lưu ảnh tin nhắn làm chứng cứ. Ảnh này không có giao dịch chuyển tiền"
        else:
            message = "Ảnh vừa tải không giống biên lai, sao kê hay tin nhắn chuyển tiền"
    log(AgentEventKind.TOOL_RESULT, message, "read_case")
    claims = [tx for tx in state.transactions[-added:] if added and any(
        d.reason is DoubtReason.CLAIMED_RECEIPT for d in tx.reader_doubts)]
    if claims:
        amounts = ", ".join(format_vnd(tx.amount_vnd.value) for tx in claims if tx.amount_vnd.value)
        log(AgentEventKind.WARNING, f"Ảnh biên lai trong tin nhắn ({amounts}) có thể là bill giả: mình chưa tính vào "
            "thiệt hại. Bạn kiểm tra số dư trong ứng dụng ngân hàng; nếu tiền thật sự đã chạy, bật lại ô "
            "\"Tính vào thiệt hại\".")
    for gap in find_duplicate_images(state.evidence):
        if set(gap.evidence_ids) & new_ids:
            log(AgentEventKind.WARNING, f"Ảnh {', '.join(gap.evidence_ids)} giống hệt nhau, mình chỉ tính một lần")
    if unreadable & new_ids:
        log(AgentEventKind.WARNING, f"{len(unreadable & new_ids)} ảnh hỏng hoặc không đúng định dạng, bạn tải lại giúp mình")
    if missing & new_ids:
        log(AgentEventKind.WARNING, f"AI chưa trả kết quả cho {len(missing & new_ids)} chứng cứ. Bạn có thể thử lại hoặc nhập tay")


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
    agent_effort: str | None = None,
) -> AgentResult:
    """Xử lý một sự kiện. `client=None` thì chỉ chạy phần code (kế hoạch mặc định, trạng thái).

    - `evidence_uploaded`: truyền `images`/`texts` của CẢ VỤ (ảnh cũ và mới). Bộ đọc đọc lại cả vụ để
      nhận ra ảnh mới là của giao dịch nào; chỉ giao dịch nằm trên ảnh mới được thêm hoặc bổ sung.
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
        draft = _draft_from_plan(state.plan)
        draft.items = [item for item in draft.items if plan_card_applies(item.card, state.narrative)]
        state.plan = build_plan(state.transactions, now=now, draft=draft, previous=state.plan)
    state.status = _status(state)
    state.model_calls += max(0, budget.calls_for_case(state.case_id) - calls_before)
    return AgentResult(state=state, events=log.events, new_questions=toolbox.new_questions)
