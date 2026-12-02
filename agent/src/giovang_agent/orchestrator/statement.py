"""Bản tường trình (F-06). LLM viết phần diễn biến; code viết phần có thông tin cá nhân và con số.

Model chỉ thấy dữ kiện đã xác nhận dạng số, giờ, enum. Thông tin nạn nhân không vào prompt:
code chèn tên, giấy tờ, số điện thoại và danh sách giao dịch sau. Phần model viết đi qua lớp
lọc số điện thoại/link và lớp chặn số liệu; vi phạm thì dùng tường trình mẫu.
"""

import json
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from ..llm import Budget, LLMClient, structured_call
from ..llm.content import user
from ..policy import allowed_numbers, require_clean, unknown_numbers
from ..schemas import CaseDocuments, CaseState, StatementDoc
from ..tools import build_documents, build_timeline, compute_damage, is_fully_confirmed, sanitize_text, template_statement
from ..tools.plan import REDACTED
from .safe_view import fmt_time

STATEMENT_TOOL = "submit_statement"

STATEMENT_SYSTEM = """You write the "diễn biến sự việc" part of a Vietnamese police statement (bản tường trình) for
a scam victim, in the first person ("tôi"), formal and plain Vietnamese with full diacritics.

You get only confirmed facts: scam type and channel (enums), and the timeline of transfers with amounts and times.
Write 2 to 4 short paragraphs: how the contact started (only as far as the enums say), what the victim was led to do,
the transfers in time order, and when they realised it was a scam if known. Do not repeat the full list of
transactions: the system adds an exact table after your text.

Rules:
- Use only amounts and times from the facts, written in digits like 5.000.000 đồng and 14:48 ngày 29/11/2026.
  Never write an amount in words.
- Never invent names, phone numbers, account numbers, links, places or platforms not given in the facts.
- No heading, no greeting, no signature, no request paragraph: the system adds those. The system has already
  written the introduction ("Tôi xin trình bày sự việc..."), so start directly with the events.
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
    return {
        "scam_type": narrative.scam_type if narrative else "unknown",
        "channel": narrative.channel if narrative else "unknown",
        "shared_otp_or_password": narrative.shared_otp_or_password if narrative else "unknown",
        "installed_unknown_app": narrative.installed_unknown_app if narrative else "unknown",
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


def _header(state: CaseState) -> str:
    v = state.victim
    parts = [f"Tôi tên là {v.full_name}" if v.full_name else "Tôi"]
    if v.id_number:
        parts.append(f"số CCCD/CMND {v.id_number}")
    if v.phone:
        parts.append(f"số điện thoại {v.phone}")
    if v.address:
        parts.append(f"địa chỉ {v.address}")
    return ", ".join(parts) + ". Tôi xin trình bày sự việc bị lừa đảo chuyển tiền như sau."


def write_statement(
    client: LLMClient,
    state: CaseState,
    *,
    now: datetime,
    model: str,
    budget: Budget | None = None,
    effort: str = "off",
) -> tuple[StatementDoc, list[str]]:
    """Trả về tường trình và cảnh báo. `LLMError` được ném ra; vi phạm lớp chặn thì dùng mẫu."""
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
    bad = [n for p in paragraphs for n in unknown_numbers(p, allowed)]
    if bad or any(REDACTED in p for p in paragraphs):
        return template_statement(state), [f"statement_rejected:{','.join(bad) or 'contact'}"]
    template = template_statement(state).paragraphs
    # Mẫu gồm: mở đầu, danh sách giao dịch, tổng tiền, lời đề nghị. Giữ ba phần sau, thay phần mở đầu.
    return StatementDoc(paragraphs=[_header(state), *paragraphs, *template[1:]], source="model"), []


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
