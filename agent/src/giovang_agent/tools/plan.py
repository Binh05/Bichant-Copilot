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

from ..schemas import (
    Bank,
    Direction,
    ExclusionReason,
    NarrativeFacts,
    PlanItem,
    Situation,
    Transaction,
    TriState,
)
from ._time import GOLDEN_WINDOW, require_aware, to_vn, within_golden_window
from .dedupe import is_active
from .money import compute_damage, format_vnd
from .timeline import last_outgoing_at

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
        code="remove_remote_app",
        title="Ngắt mạng điện thoại và gỡ ứng dụng lạ",
        detail="Ứng dụng cài theo hướng dẫn của người lạ có thể cho kẻ lừa điều khiển máy. "
        "Tắt wifi và dữ liệu di động, gỡ ứng dụng, rồi dùng máy khác để gọi ngân hàng.",
        priority=1,
        due="urgent",
        only_when=Situation.REMOTE_APP_INSTALLED,
    ),
    PlanTemplate(
        code="lock_exposed_access",
        title="Khóa ngay thẻ, tài khoản và ví có thông tin đã bị lộ",
        detail="Bạn đã cung cấp mã OTP, mật khẩu hoặc thông tin thẻ. Gọi ngân hàng yêu cầu khóa "
        "ngay, sau đó mới đổi mật khẩu.",
        priority=1,
        due="urgent",
        only_when=Situation.CREDENTIALS_SHARED,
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
        code="stop_replying",
        title="Ngừng trả lời kẻ lừa",
        detail="Không trả lời, không chuyển thêm tiền, nhưng giữ nguyên cuộc trò chuyện làm chứng cứ.",
        priority=2,
        only_when=Situation.STILL_IN_CONTACT,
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


def _outgoing(transactions: list[Transaction]) -> list[Transaction]:
    return [tx for tx in transactions if is_active(tx) and tx.direction.value == Direction.OUT]


def _last_definite_out(transactions: list[Transaction], now: datetime) -> datetime | None:
    return last_outgoing_at(transactions, now=now, include_unknown_direction=False)


def detect_situations(
    transactions: Iterable[Transaction],
    *,
    now: datetime,
    helper_mode: bool = False,
    second_scam_contact: bool = False,
    narrative: NarrativeFacts | None = None,
) -> list[Situation]:
    """Dùng cả trường chưa xác nhận: kế hoạch cần có ngay, trước khi người dùng xác nhận xong."""
    require_aware(now)
    txs = list(transactions)
    outgoing = _outgoing(txs)
    situations: list[Situation] = []

    if within_golden_window(last_outgoing_at(txs, now=now), now):
        situations.append(Situation.WITHIN_GOLDEN_WINDOW)

    # "Lãi mồi": tiền vào trước lần chuyển đi cuối. Tiền ngân hàng hoàn sau đó không tính.
    last_out = _last_definite_out(txs, now)
    if last_out is not None and any(
        is_active(tx)
        and tx.direction.value == Direction.IN
        and tx.amount_vnd.value
        and tx.occurred_at.value is not None
        and tx.occurred_at.value < last_out
        for tx in txs
    ):
        situations.append(Situation.RECEIVED_BAIT_MONEY)

    if len({tx.own_bank.value for tx in outgoing if tx.own_bank.value}) > 1:
        situations.append(Situation.MULTIPLE_BANKS)
    if len({tx.counterparty_account.value for tx in outgoing if tx.counterparty_account.value}) > 1:
        situations.append(Situation.MULTIPLE_RECIPIENT_ACCOUNTS)
    if second_scam_contact:
        situations.append(Situation.SECOND_SCAM_CONTACT)
    if helper_mode:
        situations.append(Situation.HELPER_MODE)
    if narrative is not None:
        if TriState.YES in (narrative.shared_otp_or_password, narrative.shared_card_details):
            situations.append(Situation.CREDENTIALS_SHARED)
        if narrative.installed_unknown_app == TriState.YES:
            situations.append(Situation.REMOTE_APP_INSTALLED)
        if narrative.still_in_contact == TriState.YES:
            situations.append(Situation.STILL_IN_CONTACT)
    return situations


def _own_banks(transactions: list[Transaction]) -> list[str]:
    banks: list[str] = []
    for tx in _outgoing(transactions):
        bank = tx.own_bank.value
        key = UNKNOWN_BANK if bank in (None, Bank.OTHER) else str(bank)
        if key not in banks:
            banks.append(key)
    return banks or [UNKNOWN_BANK]


def _due_at(kind: str | None, *, now: datetime, last_out: datetime | None) -> datetime | None:
    if kind == "urgent":
        if within_golden_window(last_out, now):
            return to_vn(last_out + GOLDEN_WINDOW)
        return to_vn(now + URGENT_AFTER_WINDOW)
    if kind == "day":
        return to_vn(now + WITHIN_A_DAY)
    return None


def _earliest(a: datetime | None, b: datetime | None) -> datetime | None:
    """Hạn đã hiện không bị lùi; chứng cứ mới làm hạn đúng sớm hơn thì kéo sớm lại."""
    if a is None or b is None:
        return a or b
    return min(a, b)


_SETTLED_EXCLUSIONS = {ExclusionReason.NOT_RELATED, ExclusionReason.DUPLICATE}


def _damage_sentence(transactions: list[Transaction]) -> str:
    official = compute_damage(transactions, confirmed_only=True)
    settled = all(reason in _SETTLED_EXCLUSIONS for reason in official.excluded_reasons.values())
    if official.net_loss_vnd and settled:
        return f" Tổng thiệt hại đã xác nhận: {format_vnd(official.net_loss_vnd)}."
    preview = compute_damage(transactions, confirmed_only=False)
    if preview.net_loss_vnd:
        return f" Thiệt hại tạm tính, chưa xác nhận đủ: {format_vnd(preview.net_loss_vnd)}."
    return ""


def build_plan(
    transactions: Iterable[Transaction],
    *,
    now: datetime,
    helper_mode: bool = False,
    second_scam_contact: bool = False,
    narrative: NarrativeFacts | None = None,
    previous: Iterable[PlanItem] = (),
) -> list[PlanItem]:
    """Kế hoạch mặc định. Gọi lại mỗi khi có chứng cứ mới.

    Việc đã đánh dấu xong được giữ nguyên. Hạn đã hiện không bị lùi, nhưng được kéo sớm lại
    nếu chứng cứ mới cho thấy hạn đúng sớm hơn.
    """
    require_aware(now)
    txs = list(transactions)
    situations = set(
        detect_situations(
            txs, now=now, helper_mode=helper_mode, second_scam_contact=second_scam_contact, narrative=narrative
        )
    )
    last_out = last_outgoing_at(txs, now=now)
    previous_by_id = {item.id: item for item in previous}
    banks = _own_banks(txs)
    damage_sentence = _damage_sentence(txs)

    items: list[PlanItem] = []
    for template in TEMPLATES:
        if template.only_when is not None and template.only_when not in situations:
            continue
        priority = 1 if template.urgent_when in situations else template.priority
        for bank in banks if template.per_bank else [None]:
            item_id = f"{template.code}:{bank}" if bank else template.code
            old = previous_by_id.get(item_id)
            if old is None and bank and len(banks) == 1:
                # Mục làm khi chưa biết ngân hàng vẫn giữ trạng thái sau khi biết ngân hàng.
                old = previous_by_id.get(f"{template.code}:{UNKNOWN_BANK}")
            detail = template.detail + (damage_sentence if template.code == "call_bank_hotline" else "")
            new_due = _due_at(template.due, now=now, last_out=last_out)
            items.append(
                PlanItem(
                    id=item_id,
                    code=template.code,
                    title=template.title.format(bank="của bạn" if bank == UNKNOWN_BANK else bank),
                    detail=detail,
                    due_at=_earliest(old.due_at, new_due) if old else new_due,
                    priority=priority,
                    done=old.done if old else False,
                )
            )

    far_future = datetime.max.replace(tzinfo=now.tzinfo)
    order = {template.code: index for index, template in enumerate(TEMPLATES)}
    # Cùng mức ưu tiên và cùng hạn thì theo thứ tự mẫu việc (việc chặn thiệt hại trước).
    return sorted(items, key=lambda i: (i.done, i.priority, i.due_at or far_future, order[i.code], i.id))
