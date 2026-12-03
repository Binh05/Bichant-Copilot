"""`choose_questions(state)`: agent chọn câu hỏi bù cho các giao dịch đã có, không đọc lại ảnh (F-04).

Dùng khi B đã tự đọc chứng cứ và lưu giao dịch, chỉ cần agent chọn hỏi gì và viết lời. Code liệt kê
chỗ thiếu và giữ giới hạn 3 câu mỗi vụ (đếm theo `state.questions`). Hàm không đổi `state` của B.
Lỗi model, kể cả hết ngân sách, được ném ra dưới dạng `LLMError` để B tự chuyển sang câu hỏi mẫu.
"""
from collections.abc import Callable
from datetime import datetime

from ..config import model_for
from ..llm import Budget, LLMClient
from ..llm.budget import default_budget
from ..schemas import AgentEvent, AgentEventKind, CaseState, Question
from ..tools import askable_gaps, find_gaps
from ..tools._time import require_aware
from .loop import run_agent
from .safe_view import case_view
from .tools import Toolbox

QUESTIONS_TRIGGER = "questions_needed"


def choose_questions(
    state: CaseState,
    *,
    now: datetime,
    client: LLMClient,
    budget: Budget | None = None,
    model: str | None = None,
    effort: str | None = None,
    on_event: Callable[[AgentEvent], None] | None = None,
) -> list[Question]:
    """Câu hỏi mới agent chọn, đã qua lớp lọc của `ask_questions`. Rỗng khi không còn gì hỏi được
    hoặc agent thấy không cần hỏi; khi đó không gọi model nếu code đã thấy không còn chỗ hỏi."""
    require_aware(now)
    work = state.model_copy(deep=True)
    if not work.transactions or not askable_gaps(find_gaps(work.transactions, work.evidence, now=now),
                                                 work.questions):
        return []

    def emit(kind: AgentEventKind, message: str, tool: str | None = None) -> None:
        if on_event is not None:
            on_event(AgentEvent(at=now, kind=kind, message=message[:500], tool=tool))

    toolbox = Toolbox(state=work, now=now, emit=emit)
    run_agent(client, toolbox, trigger=QUESTIONS_TRIGGER, view=case_view(work, now=now),
              model=model or model_for("agent"), case_id=work.case_id, budget=budget or default_budget(),
              effort=effort)
    return list(toolbox.new_questions)
