from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.core.db import close_database
from app.core.db_errors import database_connection_boundary
from app.core.exceptions import AppException
from app.core.logging import configure_logging
from app.features.safety.api import ScamCheckResult
from app.interfaces.mcp.checks import (
    RecipientCheckResult,
    run_message_check,
    run_recipient_check,
)
from app.platform.llm.runner import close_model_executor

SERVER_NAME = "gio-vang-checks"
RECIPIENT_TOOL = "check_recipient_account"
MESSAGE_TOOL = "check_message_scam"



@asynccontextmanager
async def lifespan(_: MCPServer) -> AsyncIterator[None]:
    try:
        yield
    finally:
        close_model_executor()
        await close_database()


async def guarded[ResultT](call: Awaitable[ResultT]) -> ResultT:
    try:
        async with database_connection_boundary():
            return await call
    except AppException as exc:
        raise ToolError(f"{exc.code.value}: {exc.message}") from exc


def build_server() -> MCPServer:
    server = MCPServer(SERVER_NAME, lifespan=lifespan)

    @server.tool(
        name=RECIPIENT_TOOL,
        description=(
            "Kiểm tra tài khoản nhận có cảnh báo rủi ro đã được nhân viên duyệt hay không. "
            "Không có cảnh báo không đồng nghĩa tài khoản an toàn."
        ),
    )
    async def check_recipient_account_tool(account_number: str, bank_code: str) -> RecipientCheckResult:
        return await guarded(run_recipient_check(account_number, bank_code))

    @server.tool(
        name=MESSAGE_TOOL,
        description="Nhận diện mẫu lừa đảo trong nội dung tin nhắn. Kết quả là cảnh báo rủi ro, không phải kết luận pháp lý.",
    )
    async def check_message_scam_tool(content: str) -> ScamCheckResult:
        return await guarded(run_message_check(content))

    return server


def main() -> None:
    configure_logging()
    build_server().run("stdio")
