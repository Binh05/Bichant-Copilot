"""Chọn đúng client theo nhà cung cấp của model trong yêu cầu.

Client được tạo lười: thiếu khóa DeepInfra không làm hỏng việc dùng Bedrock và ngược lại.
"""

import threading

from .client import BedrockClient, ConverseRequest, ConverseResponse, LLMClient, LLMConfigError
from .openai_compat import OpenAICompatClient

PROVIDER_BEDROCK = "bedrock"
PROVIDER_DEEPINFRA = "deepinfra"


class RoutingClient:
    def __init__(
        self,
        *,
        region: str | None = None,
        bedrock: LLMClient | None = None,
        deepinfra: LLMClient | None = None,
    ) -> None:
        self._region = region
        self._clients: dict[str, LLMClient] = {}
        if bedrock is not None:
            self._clients[PROVIDER_BEDROCK] = bedrock
        if deepinfra is not None:
            self._clients[PROVIDER_DEEPINFRA] = deepinfra
        self._lock = threading.Lock()

    def _client(self, provider: str) -> LLMClient:
        with self._lock:
            if provider not in self._clients:
                if provider == PROVIDER_BEDROCK:
                    self._clients[provider] = BedrockClient(region=self._region)
                elif provider == PROVIDER_DEEPINFRA:
                    self._clients[provider] = OpenAICompatClient()
                else:
                    raise LLMConfigError(f"nhà cung cấp lạ: {provider!r}")
            return self._clients[provider]

    def converse(self, request: ConverseRequest) -> ConverseResponse:
        return self._client(request.provider).converse(request)


def default_client(*, region: str | None = None) -> RoutingClient:
    """Client dùng chung cho mọi model: Bedrock và DeepInfra."""
    return RoutingClient(region=region)
