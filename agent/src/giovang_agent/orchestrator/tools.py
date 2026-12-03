"""Công cụ của agent. Mỗi công cụ là code thuần: kiểm đầu vào của model, rồi mới đổi trạng thái.

Kết quả trả cho model chỉ có id, số, giờ và enum (xem `safe_view`). Lời nhắn trên màn hình
"Đang xử lý" do code viết, không lấy chữ của model.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints, ValidationError

from .. import knowledge
from ..llm.structured import tool_input_schema
from ..policy import allowed_numbers, spelling_errors, unknown_numbers
from ..schemas import (
    MAX_QUESTIONS_PER_CASE,
    AgentEventKind,
    CaseState,
    Gap,
    GapKind,
    NarrativeFacts,
    PlanDraft,
    Question,
    TriState,
    Urgency,
)
from ..tools import (
    accept_questions,
    askable_gaps,
    build_plan,
    build_timeline,
    find_gaps,
    questions_left,
    sanitize_text,
)
from ..tools.gaps import question_target
from ..tools.plan import REDACTED
from .safe_view import fmt_time

FIELD_LABEL = {
    "direction": "chiều tiền",
    "amount_vnd": "số tiền",
    "occurred_at": "giờ giao dịch",
    "transaction_ref": "mã giao dịch",
    "own_bank": "ngân hàng của bạn",
    "counterparty_account": "số tài khoản nhận",
    "counterparty_bank": "ngân hàng nhận",
    "role": "khoản tiền",
}
_REASON_LABEL = {
    "cut_off": "bị cắt",
    "blurry": "bị mờ",
    "conflicting_images": "các ảnh ghi khác nhau",
    "unsure_same_transaction": "không chắc là cùng giao dịch",
    "unsure_related": "không chắc thuộc vụ",
    "claimed_receipt": "có thể là bill giả",
}
_KIND_LABEL = {
    GapKind.MISSING: "còn thiếu",
    GapKind.LOW_CONFIDENCE: "đọc chưa chắc",
    GapKind.CONFLICT: "các ảnh ghi khác nhau",
    GapKind.IMPLAUSIBLE: "giờ ở tương lai",
    GapKind.UNCERTAIN: "chưa chắc",
}


def gap_label(gap: Gap) -> str:
    name = FIELD_LABEL.get(gap.field or "", "giao dịch")
    reason = gap.code.rsplit(":", 1)[-1] if gap.kind == GapKind.UNCERTAIN else None
    return f"{name} {_REASON_LABEL.get(reason or '', _KIND_LABEL.get(gap.kind, 'cần xem lại'))}"


# ---------------------------------------------------------------------------
# Đầu vào của từng công cụ
# ---------------------------------------------------------------------------


class NoInput(BaseModel):
    pass


class QuestionDraft(BaseModel):
    gap_code: str = Field(description="One code from list_gaps.")
    text: Annotated[str, StringConstraints(min_length=5, max_length=300)] = Field(
        description="The question to the victim, in Vietnamese, addressing them as 'bạn'."
    )
    reason: Annotated[str, StringConstraints(min_length=3, max_length=200)] = Field(
        description="One short sentence in Vietnamese: why this answer matters for recovering the money."
    )


class AskQuestionsInput(BaseModel):
    questions: list[QuestionDraft] = Field(min_length=1, max_length=MAX_QUESTIONS_PER_CASE)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]

    def to_converse(self) -> dict[str, Any]:
        schema = tool_input_schema(self.input_model)
        schema.setdefault("properties", {})
        return {"toolSpec": {"name": self.name, "description": self.description, "inputSchema": {"json": schema}}}


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        "list_gaps",
        "List the gaps in the case that can still be asked about, most serious first, and how many questions are left.",
        NoInput,
    ),
    ToolSpec("get_timeline", "The counted transactions in time order with the running net amount sent out.", NoInput),
    ToolSpec(
        "ask_questions",
        "Ask the victim about chosen gaps. At most the number of questions left; each gap at most once. "
        "Rejected questions come back with the reason, so you can rewrite them.",
        AskQuestionsInput,
    ),
    ToolSpec(
        "update_plan",
        "Choose the extra plan items this case needs, by id from the list in your instructions. Mandatory items are "
        "always added by the system. Returns the full plan with deadlines computed by the system.",
        PlanDraft,
    ),
    ToolSpec("finish", "Call when the case needs nothing more from you right now.", NoInput),
)
TOOLS_BY_NAME = {spec.name: spec for spec in TOOL_SPECS}


MAX_MODEL_ITEMS = 3
_PLAN_EVIDENCE = {
    "K-02": ("shared_otp_or_password", "shared_card_details", "installed_unknown_app"),
    "K-06": ("vneid_access_at_risk",),
    "K-21": ("received_unexpected_money",),
    "K-22": ("received_unexpected_money",),
    "K-61": ("shared_otp_or_password", "installed_unknown_app"),
    "K-62": ("installed_unknown_app",),
    "K-64": ("momo_access_at_risk",),
    "K-65": ("opened_suspicious_link",),
}


def plan_card_applies(card_id: str, facts: NarrativeFacts | None) -> bool:
    fields = _PLAN_EVIDENCE.get(card_id)
    if fields is None:
        return True
    if facts is None:
        return False
    if card_id == "K-65" and TriState.YES in (
        facts.installed_unknown_app, facts.shared_otp_or_password, facts.shared_card_details,
    ):
        return False
    return any(getattr(facts, name) == TriState.YES for name in fields)


class ToolInputError(ValueError):
    """Đầu vào của model sai: gửi lại cho model như kết quả lỗi để nó sửa."""


@dataclass
class Toolbox:
    """Trạng thái làm việc của một lượt agent. `state` là bản sao, chỉ ghi lại khi lượt kết thúc."""

    state: CaseState
    now: datetime
    emit: Callable[[AgentEventKind, str, str | None], None]
    new_questions: list[Question] = field(default_factory=list)
    plan_updated: bool = False
    finished: bool = False

    def gaps(self) -> list[Gap]:
        return find_gaps(self.state.transactions, self.state.evidence, now=self.now)

    def run(self, name: str, raw_input: Any) -> dict[str, Any]:
        spec = TOOLS_BY_NAME.get(name)
        if spec is None:
            raise ToolInputError(f"unknown tool {name}")
        try:
            parsed = spec.input_model.model_validate(raw_input if raw_input is not None else {})
        except ValidationError as exc:
            problems = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:8]]
            raise ToolInputError("; ".join(problems)) from exc
        return getattr(self, f"_tool_{name}")(parsed)

    # -- công cụ ------------------------------------------------------------

    def _tool_list_gaps(self, _: NoInput) -> dict[str, Any]:
        gaps = askable_gaps(self.gaps(), self.state.questions)
        self.emit(AgentEventKind.TOOL_CALL, f"Rà chỗ còn thiếu: {len(gaps)} chỗ hỏi được", "list_gaps")
        return {
            "questions_left": questions_left(self.state.questions),
            "gaps": [
                {
                    "code": g.code,
                    "kind": g.kind,
                    "field": g.field,
                    "severity": g.severity,
                    "transaction_ids": g.transaction_ids,
                    "evidence_ids": g.evidence_ids,
                }
                for g in gaps
            ],
        }

    def _tool_get_timeline(self, _: NoInput) -> dict[str, Any]:
        timeline = build_timeline(self.state.transactions, confirmed_only=False)
        self.emit(AgentEventKind.TOOL_CALL, f"Xem dòng thời gian: {len(timeline.entries)} giao dịch", "get_timeline")
        return {
            "note": "provisional: not all values are confirmed by the user yet",
            "entries": [
                {
                    "transaction_id": e.transaction_id,
                    "time": fmt_time(e.occurred_at),
                    "direction": e.direction,
                    "amount_vnd": e.amount_vnd,
                    "running_net_out_vnd": e.running_net_out_vnd,
                }
                for e in timeline.entries
            ],
            "untimed_transaction_ids": timeline.untimed_transaction_ids,
        }

    def _tool_ask_questions(self, data: AskQuestionsInput) -> dict[str, Any]:
        gaps = {g.code: g for g in self.gaps()}
        # Từng câu một: câu vừa nhận làm các chỗ thiếu cùng trường của nó không hỏi được nữa.
        accepted_codes: list[str] = []
        for draft in data.questions:
            pending = [*self.state.questions, *(_stub(gaps[c], self.now) for c in accepted_codes)]
            accepted_codes += accept_questions([draft.gap_code], gaps.values(), pending)
        allowed = allowed_numbers(self.state.transactions, now=self.now, confirmed_only=False)
        asked: list[dict[str, str]] = []
        rejected: list[dict[str, str]] = []
        for draft in data.questions:
            if draft.gap_code not in accepted_codes or any(q.gap_code == draft.gap_code for q in self.new_questions):
                rejected.append({"gap_code": draft.gap_code, "reason": "not askable, already asked, or no questions left"})
                continue
            text, reason = sanitize_text(draft.text), sanitize_text(draft.reason)
            bad = unknown_numbers(f"{text} {reason}", allowed)
            if REDACTED in text or REDACTED in reason or bad:
                rejected.append({
                    "gap_code": draft.gap_code,
                    "reason": "contains a phone number, account number, link or a number not in the case: "
                    + ", ".join(bad),
                })
                continue
            misspelled = spelling_errors(f"{text} {reason}")
            if misspelled:
                rejected.append({"gap_code": draft.gap_code,
                                 "reason": "Vietnamese spelling errors, rewrite: " + ", ".join(misspelled)})
                continue
            gap = gaps[draft.gap_code]
            question = Question(
                id=f"q-{len(self.state.questions) + 1}",
                gap_code=gap.code,
                **question_target(gap),
                text=text,
                reason=reason,
                asked_at=self.now,
            )
            self.state.questions.append(question)
            self.new_questions.append(question)
            asked.append({"gap_code": gap.code, "question_id": question.id})
            self.emit(AgentEventKind.QUESTION, f"Hỏi bạn về {gap_label(gap)}", "ask_questions")
        return {"asked": asked, "rejected": rejected, "questions_left": questions_left(self.state.questions)}

    def _tool_update_plan(self, draft: PlanDraft) -> dict[str, Any]:
        dropped = []
        order = {Urgency.NOW: 0, Urgency.TODAY: 1, Urgency.LATER: 2}
        valid = []
        for item in draft.items:
            card = knowledge.BY_ID.get(item.card)
            if card is None or not card.for_plan:
                dropped.append((item, "not an item of the list"))
            elif not plan_card_applies(card.id, self.state.narrative):
                dropped.append((item, "not supported by the facts of this case"))
            elif any(v.card == item.card for v in valid):
                dropped.append((item, "duplicate"))
            else:
                valid.append(item.model_copy(update={"urgency": item.urgency or card.urgency}))
        items = sorted(valid, key=lambda i: order[i.urgency])
        for extra in items[MAX_MODEL_ITEMS:]:  # người dùng đang hoảng: ít việc, gấp nhất trước
            dropped.append((extra, "more than 3 extra items"))
        kept = [(item, "") for item in items[:MAX_MODEL_ITEMS]]
        self.state.plan = build_plan(
            self.state.transactions,
            now=self.now,
            draft=PlanDraft(items=[item for item, _ in kept]),
            previous=self.state.plan,
        )
        self.plan_updated = True
        urgent = sum(1 for p in self.state.plan if p.priority == 1 and not p.done)
        self.emit(
            AgentEventKind.PLAN_UPDATE,
            f"Lập kế hoạch: {len(self.state.plan)} việc, {urgent} việc cần làm ngay",
            "update_plan",
        )
        return {
            "plan": [
                {"id": p.id, "code": p.code, "source": p.source, "priority": p.priority, "due": fmt_time(p.due_at)}
                for p in self.state.plan
            ],
            "dropped": [{"card": item.card, "reason": reason} for item, reason in dropped],
        }

    def _tool_finish(self, _: NoInput) -> dict[str, Any]:
        self.finished = True
        return {"ok": True}


def _stub(gap: Gap, now: datetime) -> Question:
    return Question(id="pending", gap_code=gap.code, **question_target(gap), text="-", reason="-", asked_at=now)


def urgency_of(priority: int) -> Urgency:
    return {1: Urgency.NOW, 2: Urgency.TODAY}.get(priority, Urgency.LATER)
