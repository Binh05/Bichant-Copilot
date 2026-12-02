"""Đơn trình báo (F-06). LLM viết mục "Diễn biến sự việc"; code viết mọi mục còn lại.

Model chỉ thấy dữ kiện đã xác nhận dạng số, giờ, enum. Thông tin nạn nhân không vào prompt:
code điền người trình báo, thông tin đối tượng, bảng giao dịch, đề nghị và cam đoan (xem
`tools.documents`). Phần model viết đi qua lớp lọc số điện thoại/link và lớp chặn số liệu;
vi phạm thì dùng diễn biến mẫu.
"""

import json
import re
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from ..llm import Budget, LLMClient, structured_call
from ..llm.content import user
from ..policy import allowed_numbers, require_clean, unknown_numbers
from ..schemas import CaseDocuments, CaseState, Confidence, StatementDoc
from ..tools.documents import CHANNEL_LABEL, SCAM_LABEL
from ..tools import build_documents, build_timeline, compute_damage, is_fully_confirmed, sanitize_text, template_statement
from ..tools.plan import REDACTED
from .safe_view import fmt_time

STATEMENT_TOOL = "submit_statement"
_REPEATED_INTRO = re.compile(r"^\s*Tôi xin trình bày[^:.\n]*(?:như sau)?\s*[:.]\s*", re.IGNORECASE)

STATEMENT_SYSTEM = """You write the "diễn biến sự việc" part of a Vietnamese police report (đơn trình báo) for
a scam victim, in the first person ("tôi"), formal and plain Vietnamese with full diacritics.

You get facts: the confirmed transfers with amounts and times and, when known from the victim's own story, how
they were first contacted, what kind of scam it was (in Vietnamese) and a few yes/no facts. A fact that is missing
is unknown: leave it out and never write that something is unknown, unclear or not remembered.
Write 2 to 4 short paragraphs: how the contact started and what the victim was asked to do, only as far as the facts
say; then the transfers in time order. Do not add details the facts do not contain (what the other person said,
promises, platforms, places). Do not repeat the full list of transactions: the system adds an exact table after
your text.

Rules:
- Copy amounts and times exactly from the facts: amounts in digits with dots between thousands followed by "đồng",
  times as "<giờ:phút> ngày <ngày/tháng/năm>". Never write an amount in words.
- Never invent names, phone numbers, account numbers, links, places or platforms not given in the facts.
- No heading, no greeting, no signature, no request paragraph: the system adds those. The system has already
  written the introduction ("Tôi xin trình bày sự việc..."), so start directly with the events.
- Describe what happened; do not name or accuse anyone of a crime and do not cite laws. The report only states facts.
- When a fact is unknown, leave it out instead of guessing. Never state actions the facts do not show, such as
  having already reported to the police or the bank.
- Check spelling: this is an official document, every Vietnamese word must have correct diacritics.
"""


class StatementDraft(BaseModel):
    paragraphs: list[Annotated[str, StringConstraints(min_length=20, max_length=1200)]] = Field(
        min_length=1, max_length=4
    )


def _parse_draft(raw: object) -> StatementDraft:
    draft = StatementDraft.model_validate(raw)
    require_clean(draft.paragraphs)
    return draft


def statement_facts(state: CaseState) -> dict:
    """Dữ kiện cho model: chỉ giá trị đã xác nhận, không có thông tin cá nhân hay chữ từ ảnh."""
    damage = compute_damage(state.transactions, confirmed_only=True)
    timeline = build_timeline(state.transactions, confirmed_only=True)
    narrative = state.narrative
    known = narrative is not None and narrative.confidence != Confidence.LOW
    story = {
        "scam_type": SCAM_LABEL.get(narrative.scam_type) if known else None,
        "first_contact_channel": CHANNEL_LABEL.get(narrative.channel) if known else None,
        "shared_otp_or_password": narrative.shared_otp_or_password.value if narrative else None,
        "installed_unknown_app": narrative.installed_unknown_app.value if narrative else None,
    }
    return {
        **{k: v for k, v in story.items() if v not in (None, "unknown")},
        "timeline": [
            {"time": fmt_time(e.occurred_at), "direction": e.direction, "amount_vnd": e.amount_vnd}
            for e in timeline.entries
        ],
        "untimed_count": len(timeline.untimed_transaction_ids),
        "total_out_vnd": damage.total_out_vnd,
        "total_in_vnd": damage.total_in_vnd,
        "net_loss_vnd": damage.net_loss_vnd,
        "receiving_account_count": len([k for k in damage.out_by_counterparty_vnd if k != "unknown"]),
    }


def write_statement(
    client: LLMClient,
    state: CaseState,
    *,
    now: datetime,
    model: str,
    budget: Budget | None = None,
    effort: str | None = None,
) -> tuple[StatementDoc, list[str]]:
    """Trả về mục diễn biến và cảnh báo. `LLMError` được ném ra; vi phạm lớp chặn thì dùng mẫu."""
    result = structured_call(
        client,
        model=model,
        system=STATEMENT_SYSTEM,
        messages=[user("Confirmed facts (JSON):\n" + json.dumps(statement_facts(state), ensure_ascii=False))],
        schema=StatementDraft,
        parse=_parse_draft,
        tool_name=STATEMENT_TOOL,
        tool_description="Submit the paragraphs of the statement.",
        max_tokens=2000,
        case_id=state.case_id,
        purpose="statement",
        budget=budget,
        temperature=0,
        effort=effort,
    )
    allowed = allowed_numbers(state.transactions, now=now, confirmed_only=True)
    paragraphs = [sanitize_text(p) for p in result.value.paragraphs]
    # Đơn đã in sẵn câu mở đầu ("Tôi xin trình bày sự việc như sau:"): bỏ câu model viết lặp lại.
    first = _REPEATED_INTRO.sub("", paragraphs[0], count=1).strip()
    paragraphs = [p for p in [first[:1].upper() + first[1:], *paragraphs[1:]] if p]
    if not paragraphs:
        return template_statement(state), ["statement_rejected:empty"]
    bad = [n for p in paragraphs for n in unknown_numbers(p, allowed)]
    if bad or any(REDACTED in p for p in paragraphs):
        return template_statement(state), [f"statement_rejected:{','.join(bad) or 'contact'}"]
    return StatementDoc(paragraphs=paragraphs, source="model"), []


def prepare_documents(
    state: CaseState,
    *,
    now: datetime,
    client: LLMClient | None = None,
    model: str | None = None,
    budget: Budget | None = None,
) -> tuple[CaseDocuments, list[str]]:
    """Hồ sơ cho B dựng PDF. Model chỉ viết khi mọi giao dịch đã xác nhận; lỗi model thì dùng mẫu."""
    from ..config import model_for
    from ..llm import LLMError

    statement, warnings = None, []
    if client is not None and is_fully_confirmed(state.transactions) and state.transactions:
        try:
            statement, warnings = write_statement(client, state, now=now, model=model or model_for("agent"), budget=budget)
        except LLMError as exc:
            warnings = [f"statement_model_error:{exc.code}"]
    return build_documents(state, now=now, statement=statement), warnings
