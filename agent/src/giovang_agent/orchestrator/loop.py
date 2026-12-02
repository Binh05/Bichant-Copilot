"""Vòng lặp agent tự viết: model chọn công cụ, code chạy công cụ, tối đa `MAX_STEPS` lượt.

Model chỉ thấy góc nhìn an toàn (`safe_view`) và kết quả công cụ. Chữ model viết ngoài lời gọi
công cụ không tới người dùng. Câu hỏi và kế hoạch đi qua lớp lọc của từng công cụ.
"""

import json
from dataclasses import dataclass

from ..llm import Budget, LLMClient, content
from ..llm.budget import default_budget
from ..llm.structured import _error_result, build_request, metered_converse, resolve_model
from ..tools.plan import CORE_TASKS
from .tools import TOOL_SPECS, Toolbox, ToolInputError

MAX_STEPS = 8
MAX_TOKENS_PER_STEP = 2500

_CORE_LIST = "\n".join(
    f"   - {t.code}: {t.title.format(bank='<bank>')}. {t.detail}" for t in CORE_TASKS
)

AGENT_SYSTEM = """You are the case agent of "Giờ Vàng", an app that helps a Vietnamese scam victim in the first hours
after they transferred money to a scammer. Banks can sometimes freeze the money if the victim reports quickly,
so speed and complete transaction details matter more than anything else.

What you see: a JSON view of the case with only numbers, times, enums and ids. Text read from the victim's images
(scammer names, memos, links) is deliberately hidden from you. Never ask for it and never guess it.
Amounts and times are provisional until `confirmed_by_user` is true. A transaction with the doubt
`row:claimed_receipt` was only seen on a receipt the other person posted in a chat: it is excluded and may be a fake
receipt. Do not ask about it; if the case has one, add a plan item telling the victim to check their real balance
in their banking app instead of trusting screenshots, and to send nothing more.

Your job in this turn, using the tools:
1. Questions. Call list_gaps. Choose only the gaps whose answer changes what the bank or police can do: for money
   sent to the scammer, the amount, the time, the transaction reference and the receiving account matter most; a
   gap with severity 3 comes before severity 2. A detail of money the victim received matters much less than a
   detail of money they sent. The case allows only 3 questions in total, so ask at most 2 in one turn and keep the
   rest for later; asking nothing is fine when nothing important is missing. Each question: one short Vietnamese sentence or two, friendly, addressing the victim as "bạn" and
   yourself as "mình". Name the transaction by its amount and time so the victim knows which one, and say they can
   upload a clearer picture or type the value. Each reason: one sentence on why it helps get the money back.
2. Plan. The system always adds these mandatory items:
""" + _CORE_LIST + """
   Call update_plan with only the extra items this case needs, based on `facts` and `narrative` (for example shared
   OTP or password, unknown app installed, still in contact with the scammer, several banks). An extra item must
   never repeat or contradict a mandatory item: the victim keeps every message and does not block the scammer yet,
   and calling the bank is already covered (add bank details there only through a separate item if truly needed).
   Do not turn a question you asked into a plan item. No generic advice: each item changes what the victim does in
   the next 24 hours. Up to 4 items; an empty list is fine. Each call replaces your previous extra items, so send
   the full list again, dropping items that no longer apply. Urgency "now" for the golden window, "today" for the
   next 24 hours, "later" otherwise. Titles are short Vietnamese imperatives; details at most two sentences.
3. Call finish.

Hard rules:
- Never write phone numbers, hotline numbers, account numbers, links, or clock times and deadlines. The system adds
  official deadlines and tells the victim to use the hotline printed on their card or banking app.
- Only use amounts that appear in the case view. Never promise the money will come back.
- Never tell the victim to pay any fee, contact a "recovery service", or reply to the scammer.
- Write everything for the victim in Vietnamese with full diacritics.
"""

TRIGGER_TEXT = {
    "evidence_uploaded": "New evidence was just read. Review the gaps, ask what matters, then propose the plan.",
    "narrative_submitted": "The victim just told their story (see `narrative`). Update the plan accordingly.",
    "question_answered": "The victim answered or skipped a question. Ask a follow-up only if something important is "
    "still missing, then update the plan if the facts changed.",
}


@dataclass
class AgentRun:
    steps: int
    calls: int
    cost_usd: float
    stopped: str  # "finish", "no_tool_call", "max_steps", "max_tokens"


def run_agent(
    client: LLMClient,
    toolbox: Toolbox,
    *,
    trigger: str,
    view: dict,
    model: str,
    case_id: str,
    budget: Budget | None = None,
    effort: str = "off",
    max_steps: int = MAX_STEPS,
    temperature: float | None = 0.3,
) -> AgentRun:
    """Chạy agent cho một sự kiện. `LLMError` được ném ra cho `advance` xử lý."""
    budget = budget or default_budget()
    spec = resolve_model(model)
    tool_config = {"tools": [s.to_converse() for s in TOOL_SPECS], "toolChoice": {"auto": {}}}
    system = content.system(AGENT_SYSTEM, content.cache_point())
    messages = [
        content.user(
            "Case view (JSON):\n"
            + json.dumps(view, ensure_ascii=False)
            + f"\n\nEvent: {trigger}. {TRIGGER_TEXT.get(trigger, '')}"
        )
    ]
    calls, cost, stopped = 0, 0.0, "max_steps"
    for step in range(1, max_steps + 1):
        request = build_request(
            spec,
            system=system,
            messages=messages,
            max_tokens=MAX_TOKENS_PER_STEP,
            temperature=temperature,
            tool_config=tool_config,
            effort=effort,
        )
        response, record = metered_converse(client, request, spec=spec, case_id=case_id, purpose="agent", budget=budget)
        calls += 1
        cost += record.cost_usd
        messages.append(response.as_message())
        uses = response.tool_uses
        if not uses:
            stopped = "max_tokens" if response.stop_reason == "max_tokens" else "no_tool_call"
            return AgentRun(steps=step, calls=calls, cost_usd=cost, stopped=stopped)
        results = []
        for use in uses:
            try:
                output = toolbox.run(use.name, use.input)
                results.append(content.tool_result(use.tool_use_id, json.dumps(output, ensure_ascii=False)))
            except ToolInputError as exc:
                results.append(_error_result(spec, use.tool_use_id, str(exc)))
        messages.append({"role": "user", "content": results})
        if toolbox.finished:
            return AgentRun(steps=step, calls=calls, cost_usd=cost, stopped="finish")
    return AgentRun(steps=max_steps, calls=calls, cost_usd=cost, stopped=stopped)
