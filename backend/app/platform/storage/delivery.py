from typing import Annotated

from fastapi import APIRouter, Depends
from starlette.responses import Response

from app.platform.storage.local import LocalFileStorage, get_file_storage

router = APIRouter()


@router.get("/files/{token}", include_in_schema=False)
async def deliver_file(
    token: str,
    storage: Annotated[LocalFileStorage, Depends(get_file_storage)],
) -> Response:
    delivered = await storage.deliver(token)
    headers = {
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cross-Origin-Resource-Policy": "same-site",
    }
    if delivered.download_name:
        headers["Content-Disposition"] = f'inline; filename="{delivered.download_name}"'
    return Response(
        content=delivered.content,
        media_type=delivered.content_type,
        headers=headers,
    )
