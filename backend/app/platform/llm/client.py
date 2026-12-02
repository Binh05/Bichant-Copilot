import asyncio
import json
import logging
from collections.abc import Mapping
from functools import lru_cache
from typing import Any, Final, Protocol

from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException, ErrorCode
from app.platform.llm.errors import VisionProviderError
from app.platform.llm.openai_compatible import (
    OpenAICompatibleConfig,
    OpenAICompatibleVisionProvider,
)
from app.platform.llm.schemas import VisionExtraction

MAX_IMAGE_BYTES: Final = 5 * 1024 * 1024
MAX_RESPONSE_BYTES: Final = 256 * 1024
DISABLED_PROVIDER: Final = "disabled"
OPENAI_COMPATIBLE_PROVIDER: Final = "openai_compatible"
logger = logging.getLogger("app.platform.vision")

_IMAGE_SIGNATURES: Final = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}




class VisionProvider(Protocol):
    async def extract(
        self,
        image: bytes,
        mime_type: str,
        response_schema: Mapping[str, Any],
    ) -> str: ...


class VisionReader:
    def __init__(self, provider: VisionProvider | None, timeout_seconds: float) -> None:
        self._provider = provider
        self._timeout_seconds = timeout_seconds

    async def read(self, image: bytes, mime_type: str) -> VisionExtraction:
        self._validate_image(image, mime_type)
        if self._provider is None:
            raise AppException(code=ErrorCode.MODEL_UNAVAILABLE)
        raw_output = await self._call_provider(self._provider, image, mime_type)
        return self._parse(raw_output)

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
        image: bytes,
        mime_type: str,
    ) -> str:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await provider.extract(
                    image,
                    mime_type,
                    VisionExtraction.model_json_schema(),
                )
        except (TimeoutError, VisionProviderError) as exc:
            raise AppException(code=ErrorCode.MODEL_UNAVAILABLE) from exc

    @staticmethod
    def _parse(raw_output: str) -> VisionExtraction:
        if not isinstance(raw_output, str) or len(raw_output.encode("utf-8")) > MAX_RESPONSE_BYTES:
            raise AppException(code=ErrorCode.FIELD_VALUE_INVALID)
        try:
            return VisionExtraction.model_validate(json.loads(raw_output))
        except (ValueError, ValidationError) as exc:
            raise AppException(code=ErrorCode.FIELD_VALUE_INVALID) from exc


def build_vision_provider(settings: Settings) -> VisionProvider | None:
    if settings.vision_provider == DISABLED_PROVIDER:
        return None
    if settings.vision_provider != OPENAI_COMPATIBLE_PROVIDER:
        logger.warning("Vision provider disabled because the provider name is not supported")
        return None
    try:
        config = OpenAICompatibleConfig(
            base_url=settings.vision_base_url,
            api_key=settings.vision_api_key,
            model=settings.vision_model,
        )
    except ValidationError as exc:
        invalid = sorted({str(error["loc"][0]) for error in exc.errors() if error["loc"]})
        logger.warning(
            "Vision provider disabled because its configuration is incomplete or invalid",
            extra={"invalid_settings": ",".join(invalid)},
        )
        return None
    return OpenAICompatibleVisionProvider(config, settings.vision_timeout_seconds)
def build_vision_reader(settings: Settings) -> VisionReader:
    return VisionReader(
        provider=build_vision_provider(settings),
        timeout_seconds=settings.vision_timeout_seconds,
    )
@lru_cache
def get_vision_reader() -> VisionReader:
    return build_vision_reader(get_settings())
