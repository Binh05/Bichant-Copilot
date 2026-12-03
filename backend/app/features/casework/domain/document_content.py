from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.features.casework.domain.states import (
    DOCUMENT_DISCLAIMER,
    Direction,
    DocumentType,
)

_VIETNAM_TIME = timezone(timedelta(hours=7))
_DIRECTION_LABELS = {Direction.OUTGOING.value: "Chuyển đi", Direction.INCOMING.value: "Nhận về"}


@dataclass(frozen=True, slots=True)
class ContentSection:
    heading: str
    lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DocumentContent:
    title: str
    sections: tuple[ContentSection, ...]
    footer: str


def format_vnd(amount_vnd: int) -> str:
    return f"{amount_vnd:,}".replace(",", ".") + " đ"


def format_local_time(value: str) -> str:
    parsed = datetime.fromisoformat(value).astimezone(_VIETNAM_TIME)
    return parsed.strftime("%d/%m/%Y %H:%M") + " (GMT+7)"


def _reporter_section(snapshot: dict[str, Any]) -> ContentSection:
    victim = snapshot["victim"]
    lines = [f"Họ và tên: {victim['full_name'] or 'Chưa xác nhận'}"]
    lines.append(f"Số điện thoại: {victim['phone'] or 'Chưa xác nhận'}")
    if victim.get("address"):
        lines.append(f"Địa chỉ: {victim['address']}")
    return ContentSection("Người đề nghị", tuple(lines))


def _transaction_section(snapshot: dict[str, Any]) -> ContentSection:
    lines = []
    for number, item in enumerate(snapshot["transactions"], start=1):
        parts = [
            f"{number}. {format_local_time(item['occurred_at'])}",
            f"{_DIRECTION_LABELS[item['direction']]} {format_vnd(item['amount_vnd'])}",
        ]
        if item["transaction_code"]:
            parts.append(f"Mã giao dịch: {item['transaction_code']}")
        if item["bank_name"]:
            parts.append(f"Ngân hàng: {item['bank_name']}")
        if item["counterparty_name"]:
            parts.append(f"Đối ứng: {item['counterparty_name']}")
        if item["counterparty_masked"]:
            parts.append(f"Tài khoản đối ứng: {item['counterparty_masked']}")
        lines.append(" - ".join(parts))
    return ContentSection("Giao dịch đã xác nhận", tuple(lines))


def _recipient_section(snapshot: dict[str, Any]) -> ContentSection:
    lines = tuple(
        f"{recipient['bank_code']} {recipient['account_number']}" for recipient in snapshot["recipients"]
    )
    return ContentSection("Tài khoản nhận được nêu trong hồ sơ", lines or ("Chưa xác nhận",))


def _totals_section(snapshot: dict[str, Any]) -> ContentSection:
    totals = snapshot["totals"]
    return ContentSection(
        "Tổng hợp",
        (
            f"Tổng tiền đã chuyển đi: {format_vnd(totals['total_outgoing_vnd'])}",
            f"Tổng tiền đã nhận về: {format_vnd(totals['total_incoming_vnd'])}",
            f"Thiệt hại ước tính: {format_vnd(totals['loss_vnd'])}",
        ),
    )


def _incident_section(snapshot: dict[str, Any]) -> ContentSection:
    incident = snapshot["incident"]
    lines = [incident["summary"] or "Chưa có mô tả được xác nhận."]
    if incident["started_at"]:
        lines.append(f"Thời điểm bắt đầu: {format_local_time(incident['started_at'])}")
    return ContentSection("Diễn biến sự việc", tuple(lines))


def _trace_request(snapshot: dict[str, Any]) -> DocumentContent:
    request = (
        "Tôi đề nghị Quý đơn vị tiếp nhận tra soát các giao dịch dưới đây. Tôi đã chuyển tiền theo một "
        "yêu cầu mà tôi nghi ngờ là lừa đảo và mong được hướng dẫn các bước xử lý tiếp theo."
    )
    return DocumentContent(
        title="ĐỀ NGHỊ TRA SOÁT GIAO DỊCH",
        sections=(
            ContentSection("Kính gửi", (snapshot["bank_name"] or "Ngân hàng hoặc ví điện tử",)),
            _reporter_section(snapshot),
            ContentSection("Nội dung đề nghị", (request,)),
            _incident_section(snapshot),
            _transaction_section(snapshot),
            _recipient_section(snapshot),
            _totals_section(snapshot),
        ),
        footer=DOCUMENT_DISCLAIMER,
    )


def _statement(snapshot: dict[str, Any]) -> DocumentContent:
    return DocumentContent(
        title="BẢN TƯỜNG TRÌNH SỰ VIỆC",
        sections=(
            _reporter_section(snapshot),
            _incident_section(snapshot),
            _transaction_section(snapshot),
            _recipient_section(snapshot),
            _totals_section(snapshot),
        ),
        footer=DOCUMENT_DISCLAIMER,
    )


def _evidence_index(snapshot: dict[str, Any]) -> DocumentContent:
    lines = []
    for number, item in enumerate(snapshot["evidence"], start=1):
        kind = "Ảnh" if item["evidence_type"] == "image" else "Văn bản"
        name = item["original_filename"] or "không có tên"
        lines.append(
            f"{number}. {kind} - {name} - {item['mime_type']} - {item['size_bytes']} byte - "
            f"SHA-256: {item['sha256']} - {format_local_time(item['created_at'])}"
        )
    return DocumentContent(
        title="DANH MỤC CHỨNG CỨ",
        sections=(_reporter_section(snapshot), ContentSection("Chứng cứ đã lưu", tuple(lines))),
        footer=DOCUMENT_DISCLAIMER,
    )


_BUILDERS = {
    DocumentType.TRACE_REQUEST: _trace_request,
    DocumentType.STATEMENT: _statement,
    DocumentType.EVIDENCE_INDEX: _evidence_index,
}


def build_content(document_type: DocumentType, snapshot: dict[str, Any]) -> DocumentContent:
    return _BUILDERS[document_type](snapshot)
