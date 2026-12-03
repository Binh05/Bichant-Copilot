from datetime import UTC, datetime
from typing import Any

from app.features.casework.domain.document_content import DocumentContent
from app.features.casework.domain.snapshots import DOCUMENT_LAYOUT
from app.features.casework.domain.states import DOCUMENT_DISCLAIMER, DocumentType
from app.features.casework.infrastructure.agent_documents import LibraryDocumentWriter

NOW = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)
ACCOUNT = "970412345678"
OTHER_ACCOUNT = "970499998888"


def snapshot(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "document_type": "statement",
        "bank_name": None,
        "victim": {"full_name": "Nguyễn Thị Lan", "phone": "+84912345678", "address": None},
        "layout": DOCUMENT_LAYOUT,
        "incident": {"summary": None, "started_at": None},
        "recipients": [{"account_number": ACCOUNT, "bank_code": "VCB"}],
        "transactions": [
            {
                "direction": "outgoing",
                "amount_vnd": 200_000,
                "occurred_at": "2026-11-29T07:05:00Z",
                "transaction_code": "FT0001",
                "bank_name": "Vietcombank",
                "counterparty_name": "NGUYEN VAN B",
                "counterparty_masked": None,
            },
            {
                "direction": "incoming",
                "amount_vnd": 260_000,
                "occurred_at": "2026-11-29T07:12:00Z",
                "transaction_code": None,
                "bank_name": "Vietcombank",
                "counterparty_name": None,
                "counterparty_masked": None,
            },
        ],
        "totals": {"total_outgoing_vnd": 200_000, "total_incoming_vnd": 260_000, "loss_vnd": 0},
    }
    base.update(changes)
    return base


def write(document_type: DocumentType, data: dict[str, Any]) -> DocumentContent:
    return LibraryDocumentWriter().content(document_type, data, NOW)


def section(content: DocumentContent, heading: str) -> list[str]:
    return next(list(item.lines) for item in content.sections if item.heading == heading)


def text_of(content: DocumentContent) -> str:
    return "\n".join([content.title, *(f"{item.heading}\n" + "\n".join(item.lines) for item in content.sections)])


def test_statement_follows_the_police_report_layout_with_the_confirmed_story() -> None:
    story = "Tôi được mời làm nhiệm vụ trên Telegram.\n\nHọ bảo tôi chuyển tiền để nhận hoa hồng."
    content = write(DocumentType.STATEMENT, snapshot(incident={"summary": story, "started_at": None}))
    assert content.title == "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"
    assert [item.heading for item in content.sections][:3] == [
        "Độc lập - Tự do - Hạnh phúc",
        "ĐƠN TRÌNH BÁO",
        "1. Thông tin chung",
    ]
    assert section(content, "3. Diễn biến sự việc") == [
        "Tôi xin trình bày sự việc như sau:",
        "Tôi được mời làm nhiệm vụ trên Telegram.",
        "Họ bảo tôi chuyển tiền để nhận hoa hồng.",
    ]
    assert "- Tài khoản 970412345678 tại Vietcombank, tên tài khoản NGUYEN VAN B, đã nhận 200.000đ" in section(
        content, "2. Thông tin đối tượng (nếu biết)"
    )
    assert "Tôi tên là: Nguyễn Thị Lan" in section(content, "ĐƠN TRÌNH BÁO")
    assert content.footer == DOCUMENT_DISCLAIMER


def test_statement_without_a_story_uses_the_code_written_template() -> None:
    content = write(DocumentType.STATEMENT, snapshot())
    narrative = section(content, "3. Diễn biến sự việc")
    assert narrative[1] == "Tôi bị một người liên hệ."
    assert "Theo hướng dẫn của người này, tôi đã chuyển tiền 1 lần" in narrative[2]


def test_long_story_is_split_into_bounded_paragraphs() -> None:
    story = "\n".join(f"Đoạn {index} " + "chữ " * 60 for index in range(20))
    narrative = section(write(DocumentType.STATEMENT, snapshot(incident={"summary": story, "started_at": None})), "3. Diễn biến sự việc")
    paragraphs = narrative[1:]
    assert 1 <= len(paragraphs) <= 12 and all(len(item) <= 1500 for item in paragraphs)
    assert "Đoạn 19" in " ".join(paragraphs)


def test_several_recipient_accounts_are_listed_but_not_guessed_per_transaction() -> None:
    recipients = [{"account_number": ACCOUNT, "bank_code": "VCB"}, {"account_number": OTHER_ACCOUNT, "bank_code": "XYZ"}]
    content = write(DocumentType.STATEMENT, snapshot(recipients=recipients))
    suspects = section(content, "2. Thông tin đối tượng (nếu biết)")
    assert suspects == [f"- Tài khoản {ACCOUNT} tại Vietcombank", f"- Tài khoản {OTHER_ACCOUNT} tại XYZ"]
    assert all(ACCOUNT not in line for line in section(content, "4. Các giao dịch và thiệt hại"))


def test_trace_request_follows_the_bank_form_for_known_banks() -> None:
    content = write(DocumentType.TRACE_REQUEST, snapshot(document_type="trace_request", bank_name="Vietcombank"))
    assert content.sections[1].heading == "ĐƠN ĐỀ NGHỊ TRA SOÁT"
    lines = section(content, "2. Thông tin giao dịch")
    assert "- Số tiền: 200.000đ (Hai trăm nghìn đồng)" in lines
    assert f"- Số tài khoản thụ hưởng: {ACCOUNT} tại Vietcombank" in lines
    assert "260.000" not in "\n".join(lines)


def test_unknown_bank_or_out_of_range_values_fall_back_to_the_previous_layout() -> None:
    unknown = write(DocumentType.TRACE_REQUEST, snapshot(document_type="trace_request", bank_name="Ngân hàng XYZ"))
    assert unknown.title == "ĐỀ NGHỊ TRA SOÁT GIAO DỊCH"
    huge = snapshot()
    huge["transactions"][0]["amount_vnd"] = 200_000_000_000
    assert write(DocumentType.STATEMENT, huge).title == "BẢN TƯỜNG TRÌNH SỰ VIỆC"


def test_invalid_victim_values_print_blank_lines_instead_of_failing() -> None:
    content = write(DocumentType.STATEMENT, snapshot(victim={"full_name": "Lan 123", "phone": "+84912345678", "address": None}))
    reporter = section(content, "ĐƠN TRÌNH BÁO")
    assert "Tôi tên là: ………………" in reporter
    assert "Số điện thoại: +84912345678" in reporter
    assert "Lan 123" not in text_of(content)


def test_evidence_index_keeps_the_backend_layout() -> None:
    data = {
        "document_type": "evidence_index",
        "bank_name": None,
        "victim": {"full_name": "Nguyễn Thị Lan", "phone": "+84912345678", "address": None},
        "evidence": [],
    }
    assert write(DocumentType.EVIDENCE_INDEX, data).title == "DANH MỤC CHỨNG CỨ"
