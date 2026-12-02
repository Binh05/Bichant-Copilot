"""Giao diện thử của phần agent, chỉ để tự kiểm theo đặc tả. KHÔNG phải sản phẩm, không deploy.

    cd agent
    .venv\\Scripts\\python -m pip install -e ".[devui]"
    .venv\\Scripts\\streamlit run devui\\app.py

Gọi model thật (DeepInfra) theo cấu hình trong agent/.env. Trần chi tiêu riêng: 0,50 USD/ngày,
sổ chi tiêu ở eval/results/devui-usage.jsonl. Giao diện thật do C làm theo contract/.
"""

import hashlib
import json
from datetime import datetime, timedelta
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
from giovang_agent.schemas import (  # noqa: E402
    COUNTED_ROLES,
    EXTRACTED_TX_FIELDS,
    VN_TZ,
    Bank,
    CaseState,
    Direction,
    Evidence,
    Helper,
    OwnAccount,
    RiskLevel,
    TxRole,
    Victim,
)
from giovang_agent.tools import (  # noqa: E402
    build_plan,
    build_timeline,
    case_urgency,
    compute_damage,
    format_vnd,
    is_fully_confirmed,
    urgency_score,
)
from giovang_agent.tools.plan import CORE_TASKS  # noqa: E402

AGENT = Path(__file__).resolve().parent.parent
SAMPLE_CLOCK = datetime(2026, 11, 29, 15, 0, tzinfo=VN_TZ)
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}
KIND_ICON = {"step": "⏳", "tool_call": "🔧", "tool_result": "📄", "question": "❓", "plan_update": "🗒️",
             "warning": "⚠️", "error": "❌"}
FIELD_LABEL = {"direction": "Chiều tiền", "amount_vnd": "Số tiền", "occurred_at": "Thời gian",
               "transaction_ref": "Mã giao dịch", "own_bank": "Ngân hàng của bạn",
               "counterparty_account": "Số tài khoản nhận", "counterparty_bank": "Ngân hàng nhận",
               "counterparty_name": "Tên người nhận", "memo": "Nội dung", "role": "Tính vào thiệt hại"}
BANKS = [b.value for b in Bank]

st.set_page_config(page_title="Giờ Vàng - giao diện thử", page_icon="🕐", layout="wide")


@st.cache_resource
def client():
    return default_client()


@st.cache_resource
def budget():
    return Budget(daily_usd=0.5, max_calls_per_case=40, log_path=AGENT / "eval" / "results" / "devui-usage.jsonl")


ss = st.session_state
for key, value in {"state": None, "images": {}, "texts": [], "log": [], "sample": False, "start": None,
                   "approved": set(), "summaries": {}}.items():
    ss.setdefault(key, value)


def now() -> datetime:
    """Ca mẫu chạy theo đồng hồ 29/11/2026 15:00 cộng thời gian thật đã trôi (như contract/README.md)."""
    real = datetime.now(VN_TZ)
    if ss.sample:
        return SAMPLE_CLOCK + (real - ss.start)
    return real


def fmt_time(moment):
    return moment.astimezone(VN_TZ).strftime("%H:%M %d/%m/%Y") if moment else "—"


def run(event: dict, **kwargs):
    """Gọi `advance`, hiện nhật ký trực tiếp như màn "Đang xử lý"."""
    with st.status("Agent đang xử lý...", expanded=True) as box:
        def on_event(e):
            box.write(f"{KIND_ICON.get(e.kind, '•')} {e.message}")

        result = advance(ss.state, event, now=now(), client=client(), budget=budget(), on_event=on_event,
                         images=list(ss.images.values()), texts=ss.texts, **kwargs)
        box.update(label="Xong", state="complete", expanded=False)
    ss.state = result.state
    ss.log += [(e.at, e.kind, e.message) for e in result.events]
    return result


def add_evidence(name: str, data: bytes, mime: str) -> str:
    eid = f"img-{len(ss.images) + len(ss.texts) + 1}"
    ss.images[eid] = CaseImage(image_id=eid, data=data, mime=mime)
    ss.state = ss.state.model_copy(update={"evidence": [*ss.state.evidence, Evidence(
        id=eid, kind="image", sha256=hashlib.sha256(data).hexdigest(), mime=mime, size_bytes=len(data))]})
    return eid


FORM_ERRORS = {
    "full_name": "họ tên chỉ gồm chữ và khoảng trắng",
    "id_number": "CCCD 12 số hoặc CMND 9 số",
    "phone": "số điện thoại 10 số, bắt đầu bằng 0 hoặc +84",
    "account_number": "số tài khoản 6-19 chữ số",
    "own_accounts": "số tài khoản 6-19 chữ số",
    "relationship": "quan hệ tối đa 40 ký tự",
}


def digits(raw: str) -> str:
    return "".join(ch for ch in raw if ch.isdigit())


def parse_value(name: str, raw):
    if raw in (None, "", "—"):
        return None
    if name == "amount_vnd":
        return int(str(raw).replace(".", "").replace(",", "").replace("đ", "").strip())
    if name == "occurred_at":
        return datetime.strptime(str(raw).strip(), "%H:%M %d/%m/%Y").replace(tzinfo=VN_TZ)
    if name in ("own_bank", "counterparty_bank"):
        return Bank(raw)
    if name == "direction":
        return Direction(raw)
    if name == "counterparty_account":
        return "".join(ch for ch in str(raw) if ch.isdigit()) or None
    return str(raw).strip()


def set_field(tx, name, value, *, confirmed=True):
    field = getattr(tx, name)
    changed = value != field.value
    update = {"value": value, "confirmed": confirmed}
    if changed:
        update |= {"edited_by_user": True, "source_image_id": None}
    return tx.model_copy(update={name: field.model_copy(update=update)})


def field_input(name, current, key):
    if name in ("own_bank", "counterparty_bank"):
        options = [""] + BANKS
        return st.selectbox(FIELD_LABEL[name], options, index=options.index(current.value) if current else 0, key=key,
                            format_func=lambda v: v or "— chưa rõ —")
    if name == "direction":
        options = ["", "out", "in"]
        return st.selectbox(FIELD_LABEL[name], options, index=options.index(current.value) if current else 0, key=key,
                            format_func=lambda v: {"": "—", "out": "Chuyển đi", "in": "Nhận về"}[v])
    if name == "occurred_at":
        return st.text_input(FIELD_LABEL[name] + " (HH:MM dd/mm/yyyy)", value=fmt_time(current) if current else "",
                             key=key)
    if name == "amount_vnd":
        return st.text_input(FIELD_LABEL[name] + " (đồng)", value=str(current) if current else "", key=key)
    return st.text_input(FIELD_LABEL[name], value=current or "", key=key)


def show_images(ids, width=220):
    cols = st.columns(max(1, min(len(ids), 4)))
    for col, eid in zip(cols, ids):
        if eid in ss.images:
            col.image(ss.images[eid].data, caption=eid, width=width)


# ---------------------------------------------------------------------------
# Trang đầu
# ---------------------------------------------------------------------------

page = st.sidebar.radio("Màn hình", ["Trang đầu", "Vụ việc", "Kiểm tra tin nhắn", "Bàn điều tra"])
st.sidebar.caption(f"Đã chi hôm nay: {budget().spent_today():.4f} / {budget().daily_usd} USD")
if ss.state is not None:
    st.sidebar.caption(f"Vụ {ss.state.case_id}: {ss.state.status}, {ss.state.model_calls} lần gọi model")
    st.sidebar.caption(f"Đồng hồ: {fmt_time(now())}" + (" (ca mẫu)" if ss.sample else ""))
    if st.sidebar.button("Xóa vụ này (F-09)"):
        for key in ("state", "images", "texts", "log", "summaries"):
            ss[key] = None if key == "state" else ([] if key in ("texts", "log") else {})
        st.rerun()

if page == "Trang đầu":
    st.title("🕐 Giờ Vàng")
    st.subheader("Bạn vừa chuyển tiền cho kẻ lừa? Làm ngay những việc này")
    # F-01: không gọi AI, hiện ngay cả khi model lỗi.
    for task in CORE_TASKS:
        st.markdown(f"- **{task.title.format(bank='của bạn')}**: {task.detail}")
    st.info("Đây là checklist do code viết sẵn, không cần AI. Chọn **Vụ việc** ở thanh bên để bắt đầu, "
            "hoặc **Kiểm tra tin nhắn** nếu bạn vừa nhận một tin đáng ngờ.")

# ---------------------------------------------------------------------------
# Vụ việc
# ---------------------------------------------------------------------------

elif page == "Vụ việc":
    st.title("Vụ việc")
    if ss.state is None:
        st.subheader("Đồng ý và tải lên (F-02, F-09)")
        with st.form("new_case"):
            consent = st.checkbox("Tôi đồng ý cho Giờ Vàng đọc ảnh và lời kể của tôi. Ảnh và lời kể được gửi tới "
                                  "dịch vụ AI DeepInfra để đọc; thông tin cá nhân trên form không gửi đi. "
                                  "Dữ liệu tự xóa sau 24 giờ.")
            c1, c2, c3 = st.columns(3)
            name = c1.text_input("Họ tên")
            id_number = c2.text_input("CCCD/CMND")
            phone = c3.text_input("Số điện thoại")
            c4, c5 = st.columns(2)
            own_bank = c4.selectbox("Ngân hàng của bạn", [""] + BANKS, format_func=lambda v: v or "— chọn —")
            own_account = c5.text_input("Số tài khoản của bạn")
            helper = st.checkbox("Tôi làm hộ người thân (F-14)")
            h1, h2 = st.columns(2)
            helper_name = h1.text_input("Tên người hỗ trợ")
            helper_rel = h2.text_input("Quan hệ (ví dụ: con gái)")
            sample = st.checkbox("Dùng ca mẫu chị Lan (6 ảnh có sẵn, đồng hồ 29/11/2026 15:00)", value=True)
            files = st.file_uploader("Ảnh biên lai, sao kê, tin nhắn (PNG/JPG, tối đa 10 ảnh, mỗi ảnh 5 MB)",
                                     type=["png", "jpg", "jpeg"], accept_multiple_files=True)
            pasted = st.text_area("Hoặc dán tin nhắn biến động số dư")
            go = st.form_submit_button("Bắt đầu")
        if go:
            if not consent:
                st.error("Cần đồng ý trước khi tải lên.")
                st.stop()
            if not sample and len(files or []) > 10:
                st.error("Tối đa 10 ảnh.")
                st.stop()
            if any(f.size > 5 * 1024 * 1024 for f in files or []):
                st.error("Mỗi ảnh tối đa 5 MB.")
                st.stop()
            # Chuẩn hóa như form thật nên làm: bỏ khoảng trắng thừa, bỏ dấu chấm/cách trong dãy số.
            name, helper_name, helper_rel = " ".join(name.split()), " ".join(helper_name.split()), helper_rel.strip()
            id_number, own_account = digits(id_number), digits(own_account)
            phone = phone.strip().replace(" ", "").replace(".", "").replace("-", "")
            try:
                victim = Victim(
                    full_name=name or ("Nguyen Thi Lan" if sample else None), id_number=id_number or None,
                    phone=phone or None,
                    own_accounts=[OwnAccount(bank=Bank(own_bank), account_number=own_account)]
                    if own_bank and own_account else [],
                )
                helper_info = Helper(full_name=helper_name, relationship=helper_rel) \
                    if helper and helper_name and helper_rel else None
            except ValidationError as exc:
                st.error("Thông tin chưa đúng định dạng: " + "; ".join(FORM_ERRORS.get(str(e["loc"][-2] if e["loc"][-1] == 0 else e["loc"][-1]), str(e["loc"][-1]))
                                                                         for e in exc.errors()))
                st.stop()
            ss.sample, ss.start = sample, datetime.now(VN_TZ)
            t = now()
            ss.state = CaseState(case_id=f"devui-{uuid4().hex[:12]}", created_at=t, consent_at=t, victim=victim,
                                 helper=helper_info)
            ss.images, ss.texts, ss.log = {}, [], []
            if sample:
                images, _ = load_case(AGENT / "eval" / "images" / "lan")
                for img in images:
                    add_evidence(img.image_id, img.data, img.mime)
            for f in files or []:
                add_evidence(f.name, f.getvalue(), MIME[f.name.rsplit(".", 1)[-1].lower()])
            if pasted.strip():
                tid = f"txt-{len(ss.texts) + 1}"
                ss.texts.append(CaseText(evidence_id=tid, text=pasted))
                ss.state = ss.state.model_copy(update={"evidence": [*ss.state.evidence, Evidence(
                    id=tid, kind="text", sha256=hashlib.sha256(pasted.encode()).hexdigest(), mime="text/plain",
                    size_bytes=len(pasted.encode()))]})
            ss.state = ss.state.model_copy(update={"plan": build_plan([], now=now())})  # F-01 ngay, chưa cần AI
            run({"type": "evidence_uploaded", "evidence_ids": [e.id for e in ss.state.evidence]})
            st.rerun()
        st.stop()

    state: CaseState = ss.state
    tab_log, tab_q, tab_confirm, tab_plan, tab_story, tab_docs, tab_view = st.tabs(
        ["Đang xử lý", "Hỏi bù", "Xác nhận", "Tổng quan", "Kể lại", "Hồ sơ", "Agent thấy gì"])

    with tab_log:  # F-03: nhật ký agent từng bước
        for at, kind, message in ss.log:
            st.write(f"`{at.astimezone(VN_TZ):%H:%M:%S}` {KIND_ICON.get(kind, '•')} {message}")
        st.caption("Ảnh của vụ")
        show_images(list(ss.images), width=150)

    with tab_q:  # F-04
        pending = [q for q in state.questions if not q.answered and not q.skipped]
        st.caption(f"Đã hỏi {len(state.questions)}/3 câu.")
        if not pending:
            st.success("Không còn câu hỏi nào.")
        for q in pending:
            with st.container(border=True):
                st.markdown(f"**{q.text}**")
                st.caption(f"Vì sao: {q.reason}")
                show_images(q.evidence_ids)
                tx = next((t for t in state.transactions if t.id in q.transaction_ids), None)
                with st.form(f"q-{q.id}"):
                    value = field_input(q.field, getattr(tx, q.field).value, f"qv-{q.id}") \
                        if tx and q.field in FIELD_LABEL and q.field != "role" else None
                    counted = st.checkbox("Khoản này tính vào thiệt hại", value=True, key=f"qr-{q.id}") \
                        if q.field == "role" else None
                    upload = st.file_uploader("Hoặc tải ảnh rõ hơn", type=["png", "jpg", "jpeg"], key=f"qu-{q.id}")
                    c1, c2 = st.columns(2)
                    answer, skip = c1.form_submit_button("Trả lời"), c2.form_submit_button("Bỏ qua")
                if skip:
                    run({"type": "question_answered", "question_id": q.id, "skipped": True})
                    st.rerun()
                if answer:
                    if upload is not None:
                        eid = add_evidence(upload.name, upload.getvalue(), MIME[upload.name.rsplit(".", 1)[-1].lower()])
                        run({"type": "evidence_uploaded", "evidence_ids": [eid]})
                    elif tx is not None:
                        if q.field == "role":
                            role = (TxRole.SCAM_TRANSFER if tx.direction.value == Direction.OUT else TxRole.BAIT_RECEIVED) \
                                if counted else TxRole.UNRELATED
                            new_tx = set_field(tx, "role", role)
                        else:
                            try:
                                new_tx = set_field(tx, q.field, parse_value(q.field, value))
                            except ValueError as exc:
                                st.error(f"Giá trị không hợp lệ: {exc}")
                                st.stop()
                        ss.state = ss.state.model_copy(update={"transactions": [
                            new_tx if t.id == tx.id else t for t in ss.state.transactions]})
                    run({"type": "question_answered", "question_id": q.id})
                    st.rerun()

    with tab_confirm:  # F-03: mỗi trường có ảnh gốc bên cạnh, sửa được, phải bấm xác nhận
        if not state.transactions:
            st.warning("Chưa đọc được giao dịch nào. Bạn nhập tay ở đây (chưa làm trong giao diện thử).")
        for tx in state.transactions:
            done = all(getattr(tx, n).confirmed for n in ("direction", "amount_vnd", "role"))
            title = (f"{'✅' if done else '⬜'} {tx.id}: {'Chuyển' if tx.direction.value == 'out' else 'Nhận'} "
                     f"{format_vnd(tx.amount_vnd.value) if tx.amount_vnd.value else '?'} lúc "
                     f"{fmt_time(tx.occurred_at.value)}  ·  vai trò AI gợi ý: {tx.role.value}")
            with st.expander(title, expanded=not done):
                left, right = st.columns([3, 2])
                with left, st.form(f"c-{tx.id}"):
                    values = {}
                    for name in EXTRACTED_TX_FIELDS:
                        if name == "role":
                            continue
                        f = getattr(tx, name)
                        if name in ("counterparty_name", "memo"):
                            st.text(f"{FIELD_LABEL[name]}: {f.value or '—'}  (chỉ hiển thị)")
                            continue
                        values[name] = field_input(name, f.value, f"cf-{tx.id}-{name}")
                        flag = ("bạn đã nhập" if f.source_image_id is None and f.confirmed and not f.edited_by_user
                                else "đã xác nhận" if f.confirmed else f"AI đọc, chắc chắn {f.confidence}")
                        st.caption(f"↳ {flag}; ảnh gốc {f.source_image_id or 'người dùng nhập'}")
                    # Mặc định theo gợi ý của bộ đọc; "không chắc" cũng bật như con số tạm tính.
                    counted = st.checkbox("Tính vào thiệt hại",
                                          value=tx.role.value in COUNTED_ROLES or tx.role.value == TxRole.UNCLEAR)
                    if tx.reader_doubts:
                        st.warning("AI không chắc: " + ", ".join(f"{d.field or 'cả dòng'} ({d.reason})"
                                                                  for d in tx.reader_doubts))
                    if tx.conflicting_fields:
                        st.warning("Các ảnh ghi khác nhau ở: " + ", ".join(tx.conflicting_fields))
                    ok = st.form_submit_button("Xác nhận giao dịch này")
                with right:
                    show_images(tx.source_image_ids, width=200)
                if ok:
                    try:
                        new_tx = tx
                        for name, raw in values.items():
                            new_tx = set_field(new_tx, name, parse_value(name, raw))
                        for name in ("counterparty_name", "memo"):
                            new_tx = set_field(new_tx, name, getattr(tx, name).value)
                        direction = new_tx.direction.value
                        role = (TxRole.SCAM_TRANSFER if direction == Direction.OUT else TxRole.BAIT_RECEIVED) \
                            if counted else (TxRole.DUPLICATE if tx.role.value == TxRole.DUPLICATE else TxRole.UNRELATED)
                        new_tx = set_field(new_tx, "role", role)
                    except ValueError as exc:
                        st.error(f"Giá trị không hợp lệ: {exc}")
                        st.stop()
                    ss.state = ss.state.model_copy(update={"transactions": [
                        new_tx if t.id == tx.id else t for t in ss.state.transactions]})
                    run({"type": "fields_confirmed", "transaction_ids": [tx.id]})
                    st.rerun()

    with tab_plan:  # F-05, F-07
        provisional = compute_damage(state.transactions, confirmed_only=False)
        official = compute_damage(state.transactions, confirmed_only=True)
        c1, c2, c3 = st.columns(3)
        c1.metric("Thiệt hại tạm tính", format_vnd(provisional.net_loss_vnd))
        c2.metric("Thiệt hại chính thức (đã xác nhận)",
                  format_vnd(official.net_loss_vnd) if is_fully_confirmed(state.transactions) else "chưa đủ")
        c3.metric("Điểm khẩn (F-10)", case_urgency(state, now=now()).score)
        st.subheader("Dòng thời gian")
        timeline = build_timeline(state.transactions, confirmed_only=is_fully_confirmed(state.transactions))
        st.table([{"Giờ": fmt_time(e.occurred_at), "Chiều": "Chuyển" if e.direction == "out" else "Nhận",
                   "Số tiền": format_vnd(e.amount_vnd), "Đã chuyển ròng": format_vnd(e.running_net_out_vnd)
                   if e.running_net_out_vnd >= 0 else "-" + format_vnd(-e.running_net_out_vnd)}
                  for e in timeline.entries] or [{"Giờ": "—"}])
        st.subheader("Việc cần làm")
        for item in state.plan:
            label = f"{'🔴' if item.priority == 1 else '🟠' if item.priority == 2 else '⚪'} **{item.title}**" + (
                f" · hạn {fmt_time(item.due_at)}" if item.due_at else "") + (" · AI đề xuất" if item.source == "model" else "")
            checked = st.checkbox(label, value=item.done, key=f"p-{item.id}", help=item.detail)
            st.caption(item.detail)
            if checked != item.done:
                run({"type": "plan_item_toggled", "item_id": item.id, "done": checked})
                st.rerun()

    with tab_story:
        story = st.text_area("Bạn kể lại chuyện đã xảy ra (tùy chọn). Lời kể gốc không được lưu.")
        if st.button("Gửi lời kể") and story.strip():
            run({"type": "narrative_submitted"}, narrative_text=story)
            st.rerun()
        if state.narrative:
            st.json(state.narrative.model_dump(mode="json"))

    with tab_docs:  # F-06, F-14
        if st.button("Soạn hồ sơ"):
            with st.spinner("Đang soạn tường trình..."):
                ss.docs = prepare_documents(state, now=now(), client=client(), budget=budget())
        if "docs" in ss and ss.get("docs"):
            docs, warnings = ss.docs
            st.write(f"Sẵn sàng tải PDF: **{docs.ready}** · thiệt hại chính thức {format_vnd(docs.confirmed_loss_vnd)}"
                     + (f" · cảnh báo {warnings}" if warnings else ""))
            for form in docs.dispute_forms:
                with st.container(border=True):
                    st.markdown(f"**Đơn đề nghị tra soát: ngân hàng {form.bank or 'chưa rõ'}**")
                    st.table([{"Giờ": fmt_time(l.occurred_at), "Số tiền": format_vnd(l.amount_vnd),
                               "Mã GD": l.transaction_ref or "—", "TK nhận": l.counterparty_account or "—",
                               "NH nhận": l.counterparty_bank or "—"} for l in form.lines])
                    st.write(f"Tổng tiền đã chuyển qua ngân hàng này: {format_vnd(form.total_vnd)}")
                    if form.missing:
                        st.warning("Còn thiếu (bổ sung tay khi nộp): " + ", ".join(form.missing))
            st.markdown(f"**Bản tường trình** ({'AI viết' if docs.statement.source == 'model' else 'mẫu'})")
            for para in docs.statement.paragraphs:
                st.write(para)
            st.markdown("**Danh mục chứng cứ**")
            for item in docs.evidence_list:
                st.write(f"{item.index}. {item.description} ({item.evidence_id})")
            st.download_button("Tải nội dung hồ sơ (JSON cho B dựng PDF)", docs.model_dump_json(indent=1),
                               file_name="ho-so.json")

    with tab_view:
        st.caption("Đây là toàn bộ những gì agent ra quyết định được thấy: chỉ số, giờ, enum, id. "
                   "Không có chữ đọc từ ảnh, tên, số tài khoản hay lời kể gốc.")
        st.json(case_view(state, now=now()))

# ---------------------------------------------------------------------------
# Kiểm tra tin nhắn (F-08)
# ---------------------------------------------------------------------------

elif page == "Kiểm tra tin nhắn":
    st.title("Kiểm tra tin nhắn")
    text = st.text_area("Dán tin nhắn bạn vừa nhận", placeholder="Ví dụ: Chị cần nộp 12 triệu để rút tiền về tài khoản")
    image = st.file_uploader("Hoặc tải ảnh chụp tin nhắn", type=["png", "jpg", "jpeg"])
    if st.button("Kiểm tra") and (text.strip() or image is not None):
        img = CaseImage(image_id="msg", data=image.getvalue(), mime=MIME[image.name.rsplit(".", 1)[-1].lower()]) \
            if image is not None else None
        with st.spinner("Đang kiểm tra..."):
            v = check_message(client(), text=text or None, image=img, budget=budget())
        box = {RiskLevel.HIGH: st.error, RiskLevel.MEDIUM: st.warning, RiskLevel.LOW: st.success}[v.risk]
        box(f"Mức rủi ro: **{v.risk.value.upper()}** · {', '.join(c.value for c in v.categories) or 'không rõ kiểu'} "
            f"· nguồn: {v.source}")
        st.write(v.advice)
        if v.guidance:
            st.markdown("**Nếu bạn nhận được tiền 'chuyển nhầm':**")
            for step in v.guidance:
                st.markdown(f"- {step}")
        if v.hits:
            st.caption("Câu khớp luật sàn: " + " | ".join(h.matched_text for h in v.hits))
        if v.signals:
            st.caption("Dấu hiệu: " + ", ".join(s.value for s in v.signals))

# ---------------------------------------------------------------------------
# Bàn điều tra (F-10, F-11, F-12)
# ---------------------------------------------------------------------------

else:
    st.title("Bàn điều tra")
    cases_dir = AGENT / "eval" / "cases"
    cases = [json.loads(line) for line in (cases_dir / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
    clock = datetime.fromisoformat(json.loads((cases_dir / "clusters.json").read_text(encoding="utf-8"))["now"])
    if ss.state is not None and is_fully_confirmed(ss.state.transactions) and ss.state.transactions:
        if ss.sample:  # vụ vừa làm chính là ca chị Lan: thay bản giả trong 200 vụ
            cases = [c for c in cases if c["case_id"] != "case-lan"]
        cases.append(case_from_state(ss.state))
        st.caption(f"Đã thêm vụ đang làm ({ss.state.case_id}) vào dữ liệu.")
    if ss.sample:
        clock = now()
    clusters = group_cases(cases)
    size = {c.case_id: len(cl.cases) for cl in clusters for c in cl.cases}

    def mask(value: str) -> str:
        return value[:2] + "•" * max(0, len(value) - 5) + value[-3:] if value and len(value) > 5 else "•••"

    st.subheader(f"Hàng đợi theo điểm khẩn ({len(cases)} vụ)")
    rows = []
    for c in cases:
        loss = max(0, sum(t["amount_vnd"] for t in c["transfers"]) - c.get("received_back_vnd", 0))
        last = datetime.fromisoformat(c["last_transfer_at"]) if c.get("last_transfer_at") else None
        score = urgency_score(net_loss_vnd=loss, last_out_at=last, now=clock,
                              linked_case_count=size.get(c["case_id"], 1) - 1)
        rows.append({"Điểm": score.score, "Vụ": c["case_id"], "Thiệt hại": format_vnd(loss),
                     "Chuyển cuối": fmt_time(last), "Cụm": size.get(c["case_id"], 1),
                     "TK nhận (che)": ", ".join(mask(t["account"]) for t in c["transfers"] if t.get("account"))})
    rows.sort(key=lambda r: -r["Điểm"])
    st.dataframe(rows[:30], width="stretch", hide_index=True)

    st.subheader(f"Cụm ({len(clusters)})")
    labels = {f"{cl.cluster_id}: {len(cl.cases)} vụ, {format_vnd(sum(c.net_loss_vnd for c in cl.cases))}": cl
              for cl in clusters}
    chosen = labels[st.selectbox("Chọn cụm", list(labels))]
    facts = cluster_facts(chosen, now=clock)
    c1, c2, c3 = st.columns(3)
    c1.metric("Số vụ", facts.case_count)
    c2.metric("Tổng thiệt hại", format_vnd(facts.total_loss_vnd))
    c3.metric("Còn trong giờ vàng", facts.cases_in_golden_window)
    st.table([{"Loại": l.kind.value, "Định danh": l.value, "Ngân hàng": l.bank.value if l.bank else "—",
               "Số vụ dùng": len(l.case_ids)} for l in chosen.links])
    if st.button("AI tóm tắt và soạn đề nghị phối hợp"):
        with st.spinner("Đang soạn..."):
            ss.summaries[chosen.cluster_id] = summarize_cluster(client(), chosen, now=clock, budget=budget())
    if chosen.cluster_id in ss.summaries:
        summary, warnings = ss.summaries[chosen.cluster_id]
        st.caption(f"Nguồn: {summary.source} {warnings or ''}")
        for para in summary.summary:
            st.write(para)
        for i, req in enumerate(summary.requests):
            with st.container(border=True):
                for para in req.paragraphs:
                    st.write(para)
                st.write("Định danh: " + ", ".join(x.value for x in req.identifiers))
                key = f"{chosen.cluster_id}:{i}"
                if key in ss.approved:
                    st.success("Đã duyệt (US-14)")
                elif st.button("Duyệt đề nghị này", key=f"ap-{key}"):
                    ss.approved.add(key)
                    st.rerun()
