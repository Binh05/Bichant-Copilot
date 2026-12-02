from typing import Any, Generic, Self, TypeVar

from pydantic import BaseModel, Field, model_validator
from starlette.requests import Request


DataT = TypeVar("DataT")


class ErrorDetail(BaseModel):
    field: str | None = None
    code: str
    message: str


class ApiError(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)


class ResponseMeta(BaseModel):
    request_id: str


class ApiResponse(BaseModel, Generic[DataT]):
    success: bool
    data: DataT | None
    error: ApiError | None
    meta: ResponseMeta

    @model_validator(mode="after")
    def validate_result(self) -> Self:
        if self.success and self.error is not None:
            raise ValueError("Successful response cannot contain an error")
        if not self.success and (self.data is not None or self.error is None):
            raise ValueError("Failed response requires an error and null data")
        return self


def success_response(request: Request, data: DataT) -> ApiResponse[DataT]:
    return ApiResponse[DataT](
        success=True,
        data=data,
        error=None,
        meta=ResponseMeta(request_id=request.state.request_id),
    )


def error_response(
    request: Request,
    code: str,
    message: str,
    details: list[ErrorDetail] | None = None,
) -> ApiResponse[Any]:
    return ApiResponse[Any](
        success=False,
        data=None,
        error=ApiError(code=code, message=message, details=details or []),
        meta=ResponseMeta(request_id=request.state.request_id),
    )
