"""Điểm khẩn cho hàng đợi của bàn điều tra (F-10).

Công thức tạm (giả định G1, chờ mục 9 của đặc tả), tổng tối đa 100:
- Thời gian từ lần chuyển tiền cuối: tối đa 50 điểm. 30 phút đầu là "khung giờ vàng".
- Thiệt hại: tối đa 30 điểm.
- Số vụ liên quan trên đồ thị: 5 điểm mỗi vụ, tối đa 20 điểm.

Dùng cả dữ liệu chưa xác nhận: nhân viên cần xếp hàng trước khi nạn nhân xác nhận xong.
Giao dịch chưa rõ chiều được coi là có thể chuyển đi, để vụ gấp không bị xếp cuối.
"""

from datetime import datetime, timedelta

from ..schemas import CaseState, UrgencyFactor, UrgencyScore
from ._time import GOLDEN_WINDOW, elapsed, require_aware, within_golden_window
from .dedupe import is_active
from .money import compute_damage, format_vnd
from .timeline import last_outgoing_at

# (thời gian tối đa, điểm). Bậc đầu là khung giờ vàng.
TIME_BANDS: tuple[tuple[timedelta, int], ...] = (
    (GOLDEN_WINDOW, 50),
    (timedelta(hours=2), 35),
    (timedelta(hours=24), 20),
    (timedelta(hours=72), 10),
)
TIME_POINTS_AFTER_BANDS = 3

# (thiệt hại tối thiểu, điểm)
AMOUNT_BANDS: tuple[tuple[int, int], ...] = (
    (50_000_000, 30),
    (10_000_000, 22),
    (5_000_000, 16),
    (1_000_000, 10),
    (1, 5),
)

POINTS_PER_LINKED_CASE = 5
MAX_LINKED_POINTS = 20


def _time_points(last_out: datetime | None, now: datetime) -> UrgencyFactor:
    if last_out is None:
        return UrgencyFactor(code="time_unknown", points=0, detail="Chưa rõ thời điểm chuyển tiền")
    since = elapsed(last_out, now)
    points = next((p for limit, p in TIME_BANDS if since <= limit), TIME_POINTS_AFTER_BANDS)
    code = "golden_window" if within_golden_window(last_out, now) else "time_since_last_out"
    minutes = int(since.total_seconds() // 60)
    return UrgencyFactor(code=code, points=points, detail=f"Lần chuyển cuối cách đây {minutes} phút")


def _amount_points(loss_vnd: int) -> UrgencyFactor:
    points = next((p for minimum, p in AMOUNT_BANDS if loss_vnd >= minimum), 0)
    return UrgencyFactor(code="net_loss", points=points, detail=f"Thiệt hại tạm tính {format_vnd(loss_vnd)}")


def _linked_points(linked_case_count: int) -> UrgencyFactor:
    points = min(MAX_LINKED_POINTS, POINTS_PER_LINKED_CASE * max(0, linked_case_count))
    return UrgencyFactor(code="linked_cases", points=points, detail=f"{linked_case_count} vụ liên quan")


def urgency_score(
    *,
    net_loss_vnd: int,
    last_out_at: datetime | None,
    now: datetime,
    linked_case_count: int = 0,
) -> UrgencyScore:
    require_aware(now)
    factors = [
        _time_points(last_out_at, now),
        _amount_points(net_loss_vnd),
        _linked_points(linked_case_count),
    ]
    return UrgencyScore(score=min(100, sum(f.points for f in factors)), factors=factors)


def case_urgency(state: CaseState, *, now: datetime, linked_case_count: int = 0) -> UrgencyScore:
    preview = compute_damage(state.transactions, confirmed_only=False)
    unknown_direction_vnd = sum(
        tx.amount_vnd.value
        for tx in state.transactions
        if is_active(tx) and tx.direction.value is None and tx.amount_vnd.value is not None
    )
    return urgency_score(
        net_loss_vnd=preview.net_loss_vnd + unknown_direction_vnd,
        last_out_at=last_outgoing_at(state.transactions, now=now),
        now=now,
        linked_case_count=linked_case_count,
    )
