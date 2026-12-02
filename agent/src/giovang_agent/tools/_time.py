"""Quy ước thời gian dùng chung cho mọi công cụ."""

from datetime import datetime, timedelta

from ..schemas import VN_TZ

GOLDEN_WINDOW = timedelta(minutes=30)
# Giờ giao dịch sau `now` quá mức này coi là đọc nhầm (lệch đồng hồ vài phút thì bỏ qua).
FUTURE_TOLERANCE = timedelta(minutes=5)


def require_aware(now: datetime) -> datetime:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("`now` phải có múi giờ")
    return now


def is_future(moment: datetime, now: datetime) -> bool:
    return moment - now > FUTURE_TOLERANCE


def elapsed(since: datetime, now: datetime) -> timedelta:
    """Thời gian đã trôi qua, không âm."""
    return max(timedelta(0), now - since)


def within_golden_window(last_out: datetime | None, now: datetime) -> bool:
    return last_out is not None and elapsed(last_out, now) <= GOLDEN_WINDOW


def to_vn(moment: datetime) -> datetime:
    return moment.astimezone(VN_TZ)
