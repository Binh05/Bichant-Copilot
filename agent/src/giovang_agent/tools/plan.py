"""Kế hoạch xử lý (F-07): việc cần làm theo tình huống, hạn do code tính.

`build_plan` cho ra kế hoạch mặc định từ dữ liệu. Ở giai đoạn 3, agent chọn và sắp
xếp việc từ chính bộ mẫu này; khi model lỗi, kế hoạch mặc định vẫn dùng được (R6).

Nội dung các mẫu dựa trên khuyến cáo công khai (khóa thẻ, đổi mật khẩu, báo ngân hàng
và công an trong 30 phút đầu; giữ nguyên tin nhắn; cảnh giác "dịch vụ thu hồi tiền").
Nhóm cần đọc lại trước khi đưa lên sản phẩm. Không ghi số tổng đài cụ thể để tránh sai.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..schemas import Direction, PlanItem, Situation, Transaction
from .money import compute_damage, format_vnd
from .timeline import last_outgoing_at

GOLDEN_WINDOW = timedelta(minutes=30)
URGENT_AFTER_WINDOW = timedelta(minutes=30)  # hết giờ vàng: vẫn làm ngay, hạn tính từ bây giờ
WITHIN_A_DAY = timedelta(hours=24)

UNKNOWN_BANK = "unknown"


@dataclass(frozen=True)
class PlanTemplate:
    code: str
    title: str  # có thể chứa {bank}
    detail: str
    priority: int
    due: str | None = None  # "urgent" | "day" | None
    per_bank: bool = False
    only_when: Situation | None = None  # None: luôn có
    urgent_when: Situation | None = None  # tình huống này thì nâng lên ưu tiên 1


TEMPLATES: tuple[PlanTemplate, ...] = (
    PlanTemplate(
        code="stop_transfers",
        title="Không chuyển thêm bất kỳ khoản nào",
        detail="Kể cả khi được yêu cầu nộp \"phí rút tiền\", \"thuế\" hay \"phí thu hồi\". "
        "Đây là cách kẻ lừa lấy thêm tiền.",
        priority=1,
    ),
    PlanTemplate(
        code="call_bank_hotline",
        title="Gọi tổng đài ngân hàng {bank}",
        detail="Báo bị lừa đảo, yêu cầu tạm khóa tài khoản hoặc thẻ và tra soát các giao dịch "
        "đã chuyển. Đọc mã giao dịch và số tài khoản nhận trong hồ sơ.",
        priority=1,
        due="urgent",
        per_bank=True,
    ),
    PlanTemplate(
        code="secure_accounts",
        title="Đổi mật khẩu ứng dụng ngân hàng, ví và email",
        detail="Đổi mật khẩu, mã PIN. Gỡ ứng dụng lạ nếu đã cài theo hướng dẫn của người khác. "
        "Không đọc mã OTP cho bất kỳ ai.",
        priority=1,
        due="urgent",
    ),
    PlanTemplate(
        code="keep_evidence",
        title="Giữ nguyên tin nhắn, không xóa, không chặn",
        detail="Chụp lại toàn bộ cuộc trò chuyện, trang cá nhân và đường link của kẻ lừa. "
        "Tin nhắn bị xóa sẽ không còn làm chứng cứ.",
        priority=1,
    ),
    PlanTemplate(
        code="report_police",
        title="Trình báo cơ quan công an",
        detail="Đến công an nơi cư trú hoặc nơi gần nhất, mang theo bản tường trình, "
        "danh mục chứng cứ và giấy tờ tùy thân.",
        priority=2,
        due="day",
        urgent_when=Situation.WITHIN_GOLDEN_WINDOW,
    ),
    PlanTemplate(
        code="submit_dispute_form",
        title="Nộp đơn tra soát tại ngân hàng {bank}",
        detail="Mang đơn tra soát trong hồ sơ và giấy tờ tùy thân đến quầy giao dịch.",
        priority=2,
        due="day",
        per_bank=True,
    ),
    PlanTemplate(
        code="bait_money_note",
        title="Không tự chuyển trả khoản tiền đã nhận",
        detail="Khoản kẻ lừa chuyển cho bạn lúc đầu đã được trừ vào thiệt hại. Nếu có người đòi "
        "\"hoàn lại\" sang tài khoản khác, đó là thủ đoạn. Chỉ hoàn qua ngân hàng.",
        priority=2,
        only_when=Situation.RECEIVED_BAIT_MONEY,
    ),
    PlanTemplate(
        code="beware_recovery_scam",
        title="Cảnh giác lời mời \"thu hồi tiền\"",
        detail="Người tự xưng luật sư, cán bộ hay hacker hứa lấy lại tiền và đòi phí trước là "
        "lừa đảo lần hai. Dán tin nhắn vào mục \"Kiểm tra tin nhắn\" nếu nghi ngờ.",
        priority=2,
        urgent_when=Situation.SECOND_SCAM_CONTACT,
    ),
    PlanTemplate(
        code="list_recipient_accounts",
        title="Đối chiếu các tài khoản đã nhận tiền",
        detail="Bạn đã chuyển tới nhiều tài khoản khác nhau. Kiểm tra trong hồ sơ để báo đủ "
        "cho ngân hàng và công an.",
        priority=2,
        only_when=Situation.MULTIPLE_RECIPIENT_ACCOUNTS,
    ),
    PlanTemplate(
        code="helper_authorization",
        title="Chuẩn bị cho chủ tài khoản nộp đơn",
        detail="Ngân hàng thường yêu cầu chủ tài khoản trực tiếp nộp đơn tra soát hoặc có giấy "
        "ủy quyền. Người hỗ trợ nên đi cùng.",
        priority=2,
        only_when=Situation.HELPER_MODE,
    ),
    PlanTemplate(
        code="report_platform",
        title="Báo cáo tài khoản lừa đảo trên mạng xã hội",
        detail="Dùng chức năng báo cáo của ứng dụng nơi kẻ lừa liên hệ, sau khi đã chụp lại chứng cứ.",
        priority=3,
    ),
)


def detect_situations(
    transactions: Iterable[Transaction],
    *,
    now: datetime,
    helper_mode: bool = False,
    second_scam_contact: bool = False,
) -> list[Situation]:
    """Dùng cả trường chưa xác nhận: kế hoạch cần có ngay, trước khi người dùng xác nhận xong."""
    txs = list(transactions)
    outgoing = [tx for tx in txs if tx.direction.value == Direction.OUT]
    situations: list[Situation] = []

    last_out = last_outgoing_at(txs, confirmed_only=False)
    if last_out is not None and now - last_out <= GOLDEN_WINDOW:
        situations.append(Situation.WITHIN_GOLDEN_WINDOW)
    if any(tx.direction.value == Direction.IN and tx.amount_vnd.value for tx in txs):
        situations.append(Situation.RECEIVED_BAIT_MONEY)
    if len({tx.own_bank.value for tx in outgoing if tx.own_bank.value}) > 1:
        situations.append(Situation.MULTIPLE_BANKS)
    if len({tx.counterparty_account.value for tx in outgoing if tx.counterparty_account.value}) > 1:
        situations.append(Situation.MULTIPLE_RECIPIENT_ACCOUNTS)
    if second_scam_contact:
        situations.append(Situation.SECOND_SCAM_CONTACT)
    if helper_mode:
        situations.append(Situation.HELPER_MODE)
    return situations


def _own_banks(transactions: list[Transaction]) -> list[str]:
    banks: list[str] = []
    for tx in transactions:
        bank = tx.own_bank.value
        if tx.direction.value == Direction.OUT and bank and bank not in banks:
            banks.append(bank)
    return banks or [UNKNOWN_BANK]


def _due_at(kind: str | None, *, now: datetime, last_out: datetime | None) -> datetime | None:
    if kind == "urgent":
        if last_out is not None and now - last_out <= GOLDEN_WINDOW:
            return last_out + GOLDEN_WINDOW
        return now + URGENT_AFTER_WINDOW
    if kind == "day":
        return now + WITHIN_A_DAY
    return None


def build_plan(
    transactions: Iterable[Transaction],
    *,
    now: datetime,
    helper_mode: bool = False,
    second_scam_contact: bool = False,
    previous: Iterable[PlanItem] = (),
) -> list[PlanItem]:
    """Kế hoạch mặc định. Gọi lại mỗi khi có chứng cứ mới; việc đã đánh dấu xong được giữ nguyên."""
    txs = list(transactions)
    situations = set(
        detect_situations(txs, now=now, helper_mode=helper_mode, second_scam_contact=second_scam_contact)
    )
    last_out = last_outgoing_at(txs, confirmed_only=False)
    previous_by_id = {item.id: item for item in previous}
    damage = compute_damage(txs, confirmed_only=False)

    items: list[PlanItem] = []
    for template in TEMPLATES:
        if template.only_when is not None and template.only_when not in situations:
            continue
        priority = 1 if template.urgent_when in situations else template.priority
        banks = _own_banks(txs) if template.per_bank else [None]
        for bank in banks:
            item_id = f"{template.code}:{bank}" if bank else template.code
            bank_label = "của bạn" if bank in (None, UNKNOWN_BANK) else bank
            detail = template.detail
            if template.code == "call_bank_hotline" and damage.net_loss_vnd:
                detail += f" Tổng thiệt hại hiện tính được: {format_vnd(damage.net_loss_vnd)}."
            old = previous_by_id.get(item_id)
            items.append(
                PlanItem(
                    id=item_id,
                    code=template.code,
                    title=template.title.format(bank=bank_label),
                    detail=detail,
                    # Hạn đã hiện cho người dùng thì giữ nguyên, không lùi dần mỗi lần lập lại.
                    due_at=old.due_at if old and old.due_at else _due_at(template.due, now=now, last_out=last_out),
                    priority=priority,
                    done=old.done if old else False,
                )
            )

    far_future = datetime.max.replace(tzinfo=now.tzinfo)
    return sorted(items, key=lambda i: (i.done, i.priority, i.due_at or far_future, i.id))
