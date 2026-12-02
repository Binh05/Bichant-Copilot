from collections.abc import Iterable
from dataclasses import dataclass

MIN_COMMON_CASES = 2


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
