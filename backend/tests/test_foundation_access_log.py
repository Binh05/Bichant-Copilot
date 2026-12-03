import asyncio
import io
import logging
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from uvicorn.logging import AccessFormatter

from app.core.exception_handlers import register_exception_handlers
from app.core.logging import (
    AccessLogRedactionFilter,
    RedactionFilter,
    configure_logging,
    redact,
    redact_path,
)
from app.core.request_id import RequestIdMiddleware
from app.core.security import sign_token
from app.platform.storage.local import FILE_ACCESS_PURPOSE

STORAGE_KEY = "evidence/0123456789abcdef0123456789abcdef.png"
pytestmark = pytest.mark.usefixtures("foundation_settings")

ACCESS_FORMAT = '%(client_addr)s - "%(request_line)s" %(status_code)s'


def signed_file_token() -> str:
    return sign_token(FILE_ACCESS_PURPOSE, {"k": STORAGE_KEY, "n": None}, ttl_seconds=300)


@pytest.fixture
def isolated_loggers() -> Iterator[None]:
    names = ("uvicorn.access", "uvicorn.error")
    saved = {name: (list(logging.getLogger(name).filters), list(logging.getLogger(name).handlers)) for name in names}
    root = logging.getLogger()
    root_state = (root.level, list(root.handlers), [list(handler.filters) for handler in root.handlers])
    yield
    for name, (filters, handlers) in saved.items():
        logger = logging.getLogger(name)
        logger.filters[:] = filters
        logger.handlers[:] = handlers
    root.setLevel(root_state[0])
    root.handlers[:] = root_state[1]
    for handler, filters in zip(root.handlers, root_state[2], strict=False):
        handler.filters[:] = filters


def capture_access_logger() -> tuple[logging.Logger, io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(AccessFormatter(ACCESS_FORMAT, use_colors=False))
    logger = logging.getLogger("uvicorn.access")
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    return logger, stream


def test_redact_path_hides_file_token_and_keeps_the_rest() -> None:
    token = signed_file_token()

    assert redact_path(f"/api/v1/files/{token}") == "/api/v1/files/[redacted]"
    assert redact_path(f"/api/v1/files/{token}?download=1") == "/api/v1/files/[redacted]?download=1"
    assert redact_path("/api/v1/cases/0b7f4b5c-5d89-4d26-87bb-7df33c0633df") == (
        "/api/v1/cases/0b7f4b5c-5d89-4d26-87bb-7df33c0633df"
    )


def test_generic_redaction_also_hides_relative_file_paths() -> None:
    token = signed_file_token()

    assert token not in redact(f"GET /api/v1/files/{token} HTTP/1.1")
    assert token not in redact(f'path="/files/{token}"')


def test_access_filter_redacts_through_the_uvicorn_formatter(isolated_loggers: None) -> None:
    logger, stream = capture_access_logger()
    logger.addFilter(AccessLogRedactionFilter())
    token = signed_file_token()

    logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:50000", "GET", f"/api/v1/files/{token}", "1.1", 200)

    output = stream.getvalue()
    assert token not in output
    assert 'GET /api/v1/files/[redacted] HTTP/1.1" 200 OK' in output


def test_access_filter_redacts_case_tokens_in_paths(isolated_loggers: None) -> None:
    logger, stream = capture_access_logger()
    logger.addFilter(AccessLogRedactionFilter())

    logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:50000", "GET", "/x?t=gv_case_abcdefghijklmnop", "1.1", 200)

    assert "gv_case_abcdefghijklmnop" not in stream.getvalue()


def test_access_filter_drops_records_it_cannot_redact_safely(isolated_loggers: None) -> None:
    logger, stream = capture_access_logger()
    logger.addFilter(AccessLogRedactionFilter())

    logger.info("unexpected free text with /files/%s", signed_file_token())

    assert stream.getvalue() == ""


def test_configure_logging_attaches_filters_to_uvicorn_loggers_once(isolated_loggers: None) -> None:
    configure_logging()
    configure_logging()

    access_filters = [f for f in logging.getLogger("uvicorn.access").filters if isinstance(f, AccessLogRedactionFilter)]
    error_filters = [f for f in logging.getLogger("uvicorn.error").filters if isinstance(f, RedactionFilter)]
    assert len(access_filters) == 1
    assert len(error_filters) == 1


@asynccontextmanager
async def logging_lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    yield


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_real_uvicorn_server_never_logs_signed_file_urls(isolated_loggers: None) -> None:
    application = FastAPI(lifespan=logging_lifespan)
    application.add_middleware(RequestIdMiddleware)
    register_exception_handlers(application)
    port = free_port()
    config = uvicorn.Config(application, host="127.0.0.1", port=port, log_level="info")
    server = uvicorn.Server(config)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(AccessFormatter(ACCESS_FORMAT, use_colors=False))
    token = signed_file_token()

    thread = threading.Thread(target=lambda: asyncio.run(server.serve()), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        assert server.started
        logging.getLogger("uvicorn.access").addHandler(handler)
        response = httpx.get(f"http://127.0.0.1:{port}/api/v1/files/{token}", timeout=10)
        assert response.status_code == 404
    finally:
        server.should_exit = True
        thread.join(timeout=15)

    output = stream.getvalue()
    assert "GET /api/v1/files/[redacted] HTTP/1.1" in output
    assert token not in output
