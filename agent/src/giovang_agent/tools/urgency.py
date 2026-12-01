"""Điểm khẩn cho hàng đợi của bàn điều tra (F-10).

Công thức tạm (giả định G1, chờ mục 9 của đặc tả), tổng tối đa 100:
- Thời gian từ lần chuyển tiền cuối: tối đa 50 điểm. 30 phút đầu là "khung giờ vàng".
- Thiệt hại ròng: tối đa 30 điểm.
- Số vụ liên quan trên đồ thị: 5 điểm mỗi vụ, tối đa 20 điểm.
"""

from datetime import datetime

from ..schemas import CaseState, UrgencyFactor, UrgencyScore
from .money import compute_damage, format_vnd
from .timeline import last_outgoing_at

# (số phút tối đa, điểm)
TIME_BANDS: tuple[tuple[int, int], ...] = ((30, 50), (120, 35), (24 * 60, 20), (72 * 60, 10))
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


def _time_points(last_out_at: datetime | None, now: datetime) -> UrgencyFactor:
    if last_out_at is None:
        return UrgencyFactor(code="time_unknown", points=0, detail="Chưa rõ thời điểm chuyển tiền")
    minutes = max(0, int((now - last_out_at).total_seconds() // 60))
    points = next((p for limit, p in TIME_BANDS if minutes <= limit), TIME_POINTS_AFTER_BANDS)
    code = "golden_window" if minutes <= TIME_BANDS[0][0] else "time_since_last_out"
    return UrgencyFactor(code=code, points=points, detail=f"Lần chuyển cuối cách đây {minutes} phút")


def _amount_points(net_loss_vnd: int) -> UrgencyFactor:
    points = next((p for minimum, p in AMOUNT_BANDS if net_loss_vnd >= minimum), 0)
    return UrgencyFactor(code="net_loss", points=points, detail=f"Thiệt hại {format_vnd(net_loss_vnd)}")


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
    factors = [
        _time_points(last_out_at, now),
        _amount_points(net_loss_vnd),
        _linked_points(linked_case_count),
    ]
    return UrgencyScore(score=min(100, sum(f.points for f in factors)), factors=factors)


def case_urgency(state: CaseState, *, now: datetime, linked_case_count: int = 0) -> UrgencyScore:
    """Dùng cả trường chưa xác nhận: nhân viên cần xếp hàng trước khi nạn nhân xác nhận xong."""
    damage = compute_damage(state.transactions, confirmed_only=False)
    return urgency_score(
        net_loss_vnd=damage.net_loss_vnd,
        last_out_at=last_outgoing_at(state.transactions, confirmed_only=False),
        now=now,
        linked_case_count=linked_case_count,
    )
