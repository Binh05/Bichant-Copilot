import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.features.casework.domain.field_schemas import format_instant
from app.features.casework.domain.records import Evidence, ExtractedField
from app.features.casework.domain.states import Direction, DocumentType, FieldStatus
from app.features.casework.domain.timeline import totals_of

DOCUMENT_LAYOUT = "giovang-v1"
OPTIONAL_VICTIM_FIELDS = ("date_of_birth", "id_number", "id_issued_on", "id_issued_by")


@dataclass(frozen=True, slots=True)
class SnapshotTransaction:
    direction: Direction
    amount_vnd: int
    occurred_at: datetime
    transaction_code: str | None
    bank_name: str | None
    counterparty_name: str | None
    counterparty_masked: str | None


@dataclass(frozen=True, slots=True)
class SnapshotInputs:
    confirmed_fields: Sequence[ExtractedField]
    transactions: Sequence[SnapshotTransaction]
    evidence: Sequence[Evidence]


@dataclass(frozen=True, slots=True)
class DocumentTarget:
    document_type: DocumentType
    bank_name: str | None


def banks_in(inputs: SnapshotInputs) -> list[str]:
    return sorted({item.bank_name for item in inputs.transactions if item.bank_name})


def _confirmed_values(inputs: SnapshotInputs, key: str) -> list[Any]:
    return [
        field.confirmed_value
        for field in inputs.confirmed_fields
        if field.field_key == key and field.status is FieldStatus.CONFIRMED
    ]


def _first(inputs: SnapshotInputs, key: str) -> Any | None:
    values = _confirmed_values(inputs, key)
    return values[0] if values else None


def _transaction_entry(item: SnapshotTransaction) -> dict[str, Any]:
    return {
        "direction": item.direction.value,
        "amount_vnd": item.amount_vnd,
        "occurred_at": format_instant(item.occurred_at),
        "transaction_code": item.transaction_code,
        "bank_name": item.bank_name,
        "counterparty_name": item.counterparty_name,
        "counterparty_masked": item.counterparty_masked,
    }


def _evidence_entry(item: Evidence) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "evidence_type": item.evidence_type.value,
        "original_filename": item.original_filename,
        "mime_type": item.mime_type,
        "size_bytes": item.size_bytes,
        "sha256": item.sha256.hex(),
        "created_at": format_instant(item.created_at),
    }


def _victim(inputs: SnapshotInputs) -> dict[str, Any]:
    victim = {
        "full_name": _first(inputs, "victim.full_name"),
        "phone": _first(inputs, "victim.phone"),
        "address": _first(inputs, "victim.address"),
    }
    for name in OPTIONAL_VICTIM_FIELDS:
        value = _first(inputs, f"victim.{name}")
        if value is not None:
            victim[name] = value
    return victim


def build_snapshot(target: DocumentTarget, inputs: SnapshotInputs) -> dict[str, Any]:
    selected = [
        item
        for item in inputs.transactions
        if target.document_type is not DocumentType.TRACE_REQUEST or item.bank_name == target.bank_name
    ]
    ordered = sorted(
        selected,
        key=lambda item: (item.occurred_at, item.direction.value, item.amount_vnd, item.transaction_code or ""),
    )
    totals = totals_of((item.direction, item.amount_vnd) for item in ordered)
    snapshot: dict[str, Any] = {
        "document_type": target.document_type.value,
        "bank_name": target.bank_name,
        "victim": _victim(inputs),
    }
    if target.document_type is DocumentType.EVIDENCE_INDEX:
        snapshot["evidence"] = [
            _evidence_entry(item) for item in sorted(inputs.evidence, key=lambda item: str(item.id))
        ]
        return snapshot
    snapshot["layout"] = DOCUMENT_LAYOUT
    snapshot["incident"] = {
        "summary": _first(inputs, "incident.summary"),
        "started_at": _first(inputs, "incident.started_at"),
    }
    snapshot["recipients"] = sorted(
        _confirmed_values(inputs, "recipient.account_number"),
        key=lambda value: json.dumps(value, sort_keys=True),
    )
    snapshot["transactions"] = [_transaction_entry(item) for item in ordered]
    snapshot["totals"] = {
        "total_outgoing_vnd": totals.total_outgoing_vnd,
        "total_incoming_vnd": totals.total_incoming_vnd,
        "loss_vnd": totals.loss_vnd,
    }
    return snapshot


def digest_snapshot(snapshot: dict[str, Any]) -> bytes:
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).digest()


def missing_inputs(target: DocumentTarget, snapshot: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    if target.document_type is DocumentType.EVIDENCE_INDEX:
        if not snapshot.get("evidence"):
            missing.append("evidence")
        return missing
    victim = snapshot["victim"]
    if not victim["full_name"]:
        missing.append("victim.full_name")
    if not victim["phone"]:
        missing.append("victim.phone")
    if not snapshot["transactions"]:
        missing.append("transactions")
    if target.document_type is DocumentType.TRACE_REQUEST and not target.bank_name:
        missing.append("transactions.bank_name")
    return missing
