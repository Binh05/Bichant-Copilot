from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

MIN_COMMON_CASES = 2
BANK_ACCOUNT_TYPE = "bank_account"
RECIPIENT_ROLE = "recipient"
OUTGOING_DIRECTION = "outgoing"
PARAGRAPH_SEPARATOR = "\n\n"

DraftedBy = Literal["ai", "template"]


@dataclass(frozen=True, slots=True)
class BriefCase:
    case_id: UUID
    reported_at: datetime
    last_transfer_at: datetime | None
    loss_vnd: int
    transfer_count: int


@dataclass(frozen=True, slots=True)
class BriefLink:
    entity_id: UUID
    entity_type: str
    masked_value: str
    case_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class BriefCluster:
    anchor_case_id: UUID
    cases: tuple[BriefCase, ...]
    links: tuple[BriefLink, ...]


@dataclass(frozen=True, slots=True)
class DraftRequest:
    to_bank: str | None
    paragraphs: tuple[str, ...]
    entity_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class BriefDraft:
    drafted_by: DraftedBy
    paragraphs: tuple[str, ...]
    request_paragraphs: tuple[str, ...]
    requests: tuple[DraftRequest, ...]


@dataclass(frozen=True, slots=True)
class BriefText:
    summary: str
    paragraphs: tuple[str, ...]
    coordination_draft: str
    drafted_by: DraftedBy


@dataclass(frozen=True, slots=True)
class BriefFacts:
    case_count: int
    total_confirmed_loss_vnd: int
    common_entity_count: int


def compute_facts(case_losses: Iterable[int], entity_supports: Iterable[int]) -> BriefFacts:
    losses = tuple(case_losses)
    return BriefFacts(
        case_count=len(losses),
        total_confirmed_loss_vnd=sum(losses),
        common_entity_count=sum(1 for support in entity_supports if support >= MIN_COMMON_CASES),
    )


def format_vnd(amount: int) -> str:
    return f"{amount:,}".replace(",", ".")


def render_summary(facts: BriefFacts) -> str:
    sharing = (
        f"có {facts.common_entity_count} định danh xuất hiện trong từ hai vụ trở lên"
        if facts.common_entity_count
        else "chưa có định danh nào xuất hiện trong từ hai vụ trở lên"
    )
    return (
        f"Nhóm gồm {facts.case_count} vụ đã được người dùng xác nhận, {sharing}. "
        f"Tổng thiệt hại đã xác nhận là {format_vnd(facts.total_confirmed_loss_vnd)} đồng."
    )


def render_coordination_draft(facts: BriefFacts) -> str:
    target = (
        "các định danh dùng chung được nêu trong hồ sơ đính kèm"
        if facts.common_entity_count
        else "các định danh được nêu trong hồ sơ đính kèm"
    )
    return (
        f"Đề nghị đơn vị liên quan kiểm tra {target}. "
        "Nội dung chỉ dựa trên dữ liệu người dùng đã xác nhận và chưa phải kết luận về hành vi của bất kỳ cá nhân nào."
    )


def outgoing_transfers(transactions: Iterable[tuple[str, datetime]]) -> tuple[int, datetime | None]:
    times = [occurred_at for direction, occurred_at in transactions if direction == OUTGOING_DIRECTION]
    return len(times), max(times, default=None)


def link_case_ids(entity_type: str, edges: Iterable[tuple[UUID, str]]) -> tuple[UUID, ...]:
    return tuple(
        sorted(
            {case_id for case_id, role in edges if entity_type != BANK_ACCOUNT_TYPE or role == RECIPIENT_ROLE},
            key=str,
        )
    )


def brief_text(facts: BriefFacts, draft: BriefDraft) -> BriefText:
    if draft.drafted_by == "ai" and draft.paragraphs:
        return BriefText(
            summary=PARAGRAPH_SEPARATOR.join(draft.paragraphs),
            paragraphs=draft.paragraphs,
            coordination_draft=PARAGRAPH_SEPARATOR.join(draft.request_paragraphs) or render_coordination_draft(facts),
            drafted_by="ai",
        )
    summary = render_summary(facts)
    return BriefText(
        summary=summary,
        paragraphs=(summary,),
        coordination_draft=render_coordination_draft(facts),
        drafted_by="template",
    )
