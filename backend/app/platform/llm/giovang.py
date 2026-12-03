import json
import logging
import re
from collections.abc import Callable, Collection, Sequence
from datetime import datetime
from typing import Any, Final

from giovang_agent.config import model_for
from giovang_agent.llm import Budget, LLMClient, LLMError, default_budget
from giovang_agent.reader import (
    MAX_TEXT_CHARS,
    MAX_TEXTS_PER_CASE,
    CaseImage,
    CaseText,
    read_case,
)
from giovang_agent.schemas import (
    VN_TZ,
    Bank,
    Confidence,
    Contact,
    ContactKind,
    Direction,
    DoubtReason,
    Transaction,
    TxRole,
)
from giovang_agent.tools import to_case_records

from app.platform.llm.errors import VisionProviderError
from app.platform.llm.runner import reader_client, run_blocking
from app.platform.llm.schemas import VisionImage, VisionText

READER_PURPOSE: Final = "reader"
CLAIMED_RECEIPT_KIND: Final = "claimed_receipt"
CONFIDENCE: Final = {Confidence.HIGH: 0.9, Confidence.MEDIUM: 0.6, Confidence.LOW: 0.3}
DIRECTIONS: Final = {Direction.OUT: "outgoing", Direction.IN: "incoming"}
SKIPPED_ROLES: Final = frozenset({TxRole.UNRELATED, TxRole.DUPLICATE})
CONTACT_FIELD_KEYS: Final = {ContactKind.PHONE: "contact.phone", ContactKind.LINK: "contact.url"}
URL_SCHEMES: Final = ("http://", "https://")
DEFAULT_URL_SCHEME: Final = "https://"
UNREADABLE_WARNING: Final = re.compile(r"image:(?P<evidence_id>[A-Za-z0-9_-]{1,40}):unreadable")
logger = logging.getLogger("app.platform.vision")

Row = dict[str, Any]


def _vietnam_now() -> datetime:
    return datetime.now(VN_TZ)


class GioVangVisionProvider:
    def __init__(
        self,
        client_factory: Callable[[], LLMClient] = reader_client,
        budget_factory: Callable[[], Budget] = default_budget,
        clock: Callable[[], datetime] = _vietnam_now,
    ) -> None:
        self._client_factory = client_factory
        self._budget_factory = budget_factory
        self._clock = clock

    async def extract_case(
        self,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText] = (),
    ) -> str:
        return await run_blocking(self._read_case, case_id, tuple(images), frozenset(new_ids), tuple(texts))

    def _read_case(
        self,
        case_id: str,
        images: tuple[VisionImage, ...],
        new_ids: frozenset[str],
        texts: tuple[VisionText, ...] = (),
    ) -> str:
        try:
            result = read_case(
                self._client_factory(),
                [CaseImage(image_id=image.evidence_id, data=image.data, mime=image.mime_type) for image in images],
                texts=[
                    CaseText(evidence_id=item.evidence_id, text=item.text[:MAX_TEXT_CHARS])
                    for item in texts[:MAX_TEXTS_PER_CASE]
                ],
                model=model_for(READER_PURPOSE),
                case_id=case_id,
                now=self._clock(),
                budget=self._budget_factory(),
            )
            transactions, contacts = to_case_records(result.reading)
        except (LLMError, ValueError) as exc:
            logger.warning("Vision reader call failed", extra={"error_type": type(exc).__name__})
            raise VisionProviderError(type(exc).__name__) from None
        batch_ids = [image.evidence_id for image in images] + [item.evidence_id for item in texts]
        reading = _case_reading(
            transactions, contacts, result.warnings, batch_ids, new_ids - set(result.missing_evidence_ids)
        )
        reading["incomplete"] = [item for item in result.missing_evidence_ids if item in new_ids]
        return json.dumps(reading, ensure_ascii=False)


def _case_reading(
    transactions: Sequence[Transaction],
    contacts: Sequence[Contact],
    warnings: Sequence[str],
    batch_ids: Sequence[str],
    new_ids: frozenset[str],
) -> dict[str, Any]:
    in_batch = frozenset(batch_ids)
    items: dict[str, dict[str, list[Row]]] = {
        evidence_id: {"fields": [], "transactions": []} for evidence_id in batch_ids if evidence_id in new_ids
    }
    notes: list[Row] = []
    for transaction in transactions:
        if _is_claimed_receipt(transaction):
            note = _claimed_receipt_note(transaction, in_batch)
            if note is not None:
                notes.append(note)
            continue
        code_source = transaction.transaction_ref.source_image_id
        owner = code_source if transaction.transaction_ref.value and code_source in items else _first_source(transaction, items)
        row = _transaction_row(transaction)
        if owner is not None and row is not None:
            items[owner]["transactions"].append(row)
    for contact in contacts:
        field = _contact_field(contact)
        source = contact.value.source_image_id
        if field is not None and source in items:
            items[source]["fields"].append(field)
    return {"items": items, "notes": notes, "unreadable": _unreadable_ids(warnings, in_batch)}


def _first_source(transaction: Transaction, candidates: Collection[str]) -> str | None:
    return next((image_id for image_id in transaction.source_image_ids if image_id in candidates), None)


def _is_claimed_receipt(transaction: Transaction) -> bool:
    return any(doubt.reason is DoubtReason.CLAIMED_RECEIPT for doubt in transaction.reader_doubts)


def _claimed_receipt_note(transaction: Transaction, in_batch: Collection[str]) -> Row | None:
    evidence_id = _first_source(transaction, in_batch)
    if evidence_id is None:
        return None
    return {"evidence_id": evidence_id, "kind": CLAIMED_RECEIPT_KIND, "amount_vnd": transaction.amount_vnd.value}


def _transaction_row(transaction: Transaction) -> Row | None:
    direction = transaction.direction.value
    amount_vnd = transaction.amount_vnd.value
    if transaction.role.value in SKIPPED_ROLES or direction is None or amount_vnd is None:
        return None
    occurred_at = transaction.occurred_at.value
    return {
        "direction": DIRECTIONS[direction],
        "amount_vnd": amount_vnd,
        "occurred_at": occurred_at.isoformat() if occurred_at is not None else None,
        "transaction_code": transaction.transaction_ref.value,
        "bank_name": _bank_code(transaction.own_bank.value),
        "counterparty_name": transaction.counterparty_name.value,
        "counterparty_account": _account(transaction.counterparty_account.value, transaction.counterparty_bank.value),
        "confidence": min(CONFIDENCE[transaction.direction.confidence], CONFIDENCE[transaction.amount_vnd.confidence]),
    }


def _bank_code(bank: Bank | None) -> str | None:
    return None if bank is None or bank is Bank.OTHER else bank.value


def _account(number: str | None, bank: Bank | None) -> Row | None:
    return {"account_number": number, "bank_code": _bank_code(bank)} if number else None


def _contact_field(contact: Contact) -> Row | None:
    field_key = CONTACT_FIELD_KEYS.get(contact.kind)
    value = contact.value.value
    if field_key is None or not value:
        return None
    if contact.kind is ContactKind.LINK and not value.lower().startswith(URL_SCHEMES):
        value = DEFAULT_URL_SCHEME + value
    return {"field_key": field_key, "value": value, "confidence": CONFIDENCE[contact.value.confidence]}


def _unreadable_ids(warnings: Sequence[str], in_batch: Collection[str]) -> list[str]:
    matches = (UNREADABLE_WARNING.fullmatch(warning) for warning in warnings)
    return [match["evidence_id"] for match in matches if match and match["evidence_id"] in in_batch]
