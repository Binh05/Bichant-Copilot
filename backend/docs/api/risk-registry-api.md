# Risk Registry API

## 1. Kiểm tra tài khoản

### `POST /risk-checks/accounts`

Auth: `X-API-Key`, scope `risk:check`.

Request:

```json
{
  "account_number": "9704 1234 5678",
  "bank_code": "VCB"
}
```

Validation:

- `account_number`: 4–32 ký tự sau chuẩn hóa; chỉ ký tự được ngân hàng hỗ trợ.
- `bank_code`: mã canonical, 2–20 ký tự.
- Backend chuẩn hóa, tính HMAC và xóa giá trị rõ khỏi context sớm nhất có thể.
- Không nhận fingerprint từ client.

Response có cảnh báo `200`:

```json
{
  "success": true,
  "data": {
    "match": true,
    "risk_level": "high",
    "decision": "warn",
    "reason_codes": ["MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"],
    "message": "Tài khoản này có cảnh báo rủi ro đã được duyệt. Hãy kiểm tra kỹ trước khi chuyển.",
    "appeal_reference": "gv_appeal_ref_...",
    "checked_at": "2026-11-29T07:31:00Z",
    "disclaimer": "Cảnh báo dựa trên báo cáo hiện có, không phải kết luận chủ tài khoản phạm tội."
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Không có cảnh báo:

```json
{
  "success": true,
  "data": {
    "match": false,
    "risk_level": "unknown",
    "decision": "no_match",
    "reason_codes": [],
    "message": "Chưa có cảnh báo hiện hành đã được duyệt cho tài khoản này.",
    "appeal_reference": null,
    "checked_at": "2026-11-29T07:31:00Z",
    "disclaimer": "Không có cảnh báo không đồng nghĩa tài khoản an toàn."
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Không trả `safe`. Không trả case ID, reporter, số tiền từng case, supporting count, internal notes hoặc flag UUID.

## 2. Logic lookup

1. Chuẩn hóa `bank_code` và account number.
2. Tính `HMAC-SHA256(normalized_value, server_secret)`.
3. Tìm entity `(bank_account, fingerprint)`.
4. Tìm risk flag mới nhất thỏa:
   - `status=approved`;
   - chưa hết hạn;
   - `supporting_case_count > 0`.
5. Ánh xạ internal reason code sang public reason code.
6. Sinh `appeal_reference` có chữ ký, chứa flag ID và expiry, không chứa PII.
7. Không lưu request hoặc lịch sử check.

`appeal_reference` nên hết hạn sau 30 ngày. Đây là capability để gửi appeal, không phải token truy cập case.

## 3. SLO và rate limit

- SLO: p95 backend dưới 500 ms, đo từ lúc nhận request đến lúc ghi xong response, không tính mạng phía client.
- Timeout DB statement: đề xuất 300 ms.
- Không gọi LLM, storage hoặc graph builder.
- Rate limit mặc định: 60 request/phút/API key và burst 20; cấu hình được.
- `429` có `Retry-After`.
- Cache tùy chọn tối đa 30 giây, key là fingerprint; revoke/resolve appeal phải invalidate ngay.
- `Cache-Control: no-store` trên response partner để tránh giữ account input ở proxy.

## 4. Public appeal

### `POST /appeals`

Không yêu cầu API key. Header `Idempotency-Key`.

```json
{
  "appeal_reference": "gv_appeal_ref_...",
  "contact_email": "owner@example.com",
  "statement": "Tôi là chủ tài khoản và đề nghị xem xét cảnh báo."
}
```

Validation:

- Reference hợp lệ, chưa hết hạn và trỏ tới flag đã/đang được công khai.
- Email normalize lowercase, tối đa 254 ký tự.
- Statement sau trim từ 20 đến 5000 ký tự.
- Rate limit theo IP và reference.
- CAPTCHA/email verification có thể bật cho môi trường public; demo có thể tắt bằng cấu hình.

Response `201`:

```json
{
  "success": true,
  "data": {
    "appeal_id": "ed8b...",
    "receipt": "GV-APL-8X4K2P",
    "status": "open",
    "created_at": "2026-11-29T07:35:00Z"
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

Không trả risk flag ID, case nguồn hoặc resolution note nội bộ. MVP không cung cấp public GET appeal vì schema chưa có receipt token bảo mật để tra cứu.

## 5. Ví mô phỏng

Ví mô phỏng là frontend route `/wallet-demo`:

1. Người dùng nhập tài khoản và số tiền demo.
2. Frontend gọi `POST /risk-checks/accounts` bằng demo partner key qua backend/BFF an toàn; không nhúng secret lâu dài trong browser production.
3. `decision=warn`: UI dừng ở màn xác nhận và hiển thị lý do.
4. `decision=no_match`: UI nói “chưa có cảnh báo”, không nói “an toàn”.
5. Không tạo giao dịch ngân hàng và không lưu transfer demo trong database nghiệp vụ.

## 6. MCP server

MCP chỉ bọc service nội bộ, không nhân đôi logic.

### Tool `check_recipient_account`

Input:

```json
{
  "account_number": "970412345678",
  "bank_code": "VCB"
}
```

Output dùng cùng contract với `/risk-checks/accounts`, có thể bỏ `appeal_reference` nếu client MCP không có UI khiếu nại.

### Tool `check_message_scam`

Input:

```json
{
  "content": "Nộp phí để rút tiền"
}
```

Output dùng cùng rule/service với `/scam-checks/message`.

### Giới hạn MCP

- Xác thực bằng credential riêng, chỉ có scope check.
- Không truy cập trực tiếp database; gọi feature API/service.
- Không trả raw evidence hoặc PII.
- Không tạo/duyệt/revoke risk flag.
- Không tự chuyển tiền, gửi đơn hoặc gọi hệ thống tài chính thật.
- Áp dụng cùng rate limit, timeout và redaction như REST.
