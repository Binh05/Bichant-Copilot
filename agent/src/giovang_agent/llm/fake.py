"""`FakeClient`: trả lời theo kịch bản, ghi lại mọi yêu cầu. Dùng cho test và chạy thử không tốn tiền.

    fake = FakeClient(
        tool_reply("submit_reading", {"transactions": "sai"}),   # lần 1: sai schema
        tool_reply("submit_reading", {"transactions": []}),      # lần 2: đúng
    )
    fake = FakeClient(LLMThrottled("429"))                       # lần gọi đầu bị chặn
    fake = FakeClient(lambda request: text_reply("ok"))          # trả lời theo yêu cầu
"""

import threading
from collections import deque
from collections.abc import Callable
from itertools import count
from typing import Any, TypeAlias

from .client import Block, ConverseRequest, ConverseResponse, LLMError, Usage

Script: TypeAlias = ConverseResponse | LLMError | Callable[[ConverseRequest], ConverseResponse]

_ids = count(1)


def _usage(input_tokens: int, output_tokens: int, cache_read: int, cache_write: int) -> Usage:
    return Usage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_input_tokens=cache_read,
        cache_write_input_tokens=cache_write,
    )


def reply(
    *blocks: Block,
    stop_reason: str = "end_turn",
    input_tokens: int = 100,
    output_tokens: int = 50,
    cache_read: int = 0,
    cache_write: int = 0,
    latency_ms: int = 5,
) -> ConverseResponse:
    """Câu trả lời từ các khối Converse thô."""
    return ConverseResponse(
        content=list(blocks),
        stop_reason=stop_reason,
        usage=_usage(input_tokens, output_tokens, cache_read, cache_write),
        latency_ms=latency_ms,
    )


def text_reply(text: str, **kwargs: Any) -> ConverseResponse:
    return reply({"text": text}, **kwargs)


def tool_use_block(name: str, input: Any, *, tool_use_id: str | None = None) -> Block:
    return {"toolUse": {"toolUseId": tool_use_id or f"tooluse_{next(_ids)}", "name": name, "input": input}}


def tool_reply(name: str, input: Any, *, tool_use_id: str | None = None, **kwargs: Any) -> ConverseResponse:
    """Model gọi công cụ `name` với `input` (dict, hoặc giá trị sai để thử đường sửa)."""
    kwargs.setdefault("stop_reason", "tool_use")
    return reply(tool_use_block(name, input, tool_use_id=tool_use_id), **kwargs)


class FakeClient:
    """Đúng giao diện `LLMClient`. Mỗi lần gọi lấy một mục kịch bản theo thứ tự.

    Mục kịch bản: `ConverseResponse` (trả về), `LLMError` (ném ra), hoặc hàm nhận yêu cầu.
    Hết kịch bản thì ném `AssertionError`.
    """

    def __init__(self, *script: Script) -> None:
        self._script: deque[Script] = deque(script)
        self._lock = threading.Lock()
        self.requests: list[ConverseRequest] = []

    def push(self, *script: Script) -> "FakeClient":
        with self._lock:
            self._script.extend(script)
        return self

    @property
    def remaining(self) -> int:
        return len(self._script)

    @property
    def calls(self) -> int:
        return len(self.requests)

    @property
    def last_request(self) -> ConverseRequest:
        if not self.requests:
            raise AssertionError("FakeClient chưa nhận yêu cầu nào")
        return self.requests[-1]

    def converse(self, request: ConverseRequest) -> ConverseResponse:
        with self._lock:
            self.requests.append(request.model_copy(deep=True))
            if not self._script:
                raise AssertionError(f"FakeClient hết kịch bản ở lần gọi thứ {len(self.requests)}")
            item = self._script.popleft()
        if isinstance(item, LLMError):
            raise item
        if isinstance(item, ConverseResponse):
            return item
        return item(request)
