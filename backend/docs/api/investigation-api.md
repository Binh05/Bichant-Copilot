# Investigation API

Tất cả endpoint yêu cầu staff token. Response mặc định che PII.

## 1. Hàng đợi ưu tiên

### `GET /console/cases`

Query:

| Tham số | Giá trị |
|---|---|
| `status` | Lặp lại hoặc comma-separated; mặc định mọi trạng thái chưa closed |
| `min_urgent_score` | `0..100` |
| `cursor` | Cursor opaque |
| `limit` | `1..100`, mặc định 25 |

Thứ tự cố định: `urgent_score DESC, incident_at ASC NULLS LAST, created_at ASC, id ASC`.

```json
{
  "success": true,
  "data": {
    "items": [
      {
        "case_id": "0b7f...",
        "status": "ready",
        "urgent_score": 92,
        "incident_at": "2026-11-29T07:05:00Z",
        "loss_vnd": 6440000,
        "entity_count": 3,
        "masked_entities": ["VCB •••• 1234", "09••••5678"],
        "pending_risk_review": true
      }
    ],
    "next_cursor": null
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

`loss_vnd` tính từ transaction confirmed, không lưu từ model.

### Điểm khẩn

Điểm phải do `triage_queue/scoring.py` tính theo versioned rule. Contract trả thêm `score_version` ở endpoint chi tiết. Không hard-code công thức chưa được đặc tả mục 9 phê duyệt. Tổng luôn clamp `0..100`.

## 2. Chi tiết case masked

### `GET /console/cases/{case_id}`

Trả summary, timeline confirmed, action progress và masked entities cần thiết. Không trả:

- victim name/contact đầy đủ;
- ảnh gốc hoặc pasted message;
- raw OCR/raw field;
- case token/hash;
- signed evidence URL;
- document content.

Nếu demo cần xem ảnh gốc, phải có scope riêng `evidence:read` và endpoint riêng; không nằm trong MVP này.

## 3. Component đồ thị động

### `GET /console/cases/{case_id}/component`

Không có `cluster_id`. Backend dựng connected component từ `case_entities` và `entities` tại thời điểm gọi.

```json
{
  "success": true,
  "data": {
    "anchor_case_id": "0b7f...",
    "computed_at": "2026-11-29T07:25:00Z",
    "component_version": "sha256:...",
    "case_count": 3,
    "entity_count": 4,
    "cases": [
      {"case_id": "0b7f...", "loss_vnd": 6440000, "incident_at": "2026-11-29T07:05:00Z"}
    ],
    "entities": [
      {
        "entity_id": "d813...",
        "entity_type": "bank_account",
        "masked_value": "VCB •••• 1234",
        "supporting_case_count": 3,
        "roles": ["recipient"]
      }
    ],
    "edges": [
      {"case_id": "0b7f...", "entity_id": "d813...", "role": "recipient"}
    ]
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

`component_version` là hash canonical của nodes/edges, dùng phát hiện component thay đổi; không phải ID bền vững.

Chỉ link entity từ dữ liệu confirmed. Entity `mentioned` từ text chưa xác nhận không được dùng để công bố cảnh báo.

## 4. Tóm tắt component

### `POST /console/cases/{case_id}/component/brief`

```json
{
  "component_version": "sha256:..."
}
```

Nếu graph đã đổi, trả `409 STALE_COMPONENT`. Backend tính mọi con số bằng code rồi mới cho LLM diễn đạt.

Response `200`:

```json
{
  "success": true,
  "data": {
    "component_version": "sha256:...",
    "facts": {
      "case_count": 3,
      "total_confirmed_loss_vnd": 12440000,
      "common_entity_count": 1
    },
    "summary": "Ba vụ có chung một tài khoản nhận đã được người dùng xác nhận.",
    "coordination_draft": "Đề nghị đơn vị liên quan kiểm tra tài khoản được nêu trong hồ sơ đính kèm.",
    "requires_staff_review": true
  },
  "error": null,
  "meta": {
    "request_id": "req_01J..."
  }
}
```

API không tự gửi đề nghị ra ngoài.

## 5. Risk flag

### `GET /console/risk-flags`

Filter `status`, `risk_level`, cursor, limit. Trả entity masked, supporting count, status, reviewer và timestamps.

### `POST /console/risk-flags`

Header `Idempotency-Key`; scope `risk:review`.

```json
{
  "entity_id": "d813...",
  "risk_level": "high",
  "reason_codes": ["MULTIPLE_REPORTS", "SHARED_RECIPIENT_ACCOUNT"],
  "expires_at": "2026-12-31T16:59:59Z",
  "component_version": "sha256:..."
}
```

Backend không nhận `supporting_case_count`; tự tính từ case links hiện còn và đã xác nhận. Tạo status `pending`. Nếu đã có pending/approved flag tương đương, trả `409 ACTIVE_RISK_FLAG_EXISTS`.

### `POST /console/risk-flags/{flag_id}/approve`

Header `If-Match`.

```json
{
  "review_note": "Đã đối chiếu ba vụ có giao dịch xác nhận."
}
```

Điều kiện:

- status `pending`;
- supporting count lớn hơn 0;
- entity và supporting cases còn tồn tại;
- reason codes hợp lệ;
- expiry ở tương lai hoặc null.

Backend đặt `approved_by` từ principal, không lấy từ request. Response `200` trả status `approved`.

### `POST /console/risk-flags/{flag_id}/reject`

Chỉ status `pending`; request có `reason` từ 1 đến 1000 ký tự. Chuyển `rejected`.

### `POST /console/risk-flags/{flag_id}/revoke`

Chỉ status `approved`; request có `reason`. Chuyển `revoked`; public lookup đọc cùng nguồn dữ liệu trong transaction hiện tại nên ngừng trả flag ngay. MVP không dùng cache invalidation bất đồng bộ.

## 6. Appeal console

### `GET /console/appeals`

Filter `status`, cursor, limit. Scope `appeal:review`. Trả email chỉ cho principal có scope này; email không xuất hiện trong log.

### `POST /console/appeals/{appeal_id}/resolve`

Chấp nhận khiếu nại:

```json
{
  "resolution_note": "Đã xác minh cảnh báo không còn đủ căn cứ."
}
```

Trong một transaction:

1. Đặt appeal `resolved`, `resolved_at=now()`.
2. Đặt risk flag `revoked`.
3. Public lookup đọc trạng thái mới ngay sau khi transaction commit.

### `POST /console/appeals/{appeal_id}/reject`

```json
{
  "resolution_note": "Các báo cáo hỗ trợ vẫn còn hiệu lực."
}
```

Đặt appeal `rejected`, `resolved_at=now()`; giữ flag hiện tại.

## 7. Cấm ở console API

- Không có endpoint PATCH tự do cho `status`.
- Không cho staff chỉnh `supporting_case_count`.
- Không CRUD entity fingerprint.
- Không duyệt component; chỉ duyệt flag cụ thể.
- Không cho LLM tự chọn risk level, reason codes hoặc số vụ hỗ trợ.
- Không trả raw evidence chỉ để làm UI đồ thị.
