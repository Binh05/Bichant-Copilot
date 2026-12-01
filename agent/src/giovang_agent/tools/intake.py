"""Nhận đầu ra của bộ đọc ảnh và chuyển thành dữ liệu của vụ.

Model có thể trả JSON sai ở vài chỗ. Một giá trị sai định dạng chỉ làm rỗng đúng trường đó
(mức chắc chắn thấp, `find_gaps` sẽ hỏi lại), không làm hỏng cả giao dịch hay cả ảnh.
Mọi khóa lạ (ví dụ `confirmed`, `related`) bị bỏ qua: ảnh không tự xác nhận được.
"""

from collections.abc import Callable
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from ..schemas import (
    MAX_READER_ITEMS,
    READER_TX_FIELDS,
    Contact,
    DocType,
    ReaderContact,
    ReaderField,
    ReaderOutput,
    ReaderTransaction,
    Transaction,
)


class ParsedReaderOutput(BaseModel):
    output: ReaderOutput
    warnings: list[str]  # vị trí các giá trị bị bỏ, ví dụ "transactions[0].amount_vnd"


def _field_type(name: str) -> type[ReaderField]:
    return ReaderTransaction.model_fields[name].annotation


def _parse_transaction(raw: object, index: int, warnings: list[str]) -> ReaderTransaction | None:
    if not isinstance(raw, dict):
        warnings.append(f"transactions[{index}]")
        return None
    fields = {}
    for name in READER_TX_FIELDS:
        if name not in raw:
            continue
        value = raw[name]
        if not isinstance(value, dict):
            value = {"value": value}  # model quên bọc: nhận giá trị nhưng coi là chắc chắn thấp
        try:
            fields[name] = _field_type(name).model_validate(value)
        except ValidationError:
            warnings.append(f"transactions[{index}].{name}")
    return ReaderTransaction(**fields)


def parse_reader_output(raw: object) -> ParsedReaderOutput:
    """Kiểm tra từng trường của JSON do model trả về."""
    warnings: list[str] = []
    if not isinstance(raw, dict):
        return ParsedReaderOutput(output=ReaderOutput(), warnings=["root"])

    try:
        doc_type = DocType(raw.get("doc_type", DocType.OTHER))
    except ValueError:
        warnings.append("doc_type")
        doc_type = DocType.OTHER
    readable = raw.get("readable") is True

    raw_txs = raw.get("transactions") or []
    raw_contacts = raw.get("contacts") or []
    if not isinstance(raw_txs, list):
        warnings.append("transactions")
        raw_txs = []
    if not isinstance(raw_contacts, list):
        warnings.append("contacts")
        raw_contacts = []
    if len(raw_txs) > MAX_READER_ITEMS:
        warnings.append("transactions:truncated")
    if len(raw_contacts) > MAX_READER_ITEMS:
        warnings.append("contacts:truncated")

    transactions = [
        tx
        for i, item in enumerate(raw_txs[:MAX_READER_ITEMS])
        if (tx := _parse_transaction(item, i, warnings)) is not None
    ]
    contacts = []
    for i, item in enumerate(raw_contacts[:MAX_READER_ITEMS]):
        try:
            contacts.append(ReaderContact.model_validate(item))
        except ValidationError:
            warnings.append(f"contacts[{i}]")

    output = ReaderOutput(doc_type=doc_type, readable=readable, transactions=transactions, contacts=contacts)
    return ParsedReaderOutput(output=output, warnings=warnings)


def _new_transaction_id() -> str:
    return f"tx-{uuid4().hex[:12]}"


def to_case_records(
    output: ReaderOutput,
    *,
    evidence_id: str,
    new_id: Callable[[], str] = _new_transaction_id,
) -> tuple[list[Transaction], list[Contact]]:
    """Gắn ảnh nguồn, đặt mọi trường ở trạng thái chưa xác nhận. Ảnh không đọc được cho kết quả rỗng."""
    if not output.readable:
        return [], []

    transactions = []
    for reader_tx in output.transactions:
        data: dict = {"id": new_id(), "source_image_ids": [evidence_id]}
        has_value = False
        for name in READER_TX_FIELDS:
            field = getattr(reader_tx, name)
            has_value = has_value or field.value is not None
            data[name] = {
                "value": field.value,
                "confidence": field.confidence,
                "source_image_id": evidence_id,
            }
        if has_value:
            transactions.append(Transaction.model_validate(data))

    contacts = [
        Contact.model_validate(
            {
                "kind": c.kind,
                "value": {"value": c.value.value, "confidence": c.value.confidence, "source_image_id": evidence_id},
            }
        )
        for c in output.contacts
        if c.value.value is not None
    ]
    return transactions, contacts
