"""Nhận đầu ra của bộ đọc (một lần đọc cả vụ) và chuyển thành dữ liệu của vụ.

Model có thể trả JSON sai ở vài chỗ. Một giá trị sai định dạng chỉ làm rỗng đúng trường đó
(mức chắc chắn thấp, sẽ được hỏi lại), không làm hỏng cả giao dịch hay cả vụ.
Mọi khóa lạ (ví dụ `confirmed`) bị bỏ qua: ảnh không tự xác nhận được.
"""

from collections.abc import Callable, Iterable
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from pydantic import AwareDatetime

from ..schemas import (
    VN_TZ,
    Confidence,
    ContactKind,
    DoubtReason,
    TxRole,
    MAX_IMAGES_PER_CASE,
    MAX_READER_ITEMS,
    READER_TX_FIELDS,
    CaseReading,
    Contact,
    ReaderContact,
    ReaderDoubt,
    ReaderField,
    ReaderImage,
    ReaderTransaction,
    Transaction,
)


class ParsedReading(BaseModel):
    reading: CaseReading
    warnings: list[str]  # vị trí các giá trị bị bỏ, ví dụ "transactions[0].amount_vnd"


def _field_type(name: str) -> type[ReaderField]:
    return ReaderTransaction.model_fields[name].annotation


def _as_list(raw: dict, key: str, warnings: list[str], limit: int) -> list:
    value = raw.get(key) or []
    if not isinstance(value, list):
        warnings.append(key)
        return []
    if len(value) > limit:
        warnings.append(f"{key}:truncated")
    return value[:limit]


def _parse_items(items: list, model: type[BaseModel], key: str, warnings: list[str]) -> list:
    parsed = []
    for i, item in enumerate(items):
        try:
            parsed.append(model.model_validate(item))
        except (ValidationError, TypeError, ValueError):
            warnings.append(f"{key}[{i}]")
    return parsed


def _parse_transaction(raw: object, index: int, known_images: set[str], warnings: list[str]) -> ReaderTransaction | None:
    where = f"transactions[{index}]"
    if not isinstance(raw, dict):
        warnings.append(where)
        return None
    fields: dict = {}
    for name in READER_TX_FIELDS:
        if name not in raw:
            continue
        value = raw[name] if isinstance(raw[name], dict) else {"value": raw[name]}  # model quên bọc
        try:
            fields[name] = _field_type(name).model_validate(value)
        except ValidationError:
            warnings.append(f"{where}.{name}")
    raw_ids = raw.get("appears_in") or []
    if not isinstance(raw_ids, list):
        raw_ids = [raw_ids]
    appears_in = list(dict.fromkeys(i for i in raw_ids if isinstance(i, str) and i in known_images))[:10]
    if len(appears_in) != len(raw_ids):
        warnings.append(f"{where}.appears_in")
    raw_doubts = raw.get("doubts") or []
    if not isinstance(raw_doubts, list):
        warnings.append(f"{where}.doubts")
        raw_doubts = []
    doubts = _parse_items(raw_doubts[:8], ReaderDoubt, f"{where}.doubts", warnings)
    doubts = [d for d in doubts if d.reason is not DoubtReason.CLAIMED_RECEIPT]  # lý do này chỉ code đặt
    claim = raw.get("shown_only_as_claim") is True
    when = fields.get("occurred_at")
    if when is not None and when.value is not None and when.confidence is not Confidence.HIGH:
        local = when.value.astimezone(VN_TZ)
        if (local.hour, local.minute, local.second) == (0, 0, 0):
            # Có ngày mà không có giờ: model hay điền 00:00. Giờ sai còn tệ hơn để trống.
            fields["occurred_at"] = ReaderField[AwareDatetime]()
            if not any(d.field == "occurred_at" for d in doubts):
                doubts.append(ReaderDoubt(field="occurred_at", reason=DoubtReason.OTHER))
            warnings.append(f"{where}.occurred_at:midnight")
    return ReaderTransaction(appears_in=appears_in, doubts=doubts[:8], shown_only_as_claim=claim, **fields)


def parse_case_reading(raw: object, *, image_ids: Iterable[str]) -> ParsedReading:
    """Kiểm từng phần JSON do model trả về. `image_ids` là các ảnh thật đã gửi cho model."""
    known = set(image_ids)
    warnings: list[str] = []
    if not isinstance(raw, dict):
        return ParsedReading(reading=CaseReading(), warnings=["root"])

    images = [
        img
        for img in _parse_items(_as_list(raw, "images", warnings, MAX_IMAGES_PER_CASE), ReaderImage, "images", warnings)
        if img.image_id in known
    ]
    transactions = [
        tx
        for i, item in enumerate(_as_list(raw, "transactions", warnings, MAX_READER_ITEMS))
        if (tx := _parse_transaction(item, i, known, warnings)) is not None
    ]
    contacts = _parse_items(_as_list(raw, "contacts", warnings, MAX_READER_ITEMS), ReaderContact, "contacts", warnings)
    for i, contact in enumerate(contacts):
        if contact.image_id is not None and contact.image_id not in known:
            warnings.append(f"contacts[{i}].image_id")
            contact.image_id = None
    # Tài khoản nhận tiền đã nằm trong giao dịch: liệt kê lại thành liên hệ chỉ làm tố giác bị lặp.
    counterparties = {tx.counterparty_account.value for tx in transactions if tx.counterparty_account.value}
    contacts = [
        c for c in contacts if not (c.kind is ContactKind.ACCOUNT and c.value.value in counterparties)
    ]
    reading = CaseReading(images=images, transactions=transactions, contacts=contacts)
    return ParsedReading(reading=reading, warnings=warnings)


def _new_transaction_id() -> str:
    return f"tx-{uuid4().hex[:12]}"


def to_case_records(
    reading: CaseReading,
    *,
    new_id: Callable[[], str] = _new_transaction_id,
) -> tuple[list[Transaction], list[Contact]]:
    """Mọi trường ở trạng thái chưa xác nhận.

    Dòng không có số tiền bị bỏ (ảnh rác không được chiếm câu hỏi), trừ khi bộ đọc thấy rõ một giao dịch
    (có chiều tiền) và tự báo không đọc được số tiền, ví dụ biên lai bị cắt: dòng đó được giữ để hỏi lại.
    """
    transactions = []
    for reader_tx in reading.transactions:
        unreadable_amount = reader_tx.direction.value is not None and any(
            d.field == "amount_vnd" for d in reader_tx.doubts
        )
        if reader_tx.amount_vnd.value is None and not unreadable_amount:
            continue
        source = reader_tx.appears_in[0] if reader_tx.appears_in else None
        doubts = [d.model_dump() for d in reader_tx.doubts]
        data: dict = {"id": new_id(), "source_image_ids": list(reader_tx.appears_in)}
        for name in READER_TX_FIELDS:
            field = getattr(reader_tx, name)
            data[name] = {"value": field.value, "confidence": field.confidence, "source_image_id": source}
        if reader_tx.shown_only_as_claim:
            # Biên lai người kia gửi trong chat chưa chứng minh tiền đã chạy: mặc định không tính.
            # Người dùng vẫn bật lại được ô "Tính vào thiệt hại" nếu đó là giao dịch thật.
            data["role"] = {"value": TxRole.UNRELATED, "confidence": Confidence.LOW, "source_image_id": source}
            doubts = [{"field": None, "reason": DoubtReason.CLAIMED_RECEIPT}, *doubts][:8]
        data["reader_doubts"] = doubts
        transactions.append(Transaction.model_validate(data))

    contacts = [
        Contact.model_validate(
            {
                "kind": c.kind,
                "value": {"value": c.value.value, "confidence": c.value.confidence, "source_image_id": c.image_id},
            }
        )
        for c in reading.contacts
        if c.value.value is not None
    ]
    return transactions, contacts
