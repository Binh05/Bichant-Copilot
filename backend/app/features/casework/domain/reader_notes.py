from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from app.features.casework.domain.document_content import format_vnd

CLAIMED_RECEIPT: Final = "claimed_receipt"


@dataclass(frozen=True, slots=True)
class ReaderNote:
    kind: str
    amount_vnd: int | None


def mentions_claimed_receipt(notes: Iterable[ReaderNote]) -> bool:
    return any(note.kind == CLAIMED_RECEIPT for note in notes)


def merge_notes(current: Iterable[ReaderNote], found: Iterable[ReaderNote]) -> tuple[ReaderNote, ...]:
    return tuple(dict.fromkeys([*current, *found]))


def note_message(note: ReaderNote) -> str:
    amount = f" {format_vnd(note.amount_vnd)}" if note.amount_vnd else ""
    return f"Ảnh biên lai{amount} trong tin nhắn có thể là bill giả, chưa tính vào thiệt hại."
