import asyncio
import json
import logging
import re
from collections.abc import Sequence
from functools import lru_cache
from typing import Final, Protocol

from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException, ErrorCode
from app.platform.llm.errors import VisionProviderError
from app.platform.llm.giovang import GioVangVisionProvider
from app.platform.llm.schemas import (
    MAX_CASE_IMAGES,
    MAX_CASE_TEXTS,
    VisionCaseReading,
    VisionExtraction,
    VisionImage,
    VisionText,
)

MAX_IMAGE_BYTES: Final = 5 * 1024 * 1024
MAX_RESPONSE_BYTES: Final = 1024 * 1024
DISABLED_PROVIDER: Final = "disabled"
GIOVANG_PROVIDER: Final = "giovang"
logger = logging.getLogger("app.platform.vision")

_IMAGE_SIGNATURES: Final = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}
_ENTITY_ID: Final = re.compile(r"[A-Za-z0-9_-]{1,40}")


class VisionProvider(Protocol):
    async def extract_case(
        self,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText] = (),
    ) -> str: ...


class VisionReader:
    def __init__(self, provider: VisionProvider | None, timeout_seconds: float) -> None:
        self._provider = provider
        self._timeout_seconds = timeout_seconds

    async def read_case(
        self,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText] = (),
    ) -> VisionCaseReading:
        batch = tuple(images)
        notes = tuple(texts)
        if len(batch) > MAX_CASE_IMAGES:
            raise AppException(code=ErrorCode.IMAGE_LIMIT_REACHED)
        if len(notes) > MAX_CASE_TEXTS:
            raise AppException(code=ErrorCode.INVALID_REQUEST)
        self._validate_ids(case_id, [*batch, *notes], new_ids)
        if not new_ids:
            return VisionCaseReading(items={})
        for image in batch:
            self._validate_image(image.data, image.mime_type)
        if self._provider is None:
            raise AppException(code=ErrorCode.MODEL_UNAVAILABLE)
        raw_output = await self._call_provider(self._provider, case_id, batch, frozenset(new_ids), notes)
        return self._restrict(self._parse(raw_output), [*batch, *notes], new_ids)

    @staticmethod
    def _validate_ids(
        case_id: str,
        images: Sequence[VisionImage | VisionText],
        new_ids: frozenset[str],
    ) -> None:
        image_ids = [image.evidence_id for image in images]
        if (
            not _ENTITY_ID.fullmatch(case_id)
            or not all(_ENTITY_ID.fullmatch(evidence_id) for evidence_id in image_ids)
            or len(set(image_ids)) != len(image_ids)
            or not new_ids <= set(image_ids)
        ):
            raise AppException(code=ErrorCode.INVALID_REQUEST)

    @staticmethod
    def _validate_image(image: bytes, mime_type: str) -> None:
        signature = _IMAGE_SIGNATURES.get(mime_type)
        if signature is None or not image.startswith(signature):
            raise AppException(code=ErrorCode.UNSUPPORTED_MEDIA_TYPE)
        if len(image) > MAX_IMAGE_BYTES:
            raise AppException(code=ErrorCode.FILE_TOO_LARGE)

    async def _call_provider(
        self,
        provider: VisionProvider,
        case_id: str,
        images: Sequence[VisionImage],
        new_ids: frozenset[str],
        texts: Sequence[VisionText],
    ) -> str:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await provider.extract_case(case_id, images, new_ids, texts)
        except (TimeoutError, VisionProviderError) as exc:
            raise AppException(code=ErrorCode.MODEL_UNAVAILABLE) from exc

    @staticmethod
    def _parse(raw_output: str) -> VisionCaseReading:
        if not isinstance(raw_output, str) or len(raw_output.encode("utf-8")) > MAX_RESPONSE_BYTES:
            raise AppException(code=ErrorCode.FIELD_VALUE_INVALID)
        try:
            return VisionCaseReading.model_validate(json.loads(raw_output))
        except (ValueError, ValidationError) as exc:
            raise AppException(code=ErrorCode.FIELD_VALUE_INVALID) from exc

    @staticmethod
    def _restrict(
        reading: VisionCaseReading,
        images: Sequence[VisionImage | VisionText],
        new_ids: frozenset[str],
    ) -> VisionCaseReading:
        batch_ids = {image.evidence_id for image in images}
        unreadable = dict.fromkeys(item for item in reading.unreadable if item in new_ids)
        incomplete = dict.fromkeys(
            image.evidence_id for image in images
            if image.evidence_id in new_ids
            and image.evidence_id not in unreadable
            and (image.evidence_id not in reading.items or image.evidence_id in reading.incomplete)
        )
        empty = VisionExtraction(fields=[], transactions=[])
        return VisionCaseReading(
            items={
                image.evidence_id: (
                    empty if image.evidence_id in unreadable or image.evidence_id in incomplete
                    else reading.items.get(image.evidence_id, empty)
                )
                for image in images
                if image.evidence_id in new_ids
            },
            notes=[note for note in reading.notes if note.evidence_id in batch_ids],
            unreadable=list(unreadable),
            incomplete=list(incomplete),
        )


def build_vision_provider(settings: Settings) -> VisionProvider | None:
    if settings.vision_provider == GIOVANG_PROVIDER:
        return GioVangVisionProvider()
    if settings.vision_provider != DISABLED_PROVIDER:
        logger.warning("Vision provider disabled because the provider name is not supported")
    return None


def build_vision_reader(settings: Settings) -> VisionReader:
    return VisionReader(
        provider=build_vision_provider(settings),
        timeout_seconds=settings.vision_timeout_seconds,
    )


@lru_cache
def get_vision_reader() -> VisionReader:
    return build_vision_reader(get_settings())
