"""Giao diện thử theo góc nhìn nạn nhân (mẫu cho C). KHÔNG phải sản phẩm, không deploy.

    cd agent
    .venv\\Scripts\\python -m pip install -e ".[devui]"
    .venv\\Scripts\\streamlit run devui\\app.py

Ba màn cho nạn nhân: Làm ngay -> Gửi ảnh (AI đọc, hỏi, bạn xác nhận) -> Việc cần làm và hồ sơ.
Mục phụ: Kiểm tra tin nhắn, Bàn điều tra (cho nhân viên). Gọi model thật theo agent/.env,
trần riêng 0,50 USD/ngày, sổ chi tiêu ở eval/results/devui-usage.jsonl.
"""

import hashlib
import json
import math
import os
import re
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

import streamlit as st
from pydantic import ValidationError

from giovang_agent.config import load_env

load_env()

from giovang_agent.checker import check_message  # noqa: E402
from giovang_agent.cluster import case_from_state, cluster_facts, group_cases, summarize_cluster  # noqa: E402
from giovang_agent.evals.reader_eval import load_case  # noqa: E402
from giovang_agent.llm import Budget, default_client  # noqa: E402
from giovang_agent.orchestrator import advance, case_view, prepare_documents  # noqa: E402
from giovang_agent.reader import CaseImage, CaseText  # noqa: E402
from giovang_agent.config import model_for  # noqa: E402
from giovang_agent.knowledge import source_refs  # noqa: E402
from giovang_agent.llm.pricing import get_model  # noqa: E402
from giovang_agent.schemas import (  # noqa: E402
    BANK_NAMES,
    COUNTED_ROLES,
    VN_TZ,
    Bank,
    CaseState,
    Direction,
    DocType,
    DoubtReason,
    Evidence,
    Filing,
    Helper,
    OwnAccount,
    RiskLevel,
    TxRole,
    Victim,
)
from giovang_agent.tools import (  # noqa: E402
    build_plan,
    build_timeline,
    case_facts,
    last_outgoing_at,
    compute_damage,
    dispute_text,
    format_vnd,
    is_fully_confirmed,
    report_text,
    urgency_score,
)
from giovang_agent.tools.money import is_in_case  # noqa: E402
from giovang_agent.tools._time import GOLDEN_WINDOW  # noqa: E402
from giovang_agent.tools.plan import CORE_TASKS  # noqa: E402

AGENT = Path(__file__).resolve().parent.parent
SAMPLE_CLOCK = datetime(2026, 11, 29, 15, 0, tzinfo=VN_TZ)
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}
BANKS = [b.value for b in Bank]


def bank_label(code: str | None) -> str:
    return BANK_NAMES.get(Bank(code), code) if code and code != "OTHER" else ("ngân hàng khác" if code else "")
CARD_FIELDS = ("amount_vnd", "occurred_at", "counterparty_account", "counterparty_bank", "transaction_ref", "own_bank")
LABEL = {"direction": "Chiều tiền", "amount_vnd": "Số tiền", "occurred_at": "Thời gian",
         "transaction_ref": "Mã giao dịch", "own_bank": "Ngân hàng của bạn",
         "counterparty_account": "Số tài khoản nhận", "counterparty_bank": "Ngân hàng nhận", "role": "Khoản này"}
RISK_TEXT = {RiskLevel.HIGH: "Nguy hiểm, rất có thể là lừa đảo", RiskLevel.MEDIUM: "Đáng ngờ, cần cẩn thận",
             RiskLevel.LOW: "Chưa thấy dấu hiệu lừa đảo rõ ràng"}
CATEGORY_TEXT = {"withdrawal_fee": "đòi nộp phí để rút tiền", "recovery_service": "hứa lấy lại tiền đã mất",
                 "refund_other_account": "chuyển nhầm, đòi hoàn sang tài khoản khác",
                 "impersonation": "giả làm người khác (người quen, cơ quan, ngân hàng)",
                 "otp_or_credentials": "đòi mã OTP, mật khẩu", "phishing_link": "đường link giả",
                 "fake_loan": "cho vay giả", "prize": "trúng thưởng giả", "task_or_job": "việc làm, nhiệm vụ cần đặt cọc",
                 "investment": "mời đầu tư", "shopping": "mua bán, đặt cọc"}

st.set_page_config(page_title="Giờ Vàng", page_icon="🕐", layout="centered")


@st.cache_resource
def client():
    return default_client()


@st.cache_resource
def budget():
    daily = float(os.environ.get("GIOVANG_DAILY_BUDGET_USD") or 2.0)
    return Budget(daily_usd=daily, max_calls_per_case=40, log_path=AGENT / "eval" / "results" / "devui-usage.jsonl")


ss = st.session_state
for key, value in {"state": None, "images": {}, "texts": [], "log": [], "sample": False, "start": None,
                   "screen": "now", "approved": set(), "chat_verdicts": {}, "summaries": {}, "docs": None, "editing": None}.items():
    ss.setdefault(key, value)


# ---------------------------------------------------------------------------
# Tiện ích
# ---------------------------------------------------------------------------


def now() -> datetime:
    real = datetime.now(VN_TZ)
    return SAMPLE_CLOCK + (real - ss.start) if ss.sample else real


def when(moment) -> str:
    return moment.astimezone(VN_TZ).strftime("%H:%M ngày %d/%m/%Y") if moment else "chưa rõ giờ"


def digits(raw: str) -> str:
    return "".join(ch for ch in raw if ch.isdigit())


def source_line(sources, *, show: int = 2) -> str:
    """ " · Nguồn: [Công an TP Hà Nội](link), [Ngân hàng Nhà nước](link) và 1 nguồn khác" (tên ngắn, tối đa 2)."""
    if not sources:
        return ""
    by_name: dict[str, object] = {}
    for s in sources:  # mỗi cơ quan một lần, theo thứ tự xuất hiện đầu tiên
        by_name.setdefault(s.label or s.org, s)
    unique = list(by_name.values())
    shown = ", ".join(f"[{s.label or s.org}]({s.url})" for s in unique[:show])
    more = f" và {len(unique) - show} nguồn khác" if len(unique) > show else ""
    return f" · Nguồn: {shown}{more}"


def elapsed_text(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} phút"
    if minutes < 24 * 60:
        return f"{minutes // 60} giờ {minutes % 60} phút" if minutes % 60 else f"{minutes // 60} giờ"
    return f"{minutes // (24 * 60)} ngày"


def due_text(due, current) -> str:
    """Hạn theo kiểu người đang hoảng đọc được: "còn 12 phút", "đã quá hạn". Làm tròn lên như đồng hồ đếm ngược:
    còn 30 giây vẫn là "còn 1 phút", chưa phải quá hạn."""
    seconds = (due - current).total_seconds()
    if seconds <= 0:
        return "đã quá hạn"
    return f"còn {elapsed_text(math.ceil(seconds / 60))}"


def phone_digits(raw: str) -> str:
    raw = raw.strip()
    return ("+" if raw.startswith("+") else "") + digits(raw)


_UNITS = {"k": 1_000, "nghìn": 1_000, "nghin": 1_000, "ngàn": 1_000, "ngan": 1_000,
          "tr": 1_000_000, "triệu": 1_000_000, "trieu": 1_000_000, "củ": 1_000_000, "cu": 1_000_000,
          "tỷ": 1_000_000_000, "tỉ": 1_000_000_000, "ty": 1_000_000_000, "ti": 1_000_000_000}
_CURRENCY = re.compile(r"\s*(?:vnđ|vnd|đồng|dong|đ|d)\s*$")
_PART = re.compile(r"(\d+(?:[.,]\d+)?)\s*(" + "|".join(sorted(_UNITS, key=len, reverse=True)) + r")(?![a-zà-ỹ])")


def parse_amount(raw: str) -> int:
    """Số tiền người dùng gõ: "5000000", "5.000.000", "5tr", "1,5 triệu", "500k", "5 trieu", "1 triệu 200 nghìn".

    Chỉ nhận khi đọc được TOÀN BỘ chuỗi. Dạng dễ nhầm thì báo lỗi để người dùng gõ lại: số lẻ thập phân
    ("12,000,000.00"), "1,5" không có đơn vị, "5 triệu rưỡi", "2tr5".
    """
    text = _CURRENCY.sub("", raw.strip().lower())
    if re.fullmatch(r"\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*|\d+", text):
        return int(digits(text))  # 5000000, 5.000.000, 5,000,000 (cùng một dấu ngăn nghìn)
    total, end, last_unit = 0, 0, None
    for m in _PART.finditer(text):
        if text[end:m.start()].strip():
            raise ValueError("amount")  # có chữ không hiểu được giữa các phần
        unit = _UNITS[m.group(2)]
        if last_unit is not None and unit >= last_unit:
            raise ValueError("amount")  # "5 nghìn 2 triệu": thứ tự lạ
        total += round(float(m.group(1).replace(",", ".")) * unit)
        end, last_unit = m.end(), unit
    if last_unit is None or text[end:].strip():
        raise ValueError("amount")  # "1,5", "5 triệu rưỡi", "2tr5"
    return total


def run(event: dict, *, use_model: bool = True, **kwargs):
    """Gọi agent, hiện từng bước bằng lời thường như màn "Đang xử lý"."""
    with st.status("Mình đang xem chứng cứ của bạn...", expanded=True) as box:
        result = advance(ss.state, event, now=now(), client=client() if use_model else None, budget=budget(),
                         on_event=lambda e: box.write(f"• {e.message}"), images=list(ss.images.values()),
                         texts=ss.texts, **kwargs)
        box.update(label="Xong", state="complete", expanded=False)
    ss.state = result.state
    ss.log += [e.message for e in result.events]
    ss.docs = None
    return result


def add_image(data: bytes, mime: str) -> str:
    eid = f"img-{len(ss.images) + len(ss.texts) + 1}"
    ss.images[eid] = CaseImage(image_id=eid, data=data, mime=mime)
    ss.state = ss.state.model_copy(update={"evidence": [*ss.state.evidence, Evidence(
        id=eid, kind="image", sha256=hashlib.sha256(data).hexdigest(), mime=mime, size_bytes=len(data))]})
    return eid


def replace_tx(tx):
    ss.state = ss.state.model_copy(update={"transactions": [tx if t.id == tx.id else t for t in ss.state.transactions]})


def set_field(tx, name, value, *, confirmed=True):
    field = getattr(tx, name)
    update = {"value": value, "confirmed": confirmed}
    if value != field.value:
        update |= {"edited_by_user": True, "source_image_id": None}
    return tx.model_copy(update={name: field.model_copy(update=update)})


def parse(name: str, raw: str):
    raw = (raw or "").strip()
    if not raw:
        return None
    if name == "amount_vnd":
        return parse_amount(raw)
    if name == "direction":
        return Direction(raw)
    if name == "occurred_at":
        return datetime.strptime(raw, "%H:%M %d/%m/%Y").replace(tzinfo=VN_TZ)
    if name in ("own_bank", "counterparty_bank"):
        return Bank(raw)
    if name == "counterparty_account":
        return digits(raw) or None
    return raw


def counted_role(tx) -> TxRole:
    return TxRole.SCAM_TRANSFER if tx.direction.value == Direction.OUT else TxRole.BAIT_RECEIVED


def confirm(tx, *, counted: bool):
    """Nút "Đúng"/"Không tính": xác nhận các trường đang hiện, đóng câu hỏi còn mở của giao dịch này."""
    for name in ("direction", *CARD_FIELDS, "counterparty_name", "memo"):
        tx = set_field(tx, name, getattr(tx, name).value)
    tx = set_field(tx, "role", counted_role(tx) if counted else TxRole.UNRELATED)
    replace_tx(tx)
    for q in [q for q in ss.state.questions if tx.id in q.transaction_ids and not q.answered and not q.skipped]:
        run({"type": "question_answered", "question_id": q.id, "skipped": True}, use_model=False)
    run({"type": "fields_confirmed", "transaction_ids": [tx.id]}, use_model=False)


def field_box(name, current, key):
    if name in ("own_bank", "counterparty_bank"):
        options = [""] + BANKS
        return st.selectbox(LABEL[name], options, index=options.index(current.value) if current else 0, key=key,
                            format_func=lambda v: bank_label(v) or "chưa rõ")
    if name == "direction":
        options = ["out", "in"]
        return st.radio(LABEL[name], options, horizontal=True, key=key,
                        index=1 if current == Direction.IN else 0,
                        format_func=lambda v: "Tôi chuyển đi" if v == "out" else "Tôi nhận về")
    if name == "occurred_at":
        return st.text_input(LABEL[name] + " (vd 14:48 29/11/2026)", value=when(current) if current else "",
                             key=key).replace("ngày ", "")
    if name == "amount_vnd":
        return st.text_input(LABEL[name] + " (vd 1500000 hoặc 1,5 triệu)",
                             value=f"{current:,}".replace(",", ".") if current else "", key=key)
    return st.text_input(LABEL[name], value=current or "", key=key)


# ---------------------------------------------------------------------------
# Thanh bên
# ---------------------------------------------------------------------------

st.sidebar.title("🕐 Giờ Vàng")
section = st.sidebar.radio("Màn hình", ["Tôi vừa bị lừa", "Kiểm tra tin nhắn", "Bàn điều tra (nhân viên)"],
                           label_visibility="collapsed")
st.sidebar.divider()
if ss.state is not None:
    st.sidebar.caption(f"Đồng hồ: {when(now())}" + (" (ca mẫu)" if ss.sample else ""))
    if st.sidebar.button("Xóa vụ này và dữ liệu"):
        for key in ("state", "docs", "editing"):
            ss[key] = None
        ss.images, ss.texts, ss.log, ss.screen = {}, [], [], "now"
        st.rerun()
st.sidebar.caption(f"Chi phí AI hôm nay: {budget().spent_today():.3f} USD")
dev = st.sidebar.toggle("Xem AI thấy gì", help="Cho người tò mò: dữ liệu agent dùng để ra quyết định")


# ---------------------------------------------------------------------------
# Màn 1: Làm ngay
# ---------------------------------------------------------------------------

def screen_now():
    st.title("Vừa chuyển tiền cho kẻ lừa?")
    st.markdown("**30 phút đầu khi nghi bị lừa là \"khung giờ vàng\".** Cần nhanh chóng khóa thẻ ngân hàng, đổi mật "
                "khẩu, gỡ ứng dụng lạ và báo công an.")
    st.caption(source_line(source_refs(["K-60"])).strip())
    st.markdown("Càng báo sớm, khả năng phong tỏa càng cao; thời gian cứu giao dịch nhiều khi chỉ tính bằng giờ.")
    st.caption(source_line(source_refs(["K-53"])).strip())
    st.markdown("Đã quá 30 phút vẫn làm ngay 4 việc dưới đây. Trong lúc đó, gửi ảnh chụp giao dịch để Giờ Vàng soạn "
                "sẵn hồ sơ nộp ngân hàng và công an.")
    st.caption("Chưa chuyển tiền mà nghi bị lừa? Chọn **Kiểm tra tin nhắn** ở thanh bên trái.")
    for i, task in enumerate(CORE_TASKS, start=1):
        with st.container(border=True):
            st.markdown(f"**{i}. {task.title.format(bank='ngân hàng của bạn')}**")
            st.caption(task.detail + source_line(source_refs(task.cards, for_plan=True)))
    c1, c2 = st.columns(2)
    if c1.button("Gửi ảnh để soạn hồ sơ →", type="primary", width="stretch"):
        ss.screen = "upload"
        st.rerun()
    if c2.button("Xem ca mẫu chị Lan", width="stretch"):
        ss.screen, ss.sample = "upload", True
        st.rerun()


# ---------------------------------------------------------------------------
# Màn 2: Gửi ảnh, AI đọc, bạn xác nhận
# ---------------------------------------------------------------------------

FORM_FIELD = {"full_name": "Họ tên", "id_number": "CCCD", "phone": "Số điện thoại", "email": "Email",
              "address": "Nơi cư trú", "id_issued_by": "Nơi cấp", "account_number": "Số tài khoản",
              "relationship": "Quan hệ", "police_unit": "Nộp đơn trình báo tại", "place": "Địa danh"}


def upload_form():
    st.title("Gửi ảnh giao dịch")
    st.caption("Ảnh biên lai, thông báo biến động số dư, sao kê hoặc tin nhắn với kẻ lừa. PNG hoặc JPG, tối đa 10 ảnh.")
    with st.form("new"):
        sample = st.checkbox("Dùng ảnh mẫu của ca chị Lan", value=ss.sample)
        files = st.file_uploader("Chọn ảnh", type=["png", "jpg", "jpeg"], accept_multiple_files=True)
        pasted = st.text_area("Hoặc dán tin nhắn ngân hàng (không bắt buộc)")
        story = st.text_area("Kể ngắn chuyện đã xảy ra (không bắt buộc)",
                             placeholder="Ví dụ: ai liên lạc với bạn, qua đâu, họ nói gì để bạn chuyển tiền")
        with st.expander("Thông tin in vào đơn (không bắt buộc; bỏ trống thì đơn chừa chỗ để bạn viết tay)"):
            c1, c2, c3 = st.columns(3)
            name, id_number, phone = c1.text_input("Họ tên"), c2.text_input("CCCD"), c3.text_input("Số điện thoại")
            d1, d2, d3 = st.columns(3)
            birth = d1.date_input("Ngày sinh", value=None, min_value=date(1920, 1, 1), max_value=date.today(),
                                  format="DD/MM/YYYY")
            issued_on = d2.date_input("Ngày cấp CCCD", value=None, min_value=date(1990, 1, 1),
                                      max_value=date.today(), format="DD/MM/YYYY")
            issued_by = d3.text_input("Nơi cấp", placeholder="ghi như trên thẻ CCCD")
            e1, e2 = st.columns([2, 1])
            address = e1.text_input("Nơi cư trú")
            email = e2.text_input("Email (không bắt buộc)")
            c4, c5 = st.columns(2)
            own_bank = c4.selectbox("Ngân hàng của bạn", [""] + BANKS, format_func=lambda v: bank_label(v) or "chọn")
            own_account = c5.text_input("Số tài khoản của bạn")
            f1, f2 = st.columns([2, 1])
            police_unit = f1.text_input("Nộp đơn trình báo tại", placeholder="Công an phường ..., TP. ...")
            place = f2.text_input("Địa danh ghi trên đơn", placeholder="TP. Hồ Chí Minh")
            h1, h2 = st.columns(2)
            helper_name = h1.text_input("Nếu bạn làm hộ người thân: tên bạn")
            helper_rel = h2.text_input("Quan hệ (vd: con gái)")
        provider = {"deepinfra": "DeepInfra", "bedrock": "Amazon Bedrock", "openai": "OpenAI"}.get(
            get_model(model_for("reader")).provider, "bên ngoài")
        consent = st.checkbox(f"Tôi đồng ý cho Giờ Vàng đọc ảnh và lời kể. Ảnh và lời kể được gửi tới dịch vụ AI "
                              f"{provider} để đọc; thông tin cá nhân ở trên không gửi đi. Bản thử này không lưu dữ "
                              f"liệu sau khi bạn đóng trang.")
        go = st.form_submit_button("Gửi", type="primary")
    if not go:
        return
    if not consent:
        st.error("Bạn cần đồng ý trước khi gửi.")
        return
    if not sample and not files and not pasted.strip():
        st.error("Bạn chọn ít nhất một ảnh hoặc dán một tin nhắn.")
        return
    if len(files or []) > 10 or any(f.size > 5 * 1024 * 1024 for f in files or []):
        st.error("Tối đa 10 ảnh, mỗi ảnh tối đa 5 MB.")
        return
    try:
        victim = Victim(
            full_name=" ".join(name.split()) or ("Nguyen Thi Lan" if sample else None),
            id_number=digits(id_number) or None, phone=phone_digits(phone) or None,
            date_of_birth=birth, id_issued_on=issued_on, id_issued_by=" ".join(issued_by.split()) or None,
            address=" ".join(address.split()) or None, email=email.strip() or None,
            own_accounts=[OwnAccount(bank=Bank(own_bank), account_number=digits(own_account))]
            if own_bank and digits(own_account) else [])
        helper = Helper(full_name=" ".join(helper_name.split()), relationship=helper_rel.strip()) \
            if helper_name.strip() and helper_rel.strip() else None
        filing = Filing(police_unit=" ".join(police_unit.split()) or None, place=" ".join(place.split()) or None)
    except ValidationError as exc:
        wrong = {FORM_FIELD.get(str(e["loc"][0]), str(e["loc"][0])) for e in exc.errors() if e.get("loc")}
        st.error("Ô chưa đúng định dạng: " + ", ".join(sorted(wrong)) + ". Họ tên chỉ gồm chữ, CCCD 9 hoặc 12 số, "
                 "số điện thoại bắt đầu bằng 0 hoặc +84, số tài khoản 6-19 chữ số, email dạng ten@vidu.vn.")
        return
    ss.sample, ss.start = sample, datetime.now(VN_TZ)
    t = now()
    ss.state = CaseState(case_id=f"devui-{uuid4().hex[:12]}", created_at=t, consent_at=t, victim=victim, helper=helper,
                          filing=filing)
    ss.state = ss.state.model_copy(update={"plan": build_plan([], now=t)})
    ss.images, ss.texts, ss.log = {}, [], []
    if sample:
        for img in load_case(AGENT / "eval" / "images" / "lan")[0]:
            add_image(img.data, img.mime)
    for f in files or []:
        add_image(f.getvalue(), MIME[f.name.rsplit(".", 1)[-1].lower()])
    if pasted.strip():
        ss.texts.append(CaseText(evidence_id="txt-1", text=pasted))
        ss.state = ss.state.model_copy(update={"evidence": [*ss.state.evidence, Evidence(
            id="txt-1", kind="text", sha256=hashlib.sha256(pasted.encode()).hexdigest(), mime="text/plain",
            size_bytes=len(pasted.encode()))]})
    run({"type": "evidence_uploaded", "evidence_ids": [e.id for e in ss.state.evidence]})
    if story.strip():
        run({"type": "narrative_submitted"}, narrative_text=story)
    st.rerun()


def question_box(q, tx):
    with st.container(border=True):
        st.markdown(f"❓ **{q.text}**")
        st.caption(q.reason)
        if q.field == "role":
            # Một nút là xong thẻ: trả lời câu hỏi và xác nhận khoản tiền cùng lúc.
            yes, no = (("Có, tôi chuyển cho kẻ lừa", "Không, giao dịch khác") if tx.direction.value == Direction.OUT
                       else ("Có, do kẻ lừa chuyển vào", "Không, tiền khác"))
            c1, c2, c3 = st.columns(3)
            for col, label, counted in ((c1, yes, True), (c2, no, False)):
                if col.button(label, key=f"q{int(counted)}-{q.id}", type="primary" if counted else "secondary"):
                    replace_tx(set_field(tx, "role", counted_role(tx) if counted else TxRole.UNRELATED))
                    run({"type": "question_answered", "question_id": q.id}, use_model=False)
                    confirm(next(t for t in ss.state.transactions if t.id == tx.id), counted=counted)
                    st.rerun()
            if c3.button("Tôi không biết", key=f"qs-{q.id}"):
                run({"type": "question_answered", "question_id": q.id, "skipped": True}, use_model=False)
                st.rerun()
            return
        value = field_box(q.field, getattr(tx, q.field).value, f"qv-{q.id}") if q.field in LABEL else ""
        upload = st.file_uploader("Hoặc gửi ảnh rõ hơn", type=["png", "jpg", "jpeg"], key=f"qu-{q.id}")
        c1, c2 = st.columns(2)
        if c1.button("Gửi câu trả lời", key=f"qa-{q.id}", type="primary"):
            if upload is not None:
                eid = add_image(upload.getvalue(), MIME[upload.name.rsplit(".", 1)[-1].lower()])
                run({"type": "evidence_uploaded", "evidence_ids": [eid]})
            else:
                try:
                    replace_tx(set_field(tx, q.field, parse(q.field, value)))
                except ValueError:
                    st.error("Giá trị chưa đúng. Số tiền gõ đủ chữ số hoặc dạng 1,5 triệu; giờ dạng giờ:phút "
                             "ngày/tháng/năm.")
                    return
            run({"type": "question_answered", "question_id": q.id})
            st.rerun()
        if c2.button("Tôi không biết", key=f"qs-{q.id}"):
            run({"type": "question_answered", "question_id": q.id, "skipped": True})
            st.rerun()


def tx_card(tx):
    done = all(getattr(tx, n).confirmed for n in ("direction", "amount_vnd", "role"))
    verb = {Direction.OUT: "Bạn đã chuyển", Direction.IN: "Bạn đã nhận"}.get(tx.direction.value, "Khoản tiền")
    amount = format_vnd(tx.amount_vnd.value) if tx.amount_vnd.value else "số tiền chưa rõ"
    to = tx.counterparty_account.value or "tài khoản chưa rõ"
    bank = f" ({bank_label(tx.counterparty_bank.value)})" if tx.counterparty_bank.value else ""
    with st.container(border=True):
        st.markdown(f"{'✅' if done else '🔎'} **{verb} {amount}** · {when(tx.occurred_at.value)}")
        st.caption(f"{'Tới' if tx.direction.value == Direction.OUT else 'Từ'} {to}{bank} · mã giao dịch: "
                   f"{tx.transaction_ref.value or 'chưa có'}")
        with st.expander("Xem ảnh gốc"):
            for eid in tx.source_image_ids:
                if eid in ss.images:
                    st.image(ss.images[eid].data, caption=eid, width=260)
        pending = [q for q in ss.state.questions if tx.id in q.transaction_ids and not q.answered and not q.skipped]
        if pending:
            question_box(pending[0], tx)  # trả lời xong câu hỏi mới hiện nút xác nhận, để chỉ có một việc mỗi lúc
            return
        if done:
            st.caption("Bạn đã xác nhận " + ("khoản này tính vào thiệt hại." if tx.role.value in COUNTED_ROLES
                                            else "khoản này không tính."))
            return
        c1, c2, c3 = st.columns(3)
        if c1.button("Đúng", key=f"ok-{tx.id}", type="primary"):
            confirm(tx, counted=True)
            st.rerun()
        if c2.button("Sửa", key=f"ed-{tx.id}"):
            ss.editing = tx.id
        if c3.button("Không tính khoản này", key=f"no-{tx.id}"):
            confirm(tx, counted=False)
            st.rerun()
        if ss.editing == tx.id:
            with st.form(f"edit-{tx.id}"):
                direction = field_box("direction", tx.direction.value, f"e-{tx.id}-direction")
                values = {n: field_box(n, getattr(tx, n).value, f"e-{tx.id}-{n}") for n in CARD_FIELDS}
                if st.form_submit_button("Lưu và xác nhận", type="primary"):
                    try:
                        new = set_field(tx, "direction", Direction(direction))
                        for n, raw in values.items():
                            new = set_field(new, n, parse(n, raw))
                    except ValueError:
                        st.error("Giá trị chưa đúng. Số tiền gõ đủ chữ số hoặc dạng 1,5 triệu; giờ dạng giờ:phút "
                                 "ngày/tháng/năm.")
                        return
                    ss.editing = None
                    confirm(new, counted=True)
                    st.rerun()


def screen_case():
    state: CaseState = ss.state
    in_case = [tx for tx in state.transactions if is_in_case(tx)]
    left_out = [tx for tx in state.transactions if not is_in_case(tx)]
    st.title("AI đã đọc ảnh của bạn")
    with st.expander("AI đã làm gì", expanded=False):
        for message in ss.log:
            st.write(f"• {message}")
    for message in dict.fromkeys(m for m in ss.log if "bill giả" in m or "giống hệt" in m or "không giống" in m):
        st.warning(message)
    chats = [e.id for e in state.evidence if e.doc_type == DocType.CHAT and e.id in ss.images]
    if not in_case and chats:
        st.info("Ảnh của bạn là tin nhắn, chưa có giao dịch chuyển tiền nào. Nếu bạn **chưa chuyển tiền**, đừng chuyển "
                "gì thêm cho tới khi kiểm tra xong. Nếu đã chuyển, bạn gửi thêm ảnh biên lai hoặc tin báo của ngân hàng.")
        verdict = ss.chat_verdicts.get(chats[-1])
        if verdict is None and st.button("Kiểm tra tin nhắn này có phải lừa đảo không", type="primary"):
            with st.spinner("Đang kiểm tra..."):
                verdict = ss.chat_verdicts[chats[-1]] = check_message(client(), image=ss.images[chats[-1]],
                                                                      budget=budget())
        if verdict is not None:
            show_verdict(verdict)
    elif not in_case:
        st.info("Mình chưa thấy giao dịch nào trong ảnh. Bạn gửi thêm ảnh biên lai hoặc dán tin nhắn ngân hàng.")
    provisional = compute_damage(state.transactions, confirmed_only=False)
    done = sum(all(getattr(t, n).confirmed for n in ("direction", "amount_vnd", "role")) for t in in_case)
    st.markdown(f"**Thiệt hại tạm tính: {format_vnd(provisional.net_loss_vnd)}** · bạn đã xác nhận {done}/{len(in_case)} khoản")
    st.caption("Kiểm tra từng khoản dưới đây. Chỉ khoản bạn bấm \"Đúng\" mới được in vào hồ sơ.")
    for tx in in_case:
        tx_card(tx)
    if left_out:
        with st.expander(f"{len(left_out)} dòng không tính vào thiệt hại"):
            for tx in left_out:
                reason = ("có thể là bill giả do người khác gửi" if any(d.reason is DoubtReason.CLAIMED_RECEIPT
                                                                        for d in tx.reader_doubts)
                          else "bạn đã bỏ" if tx.role.confirmed else "không liên quan (lương, tiền điện...)")
                st.write(f"• {format_vnd(tx.amount_vnd.value) if tx.amount_vnd.value else '?'} · "
                         f"{when(tx.occurred_at.value)} · {reason}")
                if st.button("Thật ra khoản này bị lừa, tính vào", key=f"back-{tx.id}"):
                    replace_tx(set_field(tx, "role", counted_role(tx), confirmed=False))
                    st.rerun()
    more = st.file_uploader("Gửi thêm ảnh", type=["png", "jpg", "jpeg"], key="more")
    if more is not None and st.button("Đọc ảnh này"):
        eid = add_image(more.getvalue(), MIME[more.name.rsplit(".", 1)[-1].lower()])
        run({"type": "evidence_uploaded", "evidence_ids": [eid]})
        st.rerun()
    st.divider()
    ready = in_case and is_fully_confirmed(state.transactions)
    if st.button("Xem việc cần làm và hồ sơ →", type="primary", disabled=not ready):
        ss.screen = "docs"
        st.rerun()
    if not ready:
        st.caption("Xác nhận hết các khoản ở trên để soạn hồ sơ. Nếu chưa gọi ngân hàng, bạn gọi ngay số tổng đài "
                   "in trên thẻ hoặc trong ứng dụng ngân hàng.")
    if dev:
        st.subheader("AI thấy gì")
        st.caption("Agent ra quyết định chỉ thấy số, giờ, mã và id. Không thấy chữ trong ảnh, tên hay số tài khoản.")
        st.json(case_view(state, now=now()))


# ---------------------------------------------------------------------------
# Màn 3: Việc cần làm và hồ sơ
# ---------------------------------------------------------------------------

MISSING_TEXT = {"victim.full_name": "Họ tên của bạn", "victim.id_number": "Số CCCD", "victim.phone": "Số điện thoại",
                "victim.own_accounts": "Số tài khoản của bạn", "own_bank": "Ngân hàng bạn dùng để chuyển",
                "victim.date_of_birth": "Ngày sinh", "victim.id_issued_on": "Ngày cấp CCCD",
                "victim.id_issued_by": "Nơi cấp CCCD", "victim.address": "Nơi cư trú",
                "filing.police_unit": "Nơi nộp đơn trình báo"}


def missing_text(code: str) -> str:
    if code in MISSING_TEXT:
        return MISSING_TEXT[code]
    tx_id, _, field = code.partition(".")
    tx = next((t for t in ss.state.transactions if t.id == tx_id), None)
    amount = format_vnd(tx.amount_vnd.value) if tx and tx.amount_vnd.value else tx_id
    return f"{LABEL.get(field, field)} của khoản {amount}"


def screen_docs():
    state: CaseState = ss.state
    official = compute_damage(state.transactions, confirmed_only=True)
    st.title("Việc cần làm và hồ sơ")
    st.metric("Thiệt hại đã xác nhận", format_vnd(official.net_loss_vnd),
              help=f"Đã chuyển {format_vnd(official.total_out_vnd)}, nhận lại {format_vnd(official.total_in_vnd)}")
    st.subheader("Việc cần làm")
    current = now()
    facts = case_facts(state.transactions, now=current)
    if facts.minutes_since_last_transfer is not None:
        since = elapsed_text(facts.minutes_since_last_transfer)
        if facts.within_golden_window:
            window_end = last_outgoing_at(state.transactions, now=current) + GOLDEN_WINDOW
            st.error(f"Đã {since} kể từ lần chuyển cuối, {due_text(window_end, current)} trong khung giờ vàng: làm "
                     "ngay các việc dưới đây.")
        else:
            st.warning(f"Đã {since} kể từ lần chuyển cuối, quá khung giờ vàng 30 phút. Vẫn làm ngay các việc dưới đây.")
            st.caption("Càng báo sớm, khả năng phong tỏa càng cao" + source_line(source_refs(["K-53"])))
    groups = [("🔴 Làm ngay", [i for i in state.plan if not i.done and i.priority == 1]),
              ("🟠 Trong hôm nay", [i for i in state.plan if not i.done and i.priority == 2]),
              ("⚪ Khi có thời gian", [i for i in state.plan if not i.done and i.priority == 3]),
              ("✅ Đã làm", [i for i in state.plan if i.done])]
    for label, items in groups:
        if not items:
            continue
        # Đếm ngược chỉ có nghĩa với việc gấp; "còn 23 giờ 59 phút" ở nhóm trong hôm nay chỉ làm rối mắt.
        dues = [i.due_at for i in items if i.due_at and i.priority == 1 and not i.done]
        st.markdown(f"**{label}**" + (f" · {due_text(min(dues), current)}" if dues else ""))
        for item in items:
            checked = st.checkbox(f"**{item.title}**", value=item.done, key=f"p-{item.id}")
            if not item.done:
                st.caption(item.detail + source_line(item.sources))
            if checked != item.done:
                run({"type": "plan_item_toggled", "item_id": item.id, "done": checked}, use_model=False)
                st.rerun()
    if state.narrative is None:
        with st.expander("Kể thêm vài câu để Giờ Vàng gợi ý việc hợp với trường hợp của bạn"):
            story = st.text_area("Chuyện đã xảy ra", key="late-story",
                                 placeholder="Ví dụ: ai liên lạc với bạn, qua đâu, họ nói gì để bạn chuyển tiền, "
                                             "bạn có cài ứng dụng hay đọc mã OTP không")
            if st.button("Gửi lời kể") and story.strip():
                run({"type": "narrative_submitted"}, narrative_text=story)
                st.rerun()
    st.subheader("Hồ sơ")
    if ss.docs is None:
        with st.spinner("Đang soạn đơn trình báo..."):
            ss.docs = prepare_documents(state, now=now(), client=client(), budget=budget())
    docs, _ = ss.docs
    missing = list(dict.fromkeys([*docs.police_report.missing, *(m for f in docs.dispute_forms for m in f.missing)]))
    if missing:
        st.warning("Bạn bổ sung khi nộp (viết tay vào chỗ chấm): " + ", ".join(missing_text(m) for m in missing))
    if docs.police_report.suspect_contacts:
        st.info("Số điện thoại, link của kẻ lừa trong đơn trình báo do AI đọc từ ảnh. Bạn kiểm lại trước khi nộp.")
    with st.expander("Đơn trình báo gửi công an"):
        st.text(report_text(docs.police_report))
    for form in docs.dispute_forms:
        with st.expander(f"Đơn đề nghị tra soát gửi {form.bank_name or 'ngân hàng của bạn'}"):
            st.text(dispute_text(form))
    with st.expander("Danh mục chứng cứ"):
        for item in docs.evidence_list:
            st.write(f"{item.index}. {item.description}")
    with st.expander("Dòng thời gian"):
        for e in build_timeline(state.transactions).entries:
            st.write(f"• {when(e.occurred_at)}: {'chuyển' if e.direction == 'out' else 'nhận'} {format_vnd(e.amount_vnd)}")
    st.download_button("Tải hồ sơ (bản PDF do backend dựng; ở đây là dữ liệu JSON)", docs.model_dump_json(indent=1),
                       file_name="ho-so-gio-vang.json", disabled=not docs.ready)
    if st.button("← Quay lại các khoản tiền"):
        ss.screen = "upload"
        st.rerun()


# ---------------------------------------------------------------------------
# Kiểm tra tin nhắn
# ---------------------------------------------------------------------------

def screen_check():
    st.title("Tin này có phải lừa đảo không?")
    st.caption("Dán tin nhắn hoặc gửi ảnh chụp tin nhắn bạn nhận được. Người vừa bị lừa cũng hay bị nhắm lần hai.")
    text = st.text_area("Dán tin nhắn", placeholder="Dán nguyên văn tin nhắn bạn nhận được")
    image = st.file_uploader("Hoặc gửi ảnh chụp tin nhắn", type=["png", "jpg", "jpeg"])
    if st.button("Kiểm tra", type="primary") and (text.strip() or image is not None):
        img = CaseImage(image_id="msg", data=image.getvalue(), mime=MIME[image.name.rsplit(".", 1)[-1].lower()]) \
            if image is not None else None
        with st.spinner("Đang kiểm tra..."):
            v = check_message(client(), text=text or None, image=img, budget=budget())
        show_verdict(v)


def show_verdict(v) -> None:
    kinds = [CATEGORY_TEXT[c.value] for c in v.categories if c.value in CATEGORY_TEXT]
    {RiskLevel.HIGH: st.error, RiskLevel.MEDIUM: st.warning, RiskLevel.LOW: st.success}[v.risk](
        f"**{RISK_TEXT[v.risk]}**" + (f" ({'; '.join(kinds)})" if kinds else ""))
    st.write(v.advice)
    if v.guidance:
        st.markdown("**Nếu bạn nhận được tiền \"chuyển nhầm\":**")
        for step in v.guidance:
            st.markdown(f"- {step}")
    if v.sources:
        st.caption(source_line(v.sources).strip())
    if dev:
        st.json(v.model_dump(mode="json"))


# ---------------------------------------------------------------------------
# Bàn điều tra (nhân viên)
# ---------------------------------------------------------------------------

def screen_console():
    st.title("Bàn điều tra")
    st.caption("Cho nhân viên chống gian lận: vụ nào cần xử lý trước, vụ nào chung một kẻ lừa.")
    cases_dir = AGENT / "eval" / "cases"
    cases = [json.loads(line) for line in (cases_dir / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    clock = datetime.fromisoformat(json.loads((cases_dir / "clusters.json").read_text(encoding="utf-8"))["now"])
    if ss.state is not None and ss.state.transactions and is_fully_confirmed(ss.state.transactions):
        if ss.sample:
            cases = [c for c in cases if c["case_id"] != "case-lan"]
            clock = now()
        cases.append(case_from_state(ss.state))
    clusters = group_cases(cases)
    size = {c.case_id: len(cl.cases) for cl in clusters for c in cl.cases}

    def mask(value: str) -> str:
        return value[:2] + "•" * max(0, len(value) - 5) + value[-3:] if value and len(value) > 5 else "•••"

    rows = []
    for c in cases:
        loss = max(0, sum(t["amount_vnd"] for t in c["transfers"]) - c.get("received_back_vnd", 0))
        last = datetime.fromisoformat(c["last_transfer_at"]) if c.get("last_transfer_at") else None
        rows.append({"Độ khẩn": urgency_score(net_loss_vnd=loss, last_out_at=last, now=clock,
                                               linked_case_count=size.get(c["case_id"], 1) - 1).score,
                     "Vụ": c["case_id"], "Thiệt hại": format_vnd(loss), "Lần chuyển cuối": when(last),
                     "Số vụ cùng cụm": size.get(c["case_id"], 1),
                     "Tài khoản nhận (đã che)": ", ".join(mask(t["account"]) for t in c["transfers"] if t.get("account"))})
    rows.sort(key=lambda r: -r["Độ khẩn"])
    st.subheader("Hàng đợi")
    st.dataframe(rows[:20], width="stretch", hide_index=True)
    st.subheader("Các cụm chung kẻ lừa")
    labels = {f"{len(cl.cases)} vụ · {format_vnd(sum(c.net_loss_vnd for c in cl.cases))} · {cl.cluster_id}": cl
              for cl in clusters}
    chosen = labels[st.selectbox("Chọn cụm", list(labels))]
    facts = cluster_facts(chosen, now=clock)
    c1, c2, c3 = st.columns(3)
    c1.metric("Số vụ", facts.case_count)
    c2.metric("Tổng thiệt hại", format_vnd(facts.total_loss_vnd))
    c3.metric("Còn trong giờ vàng", facts.cases_in_golden_window)
    with st.expander("Định danh chung"):
        st.table([{"Loại": l.kind.value, "Giá trị": l.value, "Ngân hàng": l.bank.value if l.bank else "",
                   "Số vụ": len(l.case_ids)} for l in chosen.links])
    if st.button("AI tóm tắt và soạn đề nghị gửi ngân hàng", type="primary"):
        with st.spinner("Đang soạn..."):
            ss.summaries[chosen.cluster_id] = summarize_cluster(client(), chosen, now=clock, budget=budget())
    if chosen.cluster_id in ss.summaries:
        summary, _ = ss.summaries[chosen.cluster_id]
        for para in summary.summary:
            st.write(para)
        for i, req in enumerate(summary.requests):
            with st.container(border=True):
                for para in req.paragraphs:
                    st.write(para)
                st.caption("Định danh: " + ", ".join(x.value for x in req.identifiers))
                key = f"{chosen.cluster_id}:{i}"
                if key in ss.approved:
                    st.success("Đã duyệt")
                elif st.button("Duyệt đề nghị này", key=f"ap-{key}"):
                    ss.approved.add(key)
                    st.rerun()


# ---------------------------------------------------------------------------

if section == "Kiểm tra tin nhắn":
    screen_check()
elif section.startswith("Bàn điều tra"):
    screen_console()
elif ss.state is None:
    screen_now() if ss.screen == "now" else upload_form()
elif ss.screen == "docs":
    screen_docs()
else:
    screen_case()
