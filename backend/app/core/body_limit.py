import re
from collections.abc import Sequence
from dataclasses import dataclass

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exception_handlers import app_exception_handler
from app.core.exceptions import AppException, ErrorCode

_CONTENT_LENGTH_KEY = b"content-length"
_DISCONNECT: Message = {"type": "http.disconnect"}


@dataclass(frozen=True, slots=True)
class BodyLimitRule:
    methods: frozenset[str]
    path: re.Pattern[str]
    limit_bytes: int


def _declared_length(scope: Scope) -> int | None:
    values = [value for name, value in scope["headers"] if name == _CONTENT_LENGTH_KEY]
    if not values:
        return None
    if len(values) > 1 or not values[0].isdigit() or len(values[0]) > 18:
        raise AppException(ErrorCode.INVALID_REQUEST)
    return int(values[0])


class RequestBodyLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        default_limit_bytes: int,
        rules: Sequence[BodyLimitRule] = (),
    ) -> None:
        self.app = app
        self._default_limit_bytes = default_limit_bytes
        self._rules = tuple(rules)

    def _limit_for(self, scope: Scope) -> int:
        method = scope["method"]
        path = scope["path"]
        for rule in self._rules:
            if method in rule.methods and rule.path.fullmatch(path):
                return rule.limit_bytes
        return self._default_limit_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(scope)
        try:
            declared = _declared_length(scope)
        except AppException as exc:
            await self._reject(scope, send, exc)
            return
        if declared is not None and declared > limit:
            await self._reject(scope, send, AppException(ErrorCode.REQUEST_TOO_LARGE))
            return

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            if exceeded:
                return _DISCONNECT
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    return _DISCONNECT
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            if exceeded and not response_started:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not exceeded or response_started:
                raise
        if exceeded and not response_started:
            await self._reject(scope, send, AppException(ErrorCode.REQUEST_TOO_LARGE))

    async def _reject(self, scope: Scope, send: Send, exc: AppException) -> None:
        async def send_closing(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Connection"] = "close"
            await send(message)

        response = await app_exception_handler(Request(scope), exc)
        await response(scope, _unused_receive, send_closing)


async def _unused_receive() -> Message:
    return _DISCONNECT
