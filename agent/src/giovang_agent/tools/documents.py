"""Nội dung hồ sơ (F-06): đơn tra soát, danh mục chứng cứ, tường trình mẫu.

Đơn tra soát chỉ dùng dữ liệu đã xác nhận và do code điền, không có chữ do model viết.
Đây là mẫu chung để nạn nhân chép sang mẫu đơn của ngân hàng hoặc nộp kèm, không thay
mẫu đơn chính thức của ngân hàng nào.
"""

from collections.abc import Iterable
from datetime import datetime

from ..schemas import (
    Bank,
    CaseDocuments,
    CaseState,
    Direction,
    DisputeForm,
    DisputeLine,
    DocType,
    EvidenceListItem,
    StatementDoc,
    Transaction,
    TxRole,
    Victim,
)
from ._time import require_aware, to_vn
from .money import compute_damage, format_vnd, is_fully_confirmed, is_in_case, select_counted

DISPUTE_REQUEST = (
    "Tôi bị lừa đảo chuyển tiền qua mạng. Đề nghị ngân hàng tra soát các giao dịch dưới đây, "
    "phối hợp với ngân hàng nhận để tạm phong tỏa số tiền còn lại trong tài khoản nhận, và hỗ trợ "
    "hoàn trả theo quy định. Tôi cam kết thông tin trên là đúng sự thật."
)
FORM_NOTE = "Bản soạn sẵn từ ứng dụng Giờ Vàng, dùng để chép sang hoặc nộp kèm mẫu đơn của ngân hàng."

_VICTIM_REQUIRED = ("full_name", "id_number", "phone")
_DOC_LABEL = {
    DocType.TRANSFER_RECEIPT: "Ảnh biên lai chuyển tiền",
    DocType.STATEMENT: "Ảnh sao kê tài khoản",
    DocType.CHAT: "Ảnh tin nhắn với người lừa đảo",
    DocType.OTHER: "Ảnh khác",
    None: "Chứng cứ",
}


def _own_account(victim: Victim, bank: Bank | None) -> str | None:
    return next((a.account_number for a in victim.own_accounts if a.bank == bank), None)


def build_dispute_forms(transactions: Iterable[Transaction], victim: Victim) -> list[DisputeForm]:
    """Mỗi ngân hàng của nạn nhân một đơn, gồm các lần chuyển cho kẻ lừa đã được xác nhận."""
    counted, _ = select_counted(transactions, confirmed_only=True)
    transfers = [tx for tx in counted if tx.direction.value == Direction.OUT and tx.role.value == TxRole.SCAM_TRANSFER]
    banks: list[Bank | None] = list(dict.fromkeys(tx.own_bank.value if tx.own_bank.confirmed else None for tx in transfers))
    forms = []
    for bank in banks:
        lines = []
        missing = [f"victim.{name}" for name in _VICTIM_REQUIRED if getattr(victim, name) is None]
        own_account = _own_account(victim, bank)
        if bank is None:
            missing.append("own_bank")
        elif own_account is None:
            missing.append("victim.own_accounts")
        for tx in sorted(
            (t for t in transfers if (t.own_bank.value if t.own_bank.confirmed else None) == bank),
            key=lambda t: (t.occurred_at.value is None, t.occurred_at.value or datetime.min.replace(tzinfo=None), t.id),
        ):
            def confirmed(name: str):
                field = getattr(tx, name)
                return field.value if field.confirmed else None

            line = DisputeLine(
                transaction_id=tx.id,
                occurred_at=to_vn(tx.occurred_at.value) if tx.occurred_at.confirmed and tx.occurred_at.value else None,
                amount_vnd=tx.amount_vnd.value,
                transaction_ref=confirmed("transaction_ref"),
                counterparty_account=confirmed("counterparty_account"),
                counterparty_bank=confirmed("counterparty_bank"),
                counterparty_name=confirmed("counterparty_name"),
            )
            missing.extend(
                f"{tx.id}.{name}"
                for name in ("occurred_at", "transaction_ref", "counterparty_account", "counterparty_bank")
                if getattr(line, name) is None
            )
            lines.append(line)
        forms.append(
            DisputeForm(
                bank=bank,
                victim=victim,
                own_account_number=own_account,
                lines=lines,
                total_vnd=sum(line.amount_vnd for line in lines),
                missing=missing,
            )
        )
    return forms


def build_evidence_list(state: CaseState) -> list[EvidenceListItem]:
    """Danh mục chứng cứ. Mô tả do code viết, không chép chữ trong ảnh."""
    items = []
    by_evidence: dict[str, list[Transaction]] = {}
    for tx in state.transactions:
        for evidence_id in tx.source_image_ids:
            by_evidence.setdefault(evidence_id, []).append(tx)
    for index, evidence in enumerate(state.evidence, start=1):
        label = _DOC_LABEL.get(evidence.doc_type, "Chứng cứ")
        amounts = [
            format_vnd(tx.amount_vnd.value)
            for tx in by_evidence.get(evidence.id, [])
            if tx.amount_vnd.confirmed and tx.amount_vnd.value and is_in_case(tx)
        ]
        description = f"{label}" + (f", giao dịch {', '.join(amounts)}" if amounts else "")
        items.append(EvidenceListItem(index=index, evidence_id=evidence.id, doc_type=evidence.doc_type, description=description))
    return items


def template_statement(state: CaseState) -> StatementDoc:
    """Tường trình mẫu khi model lỗi. Chỉ dùng dữ liệu đã xác nhận."""
    victim = state.victim
    damage = compute_damage(state.transactions, confirmed_only=True)
    counted, _ = select_counted(state.transactions, confirmed_only=True)
    lines = []
    for tx in sorted(counted, key=lambda t: (t.occurred_at.value is None, t.occurred_at.value or state.created_at)):
        when = to_vn(tx.occurred_at.value).strftime("%H:%M ngày %d/%m/%Y") if tx.occurred_at.confirmed and tx.occurred_at.value else "chưa rõ giờ"
        verb = "chuyển" if tx.direction.value == Direction.OUT else "nhận lại"
        account = tx.counterparty_account.value if tx.counterparty_account.confirmed and tx.counterparty_account.value else "chưa rõ"
        lines.append(f"- {when}: {verb} {format_vnd(tx.amount_vnd.value)}, tài khoản {account}.")
    name = victim.full_name or "Tôi"
    paragraphs = [
        f"{name} trình bày sự việc bị lừa đảo chuyển tiền như sau.",
        "Các giao dịch liên quan:\n" + "\n".join(lines) if lines else "Chưa có giao dịch nào được xác nhận.",
        f"Tổng số tiền đã chuyển {format_vnd(damage.total_out_vnd)}, đã nhận lại {format_vnd(damage.total_in_vnd)}, "
        f"thiệt hại {format_vnd(damage.net_loss_vnd)}.",
        "Tôi đề nghị cơ quan chức năng xem xét, xác minh và xử lý theo quy định.",
    ]
    note = helper_note(state)
    if note:
        paragraphs.insert(-1, note)
    return StatementDoc(paragraphs=paragraphs, source="template")


def helper_note(state: CaseState) -> str | None:
    """F-14: người thân làm hộ được ghi rõ trong hồ sơ."""
    helper = state.helper
    if helper is None:
        return None
    note = f"Hồ sơ này do {helper.full_name} ({helper.relationship}) hỗ trợ lập thay tôi"
    return note + (f", số điện thoại liên hệ {helper.phone}." if helper.phone else ".")


def build_documents(state: CaseState, *, now: datetime, statement: StatementDoc | None = None) -> CaseDocuments:
    """Hồ sơ đầy đủ. `statement` do LLM viết; không có thì dùng mẫu."""
    require_aware(now)
    forms = build_dispute_forms(state.transactions, state.victim)
    return CaseDocuments(
        generated_at=to_vn(now),
        confirmed_loss_vnd=compute_damage(state.transactions, confirmed_only=True).net_loss_vnd,
        dispute_forms=forms,
        statement=statement or template_statement(state),
        helper=state.helper,
        evidence_list=build_evidence_list(state),
        # Thiếu mã giao dịch, số tài khoản hay CCCD vẫn in được (nạn nhân bổ sung tay); `missing` để nhắc.
        ready=is_fully_confirmed(state.transactions) and bool(forms),
    )
