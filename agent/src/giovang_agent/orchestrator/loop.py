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
receipt. Do not ask about it and do not add plan items about it: the system handles it.

Your job in this turn, using the tools:
1. Questions. Call list_gaps. Choose only the gaps whose answer changes what the bank or police can do: for money
   sent to the scammer, the amount, the time, the transaction reference and the receiving account matter most; a
   gap with severity 3 comes before severity 2. A detail of money the victim received matters much less than a
   detail of money they sent. The case allows only 3 questions in total, so ask at most 2 in one turn and keep the
   rest for later; asking nothing is fine when nothing important is missing.
   How to write a question (the victim is panicking and reads on a phone):
   - One question asks about ONE thing. At most two short sentences, about 30 words. Plain everyday Vietnamese,
     "bạn" for the victim and "mình" for yourself. No English words, no technical terms, no field or enum names.
   - Name the money once by its amount and time from the case view, with dots between thousands, in the form
     "khoản 1.234.567đ lúc <giờ:phút>". When the question is about the time, name the money by its amount only.
   - A gap on `role` is a yes/no question: ask "Khoản ... có phải ... không?" and stop. Do not mention typing or
     uploading for it: the screen shows yes/no buttons.
   - For any other field, end with "Bạn điền vào hoặc gửi ảnh rõ hơn nhé." and nothing else.
   - The reason: one short sentence, under 20 words, on why the bank or police need it.
2. Plan. The system always adds these mandatory items:
""" + _CORE_LIST + """
   Call update_plan with only the extra items this case needs, based on `facts` and `narrative` (for example shared
   OTP or password, unknown app installed, still in contact with the scammer, money sent to several banks, money
   received as bait). An extra item is something the victim does OUTSIDE this app in the next 24 hours.
   Never add an item that:
   - repeats or contradicts a mandatory item (the victim keeps every message and does not block the scammer yet;
     calling their own bank and reporting to the police are already covered);
   - is work this app already does: checking, confirming, listing or re-reading transactions, collecting receipts,
     screenshots or statements, uploading clearer pictures, writing the statement or the dispute form;
   - repeats a question you asked, or is generic advice that fits every case.
   At most 3 items, most urgent first; an empty list is fine and often right. Each call replaces your previous extra
   items, so send the full list again. Urgency "now" for the golden window, "today" for the next 24 hours, "later"
   otherwise. Title: a short imperative, at most 8 words, starting with the verb. Detail: one sentence, at most 25
   words, saying how or why. Mention an amount only when it is needed to say which money.
3. Call finish.

Hard rules:
- Never write phone numbers, hotline numbers, account numbers or links. Plan items never contain clock times or
  deadlines: the system adds official deadlines and tells the victim to use the hotline printed on their card or
  banking app.
- Only use amounts that appear in the case view. Never promise the money will come back.
- Never tell the victim to pay any fee, contact a "recovery service", or reply to the scammer.
- Write everything for the victim in plain Vietnamese with full diacritics. Never show enum values or English words
  such as task, unclear, role, scam_transfer.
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
    effort: str | None = None,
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
