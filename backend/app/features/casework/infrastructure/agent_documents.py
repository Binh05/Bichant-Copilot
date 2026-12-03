import re
import textwrap
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any, Final

from giovang_agent.schemas import (
    BANK_NAMES,
    Bank,
    CaseDocuments,
    CaseState,
    PersonName,
    StatementDoc,
    Victim,
)
from giovang_agent.schemas import Transaction as AgentTransaction
from giovang_agent.tools import build_documents, dispute_text, report_text
from pydantic import TypeAdapter, ValidationError

from app.features.casework.domain.document_content import (
    ContentSection,
    DocumentContent,
    build_content,
)
from app.features.casework.domain.states import (
    DOCUMENT_DISCLAIMER,
    Direction,
    DocumentType,
)
from app.features.casework.infrastructure.agent_plan import agent_bank

DOCUMENT_CASE_ID: Final = "document"
MAX_PARAGRAPHS: Final = 12
MAX_PARAGRAPH_CHARS: Final = 1500
TRANSACTION_REF: Final = re.compile(r"[A-Za-z0-9._-]{4,40}")
ACCOUNT_NUMBER: Final = re.compile(r"\d{6,19}")
VICTIM_FIELDS: Final = ("full_name", "phone", "address", "date_of_birth", "id_number", "id_issued_on", "id_issued_by")
REPORT_HEADINGS: Final = frozenset(
    {
        "1. Thông tin chung",
        "2. Thông tin đối tượng (nếu biết)",
        "3. Diễn biến sự việc",
        "4. Các giao dịch và thiệt hại",
        "5. Tài liệu kèm theo",
        "6. Đề nghị",
    }
)
DISPUTE_HEADINGS: Final = frozenset({"2. Thông tin giao dịch", "3. Nội dung đề nghị"})
DISPUTE_KIND_PREFIX: Final = "1. Loại đề nghị"
SUSPECT_HEADING: Final = "2. Thông tin đối tượng (nếu biết)"
UNKNOWN_SUSPECT: Final = "- Chưa rõ."
UNKNOWN_BANK: Final = "ngân hàng chưa rõ"
PERSON_NAME: Final = TypeAdapter(PersonName)

Recipient = tuple[str, Bank | None]


def _confirmed(value: object) -> dict[str, object]:
    return {"value": value, "confidence": "high", "confirmed": True}


def _matching(value: object, pattern: re.Pattern[str]) -> str | None:
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def _person(value: object) -> str | None:
    try:
        return PERSON_NAME.validate_python(value)
    except ValidationError:
        return None


def _victim(values: Mapping[str, Any]) -> Victim:
    accepted: dict[str, Any] = {}
    for name in VICTIM_FIELDS:
        value = values.get(name)
        if value is None:
            continue
        try:
            Victim.model_validate({name: value})
        except ValidationError:
            continue
        accepted[name] = value
    return Victim.model_validate(accepted)


def _single_recipient(recipients: Sequence[Mapping[str, Any]]) -> Recipient | None:
    if len(recipients) != 1:
        return None
    number = _matching(recipients[0].get("account_number"), ACCOUNT_NUMBER)
    return (number, agent_bank(recipients[0].get("bank_code"))) if number else None


def _transaction(index: int, item: Mapping[str, Any], recipient: Recipient | None) -> AgentTransaction:
    outgoing = item["direction"] == Direction.OUTGOING.value
    data: dict[str, Any] = {
        "id": f"tx-{index}",
        "direction": _confirmed("out" if outgoing else "in"),
        "amount_vnd": _confirmed(item["amount_vnd"]),
        "occurred_at": _confirmed(datetime.fromisoformat(item["occurred_at"])),
        "own_bank": _confirmed(agent_bank(item["bank_name"])),
        "role": _confirmed("scam_transfer" if outgoing else "bait_received"),
        "transaction_ref": _confirmed(_matching(item["transaction_code"], TRANSACTION_REF)),
        "counterparty_name": _confirmed(_person(item["counterparty_name"])),
    }
    if outgoing and recipient is not None:
        data["counterparty_account"] = _confirmed(recipient[0])
        data["counterparty_bank"] = _confirmed(recipient[1])
    return AgentTransaction.model_validate(data)


def _paragraphs(summary: str) -> list[str]:
    lines = [line.strip() for line in summary.splitlines() if line.strip()]
    chunks = [chunk for line in lines for chunk in textwrap.wrap(line, MAX_PARAGRAPH_CHARS)]
    if len(chunks) > MAX_PARAGRAPHS:
        chunks = textwrap.wrap(" ".join(lines), MAX_PARAGRAPH_CHARS)
    return chunks


def _statement(snapshot: Mapping[str, Any]) -> StatementDoc | None:
    summary = snapshot["incident"]["summary"]
    paragraphs = _paragraphs(summary) if summary else []
    return StatementDoc(paragraphs=paragraphs, source="template") if paragraphs else None


def _documents(snapshot: Mapping[str, Any], recipient: Recipient | None, now: datetime) -> CaseDocuments:
    state = CaseState(
        case_id=DOCUMENT_CASE_ID,
        created_at=now,
        consent_at=now,
        victim=_victim(snapshot["victim"]),
        transactions=[
            _transaction(index, item, recipient) for index, item in enumerate(snapshot["transactions"], start=1)
        ],
    )
    return build_documents(state, now=now, statement=_statement(snapshot))


def _trimmed(lines: Sequence[str]) -> tuple[str, ...]:
    kept = list(lines)
    while kept and not kept[0]:
        kept.pop(0)
    while kept and not kept[-1]:
        kept.pop()
    return tuple(kept)


def _content(text: str, starts_section: Callable[[str], bool]) -> DocumentContent:
    title, first_heading, *rest = text.splitlines()
    sections: list[ContentSection] = []
    heading, body = first_heading, []
    for line in rest:
        if starts_section(line):
            sections.append(ContentSection(heading, _trimmed(body)))
            heading, body = line, []
        else:
            body.append(line)
    sections.append(ContentSection(heading, _trimmed(body)))
    return DocumentContent(title=title, sections=tuple(sections), footer=DOCUMENT_DISCLAIMER)


def _bank_label(code: object) -> str:
    text = code.strip() if isinstance(code, str) else ""
    bank = agent_bank(text)
    return BANK_NAMES.get(bank, text) if bank is not None else UNKNOWN_BANK


def _listed_recipients(content: DocumentContent, recipients: Sequence[Mapping[str, Any]]) -> DocumentContent:
    listed = tuple(
        f"- Tài khoản {item['account_number']} tại {_bank_label(item.get('bank_code'))}" for item in recipients
    )
    return DocumentContent(
        title=content.title,
        sections=tuple(
            ContentSection(section.heading, (*(line for line in section.lines if line != UNKNOWN_SUSPECT), *listed))
            if section.heading == SUSPECT_HEADING
            else section
            for section in content.sections
        ),
        footer=content.footer,
    )


def _report_content(snapshot: Mapping[str, Any], now: datetime) -> DocumentContent:
    recipients = snapshot["recipients"]
    recipient = _single_recipient(recipients)
    report = _documents(snapshot, recipient, now).police_report
    content = _content(report_text(report), lambda line: line == report.title or line in REPORT_HEADINGS)
    return content if recipient is not None or not recipients else _listed_recipients(content, recipients)


def _dispute_content(snapshot: Mapping[str, Any], now: datetime) -> DocumentContent | None:
    bank = agent_bank(snapshot["bank_name"])
    if bank is None or bank is Bank.OTHER:
        return None
    documents = _documents(snapshot, _single_recipient(snapshot["recipients"]), now)
    form = next((item for item in documents.dispute_forms if item.bank is bank), None)
    if form is None:
        return None
    return _content(
        dispute_text(form),
        lambda line: line == form.title or line in DISPUTE_HEADINGS or line.startswith(DISPUTE_KIND_PREFIX),
    )


def _library_content(
    document_type: DocumentType,
    snapshot: Mapping[str, Any],
    now: datetime,
) -> DocumentContent | None:
    try:
        if document_type is DocumentType.STATEMENT:
            return _report_content(snapshot, now)
        if document_type is DocumentType.TRACE_REQUEST:
            return _dispute_content(snapshot, now)
    except ValidationError:
        return None
    return None


class LibraryDocumentWriter:
    def content(
        self,
        document_type: DocumentType,
        snapshot: Mapping[str, Any],
        now: datetime,
    ) -> DocumentContent:
        return _library_content(document_type, snapshot, now) or build_content(document_type, dict(snapshot))
