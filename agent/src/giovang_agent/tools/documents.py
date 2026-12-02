"""Nội dung hồ sơ (F-06): đơn trình báo gửi công an, đơn đề nghị tra soát gửi ngân hàng, danh mục chứng cứ.

Bố cục theo mẫu thật: đơn trình báo hành vi có dấu hiệu lừa đảo qua mạng (chỉ trình bày sự việc, không kết luận
ai phạm tội, không trích điều luật) và mẫu đề nghị tra soát của ngân hàng (Mẫu 08/TKTC). Mọi câu chữ cố định,
con số, thông tin cá nhân do code điền từ dữ liệu đã xác nhận. Model chỉ viết mục "Diễn biến sự việc".
Đây là bản soạn sẵn để nạn nhân nộp hoặc chép sang mẫu của nơi nhận, không thay mẫu chính thức.
"""

from collections.abc import Iterable
from datetime import datetime

from ..schemas import (
    Bank,
    CaseDocuments,
    CaseState,
    ContactChannel,
    ContactKind,
    Direction,
    DisputeForm,
    DisputeLine,
    DocType,
    EvidenceListItem,
    PoliceReport,
    ReportLine,
    ScamType,
    StatementDoc,
    SuspectAccount,
    SuspectContact,
    Transaction,
    TxRole,
    Victim,
)
from ._time import require_aware, to_vn
from .money import compute_damage, format_vnd, is_fully_confirmed, is_in_case, select_counted, vnd_in_words

NATIONAL_HEADER = ["CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", "Độc lập - Tự do - Hạnh phúc"]
BLANK = "………………"

REPORT_TITLE = "ĐƠN TRÌNH BÁO"
REPORT_SUBJECT = "(V/v: hành vi có dấu hiệu lừa đảo chiếm đoạt tài sản qua mạng)"
REPORT_INTRO = "Tôi xin trình bày sự việc như sau:"
REPORT_REQUESTS = [
    "Tiếp nhận đơn, xác minh và xử lý sự việc theo quy định của pháp luật.",
    "Phối hợp với các ngân hàng liên quan để tạm phong tỏa các tài khoản đã nhận tiền nêu trên.",
    "Hỗ trợ tôi thu hồi số tiền đã mất.",
]
REPORT_COMMITMENT = (
    "Tôi cam đoan những nội dung trình bày trên là đúng sự thật và chịu trách nhiệm trước pháp luật về nội dung "
    "trình báo của mình."
)
ID_COPY = "Bản sao Căn cước công dân của người trình báo"

DISPUTE_TITLE = "ĐƠN ĐỀ NGHỊ TRA SOÁT"
DISPUTE_KIND = "Tra soát"
DISPUTE_REQUEST = (
    "Tôi là chủ tài khoản nêu trên. Các giao dịch nêu trên được thực hiện do tôi bị lừa đảo qua mạng. Đề nghị Quý "
    "Ngân hàng tra soát các giao dịch này, phối hợp với ngân hàng nhận tiền để tạm phong tỏa số tiền còn lại trong "
    "tài khoản nhận và hỗ trợ hoàn trả theo quy định. Tôi cam kết thông tin trên là đúng sự thật."
)
FORM_NOTE = "Bản soạn sẵn từ ứng dụng Giờ Vàng, dùng để nộp kèm hoặc chép sang mẫu đơn của ngân hàng."

BANK_NAMES: dict[Bank, str] = {
    Bank.VCB: "Vietcombank", Bank.BIDV: "BIDV", Bank.CTG: "VietinBank", Bank.AGRIBANK: "Agribank",
    Bank.TCB: "Techcombank", Bank.MBB: "MB", Bank.ACB: "ACB", Bank.VPB: "VPBank", Bank.TPB: "TPBank",
    Bank.STB: "Sacombank", Bank.HDB: "HDBank", Bank.VIB: "VIB", Bank.SHB: "SHB", Bank.EIB: "Eximbank",
    Bank.MSB: "MSB", Bank.OCB: "OCB", Bank.SCB: "SCB", Bank.SEAB: "SeABank", Bank.LPB: "LPBank",
    Bank.NAB: "Nam A Bank", Bank.ABB: "ABBANK", Bank.BAB: "Bac A Bank", Bank.VAB: "VietABank",
    Bank.KLB: "KienlongBank", Bank.NCB: "NCB", Bank.PGB: "PGBank", Bank.SGB: "Saigonbank", Bank.BVB: "BVBank",
    Bank.CAKE: "Cake", Bank.TIMO: "Timo", Bank.MOMO: "MoMo", Bank.ZALOPAY: "ZaloPay", Bank.VNPAY: "VNPAY",
    Bank.VIETTELMONEY: "Viettel Money", Bank.SHOPEEPAY: "ShopeePay",
}
WALLETS = {Bank.MOMO, Bank.ZALOPAY, Bank.VNPAY, Bank.VIETTELMONEY, Bank.SHOPEEPAY}

CHANNEL_LABEL = {
    ContactChannel.ZALO: "Zalo", ContactChannel.TELEGRAM: "Telegram", ContactChannel.FACEBOOK: "Facebook",
    ContactChannel.PHONE_CALL: "cuộc gọi điện thoại", ContactChannel.SMS: "tin nhắn SMS",
    ContactChannel.WEBSITE_APP: "trang web hoặc ứng dụng",
}
SCAM_LABEL = {
    ScamType.TASK: "mời làm nhiệm vụ, cộng tác viên trên mạng",
    ScamType.INVESTMENT: "mời đầu tư",
    ScamType.IMPERSONATION_AUTHORITY: "tự xưng là người của cơ quan công an, viện kiểm sát hoặc tòa án",
    ScamType.IMPERSONATION_BANK: "tự xưng là nhân viên ngân hàng, ví điện tử hoặc nhà mạng",
    ScamType.MISTAKEN_TRANSFER: "báo đã chuyển nhầm tiền",
    ScamType.LOAN: "mời vay tiền",
    ScamType.ROMANCE: "làm quen, hẹn hò",
    ScamType.SHOPPING: "mua bán hàng",
    ScamType.JOB: "tuyển dụng việc làm",
    ScamType.PRIZE: "báo trúng thưởng",
}

_VICTIM_REQUIRED = ("full_name", "id_number", "phone")
_REPORTER_REQUIRED = ("full_name", "date_of_birth", "id_number", "id_issued_on", "id_issued_by", "phone", "address")
_DOC_LABEL = {
    DocType.TRANSFER_RECEIPT: "Ảnh biên lai chuyển tiền",
    DocType.STATEMENT: "Ảnh sao kê tài khoản",
    DocType.CHAT: "Ảnh tin nhắn với người lừa đảo",
    DocType.OTHER: "Ảnh khác",
    None: "Chứng cứ",
}


def bank_name(bank: Bank | None) -> str | None:
    return BANK_NAMES.get(bank) if bank else None


def place_date(place: str | None, now: datetime) -> str:
    """Theo cách ghi ngày trên văn bản hành chính: ngày dưới 10 và tháng 1, 2 thêm số 0."""
    d = to_vn(now)
    month = f"{d.month:02d}" if d.month < 3 else str(d.month)
    return f"{place or BLANK}, ngày {d.day:02d} tháng {month} năm {d.year}"


def _when(tx: Transaction) -> datetime | None:
    return to_vn(tx.occurred_at.value) if tx.occurred_at.confirmed and tx.occurred_at.value else None


def _confirmed(tx: Transaction, name: str):
    field = getattr(tx, name)
    return field.value if field.confirmed else None


def _sort_key(tx: Transaction):
    return (tx.occurred_at.value is None, tx.occurred_at.value or datetime.min.replace(tzinfo=None), tx.id)


def _own_account(victim: Victim, bank: Bank | None) -> str | None:
    return next((a.account_number for a in victim.own_accounts if a.bank == bank), None)


def _recipient(bank: Bank | None) -> str:
    if bank is None or bank is Bank.OTHER:
        return f"Kính gửi: Ngân hàng {BLANK} - Chi nhánh/Phòng giao dịch {BLANK}"
    if bank in WALLETS:
        return f"Kính gửi: {BANK_NAMES[bank]}"
    return f"Kính gửi: Ngân hàng {BANK_NAMES[bank]} - Chi nhánh/Phòng giao dịch {BLANK}"


def build_dispute_forms(transactions: Iterable[Transaction], victim: Victim, *, now: datetime,
                        place: str | None = None) -> list[DisputeForm]:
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
        for tx in sorted((t for t in transfers if (t.own_bank.value if t.own_bank.confirmed else None) == bank),
                         key=_sort_key):
            counterparty_bank = _confirmed(tx, "counterparty_bank")
            line = DisputeLine(
                transaction_id=tx.id,
                occurred_at=_when(tx),
                amount_vnd=tx.amount_vnd.value,
                amount_in_words=vnd_in_words(tx.amount_vnd.value),
                transaction_ref=_confirmed(tx, "transaction_ref"),
                counterparty_account=_confirmed(tx, "counterparty_account"),
                counterparty_bank=counterparty_bank,
                counterparty_bank_name=bank_name(counterparty_bank),
                counterparty_name=_confirmed(tx, "counterparty_name"),
            )
            missing.extend(
                f"{tx.id}.{name}"
                for name in ("occurred_at", "transaction_ref", "counterparty_account", "counterparty_bank")
                if getattr(line, name) is None
            )
            lines.append(line)
        total = sum(line.amount_vnd for line in lines)
        forms.append(
            DisputeForm(
                bank=bank,
                bank_name=bank_name(bank),
                place_date=place_date(place, now),
                title=DISPUTE_TITLE,
                recipient=_recipient(bank),
                victim=victim,
                own_account_number=own_account,
                request_kind=DISPUTE_KIND,
                lines=lines,
                total_vnd=total,
                total_in_words=vnd_in_words(total),
                request=DISPUTE_REQUEST,
                note=FORM_NOTE,
                signer_label="CHỦ TÀI KHOẢN",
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


def _span(times: list[datetime]) -> str | None:
    if not times:
        return None
    first, last = min(times), max(times)
    if first == last:
        return f"lúc {first:%H:%M} ngày {first:%d/%m/%Y}"
    if first.date() == last.date():
        return f"từ {first:%H:%M} đến {last:%H:%M} ngày {first:%d/%m/%Y}"
    return f"từ {first:%H:%M} ngày {first:%d/%m/%Y} đến {last:%H:%M} ngày {last:%d/%m/%Y}"


def _counted_out(state: CaseState) -> list[Transaction]:
    counted, _ = select_counted(state.transactions, confirmed_only=True)
    return sorted((tx for tx in counted if tx.direction.value == Direction.OUT), key=_sort_key)


def template_statement(state: CaseState) -> StatementDoc:
    """Mục "Diễn biến sự việc" khi model lỗi. Chỉ dùng enum và dữ liệu đã xác nhận; bảng giao dịch in riêng."""
    narrative = state.narrative
    channel = CHANNEL_LABEL.get(narrative.channel) if narrative else None
    scam = SCAM_LABEL.get(narrative.scam_type) if narrative else None
    first = "Tôi bị một người lạ liên hệ" + (f" qua {channel}" if channel else "") + (f", {scam}" if scam else "") + "."
    outs = _counted_out(state)
    span = _span([t for t in (_when(tx) for tx in outs) if t])
    damage = compute_damage(state.transactions, confirmed_only=True)
    if outs:
        second = f"Theo hướng dẫn của người này, tôi đã chuyển tiền {len(outs)} lần" + (f", {span}" if span else "")
        second += f", tổng cộng {format_vnd(damage.total_out_vnd)}."
        if damage.total_in_vnd:
            second += f" Tôi được chuyển lại {format_vnd(damage.total_in_vnd)}."
        second += f" Số tiền thiệt hại là {format_vnd(damage.net_loss_vnd)}. Chi tiết từng giao dịch ở bảng dưới đây."
    else:
        second = "Chưa có giao dịch nào được xác nhận."
    return StatementDoc(paragraphs=[first, second], source="template")


def helper_note(state: CaseState) -> str | None:
    """F-14: người thân làm hộ được ghi rõ trong hồ sơ."""
    helper = state.helper
    if helper is None:
        return None
    note = f"Hồ sơ này do {helper.full_name} ({helper.relationship}) hỗ trợ lập thay tôi"
    return note + (f", số điện thoại liên hệ {helper.phone}." if helper.phone else ".")


def build_police_report(state: CaseState, *, now: datetime, narrative: StatementDoc | None = None,
                        evidence_list: list[EvidenceListItem] | None = None) -> PoliceReport:
    """Đơn trình báo gửi công an. Chỉ mục diễn biến (`narrative`) do model viết."""
    victim, filing = state.victim, state.filing
    counted, _ = select_counted(state.transactions, confirmed_only=True)
    counted = sorted(counted, key=_sort_key)
    damage = compute_damage(state.transactions, confirmed_only=True)

    accounts: dict[tuple[str, Bank | None], SuspectAccount] = {}
    for tx in counted:
        account = _confirmed(tx, "counterparty_account")
        if tx.direction.value != Direction.OUT or not account:
            continue
        key = (account, _confirmed(tx, "counterparty_bank"))
        found = accounts.get(key)
        if found is None:
            accounts[key] = SuspectAccount(account_number=account, bank=key[1], bank_name=bank_name(key[1]),
                                           account_name=_confirmed(tx, "counterparty_name"),
                                           received_vnd=tx.amount_vnd.value)
        else:
            found.received_vnd += tx.amount_vnd.value
            found.account_name = found.account_name or _confirmed(tx, "counterparty_name")
    known = {a for a, _ in accounts}
    contacts = list({(c.kind, c.value.value): SuspectContact(kind=c.kind, value=c.value.value, evidence_id=e.id)
                     for e in state.evidence for c in e.contacts
                     if c.value.value and c.value.value not in known}.values())

    narrative_facts = state.narrative
    summary = []
    channel = CHANNEL_LABEL.get(narrative_facts.channel) if narrative_facts else None
    if channel:
        summary.append(f"Kênh bị liên lạc: {channel}.")
    outs = [tx for tx in counted if tx.direction.value == Direction.OUT]
    span = _span([t for t in (_when(tx) for tx in outs) if t])
    if outs:
        summary.append(f"Số lần chuyển tiền: {len(outs)}" + (f", {span}" if span else "") + ".")

    missing = [f"victim.{name}" for name in _REPORTER_REQUIRED if getattr(victim, name) is None]
    if filing.police_unit is None:
        missing.append("filing.police_unit")
    attachments = [item.description for item in (evidence_list if evidence_list is not None else build_evidence_list(state))]
    return PoliceReport(
        national_header=NATIONAL_HEADER,
        place_date=place_date(filing.place, now),
        title=REPORT_TITLE,
        subject=REPORT_SUBJECT,
        recipient=f"Kính gửi: {filing.police_unit or 'Công an ' + BLANK}",
        reporter=victim,
        helper_note=helper_note(state),
        contact_summary=summary,
        suspect_accounts=list(accounts.values()),
        suspect_contacts=contacts,
        narrative_intro=REPORT_INTRO,
        narrative=narrative or template_statement(state),
        transactions=[
            ReportLine(
                transaction_id=tx.id,
                occurred_at=_when(tx),
                direction=tx.direction.value,
                amount_vnd=tx.amount_vnd.value,
                own_bank=_confirmed(tx, "own_bank"),
                counterparty_account=_confirmed(tx, "counterparty_account"),
                counterparty_bank=_confirmed(tx, "counterparty_bank"),
                transaction_ref=_confirmed(tx, "transaction_ref"),
            )
            for tx in counted
        ],
        total_out_vnd=damage.total_out_vnd,
        total_in_vnd=damage.total_in_vnd,
        net_loss_vnd=damage.net_loss_vnd,
        net_loss_in_words=vnd_in_words(damage.net_loss_vnd),
        attachments=[*attachments, ID_COPY],
        requests=REPORT_REQUESTS,
        commitment=REPORT_COMMITMENT,
        signer_label="NGƯỜI TRÌNH BÁO",
        signer_name=victim.full_name,
        missing=missing,
    )


def build_documents(state: CaseState, *, now: datetime, statement: StatementDoc | None = None) -> CaseDocuments:
    """Hồ sơ đầy đủ. `statement` là mục diễn biến do LLM viết; không có thì dùng mẫu."""
    require_aware(now)
    forms = build_dispute_forms(state.transactions, state.victim, now=now, place=state.filing.place)
    evidence = build_evidence_list(state)
    return CaseDocuments(
        generated_at=to_vn(now),
        confirmed_loss_vnd=compute_damage(state.transactions, confirmed_only=True).net_loss_vnd,
        police_report=build_police_report(state, now=now, narrative=statement, evidence_list=evidence),
        dispute_forms=forms,
        helper=state.helper,
        evidence_list=evidence,
        # Thiếu mã giao dịch, số tài khoản hay CCCD vẫn in được (nạn nhân bổ sung tay); `missing` để nhắc.
        ready=is_fully_confirmed(state.transactions) and bool(forms),
    )


# ---------------------------------------------------------------------------
# Bản in dạng chữ: để xem nhanh và làm bản tham chiếu khi B dựng PDF
# ---------------------------------------------------------------------------

_DIRECTION_LABEL = {Direction.OUT: "Chuyển đi", Direction.IN: "Nhận lại"}
CONTACT_LABEL = {ContactKind.PHONE: "Số điện thoại", ContactKind.LINK: "Đường link",
                 ContactKind.HANDLE: "Tài khoản mạng xã hội", ContactKind.ACCOUNT: "Số tài khoản"}


def _d(value) -> str:
    return value.strftime("%d/%m/%Y") if value else BLANK


def _t(value: datetime | None) -> str:
    return value.strftime("%H:%M ngày %d/%m/%Y") if value else BLANK


def _bank(code: Bank | None) -> str:
    return bank_name(code) or BLANK


def _reporter_lines(v: Victim) -> list[str]:
    return [
        f"Tôi tên là: {v.full_name or BLANK}",
        f"Ngày sinh: {_d(v.date_of_birth)}",
        f"Số CCCD/CMND: {v.id_number or BLANK}, cấp ngày {_d(v.id_issued_on)}, nơi cấp {v.id_issued_by or BLANK}",
        f"Nơi cư trú: {v.address or BLANK}",
        f"Số điện thoại: {v.phone or BLANK}" + (f", email: {v.email}" if v.email else ""),
    ]


def report_text(r: PoliceReport) -> str:
    out = [*r.national_header, "", r.place_date, "", r.title, r.subject, "", r.recipient, "", *_reporter_lines(r.reporter)]
    if r.helper_note:
        out.append(r.helper_note)
    out += ["", "1. Thông tin chung", *(f"- {line}" for line in r.contact_summary or ["Chưa rõ kênh liên lạc."])]
    out += ["", "2. Thông tin đối tượng (nếu biết)"]
    out += [f"- Tài khoản {a.account_number} tại {_bank(a.bank)}, tên tài khoản {a.account_name or BLANK}, "
            f"đã nhận {format_vnd(a.received_vnd)}" for a in r.suspect_accounts]
    out += [f"- {CONTACT_LABEL[c.kind]}: {c.value} (đọc từ ảnh, cần kiểm lại)" for c in r.suspect_contacts]
    if not r.suspect_accounts and not r.suspect_contacts:
        out.append("- Chưa rõ.")
    out += ["", "3. Diễn biến sự việc", r.narrative_intro, *r.narrative.paragraphs]
    out += ["", "4. Các giao dịch và thiệt hại"]
    out += [f"- {_t(line.occurred_at)}: {_DIRECTION_LABEL[line.direction]} {format_vnd(line.amount_vnd)}, "
            f"tài khoản {line.counterparty_account or BLANK} ({_bank(line.counterparty_bank)}), "
            f"mã giao dịch {line.transaction_ref or BLANK}" for line in r.transactions]
    out.append(f"Tổng đã chuyển {format_vnd(r.total_out_vnd)}, đã nhận lại {format_vnd(r.total_in_vnd)}, "
               f"thiệt hại {format_vnd(r.net_loss_vnd)} (bằng chữ: {r.net_loss_in_words}).")
    out += ["", "5. Tài liệu kèm theo", *(f"- {a}" for a in r.attachments)]
    out += ["", "6. Đề nghị", *(f"- {q}" for q in r.requests)]
    out += ["", r.commitment, "", r.signer_label, "(Ký và ghi rõ họ tên)", r.signer_name or ""]
    return "\n".join(out).rstrip()


def dispute_text(f: DisputeForm) -> str:
    v = f.victim
    out = [*NATIONAL_HEADER, "", f.place_date, "", f.title, "", f.recipient, "",
           f"Chủ tài khoản: {v.full_name or BLANK}",
           f"Số tài khoản: {f.own_account_number or BLANK}",
           f"Số CCCD/CMND: {v.id_number or BLANK}, cấp ngày {_d(v.id_issued_on)}, nơi cấp {v.id_issued_by or BLANK}",
           f"Địa chỉ: {v.address or BLANK}",
           f"Số điện thoại: {v.phone or BLANK}" + (f", email: {v.email}" if v.email else ""),
           "", f"1. Loại đề nghị: {f.request_kind}", "", "2. Thông tin giao dịch"]
    for i, line in enumerate(f.lines, start=1):
        out += [f"Giao dịch {i}: chuyển tiền",
                f"- Số giao dịch: {line.transaction_ref or BLANK}",
                f"- Số tiền: {format_vnd(line.amount_vnd)} ({line.amount_in_words})",
                f"- Thời gian: {_t(line.occurred_at)}",
                f"- Người thụ hưởng: {line.counterparty_name or BLANK}",
                f"- Số tài khoản thụ hưởng: {line.counterparty_account or BLANK} tại {line.counterparty_bank_name or BLANK}"]
    out += [f"Tổng số tiền: {format_vnd(f.total_vnd)} ({f.total_in_words})", "", "3. Nội dung đề nghị", f.request,
            "", f.signer_label, "(Ký và ghi rõ họ tên)", v.full_name or "", "", f.note]
    return "\n".join(out).rstrip()
