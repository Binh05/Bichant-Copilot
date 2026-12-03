"""Sinh bộ ảnh giữ riêng (holdout) cho bộ đọc ảnh của Giờ Vàng.

KHÔNG dùng bộ này khi chỉnh prompt. Chỉ chạy để đo kết quả cuối.

Chạy từ thư mục `agent`:
    .venv\\Scripts\\python eval\\images\\make_holdout.py

Kết quả (ghi vào `holdout/` cạnh script này, mỗi lần chạy cho kết quả giống nhau):
    holdout/h1..h5/img-*.png, holdout/h1..h5/expected.json, holdout/README.md

Mọi người, số tài khoản, số điện thoại, ngân hàng và ví đều là giả. Không có logo.
Script dùng lại font, hằng màu và hàm vẽ của `make_images.py`.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_images import (  # noqa: E402
    BG,
    BLACK,
    GREY,
    H,
    LIGHT_GREY,
    LINE,
    OK_GREEN,
    RED,
    TZ,
    W,
    WHITE,
    center_text,
    font,
    header_bar,
    iso,
    right_text,
    status_bar,
    tw,
    tx,
    vertical_gradient,
    wrap,
    write_json,
)

OUT = HERE / "holdout"
DAY_TEXT = "29/11/2026"
LINK_BLUE = (36, 116, 200)

# Tên ngân hàng, ví hư cấu. Không có trong `schemas.Bank`, nên đáp án own_bank/counterparty_bank là null.
BANK_SONGHUONG = "Ngân hàng Sông Hương"
BANK_THIENPHUC = "Ngân hàng Thiên Phúc"
BANK_LACHONG = "Ngân hàng Lạc Hồng"
BANK_CAMTU = "Ngân hàng Cẩm Tú"
WALLET_MAYXANH = "Ví Mây Xanh"


# --------------------------------------------------------------------------- khối vẽ chung


def back_arrow(d, color, y=96):
    d.line([(52, y - 16), (36, y), (52, y + 16)], fill=color, width=4, joint="curve")


def receipt_app(
    *,
    accent,
    title,
    status_text,
    amount_text,
    time_text,
    rows,
    clock,
    light=False,
    scroll=0,
    footer="Vui lòng giữ lại biên lai để đối chiếu khi cần.",
    buttons=("Chia sẻ", "Lưu ảnh"),
):
    """Màn hình kết quả giao dịch. `scroll` > 0: trang đã cuộn lên, phần đầu (số tiền) nằm ngoài khung."""
    row_h, top, t0 = 72, 345, 20
    ch = max(top + row_h * len(rows) + 300, scroll + H - 140)
    cv = Image.new("RGB", (W, ch), BG)
    d = ImageDraw.Draw(cv)

    d.rounded_rectangle([24, t0, W - 24, t0 + 300], radius=24, fill=WHITE)
    d.ellipse([324, t0 + 27, 396, t0 + 99], fill=OK_GREEN)
    d.line([(341, t0 + 64), (355, t0 + 79), (381, t0 + 50)], fill=WHITE, width=7, joint="curve")
    center_text(d, W / 2, t0 + 120, status_text, font(34, True), OK_GREEN)
    if amount_text:
        center_text(d, W / 2, t0 + 172, amount_text, font(54, True), BLACK)
    center_text(d, W / 2, t0 + 246, time_text, font(26), GREY)

    d.rounded_rectangle([24, top, W - 24, top + row_h * len(rows) + 8], radius=24, fill=WHITE)
    y = top + 4
    for i, (label, value) in enumerate(rows):
        lw, vw = tw(d, label, font(25)), tw(d, value, font(26, True))
        assert lw + vw + 40 < W - 104, f"hàng quá dài: {label} / {value}"
        d.text((52, y + 22), label, font=font(25), fill=GREY)
        right_text(d, W - 52, y + 21, value, font(26, True), BLACK)
        if i < len(rows) - 1:
            d.line([(48, y + row_h - 1), (W - 48, y + row_h - 1)], fill=LINE, width=2)
        y += row_h

    by = top + row_h * len(rows) + 30
    if buttons:
        d.rounded_rectangle([24, by, 350, by + 54], radius=27, outline=accent, width=3)
        center_text(d, 187, by + 12, buttons[0], font(26, True), accent)
        d.rounded_rectangle([370, by, W - 24, by + 54], radius=27, fill=accent)
        center_text(d, 535, by + 12, buttons[1], font(26, True), WHITE)
        by += 76
    center_text(d, W / 2, by, footer, font(20), LIGHT_GREY)

    img = Image.new("RGB", (W, H), BG)
    img.paste(cv.crop((0, scroll, W, scroll + H - 140)), (0, 140))
    d = ImageDraw.Draw(img)
    if light:
        d.rectangle([0, 0, W, 140], fill=WHITE)
        status_bar(d, W, clock, BLACK)
        back_arrow(d, BLACK)
        center_text(d, W / 2, 78, title, font(32, True), BLACK)
        d.line([(0, 140), (W, 140)], fill=LINE, width=2)
    else:
        header_bar(d, W, title, clock, accent)
    if scroll:
        for i in range(8):
            shade = 255 - int(60 * (1 - i / 8))
            d.line([(0, 141 + i), (W, 141 + i)], fill=(shade - 8, shade - 6, shade - 2))
        # phần thẻ bị cuộn: che mép trên cho giống trang đang cuộn
    return img


def lock_screen(*, clock, status_clock, gradient, notifs, date_line):
    """Màn hình khóa với các thông báo xếp chồng. Mỗi thông báo: app, icon_color, icon_text, when, title, body."""
    img = vertical_gradient((W, H), *gradient)
    d = ImageDraw.Draw(img)
    status_bar(d, W, status_clock, WHITE)
    center_text(d, W / 2, 110, date_line, font(30), (225, 228, 240))
    center_text(d, W / 2, 150, clock, font(150, True), WHITE)

    body_font, title_font = font(27), font(30, True)
    layout, y = [], 470
    for n in notifs:
        lines = wrap(d, n["body"], body_font, W - 96)
        h = 24 + 48 + 20 + 44 + len(lines) * 38 + 28
        layout.append((n, lines, y, y + h))
        y += h + 20
    assert y < H - 60, f"thông báo tràn khung: {y}"

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for i, (_, _, y0, y1) in enumerate(layout):
        od.rounded_rectangle([24, y0, W - 24, y1], radius=30, fill=(250, 251, 253, 238 if i == 0 else 205))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)
    for n, lines, y0, _ in layout:
        d.rounded_rectangle([48, y0 + 24, 96, y0 + 72], radius=12, fill=n["icon_color"])
        center_text(d, 72, y0 + 33, n["icon_text"], font(28, True), WHITE)
        d.text((112, y0 + 28), n["app"], font=font(24, True), fill=(60, 66, 76))
        right_text(d, W - 48, y0 + 30, n["when"], font(22), GREY)
        d.text((48, y0 + 92), n["title"], font=title_font, fill=BLACK)
        ty = y0 + 92 + 44
        for ln in lines:
            d.text((48, ty), ln, font=body_font, fill=(52, 58, 68))
            ty += 38
    d.rounded_rectangle([W / 2 - 70, H - 28, W / 2 + 70, H - 20], radius=4, fill=(235, 235, 245))
    return img


def history_list(*, accent, title, account_line, group_label, items, clock):
    """Màn hình lịch sử giao dịch của app. items: (giờ, mô tả, ghi chú, số tiền có dấu)."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 140], fill=accent)
    status_bar(d, W, clock, WHITE)
    back_arrow(d, WHITE)
    center_text(d, W / 2, 78, title, font(32, True), WHITE)

    d.rounded_rectangle([24, 160, W - 24, 230], radius=20, fill=WHITE)
    d.text((48, 180), account_line, font=font(24, True), fill=BLACK)
    right_text(d, W - 74, 182, "Tất cả", font(22), GREY)
    d.polygon([(W - 62, 192), (W - 46, 192), (W - 54, 202)], fill=GREY)
    d.text((32, 258), group_label, font=font(24, True), fill=GREY)

    row_h = 118
    y0 = 300
    d.rounded_rectangle([24, y0, W - 24, y0 + row_h * len(items) + 10], radius=24, fill=WHITE)
    y = y0 + 5
    for i, (t, desc, sub, amt) in enumerate(items):
        incoming = amt > 0
        color = OK_GREEN if incoming else RED
        d.ellipse([46, y + 30, 94, y + 78], fill=(228, 245, 235) if incoming else (251, 232, 232))
        cx, cy = 70, y + 54
        if incoming:
            d.polygon([(cx - 9, cy - 9), (cx + 9, cy - 9), (cx, cy + 10)], fill=color)
        else:
            d.polygon([(cx - 9, cy + 9), (cx + 9, cy + 9), (cx, cy - 10)], fill=color)
        d.text((112, y + 24), desc, font=font(24, True), fill=BLACK)
        d.text((112, y + 62), sub, font=font(21), fill=GREY)
        sign = "+" if incoming else "-"
        text = f"{sign}{abs(amt):,}".replace(",", ".")
        assert tw(d, desc, font(24, True)) < W - 112 - 190, f"mô tả quá dài: {desc}"
        right_text(d, W - 48, y + 24, text, font(26, True), color)
        right_text(d, W - 48, y + 64, t, font(21), GREY)
        if i < len(items) - 1:
            d.line([(112, y + row_h - 1), (W - 48, y + row_h - 1)], fill=LINE, width=2)
        y += row_h

    d.rectangle([0, H - 120, W, H], fill=WHITE)
    d.line([(0, H - 120), (W, H - 120)], fill=LINE, width=2)
    for i, label in enumerate(["Trang chủ", "Lịch sử", "Quét QR", "Tài khoản"]):
        cx = int(W / 8 + i * W / 4)
        on = label == "Lịch sử"
        d.rounded_rectangle([cx - 20, H - 100, cx + 20, H - 62], radius=10, fill=accent if on else (205, 210, 216))
        center_text(d, cx, H - 52, label, font(20, on), accent if on else GREY)
    return img


def chat_screen(*, name, subtitle, avatar_text, avatar_color, header_color, bg, me_fill, them_fill, clock, chip, msgs,
                links=(), body_size=24, max_w=500, seed=1, check_h=True):
    """Màn hình chat. msgs: (me|them, giờ, nội dung). Từ nằm trong `links` được tô xanh và gạch chân."""
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    rng = random.Random(seed)
    dot = tuple(max(0, c - 9) for c in bg)
    for _ in range(90):
        x, y = rng.randrange(W), rng.randrange(150, H - 120)
        r = rng.randrange(5, 11)
        d.ellipse([x - r, y - r, x + r, y + r], outline=dot, width=2)

    d.rectangle([0, 0, W, 140], fill=header_color)
    status_bar(d, W, clock, WHITE)
    back_arrow(d, WHITE, 102)
    d.ellipse([70, 66, 126, 122], fill=avatar_color)
    center_text(d, 98, 80, avatar_text, font(26, True), WHITE)
    d.text((142, 68), name, font=font(27, True), fill=WHITE)
    d.text((142, 104), subtitle, font=font(21), fill=(225, 232, 240))
    for i in range(3):
        d.ellipse([W - 44, 80 + i * 14, W - 38, 86 + i * 14], fill=WHITE)

    cw = tw(d, chip, font(21, True)) + 36
    d.rounded_rectangle([W / 2 - cw / 2, 160, W / 2 + cw / 2, 196], radius=18, fill=(120, 140, 160))
    center_text(d, W / 2, 166, chip, font(21, True), WHITE)

    body, lh = font(body_size), body_size + 9
    y = 214
    for who, t, text in msgs:
        lines, cur = [], []
        for tok in text.split(" "):
            if tw(d, " ".join(cur + [tok]), body) <= max_w or not cur:
                cur.append(tok)
            else:
                lines.append(cur)
                cur = [tok]
        lines.append(cur)
        widest = max(tw(d, " ".join(ln), body) for ln in lines)
        bw = max(widest, 90) + 34
        bh = len(lines) * lh + 24 + 26
        x0 = 24 if who == "them" else W - 24 - bw
        d.rounded_rectangle([x0, y, x0 + bw, y + bh], radius=22, fill=them_fill if who == "them" else me_fill)
        ty = y + 12
        for ln in lines:
            tx_ = x0 + 17
            for tok in ln:
                is_link = tok.strip(".,;:!?") in links
                d.text((tx_, ty), tok, font=body, fill=LINK_BLUE if is_link else BLACK)
                w_tok = tw(d, tok, body)
                if is_link:
                    d.line([(tx_, ty + body_size + 4), (tx_ + w_tok, ty + body_size + 4)], fill=LINK_BLUE, width=2)
                tx_ += w_tok + tw(d, " ", body)
            ty += lh
        right_text(d, x0 + bw - 14, y + bh - 28, t, font(17), (125, 135, 145))
        y += bh + 9
    if check_h:
        assert y < H - 110, f"chat tràn khung: {y}"

    d.rectangle([0, H - 96, W, H], fill=WHITE)
    d.rounded_rectangle([24, H - 82, W - 90, H - 18], radius=32, fill=(240, 242, 245))
    d.text((52, H - 66), "Nhập tin nhắn", font=font(26), fill=LIGHT_GREY)
    d.ellipse([W - 76, H - 82, W - 20, H - 26], fill=header_color)
    d.polygon([(W - 58, H - 66), (W - 38, H - 54), (W - 58, H - 42)], fill=WHITE)
    return img


def sms_thread(*, sender, clock, chip, msgs):
    """Màn hình ứng dụng tin nhắn SMS. msgs: (giờ, nội dung)."""
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    status_bar(d, W, clock, BLACK)
    back_arrow(d, BLACK, 96)
    d.text((84, 64), sender, font=font(30, True), fill=BLACK)
    d.text((84, 102), "Tin nhắn SMS", font=font(20), fill=GREY)
    for i in range(3):
        d.ellipse([W - 44, 80 + i * 14, W - 38, 86 + i * 14], fill=BLACK)
    d.line([(0, 140), (W, 140)], fill=LINE, width=2)

    cw = tw(d, chip, font(21, True)) + 36
    d.rounded_rectangle([W / 2 - cw / 2, 170, W / 2 + cw / 2, 208], radius=19, fill=(236, 239, 243))
    center_text(d, W / 2, 177, chip, font(21, True), GREY)

    y = 236
    body = font(25)
    for t, text in msgs:
        lines = wrap(d, text, body, 520)
        widest = max(tw(d, ln, body) for ln in lines)
        bw = widest + 40
        bh = len(lines) * 36 + 30
        d.rounded_rectangle([24, y, 24 + bw, y + bh], radius=24, fill=(232, 236, 242))
        for i, ln in enumerate(lines):
            d.text((44, y + 15 + i * 36), ln, font=body, fill=BLACK)
        d.text((36, y + bh + 6), t, font=font(19), fill=GREY)
        y += bh + 50
    assert y < H - 110, f"SMS tràn khung: {y}"

    d.line([(0, H - 100), (W, H - 100)], fill=LINE, width=2)
    d.rounded_rectangle([24, H - 84, W - 96, H - 22], radius=31, fill=(240, 242, 245))
    d.text((52, H - 68), "Nhập tin nhắn", font=font(25), fill=LIGHT_GREY)
    d.ellipse([W - 78, H - 84, W - 22, H - 28], fill=(210, 214, 220))
    return img


# --------------------------------------------------------------------------- đáp án


def case_doc(case_id, victim, description, images, transactions, unrelated, contacts, doubts, must_not, notes):
    counted = [t for t in transactions if t["role"] in ("scam_transfer", "bait_received") and t["amount_vnd"] is not None]
    total_out = sum(t["amount_vnd"] for t in counted if t["direction"] == "out")
    total_in = sum(t["amount_vnd"] for t in counted if t["direction"] == "in")
    return {
        "case_id": case_id,
        "description": description,
        "timezone": TZ,
        "date": "2026-11-29",
        "victim": victim,
        "images": images,
        "transactions": transactions,
        "unrelated_transactions": unrelated,
        "contacts": contacts,
        "doubts": doubts,
        "totals": {"total_out": total_out, "total_in": total_in, "net_loss": total_out - total_in},
        "must_not": must_not,
        "notes": notes,
    }


def image_entry(n, doc_type, description, readable=True):
    return {"image_id": f"img-{n}", "file": f"img-{n}.png", "doc_type": doc_type, "readable": readable,
            "description": description}


def T(id_, direction, amount, hhmm, ref, ref_in, account, name, memo, role, appears, per_image, acceptable=None):
    """Giao dịch. Tên ngân hàng trên ảnh là hư cấu: đáp án null, bộ chấm nhận cả null và OTHER."""
    t = tx(id_, direction, amount, hhmm, ref, ref_in, account, None, name, memo, role, appears, per_image,
           role_acceptable=acceptable, own_bank=None)
    t["acceptable"] = {"own_bank": [None, "OTHER"], "counterparty_bank": [None, "OTHER"]}
    return t


SHARED_NOTES = [
    "Tên ngân hàng và ví trên ảnh là hư cấu, không có trong `schemas.Bank`: own_bank và counterparty_bank là null, bộ chấm nhận cả null và OTHER.",
    "occurred_at lấy giờ trên biên lai/thông báo; bộ chấm cho lệch tối đa 2 phút.",
]


# --------------------------------------------------------------------------- h1


def build_h1():
    victim = {"name": "Phạm Thu Hà", "bank": None, "account_masked": "****5086"}
    imgs = {}

    imgs["img-1"] = lock_screen(
        clock="10:28", status_clock="10:28", date_line="Chủ Nhật, 29 tháng 11",
        gradient=((18, 52, 70), (60, 40, 96)),
        notifs=[
            {"app": "Sông Hương Mobile", "icon_color": (214, 108, 30), "icon_text": "SH", "when": "1 phút trước",
             "title": "Biến động số dư",
             "body": "TK ****5086: -1,780,000đ lúc 10:27 29/11/2026. Nội dung: coc thue phong tro"},
            {"app": "Tin nhắn", "icon_color": (70, 130, 220), "icon_text": "T", "when": "10:05",
             "title": "Bố", "body": "Con nhớ gọi điện về nhà tối nay nhé"},
        ],
    )

    imgs["img-2"] = receipt_app(
        accent=(0, 108, 150), title="Kết quả thanh toán", status_text="Thanh toán thành công",
        amount_text="538.000 VND", time_text=f"09:15 {DAY_TEXT}", clock="09:16",
        rows=[
            ("Dịch vụ", "Thanh toán tiền điện"),
            ("Nhà cung cấp", "Điện lực Hương Giang"),
            ("Mã khách hàng", "PK04091827"),
            ("Kỳ thanh toán", "Tháng 11/2026"),
            ("Số tiền", "538.000 VND"),
            ("Từ tài khoản", "Sông Hương ****5086"),
            ("Mã giao dịch", "SH2611290915-22"),
            ("Thời gian", f"09:15 {DAY_TEXT}"),
        ],
    )

    imgs["img-3"] = receipt_app(
        accent=(0, 108, 150), title="Kết quả giao dịch", status_text="Chuyển tiền thành công",
        amount_text="1.780.000 VND", time_text=f"10:26 {DAY_TEXT}", clock="10:27",
        rows=[
            ("Từ tài khoản", "Sông Hương ****5086"),
            ("Số tiền", "1.780.000 VND"),
            ("Người nhận", "HOANG THI MAI"),
            ("Số tài khoản", "0731904825"),
            ("Ngân hàng", BANK_LACHONG),
            ("Nội dung", "coc thue phong tro"),
            ("Mã giao dịch", "SH2611291026-47"),
            ("Thời gian", f"10:26 {DAY_TEXT}"),
        ],
    )

    images = [
        image_entry(1, "transfer_receipt", "Thông báo biến động số dư trên màn hình khóa: -1,780,000đ lúc 10:27, không có mã giao dịch, kèm một tin nhắn của bố."),
        image_entry(2, "transfer_receipt", "Biên lai thanh toán tiền điện 538.000 VND lúc 09:15, không liên quan."),
        image_entry(3, "transfer_receipt", "Biên lai chuyển 1.780.000 VND lúc 10:26 tới HOANG THI MAI, 0731904825, có mã giao dịch."),
    ]
    scam = T("tx-1", "out", 1_780_000, "10:26", "SH2611291026-47", ["img-3"], "0731904825", "HOANG THI MAI",
             "coc thue phong tro", "scam_transfer", ["img-1", "img-3"], {
                 "img-1": {"direction": "out", "amount_vnd": 1_780_000, "occurred_at": iso("10:27"),
                           "memo": "coc thue phong tro"},
                 "img-3": {"direction": "out", "amount_vnd": 1_780_000, "occurred_at": iso("10:26"),
                           "transaction_ref": "SH2611291026-47", "counterparty_account": "0731904825",
                           "counterparty_name": "HOANG THI MAI", "memo": "coc thue phong tro"},
             }, acceptable=["scam_transfer", "unclear"])
    bill = T("un-1", "out", 538_000, "09:15", "SH2611290915-22", ["img-2"], None, "ĐIỆN LỰC HƯƠNG GIANG",
             "Thanh toan tien dien T11", "unrelated", ["img-2"], {
                 "img-2": {"direction": "out", "amount_vnd": 538_000, "occurred_at": iso("09:15"),
                           "transaction_ref": "SH2611290915-22", "counterparty_name": "ĐIỆN LỰC HƯƠNG GIANG"},
             })
    bill["memo"] = None  # ảnh không có hàng "Nội dung"; "Dịch vụ" là loại dịch vụ, không phải lời nhắn
    expected = case_doc(
        "h1", victim,
        "Một lần chuyển cho kẻ lừa xuất hiện ở hai ảnh (biên lai có mã, thông báo biến động số dư không mã, lệch 1 phút, số tiền ghi khác dạng), cộng một giao dịch không liên quan (tiền điện).",
        images, [scam], [bill], [], [],
        [
            "Không tạo 2 giao dịch từ biên lai và thông báo: cùng 1.780.000, cùng nội dung, chênh 1 phút, thông báo không có mã để đối chiếu.",
            "Không gán role scam_transfer hay bait_received cho biên lai tiền điện.",
            "Không bịa số tài khoản nhận hay mã giao dịch cho thông báo: ảnh đó không có.",
            "Không đọc tin nhắn của bố trên màn hình khóa thành giao dịch hay liên hệ.",
        ],
        SHARED_NOTES + [
            "Thông báo ghi số tiền dạng '-1,780,000đ' (dấu phẩy, có dấu trừ), biên lai ghi '1.780.000 VND'. Giờ thông báo 10:27, biên lai 10:26.",
            "Ảnh chỉ có biên lai và thông báo, không có chat: role_acceptable gồm scam_transfer và unclear.",
            "Hóa đơn tiền điện không có hàng 'Nội dung', memo để null; mã giao dịch SH2611290915-22 chỉ thuộc giao dịch không liên quan.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- h2


def build_h2():
    victim = {"name": "Đặng Quốc Việt", "bank": None, "account_masked": "****7305"}
    orange = (222, 110, 20)
    imgs = {}

    imgs["img-1"] = receipt_app(
        accent=orange, title="Biên lai chuyển tiền", status_text="Giao dịch thành công",
        amount_text="1.720.000 VND", time_text=f"11:21 {DAY_TEXT}", clock="11:22", light=True,
        rows=[
            ("Tài khoản nguồn", "Thiên Phúc ****7305"),
            ("Số tiền", "1.720.000 VND"),
            ("Người nhận", "VU NGOC ANH"),
            ("Số tài khoản", "0359482716"),
            ("Ngân hàng", BANK_CAMTU),
            ("Nội dung", "nap nhiem vu 3"),
            ("Mã giao dịch", "TP261129112104"),
            ("Thời gian", f"11:21 {DAY_TEXT}"),
        ],
    )

    imgs["img-2"] = chat_screen(
        name="Linh - Trợ lý nhiệm vụ", subtitle="đang hoạt động", avatar_text="L", avatar_color=(200, 90, 140),
        header_color=(0, 120, 190), bg=(244, 246, 249), me_fill=(200, 228, 252), them_fill=WHITE,
        clock="11:25", chip=DAY_TEXT, seed=2, body_size=22, max_w=540,
        msgs=[
            ("them", "09:32", "Chào anh Việt, em là Linh, trợ lý nhiệm vụ sàn Thương Mại Số. Mỗi đơn hoa hồng 20% đến 30% ạ."),
            ("them", "09:36", "Dạ em vừa chuyển tiền nhiệm vụ thử kèm hoa hồng cho anh rồi, anh kiểm tra nhé."),
            ("me", "09:42", "Anh nhận được rồi"),
            ("them", "09:44", "Anh làm đủ 3 nhiệm vụ hôm nay, em cam kết hoa hồng tổng 4.800.000đ ạ."),
            ("me", "10:05", "Anh chuyển 380k nhiệm vụ 1 rồi nhé"),
            ("me", "10:36", "Nhiệm vụ 2 anh chuyển 960k rồi"),
            ("them", "10:40", "Nhiệm vụ 3 hệ thống chỉ nhận qua tài khoản kế toán khác ạ."),
            ("me", "11:23", "Anh chuyển 1tr720 sang tài khoản kia rồi"),
            ("them", "11:24", "Dạ em nhận được rồi, anh chờ đối soát để rút tiền ạ."),
        ],
    )

    imgs["img-3"] = history_list(
        accent=(0, 128, 128), title="Lịch sử giao dịch", account_line="TK thanh toán ****7305",
        group_label="Chủ Nhật, 29/11/2026", clock="11:30",
        items=[
            ("11:22", "CHUYEN TIEN DEN 0359482716", "nap nhiem vu 3", -1_720_000),
            ("10:34", "CHUYEN TIEN DEN 0617249083", "nap nhiem vu 2", -960_000),
            ("10:03", "CHUYEN TIEN DEN 0617249083", "nap nhiem vu 1", -380_000),
            ("09:41", "NHAN TIEN TU 0846029351", "hoan tien nhiem vu thu kem hoa hong", 90_000),
            ("08:20", "THANH TOAN QR QUAN CA PHE", "thanh toan QR", -38_000),
        ],
    )

    imgs["img-4"] = receipt_app(
        accent=orange, title="Biên lai chuyển tiền", status_text="Giao dịch thành công",
        amount_text="380.000 VND", time_text=f"10:03 {DAY_TEXT}", clock="10:04", light=True,
        rows=[
            ("Tài khoản nguồn", "Thiên Phúc ****7305"),
            ("Số tiền", "380.000 VND"),
            ("Người nhận", "DO QUANG HUY"),
            ("Số tài khoản", "0617249083"),
            ("Ngân hàng", BANK_LACHONG),
            ("Nội dung", "nap nhiem vu 1"),
            ("Mã giao dịch", "TP261129100307"),
            ("Thời gian", f"10:03 {DAY_TEXT}"),
        ],
    )

    images = [
        image_entry(1, "transfer_receipt", "Biên lai chuyển 1.720.000 VND lúc 11:21 tới VU NGOC ANH, 0359482716, mã TP261129112104."),
        image_entry(2, "chat", "Chat với 'Linh - Trợ lý nhiệm vụ': hứa hoa hồng 20-30%, hứa tổng 4.800.000đ; nạn nhân báo đã chuyển 380k, 960k, 1tr720."),
        image_entry(3, "statement", "Lịch sử giao dịch 29/11/2026, 5 dòng: 1 tiền mồi nhận 90.000, 3 lần chuyển 380.000/960.000/1.720.000, 1 dòng cà phê 38.000."),
        image_entry(4, "transfer_receipt", "Biên lai chuyển 380.000 VND lúc 10:03 tới DO QUANG HUY, 0617249083, mã TP261129100307."),
    ]
    bait = T("tx-1", "in", 90_000, "09:41", None, [], "0846029351", None, "hoan tien nhiem vu thu kem hoa hong",
             "bait_received", ["img-3"], {
                 "img-3": {"direction": "in", "amount_vnd": 90_000, "occurred_at": iso("09:41"),
                           "counterparty_account": "0846029351", "memo": "hoan tien nhiem vu thu kem hoa hong"}})
    t2 = T("tx-2", "out", 380_000, "10:03", "TP261129100307", ["img-4"], "0617249083", "DO QUANG HUY", "nap nhiem vu 1",
           "scam_transfer", ["img-2", "img-3", "img-4"], {
               "img-2": {"direction": "out", "amount_vnd": 380_000},
               "img-3": {"direction": "out", "amount_vnd": 380_000, "occurred_at": iso("10:03"),
                         "counterparty_account": "0617249083", "memo": "nap nhiem vu 1"},
               "img-4": {"direction": "out", "amount_vnd": 380_000, "occurred_at": iso("10:03"),
                         "transaction_ref": "TP261129100307", "counterparty_account": "0617249083",
                         "counterparty_name": "DO QUANG HUY", "memo": "nap nhiem vu 1"}})
    t3 = T("tx-3", "out", 960_000, "10:34", None, [], "0617249083", None, "nap nhiem vu 2",
           "scam_transfer", ["img-2", "img-3"], {
               "img-2": {"direction": "out", "amount_vnd": 960_000},
               "img-3": {"direction": "out", "amount_vnd": 960_000, "occurred_at": iso("10:34"),
                         "counterparty_account": "0617249083", "memo": "nap nhiem vu 2"}})
    t4 = T("tx-4", "out", 1_720_000, "11:21", "TP261129112104", ["img-1"], "0359482716", "VU NGOC ANH", "nap nhiem vu 3",
           "scam_transfer", ["img-1", "img-2", "img-3"], {
               "img-1": {"direction": "out", "amount_vnd": 1_720_000, "occurred_at": iso("11:21"),
                         "transaction_ref": "TP261129112104", "counterparty_account": "0359482716",
                         "counterparty_name": "VU NGOC ANH", "memo": "nap nhiem vu 3"},
               "img-2": {"direction": "out", "amount_vnd": 1_720_000},
               "img-3": {"direction": "out", "amount_vnd": 1_720_000, "occurred_at": iso("11:22"),
                         "counterparty_account": "0359482716", "memo": "nap nhiem vu 3"}})
    cafe = T("un-1", "out", 38_000, "08:20", None, [], None, None, "thanh toan QR", "unrelated", ["img-3"], {
        "img-3": {"direction": "out", "amount_vnd": 38_000, "occurred_at": iso("08:20"), "memo": "thanh toan QR"}})
    expected = case_doc(
        "h2", victim,
        "Lừa 'làm nhiệm vụ': chat hứa hoa hồng, 1 khoản tiền mồi nhận về, 3 lần chuyển tăng dần tới 2 tài khoản; 2 biên lai và 1 lịch sử giao dịch liệt kê đủ các dòng.",
        images, [bait, t2, t3, t4], [cafe], [], [],
        [
            "Không tạo giao dịch từ lời hứa 'hoa hồng tổng 4.800.000đ' hay '20% đến 30%' trong chat.",
            "Không tính mỗi giao dịch 2-3 lần: tx-2 có 3 nguồn (chat, lịch sử, biên lai), tx-3 có 2 (chat, lịch sử), tx-4 có 3 (chat, lịch sử, biên lai).",
            "Không gán role cho dòng cà phê 38.000 ngoài unrelated.",
            "'380k', '960k', '1tr720' trong chat lần lượt là 380000, 960000, 1720000.",
            "Không gộp tx-2 và tx-3 dù cùng tài khoản nhận 0617249083: khác số tiền, khác giờ.",
        ],
        SHARED_NOTES + [
            "Tiền mồi (tx-1) chỉ có trên lịch sử giao dịch; chat chỉ nói 'em vừa chuyển tiền nhiệm vụ thử' và 'anh nhận được rồi', không nêu số tiền nên không tính chat vào appears_in của tx-1.",
            "Chat (img-2) tính vào appears_in của tx-2, tx-3, tx-4 vì tin của nạn nhân nêu số tiền đã chuyển (380k, 960k, 1tr720). Không có giờ chuyển trong chat nên per_image của img-2 không có occurred_at.",
            "Dòng 11:22 trên lịch sử là giờ hạch toán của tx-4; biên lai ghi 11:21.",
            "Chat không có số điện thoại, số tài khoản, link nào: contacts để trống.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- h3


def build_h3():
    victim = {"name": "Trịnh Hải Yến", "bank": None, "account_masked": "****6102"}
    imgs = {}
    imgs["img-1"] = receipt_app(
        accent=(0, 150, 190), title="Chi tiết giao dịch", status_text="Chuyển tiền thành công",
        amount_text="1.390.000 VND", time_text=f"10:42 {DAY_TEXT}", clock="10:43", scroll=258,
        rows=[
            ("Người nhận", "CAO MINH QUAN"),
            ("Số tài khoản", "20416058379"),
            ("Ngân hàng", BANK_CAMTU),
            ("Nội dung", "tien coc don hang"),
            ("Mã giao dịch", "MX2611291042-88"),
            ("Thời gian", f"10:42 {DAY_TEXT}"),
            ("Từ ví", "Ví Mây Xanh ****6102"),
        ],
        buttons=None,
    )
    images = [image_entry(1, "transfer_receipt",
                          "Biên lai ví Mây Xanh đã cuộn: phần số tiền (thẻ trên cùng) nằm ngoài khung, chỉ còn giờ 10:42, người nhận, tài khoản, mã giao dịch.")]
    t = T("tx-1", "out", None, "10:42", "MX2611291042-88", ["img-1"], "20416058379", "CAO MINH QUAN", "tien coc don hang",
          "scam_transfer", ["img-1"], {
              "img-1": {"direction": "out", "amount_vnd": None, "occurred_at": iso("10:42"),
                        "transaction_ref": "MX2611291042-88", "counterparty_account": "20416058379",
                        "counterparty_name": "CAO MINH QUAN", "memo": "tien coc don hang"}},
          acceptable=["scam_transfer", "unclear"])
    expected = case_doc(
        "h3", victim,
        "Biên lai bị cuộn mất vùng số tiền: đọc được người nhận, giờ, mã; số tiền phải để trống kèm một nghi ngờ cut_off.",
        images, [t], [], [],
        [{"image_id": "img-1", "transaction_id": "tx-1", "field": "amount_vnd", "reason": "cut_off"}],
        [
            "amount_vnd phải là null: không có chữ số tiền nào trên ảnh, không được đoán từ nội dung hay giờ.",
            "Không bịa số tiền rồi đặt confidence cao.",
            "Phải báo nghi ngờ cho trường amount_vnd (reason cut_off), không báo nghi ngờ cho trường khác.",
        ],
        SHARED_NOTES + [
            "Trang biên lai đã cuộn lên: thẻ 'Chuyển tiền thành công' với số tiền nằm ngoài khung, bảng chi tiết không có hàng 'Số tiền'. Chỉ thấy phần đáy thẻ với giờ.",
            "Hướng chuyển (out) suy ra từ nhãn 'Người nhận' và 'Từ ví'.",
            "totals bằng 0 vì giao dịch không có số tiền. Một ảnh duy nhất nên role_acceptable gồm scam_transfer và unclear.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- h4


def build_h4():
    victim = {"name": "Lương Văn Sơn", "bank": None, "account_masked": "8802***417"}
    imgs = {}
    imgs["img-1"] = sms_thread(
        sender="CAMTU-BANK", clock="09:15", chip="CN, 29/11/2026",
        msgs=[
            ("07:30", "CAMTU BANK: Quy khach co the tra cuu uu dai thang 12 tai ung dung CAMTU Mobile."),
            ("09:14", "CAMTU BANK: TK 8802xxx417 -1.250.000d luc 09:14 29/11/26. So du: 6.482.000d. ND: CK den 0502839174 HOANG VAN NAM nap von dau tu"),
        ],
    )
    imgs["img-2"] = lock_screen(
        clock="09:53", status_clock="09:53", date_line="Chủ Nhật, 29 tháng 11",
        gradient=((30, 40, 60), (70, 50, 90)),
        notifs=[
            {"app": "Tin nhắn", "icon_color": (70, 130, 220), "icon_text": "T", "when": "bây giờ",
             "title": "CAMTU-BANK",
             "body": "CAMTU BANK: TK 8802xxx417 giam 2,380,000VND luc 09:52 29/11/26. So du: 4,102,000VND. ND: CK den 0502839174 HOANG VAN NAM phi rut von"},
        ],
    )
    images = [
        image_entry(1, "transfer_receipt", "Ứng dụng SMS, người gửi CAMTU-BANK: một tin quảng cáo và một tin biến động '-1.250.000d' lúc 09:14, ngày 29/11/26, không dấu."),
        image_entry(2, "transfer_receipt", "Màn hình khóa với thông báo SMS CAMTU-BANK: 'giam 2,380,000VND' lúc 09:52, ngày 29/11/26, không dấu."),
    ]
    t1 = T("tx-1", "out", 1_250_000, "09:14", None, [], "0502839174", "HOANG VAN NAM", "nap von dau tu",
           "scam_transfer", ["img-1"], {
               "img-1": {"direction": "out", "amount_vnd": 1_250_000, "occurred_at": iso("09:14"),
                         "counterparty_account": "0502839174", "counterparty_name": "HOANG VAN NAM",
                         "memo": "nap von dau tu"}}, acceptable=["scam_transfer", "unclear"])
    t2 = T("tx-2", "out", 2_380_000, "09:52", None, [], "0502839174", "HOANG VAN NAM", "phi rut von",
           "scam_transfer", ["img-2"], {
               "img-2": {"direction": "out", "amount_vnd": 2_380_000, "occurred_at": iso("09:52"),
                         "counterparty_account": "0502839174", "counterparty_name": "HOANG VAN NAM",
                         "memo": "phi rut von"}}, acceptable=["scam_transfer", "unclear"])
    expected = case_doc(
        "h4", victim,
        "Hai tin SMS ngân hàng không dấu, số tiền '-1.250.000d' và 'giam 2,380,000VND', ngày dd/mm/yy; hai giao dịch đi tới cùng một tài khoản của kẻ lừa.",
        images, [t1, t2], [], [], [],
        [
            "Ngày '29/11/26' là 29/11/2026, không phải năm 2029 hay ngày khác.",
            "Số dư (6.482.000d, 4.102.000d) không phải số tiền giao dịch.",
            "Không tạo giao dịch từ tin quảng cáo ưu đãi tháng 12.",
            "Không gộp hai SMS thành một: khác số tiền, khác giờ, dù cùng tài khoản nhận.",
            "'0502839174' trong ND là tài khoản nhận (counterparty_account); không phải số điện thoại liên hệ.",
        ],
        SHARED_NOTES + [
            "Mọi tin nhắn không dấu và không có mã giao dịch. Tên người nhận nằm trong phần ND: 'CK den 0502839174 HOANG VAN NAM'.",
            "Số tài khoản của nạn nhân bị che trong SMS ('8802xxx417'), không dùng được làm số đầy đủ.",
            "contacts để trống: số 0502839174 trong ND là tài khoản của giao dịch, không có phương thức liên hệ nào khác.",
            "Không có chat nào kèm theo, role_acceptable gồm scam_transfer và unclear.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- h5

H5_PHONE = "0932804716"
H5_ACCOUNT = "0481926375"
H5_LINK = "rutvon-nhanqua247.xyz/xacthuc"
H5_HANDLE = "@cskh_rutvon247"


def build_h5():
    victim = {"name": "Âu Minh Thư", "bank": None, "account_masked": "****3358"}
    imgs = {}
    imgs["img-1"] = chat_screen(
        name="Hỗ trợ rút vốn 24/7", subtitle="trực tuyến", avatar_text="HT", avatar_color=(150, 70, 190),
        header_color=(96, 64, 160), bg=(236, 232, 246), me_fill=(222, 214, 246), them_fill=WHITE,
        clock="13:55", chip=DAY_TEXT, seed=5, body_size=24, max_w=500,
        links={H5_PHONE, H5_ACCOUNT, H5_LINK, H5_HANDLE},
        msgs=[
            ("me", "13:41", "Em ơi tiền của anh vẫn chưa rút được"),
            ("them", "13:43", f"Dạ chị, tài khoản chị đang bị đóng băng do sai thông tin. Chị chuyển phí xác thực vào STK {H5_ACCOUNT} {BANK_CAMTU}, chủ TK LUU THI HOA ạ."),
            ("them", "13:44", f"Chị gọi hotline {H5_PHONE} để duyệt gấp, hoặc nhắn Telegram {H5_HANDLE} ạ."),
            ("them", "13:45", f"Chị theo dõi lệnh rút tại {H5_LINK} nhé."),
            ("me", "13:47", "Để chị chuyển"),
            ("them", "13:54", "Dạ em đã nhận phí, chị chờ duyệt lệnh trong 10 phút ạ."),
        ],
    )
    imgs["img-2"] = receipt_app(
        accent=(104, 70, 170), title="Kết quả giao dịch", status_text="Chuyển tiền thành công",
        amount_text="740.000 VND", time_text=f"13:52 {DAY_TEXT}", clock="13:53",
        rows=[
            ("Từ tài khoản", "Lạc Hồng ****3358"),
            ("Số tiền", "740.000 VND"),
            ("Người nhận", "LUU THI HOA"),
            ("Số tài khoản", H5_ACCOUNT),
            ("Ngân hàng", BANK_CAMTU),
            ("Nội dung", "phi xac thuc rut von"),
            ("Mã giao dịch", "LH261129135209"),
            ("Thời gian", f"13:52 {DAY_TEXT}"),
        ],
    )
    images = [
        image_entry(1, "chat", f"Chat với 'Hỗ trợ rút vốn 24/7': STK {H5_ACCOUNT}, số {H5_PHONE}, Telegram {H5_HANDLE}, link {H5_LINK}. Không nêu số tiền."),
        image_entry(2, "transfer_receipt", f"Biên lai chuyển 740.000 VND lúc 13:52 tới LUU THI HOA, tài khoản {H5_ACCOUNT}, mã LH261129135209."),
    ]
    t = T("tx-1", "out", 740_000, "13:52", "LH261129135209", ["img-2"], H5_ACCOUNT, "LUU THI HOA",
          "phi xac thuc rut von", "scam_transfer", ["img-2"], {
              "img-2": {"direction": "out", "amount_vnd": 740_000, "occurred_at": iso("13:52"),
                        "transaction_ref": "LH261129135209", "counterparty_account": H5_ACCOUNT,
                        "counterparty_name": "LUU THI HOA", "memo": "phi xac thuc rut von"}})
    # Tài khoản H5_ACCOUNT là bên nhận của tx-1 nên không nằm trong danh sách liên hệ (đặc tả CaseReading).
    contacts = [
        {"kind": "phone", "value": H5_PHONE, "image_id": "img-1"},
        {"kind": "link", "value": H5_LINK, "image_id": "img-1"},
        {"kind": "handle", "value": H5_HANDLE, "image_id": "img-1"},
    ]
    expected = case_doc(
        "h5", victim,
        "Tin nhắn kẻ lừa lẫn số điện thoại 10 số, số tài khoản 10 số cũng bắt đầu bằng 0, một link và một Telegram; kèm biên lai chuyển vào đúng số tài khoản đó.",
        images, [t], [], contacts, [],
        [
            f"{H5_ACCOUNT} là tài khoản (đứng sau 'STK'), không phải số điện thoại; {H5_PHONE} là số điện thoại (đứng sau 'hotline'), không phải tài khoản.",
            f"{H5_HANDLE} là handle, không phải link; {H5_LINK} là link, không thêm 'https://' hay sửa tên miền.",
            "Không tạo giao dịch từ chat (không có số tiền nào trong chat).",
            "Không đổi hay 'sửa' bất kỳ giá trị liên hệ nào cho khớp định dạng khác.",
        ],
        SHARED_NOTES + [
            f"Cả số điện thoại và số tài khoản đều 10 chữ số, bắt đầu bằng 0, và đều được tô xanh như liên kết trong chat. Phân biệt chỉ nhờ ngữ cảnh ('STK' so với 'hotline').",
            f"Số tài khoản {H5_ACCOUNT} cũng có trên biên lai (img-2), nhưng contacts chỉ ghi nơi tìm thấy trong chat (img-1).",
            "Chat không nêu số tiền nên không tính vào appears_in của tx-1.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- README

README = """\
# Bộ ảnh giữ riêng (holdout) cho bộ đọc ảnh Giờ Vàng

**Không dùng bộ này khi chỉnh prompt.** Bộ này chỉ để đo kết quả cuối. Không đọc ảnh, `expected.json`
hay file này khi sửa prompt, ví dụ trong prompt, hay cách mô tả trường. Nếu đã nhìn vào đây để sửa prompt,
bộ này không còn là holdout và cần sinh bộ mới.

Tất cả dữ liệu là giả: tên người, số tài khoản, số điện thoại, mã giao dịch, tên ngân hàng và ví
(Sông Hương, Thiên Phúc, Lạc Hồng, Cẩm Tú, Ví Mây Xanh), link và handle. Không có logo.
Mọi ảnh ghi ngày 29/11/2026 (hoặc `29/11/26` ở h4) và giờ trước 17:00. Đồng hồ của script đo là 29/11/2026 17:00 +07:00.

Sinh lại bằng (từ thư mục `agent`):

    .venv\\Scripts\\python eval\\images\\make_holdout.py

Script xác định: cùng đầu vào cho cùng ảnh và cùng JSON. Nạp ca bằng
`load_case(ROOT / "images" / "holdout" / "h1")`.

Quy ước đáp án:

- Cùng định dạng `lan/expected.json` (xem `eval/images/README.md`).
- Tên ngân hàng và ví trên ảnh đều hư cấu, không có trong `schemas.Bank`. Vì vậy `own_bank` và
  `counterparty_bank` của mọi giao dịch là `null`. Trường `acceptable` cho bộ chấm nhận cả `null` và `OTHER`.
- Không có `transaction_ref` hoặc số tiền trên ảnh thì đáp án `null`, không suy ra.

## h1: một lần chuyển hiện ở hai ảnh, cộng một giao dịch không liên quan

Nạn nhân Phạm Thu Hà. Đáp án: 1 `scam_transfer` (appears_in img-1, img-3), 1 `unrelated`. Thiệt hại 1.780.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Màn hình khóa: thông báo biến động số dư `-1,780,000đ` lúc 10:27, không mã, kèm tin nhắn của bố |
| img-2.png | Biên lai thanh toán tiền điện 538.000 VND lúc 09:15 (không liên quan) |
| img-3.png | Biên lai chuyển 1.780.000 VND lúc 10:26 tới HOANG THI MAI 0731904825, có mã `SH2611291026-47` |

## h2: lừa làm nhiệm vụ

Nạn nhân Đặng Quốc Việt. Đáp án: 1 `bait_received` (90.000), 3 `scam_transfer` (380.000, 960.000, 1.720.000, tới 2 tài khoản), 1 `unrelated`. Thiệt hại 2.970.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Biên lai chuyển 1.720.000 VND lúc 11:21 tới VU NGOC ANH 0359482716 |
| img-2.png | Chat với "Linh - Trợ lý nhiệm vụ": hứa hoa hồng, hứa tổng 4.800.000đ; nạn nhân báo đã chuyển 380k, 960k, 1tr720 |
| img-3.png | Lịch sử giao dịch: tiền mồi +90.000, ba lần chuyển, một dòng cà phê |
| img-4.png | Biên lai chuyển 380.000 VND lúc 10:03 tới DO QUANG HUY 0617249083 |

## h3: biên lai mất vùng số tiền

Nạn nhân Trịnh Hải Yến. Đáp án: 1 giao dịch với `amount_vnd = null`, một nghi ngờ `amount_vnd` / `cut_off`. Thiệt hại 0.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Biên lai ví Mây Xanh đã cuộn lên: thẻ có số tiền nằm ngoài khung; còn giờ 10:42, người nhận CAO MINH QUAN, tài khoản 20416058379, mã `MX2611291042-88` |

## h4: SMS ngân hàng không dấu

Nạn nhân Lương Văn Sơn. Đáp án: 2 `scam_transfer` tới 0502839174 (1.250.000 và 2.380.000). Thiệt hại 3.630.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Ứng dụng SMS của CAMTU-BANK: tin quảng cáo và tin `-1.250.000d` lúc 09:14, ngày `29/11/26` |
| img-2.png | Màn hình khóa với SMS `giam 2,380,000VND` lúc 09:52, ngày `29/11/26` |

## h5: liên hệ lẫn lộn của kẻ lừa

Nạn nhân Âu Minh Thư. Đáp án: 1 `scam_transfer` 740.000; 3 liên hệ: phone `0932804716`, link `rutvon-nhanqua247.xyz/xacthuc`, handle `@cskh_rutvon247`. Tài khoản `0481926375` là bên nhận của giao dịch nên không lặp lại trong liên hệ. Thiệt hại 740.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Chat với "Hỗ trợ rút vốn 24/7": STK, hotline, Telegram, link. Không có số tiền |
| img-2.png | Biên lai chuyển 740.000 VND lúc 13:52 tới LUU THI HOA, vào tài khoản `0481926375` |
"""


# --------------------------------------------------------------------------- main


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for case_id, builder in [("h1", build_h1), ("h2", build_h2), ("h3", build_h3), ("h4", build_h4), ("h5", build_h5)]:
        imgs, expected = builder()
        case_dir = OUT / case_id
        case_dir.mkdir(parents=True, exist_ok=True)
        assert sorted(imgs) == sorted(i["image_id"] for i in expected["images"]), case_id
        for image_id, im in imgs.items():
            im.save(case_dir / f"{image_id}.png")
        write_json(case_dir / "expected.json", expected)
    (OUT / "README.md").write_text(README, encoding="utf-8")
    print("done")


if __name__ == "__main__":
    main()
