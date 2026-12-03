from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.application.extraction_mapping import (
    ExtractionDrafts,
    from_text,
    from_vision,
)
from app.features.casework.application.runtime import Runtime
from app.features.casework.domain.reader_notes import ReaderNote
from app.features.casework.domain.records import Evidence
from app.features.casework.domain.states import EvidenceType, ProcessingStatus
from app.platform.llm.schemas import VisionCaseReading, VisionImage


class ReadingFailed(Exception):
    def __init__(self, evidence_ids: tuple[UUID, ...], error: AppException) -> None:
        super().__init__(error.code.value)
        self.evidence_ids = evidence_ids
        self.error = error


@dataclass(frozen=True, slots=True)
class BatchReading:
    drafts: Mapping[UUID, ExtractionDrafts]
    unreadable: frozenset[UUID] = frozenset()
    notes: Mapping[UUID, tuple[ReaderNote, ...]] = field(default_factory=dict)
    incomplete: frozenset[UUID] = frozenset()


def context_images(evidence: Sequence[Evidence], exclude: Collection[UUID] = ()) -> tuple[Evidence, ...]:
    return tuple(
        item
        for item in evidence
        if item.evidence_type is EvidenceType.IMAGE
        and item.processing_status is ProcessingStatus.PROCESSED
        and item.storage_key is not None
        and item.id not in exclude
    )


async def _vision_image(runtime: Runtime, evidence: Evidence) -> VisionImage:
    if evidence.storage_key is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    data = await runtime.storage.read(evidence.storage_key)
    return VisionImage(evidence_id=str(evidence.id), data=data, mime_type=evidence.mime_type)


def _from_case_reading(reading: VisionCaseReading, batch: Sequence[Evidence]) -> BatchReading:
    ids = {str(item.id): item.id for item in batch}
    notes: dict[UUID, list[ReaderNote]] = {}
    for note in reading.notes:
        if note.evidence_id in ids:
            notes.setdefault(ids[note.evidence_id], []).append(ReaderNote(note.kind, note.amount_vnd))
    return BatchReading(
        drafts={ids[key]: from_vision(extraction) for key, extraction in reading.items.items() if key in ids},
        unreadable=frozenset(ids[key] for key in reading.unreadable if key in ids),
        incomplete=frozenset(ids[key] for key in reading.incomplete if key in ids),
        notes={evidence_id: tuple(found) for evidence_id, found in notes.items()},
    )


async def read_batch(
    runtime: Runtime,
    case_id: UUID,
    targets: Sequence[Evidence],
    context: Sequence[Evidence],
) -> BatchReading:
    drafts = {
        item.id: from_text(item.content_text or "") for item in targets if item.evidence_type is EvidenceType.TEXT
    }
    image_targets = tuple(item for item in targets if item.evidence_type is EvidenceType.IMAGE)
    if not image_targets:
        return BatchReading(drafts=drafts)
    target_ids = {item.id for item in image_targets}
    batch = sorted(
        [*image_targets, *(item for item in context if item.id not in target_ids)],
        key=lambda item: (item.created_at, str(item.id)),
    )
    try:
        images = [await _vision_image(runtime, item) for item in batch]
        reading = await runtime.vision.read_case(
            str(case_id),
            images,
            frozenset(str(item.id) for item in image_targets),
        )
    except AppException as exc:
        raise ReadingFailed(tuple(item.id for item in image_targets), exc) from exc
    result = _from_case_reading(reading, batch)
    return BatchReading(
        drafts={**drafts, **result.drafts},
        unreadable=result.unreadable,
        notes=result.notes,
        incomplete=result.incomplete,
    )
