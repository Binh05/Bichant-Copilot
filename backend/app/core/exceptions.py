from enum import StrEnum

from app.core.responses import ErrorDetail


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    INVALID_CREDENTIAL = "INVALID_CREDENTIAL"
    INSUFFICIENT_SCOPE = "INSUFFICIENT_SCOPE"
    CASE_NOT_FOUND = "CASE_NOT_FOUND"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    INVALID_CASE_STATE = "INVALID_CASE_STATE"
    INVALID_EVIDENCE_STATE = "INVALID_EVIDENCE_STATE"
    EVIDENCE_DUPLICATE = "EVIDENCE_DUPLICATE"
    IMAGE_LIMIT_REACHED = "IMAGE_LIMIT_REACHED"
    STALE_RESOURCE = "STALE_RESOURCE"
    STALE_COMPONENT = "STALE_COMPONENT"
    ACTIVE_RISK_FLAG_EXISTS = "ACTIVE_RISK_FLAG_EXISTS"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    REQUEST_TOO_LARGE = "REQUEST_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
    CONSENT_REQUIRED = "CONSENT_REQUIRED"
    FIELD_VALUE_INVALID = "FIELD_VALUE_INVALID"
    CASE_NOT_CONFIRMABLE = "CASE_NOT_CONFIRMABLE"
    DOCUMENT_INPUT_INCOMPLETE = "DOCUMENT_INPUT_INCOMPLETE"
    APPEAL_REFERENCE_INVALID = "APPEAL_REFERENCE_INVALID"
    RATE_LIMITED = "RATE_LIMITED"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    STORAGE_UNAVAILABLE = "STORAGE_UNAVAILABLE"
    STORAGE_DELETE_FAILED = "STORAGE_DELETE_FAILED"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR"


ERROR_DEFINITIONS: dict[ErrorCode, tuple[int, str]] = {
    ErrorCode.INVALID_REQUEST: (400, "Yêu cầu không hợp lệ."),
    ErrorCode.VALIDATION_ERROR: (422, "Dữ liệu yêu cầu không hợp lệ."),
    ErrorCode.METHOD_NOT_ALLOWED: (405, "Phương thức không được hỗ trợ."),
    ErrorCode.AUTHENTICATION_REQUIRED: (401, "Yêu cầu thông tin xác thực."),
    ErrorCode.INVALID_CREDENTIAL: (401, "Thông tin xác thực không hợp lệ."),
    ErrorCode.INSUFFICIENT_SCOPE: (403, "Không có quyền thực hiện thao tác này."),
    ErrorCode.CASE_NOT_FOUND: (404, "Không tìm thấy vụ việc."),
    ErrorCode.RESOURCE_NOT_FOUND: (404, "Không tìm thấy tài nguyên."),
    ErrorCode.INVALID_CASE_STATE: (409, "Trạng thái vụ việc không hợp lệ."),
    ErrorCode.INVALID_EVIDENCE_STATE: (409, "Trạng thái chứng cứ không hợp lệ."),
    ErrorCode.EVIDENCE_DUPLICATE: (409, "Chứng cứ đã tồn tại."),
    ErrorCode.IMAGE_LIMIT_REACHED: (409, "Đã đạt giới hạn số lượng ảnh."),
    ErrorCode.STALE_RESOURCE: (409, "Dữ liệu đã thay đổi. Vui lòng tải lại."),
    ErrorCode.STALE_COMPONENT: (409, "Nhóm vụ việc đã thay đổi. Vui lòng tải lại."),
    ErrorCode.ACTIVE_RISK_FLAG_EXISTS: (409, "Cảnh báo đang hoạt động đã tồn tại."),
    ErrorCode.IDEMPOTENCY_KEY_REUSED: (409, "Idempotency key đã được dùng cho yêu cầu khác."),
    ErrorCode.FILE_TOO_LARGE: (413, "File vượt quá kích thước cho phép."),
    ErrorCode.REQUEST_TOO_LARGE: (413, "Yêu cầu vượt quá kích thước cho phép."),
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: (415, "Định dạng dữ liệu không được hỗ trợ."),
    ErrorCode.CONSENT_REQUIRED: (422, "Cần đồng ý trước khi tiếp tục."),
    ErrorCode.FIELD_VALUE_INVALID: (422, "Giá trị trường không hợp lệ."),
    ErrorCode.CASE_NOT_CONFIRMABLE: (422, "Vụ việc chưa đủ điều kiện xác nhận."),
    ErrorCode.DOCUMENT_INPUT_INCOMPLETE: (422, "Chưa đủ dữ liệu để tạo tài liệu."),
    ErrorCode.APPEAL_REFERENCE_INVALID: (422, "Mã tham chiếu khiếu nại không hợp lệ."),
    ErrorCode.RATE_LIMITED: (429, "Đã vượt quá giới hạn yêu cầu."),
    ErrorCode.MODEL_UNAVAILABLE: (503, "Dịch vụ đọc chứng cứ tạm thời không sẵn sàng."),
    ErrorCode.STORAGE_UNAVAILABLE: (503, "Kho file tạm thời không sẵn sàng."),
    ErrorCode.STORAGE_DELETE_FAILED: (503, "Chưa thể xóa toàn bộ file."),
    ErrorCode.DATABASE_UNAVAILABLE: (503, "Database tạm thời không sẵn sàng."),
    ErrorCode.SERVICE_UNAVAILABLE: (503, "Dịch vụ tạm thời không sẵn sàng."),
    ErrorCode.INTERNAL_SERVER_ERROR: (500, "Hệ thống đang gặp lỗi. Vui lòng thử lại sau."),
}


_ALLOWED_ERROR_HEADERS = {
    "allow": "Allow",
    "retry-after": "Retry-After",
    "www-authenticate": "WWW-Authenticate",
}


def filter_error_headers(headers: dict[str, str] | None) -> dict[str, str]:
    if not headers:
        return {}
    return {
        canonical_name: value
        for name, value in headers.items()
        if (canonical_name := _ALLOWED_ERROR_HEADERS.get(name.lower()))
    }


class AppException(Exception):
    def __init__(
        self,
        code: ErrorCode,
        details: list[ErrorDetail] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        status_code, message = ERROR_DEFINITIONS[code]
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or []
        self.headers = filter_error_headers(headers)
