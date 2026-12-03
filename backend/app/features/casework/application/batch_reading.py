import logging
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
from app.platform.llm.schemas import (
    MAX_CASE_TEXTS,
    VisionCaseReading,
    VisionImage,
    VisionText,
)

logger = logging.getLogger("app.casework")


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
        if item.processing_status is ProcessingStatus.PROCESSED
        and item.id not in exclude
        and (
            (item.evidence_type is EvidenceType.IMAGE and item.storage_key is not None)
            or (item.evidence_type is EvidenceType.TEXT and item.content_text)
        )
    )


async def _vision_image(runtime: Runtime, evidence: Evidence) -> VisionImage:
    if evidence.storage_key is None:
        raise AppException(ErrorCode.RESOURCE_NOT_FOUND)
    data = await runtime.storage.read(evidence.storage_key)
    return VisionImage(evidence_id=str(evidence.id), data=data, mime_type=evidence.mime_type)


def _ordered(items: Sequence[Evidence]) -> list[Evidence]:
    return sorted(items, key=lambda item: (item.created_at, str(item.id)))


def _text_batch(targets: Sequence[Evidence], context: Sequence[Evidence]) -> list[Evidence]:
    target_ids = {item.id for item in targets}
    chosen = [*_ordered(targets), *_ordered([item for item in context if item.id not in target_ids])]
    return chosen[:MAX_CASE_TEXTS]


def _from_case_reading(reading: VisionCaseReading, batch: Sequence[Evidence]) -> BatchReading:
    ids = {str(item.id): item.id for item in batch}
    texts = {item.id for item in batch if item.evidence_type is EvidenceType.TEXT}
    notes: dict[UUID, list[ReaderNote]] = {}
    for note in reading.notes:
        if note.evidence_id in ids:
            notes.setdefault(ids[note.evidence_id], []).append(ReaderNote(note.kind, note.amount_vnd))
    return BatchReading(
        drafts={ids[key]: from_vision(extraction) for key, extraction in reading.items.items() if key in ids},
        unreadable=frozenset(ids[key] for key in reading.unreadable if key in ids) - texts,
        incomplete=frozenset(ids[key] for key in reading.incomplete if key in ids) - texts,
        notes={evidence_id: tuple(found) for evidence_id, found in notes.items()},
    )


def _merged(rules: ExtractionDrafts, model: ExtractionDrafts | None) -> ExtractionDrafts:
    if model is None:
        return rules
    return ExtractionDrafts(fields=[*rules.fields, *model.fields], transactions=list(model.transactions))


async def read_batch(
    runtime: Runtime,
    case_id: UUID,
    targets: Sequence[Evidence],
    context: Sequence[Evidence],
) -> BatchReading:
    text_targets = [item for item in targets if item.evidence_type is EvidenceType.TEXT]
    by_rules = {item.id: from_text(item.content_text or "") for item in text_targets}
    image_targets = tuple(item for item in targets if item.evidence_type is EvidenceType.IMAGE)
    text_batch = _text_batch(text_targets, [item for item in context if item.evidence_type is EvidenceType.TEXT])
    sent_texts = [item for item in text_batch if item.id in by_rules]
    if not image_targets and not sent_texts:
        return BatchReading(drafts=by_rules)
    target_ids = {item.id for item in image_targets}
    image_batch = _ordered(
        [*image_targets, *(item for item in context if item.evidence_type is EvidenceType.IMAGE and item.id not in target_ids)]
    )
    new_ids = frozenset(str(item.id) for item in [*image_targets, *sent_texts])
    try:
        images = [await _vision_image(runtime, item) for item in image_batch]
        reading = await runtime.vision.read_case(
            str(case_id),
            images,
            new_ids,
            [VisionText(evidence_id=str(item.id), text=item.content_text or "") for item in text_batch],
        )
    except AppException as exc:
        if image_targets:
            raise ReadingFailed(tuple(item.id for item in image_targets), exc) from exc
        logger.warning("Pasted text was read by rules only because the model did not answer")
        return BatchReading(drafts=by_rules)
    result = _from_case_reading(reading, [*image_batch, *text_batch])
    return BatchReading(
        drafts={
            **result.drafts,
            **{evidence_id: _merged(rules, result.drafts.get(evidence_id)) for evidence_id, rules in by_rules.items()},
        },
        unreadable=result.unreadable,
        notes=result.notes,
        incomplete=result.incomplete,
    )
