"""Dữ liệu dùng chung. Ca chị Lan theo mục 5 của đặc tả (dữ liệu giả lập)."""

from datetime import datetime

import pytest

from giovang_agent.schemas import VN_TZ, Transaction

CASE_DAY = (2026, 11, 29)


def at(hhmm: str) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return datetime(*CASE_DAY, hour, minute, tzinfo=VN_TZ)


def field(value, *, confidence: str = "high", confirmed: bool = True, source: str | None = "img-1") -> dict:
    return {"value": value, "confidence": confidence, "confirmed": confirmed, "source_image_id": source}


def make_tx(
    tx_id: str,
    direction: str | None,
    amount: int | None,
    hhmm: str | None,
    *,
    ref: str | None = None,
    account: str | None = "0987654321",
    bank: str | None = "TCB",
    own_bank: str | None = "VCB",
    confirmed: bool = True,
    confidence: str = "high",
    sources: list[str] | None = None,
    **overrides: dict,
) -> Transaction:
    sources = sources or [f"img-{tx_id}"]
    src = sources[0]

    def f(value):
        return field(value, confidence=confidence, confirmed=confirmed, source=src)

    data = {
        "id": tx_id,
        "direction": f(direction),
        "amount_vnd": f(amount),
        "occurred_at": f(at(hhmm) if hhmm else None),
        "transaction_ref": f(ref if ref is not None else f"FT{tx_id.upper().replace('-', '')}0001"),
        "own_bank": f(own_bank),
        "counterparty_account": f(account),
        "counterparty_bank": f(bank),
        "source_image_ids": sources,
    }
    data.update(overrides)
    return Transaction.model_validate(data)


@pytest.fixture
def lan_case() -> list[Transaction]:
    """Đã chuyển 6.700.000đ, nhận lại 260.000đ, thiệt hại 6.440.000đ."""
    return [
        make_tx("tx-1", "out", 200_000, "14:05", account="0987654321"),
        make_tx("tx-2", "in", 260_000, "14:12", account="0911222333"),
        make_tx("tx-3", "out", 1_500_000, "14:20", account="0987654321"),
        make_tx("tx-4", "out", 5_000_000, "14:48", account="0555666777", bank="MBB"),
    ]
