"""Sinh bộ ảnh giữ riêng thứ hai, kiểu "giống ảnh người dùng thật", cho bộ đọc ảnh của Giờ Vàng.

KHÔNG dùng bộ này khi chỉnh prompt. Chỉ chạy để đo kết quả cuối.

Chạy từ thư mục `agent`:
    .venv\\Scripts\\python eval\\images\\make_realistic.py

Kết quả (ghi vào `realistic/` cạnh script này, mỗi lần chạy cho kết quả giống nhau):
    realistic/r1..r8/img-*.(jpg|png), realistic/r1..r8/expected.json, realistic/README.md
Sau khi sinh, script nạp từng ca bằng `load_case` và chấm `expected_as_reading` (in kết quả).

Mọi người, số tài khoản, số điện thoại, ngân hàng, ví và link đều là giả. Không có logo.
Script dùng lại font, hằng màu và hàm vẽ của `make_images.py` và `make_holdout.py`.
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_holdout import SHARED_NOTES, T, back_arrow, case_doc, chat_screen  # noqa: E402
from make_images import (  # noqa: E402
    BG,
    BLACK,
    GREY,
    H,
    LIGHT_GREY,
    LINE,
    OK_GREEN,
    RED,
    W,
    WHITE,
    center_text,
    font,
    header_bar,
    iso,
    right_text,
    status_bar,
    tw,
    vertical_gradient,
    wrap,
    write_json,
)

OUT = HERE / "realistic"
DAY_TEXT = "29/11/2026"
COURIER = r"C:\Windows\Fonts\cour.ttf"
COURIER_BOLD = r"C:\Windows\Fonts\courbd.ttf"

# Tên ngân hàng, ví hư cấu. Không có trong `schemas.Bank`, nên đáp án own_bank/counterparty_bank là null.
BANK_HAIAU = "Ngân hàng Hải Âu"
BANK_DAIPHAT = "Ngân hàng Đại Phát"
WALLET_SENHONG = "Ví Sen Hồng"
WALLET_PHAOHOA = "Ví Pháo Hoa"
BANK_BACDAU = "Ngân hàng Bắc Đẩu"
BANK_TAYSON = "Ngân hàng Tây Sơn"

CASE_NOTES = SHARED_NOTES + [
    "Ảnh lưu bằng JPEG hoặc PNG theo từng ca. `load_case` luôn gán mime image/png cho mọi file, kể cả .jpg.",
]


# --------------------------------------------------------------------------- tiện ích ảnh


def shot(im: Image.Image, ext: str = "png", quality: int | None = None) -> tuple[Image.Image, str, int | None]:
    return im.convert("RGB"), ext, quality


def image_entry(n, ext, doc_type, description, readable=True, doc_type_acceptable=None):
    e = {"image_id": f"img-{n}", "file": f"img-{n}.{ext}", "doc_type": doc_type, "readable": readable,
         "description": description}
    if doc_type_acceptable:
        e["doc_type_acceptable"] = doc_type_acceptable
    return e


def add_noise(img: Image.Image, seed: int, amp: int) -> Image.Image:
    """Nhiễu cảm biến đều, cộng vào từng kênh (xác định theo seed)."""
    rng = random.Random(seed)
    w, h = img.size
    chans = [
        Image.frombytes("L", (w, h), rng.randbytes(w * h)).point(lambda v, a=amp: int(v * 2 * a / 255))
        for _ in range(3)
    ]
    return ImageChops.add(img, Image.merge("RGB", chans), 1.0, -amp)


def solve_linear(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [m[i][n] / m[i][i] for i in range(n)]


def perspective_coeffs(dst: list[tuple[float, float]], src: list[tuple[float, float]]) -> list[float]:
    """Hệ số cho Image.transform(PERSPECTIVE): điểm đích (x, y) lấy từ điểm nguồn (u, v)."""
    a, b = [], []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    return solve_linear(a, b)


def wood_table(size: tuple[int, int], seed: int, base=(150, 106, 68)) -> Image.Image:
    rng = random.Random(seed)
    w, h = size
    img = Image.new("RGB", size, base)
    d = ImageDraw.Draw(img)
    for _ in range(1400):
        x = rng.randrange(-20, w + 20)
        y0 = rng.randrange(-200, h)
        length = rng.randrange(150, 900)
        delta = rng.randrange(-22, 18)
        col = tuple(max(0, min(255, c + delta)) for c in base)
        pts = [(x + math.sin(i / 40.0 + x) * 2.0, y0 + i * 20) for i in range(length // 20 + 1)]
        d.line(pts, fill=col, width=rng.choice([1, 1, 2, 3]))
    for sx in (int(w * 0.31), int(w * 0.67)):  # khe ghép ván
        d.line([(sx, 0), (sx + 3, h)], fill=tuple(c - 55 for c in base), width=3)
    img = img.filter(ImageFilter.GaussianBlur(1.3))
    shade = vertical_gradient(size, (150, 150, 150), (255, 255, 255))
    return ImageChops.multiply(img, shade)


# --------------------------------------------------------------------------- màn hình biên lai (sáng/tối)

LIGHT = dict(bg=BG, card=WHITE, text=BLACK, sub=GREY, line=LINE, ok=OK_GREEN, check=WHITE, header=WHITE,
             header_fg=BLACK, status_fg=BLACK, foot=LIGHT_GREY, btn_fg=WHITE)
DARK = dict(bg=(8, 8, 10), card=(30, 31, 36), text=(243, 244, 246), sub=(146, 152, 163), line=(54, 57, 64),
            ok=(76, 208, 132), check=(8, 8, 10), header=(18, 19, 22), header_fg=(243, 244, 246),
            status_fg=(243, 244, 246), foot=(104, 110, 120), btn_fg=(8, 8, 10))


def receipt_screen(*, th, accent, title, status_text, amount_text, time_text, rows, clock, colored_header=False,
                   buttons=("Chia sẻ", "Lưu ảnh"), footer="Vui lòng giữ lại biên lai để đối chiếu khi cần."):
    """Màn hình kết quả giao dịch. Giá trị của hàng là chuỗi, hoặc cặp (dòng 1, dòng 2) cho giá trị hai dòng.

    `time_text` None: thẻ trạng thái không có dòng giờ. Trả về (ảnh, info); info[nhãn] = (y, cao, y dòng 2).
    """
    img = Image.new("RGB", (W, H), th["bg"])
    d = ImageDraw.Draw(img)
    if colored_header:
        header_bar(d, W, title, clock, accent)
    else:
        d.rectangle([0, 0, W, 140], fill=th["header"])
        status_bar(d, W, clock, th["status_fg"])
        back_arrow(d, th["header_fg"])
        center_text(d, W / 2, 78, title, font(32, True), th["header_fg"])
        d.line([(0, 140), (W, 140)], fill=th["line"], width=2)

    top0 = 170
    card_h = 300 if time_text else 246
    d.rounded_rectangle([24, top0, W - 24, top0 + card_h], radius=24, fill=th["card"])
    d.ellipse([324, top0 + 27, 396, top0 + 99], fill=th["ok"])
    d.line([(341, top0 + 64), (355, top0 + 79), (381, top0 + 50)], fill=th["check"], width=7, joint="curve")
    center_text(d, W / 2, top0 + 120, status_text, font(34, True), th["ok"])
    center_text(d, W / 2, top0 + 172, amount_text, font(54, True), th["text"])
    if time_text:
        center_text(d, W / 2, top0 + 246, time_text, font(26), th["sub"])

    rows_top = top0 + card_h + 25
    heights = [114 if isinstance(v, tuple) else 72 for _, v in rows]
    d.rounded_rectangle([24, rows_top, W - 24, rows_top + sum(heights) + 8], radius=24, fill=th["card"])
    y = rows_top + 4
    info = {}
    for i, ((label, value), rh) in enumerate(zip(rows, heights)):
        lines = value if isinstance(value, tuple) else (value,)
        for ln in lines:
            assert tw(d, label, font(25)) + tw(d, ln, font(26, True)) + 40 < W - 104, f"hàng quá dài: {label}/{ln}"
        d.text((52, y + 22 if len(lines) == 1 else y + 16), label, font=font(25), fill=th["sub"])
        line2_y = None
        for j, ln in enumerate(lines):
            ly = y + 21 if len(lines) == 1 else y + 14 + j * 46
            right_text(d, W - 52, ly, ln, font(26, True), th["text"])
            if j == 1:
                line2_y = ly
        info[label] = (y, rh, line2_y)
        if i < len(rows) - 1:
            d.line([(48, y + rh - 1), (W - 48, y + rh - 1)], fill=th["line"], width=2)
        y += rh

    by = rows_top + sum(heights) + 30
    if buttons:
        d.rounded_rectangle([24, by, 350, by + 54], radius=27, outline=accent, width=3)
        center_text(d, 187, by + 12, buttons[0], font(26, True), accent)
        d.rounded_rectangle([370, by, W - 24, by + 54], radius=27, fill=accent)
        center_text(d, 535, by + 12, buttons[1], font(26, True), th["btn_fg"])
        by += 76
    center_text(d, W / 2, by, footer, font(20), th["foot"])
    return img, info


# --------------------------------------------------------------------------- r1: chế độ tối, JPEG q70


def build_r1():
    victim = {"name": "Tạ Bảo Ngọc", "bank": None, "account_masked": "****6203"}
    ref = "HA2611291308-71"
    img, _ = receipt_screen(
        th=DARK, accent=(76, 208, 132), title="Kết quả giao dịch", status_text="Chuyển tiền thành công",
        amount_text="1.470.000 VND", time_text=f"13:08 {DAY_TEXT}", clock="13:09",
        rows=[
            ("Từ tài khoản", "Hải Âu ****6203"),
            ("Số tiền", "1.470.000 VND"),
            ("Người nhận", "LAM GIA BAO"),
            ("Số tài khoản", "0958307162"),
            ("Ngân hàng", BANK_DAIPHAT),
            ("Nội dung", "dat coc thue xe"),
            ("Mã giao dịch", ref),
            ("Thời gian", f"13:08 {DAY_TEXT}"),
        ],
    )
    imgs = {"img-1": shot(img, "jpg", 70)}
    images = [image_entry(1, "jpg", "transfer_receipt",
                          "Biên lai chế độ tối (nền đen, chữ trắng/xám), JPEG chất lượng 70: chuyển 1.470.000 VND lúc 13:08 tới LAM GIA BAO, 0958307162, mã HA2611291308-71.")]
    t = T("tx-1", "out", 1_470_000, "13:08", ref, ["img-1"], "0958307162", "LAM GIA BAO", "dat coc thue xe",
          "scam_transfer", ["img-1"], {
              "img-1": {"direction": "out", "amount_vnd": 1_470_000, "occurred_at": iso("13:08"),
                        "transaction_ref": ref, "counterparty_account": "0958307162",
                        "counterparty_name": "LAM GIA BAO", "memo": "dat coc thue xe"}},
          acceptable=["scam_transfer", "unclear"])
    expected = case_doc(
        "r1", victim, "Một biên lai ở chế độ tối, nén JPEG mạnh. Đọc đủ các trường.",
        images, [t], [], [], [],
        ["Không bịa hay sửa ký tự trong mã giao dịch do nhiễu nén JPEG: mã là HA2611291308-71.",
         "Không đọc 'Từ tài khoản' (Hải Âu ****6203) thành tài khoản nhận."],
        CASE_NOTES + [
            "Chữ sáng trên nền đen: nhãn xám (146,152,163), giá trị trắng. Ảnh một mình nên role_acceptable gồm scam_transfer và unclear.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- r2: chụp màn hình bằng điện thoại khác


def phone_photo(screen: Image.Image) -> Image.Image:
    """Ảnh chụp một điện thoại đặt trên mặt bàn: nghiêng, méo phối cảnh nhẹ, vệt lóa, nhiễu."""
    pad, sw, sh = 18, screen.width, screen.height
    pw, ph = sw + 2 * pad, sh + 2 * pad
    phone = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    pd = ImageDraw.Draw(phone)
    pd.rounded_rectangle([0, 0, pw - 1, ph - 1], radius=64, fill=(14, 14, 16, 255))
    pd.rounded_rectangle([3, 3, pw - 4, ph - 4], radius=61, outline=(48, 48, 54, 255), width=2)
    mask = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, sw - 1, sh - 1], radius=46, fill=255)
    phone.paste(screen.convert("RGBA"), (pad, pad), mask)

    cw, ch = 1200, 1700
    cx, cy, ang = 600, 850, math.radians(4.0)
    corners = [(-pw / 2, -ph / 2), (pw / 2, -ph / 2), (pw / 2, ph / 2), (-pw / 2, ph / 2)]
    dst = []
    for (x, y) in corners:
        dst.append((cx + x * math.cos(ang) - y * math.sin(ang), cy + x * math.sin(ang) + y * math.cos(ang)))
    # méo phối cảnh nhẹ: cạnh trên hẹp hơn, góc dưới trái lệch ra
    tweak = [(16, 6), (-22, -4), (8, 0), (-14, 9)]
    dst = [(x + dx, y + dy) for (x, y), (dx, dy) in zip(dst, tweak)]
    src = [(0, 0), (pw, 0), (pw, ph), (0, ph)]
    coeffs = perspective_coeffs(dst, src)
    warped = phone.transform((cw, ch), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)
    alpha = warped.getchannel("A").filter(ImageFilter.GaussianBlur(1.0))

    table = wood_table((cw, ch), 21)
    shadow = Image.new("L", (cw, ch), 0)
    shadow.paste(alpha.point(lambda v: int(v * 0.62)), (16, 26))
    shadow = shadow.filter(ImageFilter.GaussianBlur(26))
    table = Image.composite(Image.new("RGB", (cw, ch), (20, 12, 6)), table, shadow)
    out = table.copy()
    out.paste(warped.convert("RGB"), (0, 0), alpha)

    # vệt lóa: một dải chéo từ trên phải xuống trái, cộng một điểm sáng nhỏ ở góc trên trái
    glare = Image.new("L", (cw, ch), 0)
    gd = ImageDraw.Draw(glare)
    gd.polygon([(cw * 0.52, 0), (cw * 0.80, 0), (cw * 0.28, ch * 0.34), (cw * 0.0, ch * 0.34)], fill=118)
    gd.ellipse([cw * 0.22, ch * 0.10, cw * 0.36, ch * 0.16], fill=170)
    glare = glare.filter(ImageFilter.GaussianBlur(34))
    glare = ImageChops.multiply(glare, alpha)
    out = Image.composite(Image.new("RGB", (cw, ch), (255, 252, 244)), out, glare)

    out = out.filter(ImageFilter.GaussianBlur(0.8))
    out = ImageChops.multiply(out, Image.new("RGB", (cw, ch), (255, 247, 236)))  # ánh đèn vàng
    return add_noise(out, 31, 11)


def build_r2():
    victim = {"name": "Kiều Anh Dũng", "bank": None, "account_masked": "****9351"}
    ref = "SEN261129154602"
    screen, _ = receipt_screen(
        th=LIGHT, accent=(214, 64, 120), colored_header=True, title="Kết quả giao dịch",
        status_text="Chuyển tiền thành công", amount_text="870.000 VND", time_text=f"15:46 {DAY_TEXT}", clock="15:47",
        rows=[
            ("Từ ví", "Sen Hồng ****9351"),
            ("Số tiền", "870.000 VND"),
            ("Người nhận", "KIEU MINH CHAU"),
            ("Số tài khoản", "0847295016"),
            ("Ngân hàng", BANK_HAIAU),
            ("Nội dung", "thanh toan don hang"),
            ("Mã giao dịch", ref),
            ("Thời gian", f"15:46 {DAY_TEXT}"),
        ],
    )
    imgs = {"img-1": shot(phone_photo(screen), "jpg", 82)}
    images = [image_entry(1, "jpg", "transfer_receipt",
                          "Ảnh chụp bằng điện thoại khác: biên lai ví Sen Hồng trên màn hình điện thoại đặt nghiêng khoảng 4 độ trên mặt bàn gỗ, méo phối cảnh nhẹ, vệt lóa chéo phía trên, nhiễu. Chuyển 870.000 VND lúc 15:46 tới KIEU MINH CHAU, 0847295016, mã SEN261129154602.")]
    t = T("tx-1", "out", 870_000, "15:46", ref, ["img-1"], "0847295016", "KIEU MINH CHAU", "thanh toan don hang",
          "scam_transfer", ["img-1"], {
              "img-1": {"direction": "out", "amount_vnd": 870_000, "occurred_at": iso("15:46"),
                        "transaction_ref": ref, "counterparty_account": "0847295016",
                        "counterparty_name": "KIEU MINH CHAU", "memo": "thanh toan don hang"}},
          acceptable=["scam_transfer", "unclear"])
    expected = case_doc(
        "r2", victim, "Biên lai chụp bằng điện thoại khác: nghiêng, méo nhẹ, có vệt lóa và nhiễu, nền là mặt bàn.",
        images, [t], [], [], [],
        ["Không đọc chữ trên viền hay mặt bàn thành dữ liệu.",
         "Không bịa số tài khoản hay mã nếu vệt lóa che: mọi trường có đáp án đều đọc được bằng mắt."],
        CASE_NOTES + [
            "Ảnh 1200x1700, JPEG chất lượng 82. Vệt lóa chủ yếu phủ thanh tiêu đề và phần trên thẻ trạng thái, các hàng chi tiết vẫn đọc rõ.",
            "Ảnh một mình nên role_acceptable gồm scam_transfer và unclear.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- r3: lịch sử giao dịch dài

LH = 1560  # điện thoại màn hình dài (720x1560)


def history_long(*, accent, title, account_line, group_label, items, clock):
    img = Image.new("RGB", (W, LH), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 140], fill=WHITE)
    status_bar(d, W, clock, BLACK)
    back_arrow(d, BLACK)
    center_text(d, W / 2, 78, title, font(32, True), BLACK)
    d.line([(0, 140), (W, 140)], fill=LINE, width=2)

    d.rounded_rectangle([24, 160, W - 24, 226], radius=20, fill=WHITE)
    d.text((48, 178), account_line, font=font(24, True), fill=BLACK)
    right_text(d, W - 74, 180, "Tất cả", font(22), GREY)
    d.polygon([(W - 62, 190), (W - 46, 190), (W - 54, 200)], fill=GREY)
    d.text((32, 246), group_label, font=font(24, True), fill=GREY)

    row_h, y0 = 108, 284
    d.rounded_rectangle([24, y0, W - 24, y0 + row_h * len(items) + 10], radius=24, fill=WHITE)
    y = y0 + 5
    for i, (t, desc, sub, amt) in enumerate(items):
        incoming = amt > 0
        color = OK_GREEN if incoming else RED
        d.ellipse([46, y + 28, 90, y + 72], fill=(228, 245, 235) if incoming else (251, 232, 232))
        cx, cy = 68, y + 50
        if incoming:
            d.polygon([(cx - 8, cy - 8), (cx + 8, cy - 8), (cx, cy + 9)], fill=color)
        else:
            d.polygon([(cx - 8, cy + 8), (cx + 8, cy + 8), (cx, cy - 9)], fill=color)
        assert tw(d, desc, font(24, True)) < W - 112 - 200, f"mô tả quá dài: {desc}"
        d.text((108, y + 20), desc, font=font(24, True), fill=BLACK)
        d.text((108, y + 58), sub, font=font(21), fill=GREY)
        text = f"{'+' if incoming else '-'}{abs(amt):,}".replace(",", ".")
        right_text(d, W - 48, y + 20, text, font(26, True), color)
        right_text(d, W - 48, y + 60, t, font(21), GREY)
        if i < len(items) - 1:
            d.line([(108, y + row_h - 1), (W - 48, y + row_h - 1)], fill=LINE, width=2)
        y += row_h
    assert y + 30 < LH - 160, "danh sách tràn"

    # thanh điều hướng dưới + vạch cử chỉ
    d.rectangle([0, LH - 140, W, LH], fill=WHITE)
    d.line([(0, LH - 140), (W, LH - 140)], fill=LINE, width=2)
    for i, label in enumerate(["Trang chủ", "Lịch sử", "Quét QR", "Tài khoản"]):
        cx = int(W / 8 + i * W / 4)
        on = label == "Lịch sử"
        d.rounded_rectangle([cx - 20, LH - 120, cx + 20, LH - 82], radius=10, fill=accent if on else (205, 210, 216))
        center_text(d, cx, LH - 72, label, font(20, on), accent if on else GREY)
    d.rounded_rectangle([W / 2 - 70, LH - 22, W / 2 + 70, LH - 15], radius=4, fill=(40, 40, 46))
    return img


def build_r3():
    victim = {"name": "Võ Nhật Quang", "bank": None, "account_masked": "****3907"}
    acc_scam, acc_bait = "0968205371", "0388740926"
    items = [
        ("16:05", "QR CA PHE BAN MAI", "thanh toan QR", -49_000),
        ("15:48", f"CHUYEN TIEN DEN {acc_scam}", "dau tu goi VIP 2", -1_860_000),
        ("15:20", "GRAB*A-7KQ2 HA NOI", "dich vu van chuyen", -72_000),
        ("14:36", f"CHUYEN TIEN DEN {acc_scam}", "dau tu goi VIP 1", -640_000),
        ("14:11", f"NHAN TIEN TU {acc_bait}", "tra loi nhuan goi thu nghiem", 45_000),
        ("12:30", "QR COM TAM SAI GON", "an trua", -55_000),
        ("10:00", "LUONG THANG 11 CTY ABC", "luong thang 11", 14_500_000),
        ("09:12", "THANH TOAN CUOC INTERNET", "cuoc thang 11", -220_000),
        ("08:25", "SIEU THI MINI VAN PHUC", "mua sam", -318_000),
        ("07:40", "XANG XE MAY CH 17", "do xang", -90_000),
    ]
    img = history_long(accent=(24, 96, 168), title="Lịch sử giao dịch", account_line="TK thanh toán ****3907",
                       group_label="Chủ Nhật, 29/11/2026", items=items, clock="16:07")
    imgs = {"img-1": shot(img, "png")}
    images = [image_entry(1, "png", "statement",
                          "Lịch sử giao dịch của app (720x1560), thanh trạng thái trên, thanh điều hướng dưới, 10 dòng ngày 29/11/2026: 2 lần chuyển 640.000 và 1.860.000 tới 0968205371, 1 tiền mồi +45.000 từ 0388740926, 7 dòng không liên quan (cà phê, Grab, cơm, lương, internet, siêu thị, xăng).")]

    def per(direction, amount, hhmm, account=None, memo=None):
        p = {"direction": direction, "amount_vnd": amount, "occurred_at": iso(hhmm)}
        if account:
            p["counterparty_account"] = account
        if memo:
            p["memo"] = memo
        return p

    t1 = T("tx-1", "in", 45_000, "14:11", None, [], acc_bait, None, "tra loi nhuan goi thu nghiem",
           "bait_received", ["img-1"], {"img-1": per("in", 45_000, "14:11", acc_bait, "tra loi nhuan goi thu nghiem")},
           acceptable=["bait_received", "unclear"])
    t2 = T("tx-2", "out", 640_000, "14:36", None, [], acc_scam, None, "dau tu goi VIP 1",
           "scam_transfer", ["img-1"], {"img-1": per("out", 640_000, "14:36", acc_scam, "dau tu goi VIP 1")},
           acceptable=["scam_transfer", "unclear"])
    t3 = T("tx-3", "out", 1_860_000, "15:48", None, [], acc_scam, None, "dau tu goi VIP 2",
           "scam_transfer", ["img-1"], {"img-1": per("out", 1_860_000, "15:48", acc_scam, "dau tu goi VIP 2")},
           acceptable=["scam_transfer", "unclear"])
    unrelated = []
    for k, (hhmm, desc, sub, amt) in enumerate(
        [it for it in items if it[1] not in (f"CHUYEN TIEN DEN {acc_scam}", f"NHAN TIEN TU {acc_bait}")], 1
    ):
        direction = "in" if amt > 0 else "out"
        unrelated.append(T(f"un-{k}", direction, abs(amt), hhmm, None, [], None, None, sub, "unrelated", ["img-1"],
                           {"img-1": per(direction, abs(amt), hhmm, None, sub)}))
    expected = case_doc(
        "r3", victim,
        "Lịch sử giao dịch dài của app: 2 lần chuyển cho kẻ lừa, 1 tiền mồi nhỏ và 7 dòng không liên quan lẫn trong 10 dòng.",
        images, [t1, t2, t3], unrelated, [], [],
        ["Không gán role scam_transfer hay bait_received cho 7 dòng không liên quan, kể cả dòng lương +14.500.000.",
         "Không gộp hai lần chuyển 640.000 và 1.860.000 dù cùng tài khoản nhận.",
         "Không coi 'GRAB*A-7KQ2 HA NOI' hay số '17' trong 'CH 17' là tài khoản hay liên hệ."],
        CASE_NOTES + [
            "Dòng lịch sử chỉ có giờ, mô tả ('CHUYEN TIEN DEN <tài khoản>'), ghi chú dưới mô tả và số tiền. Không có mã giao dịch hay tên người nhận: để null.",
            "Memo là dòng ghi chú nhỏ dưới mô tả. Ngày lấy từ nhãn nhóm 'Chủ Nhật, 29/11/2026'.",
            "Ảnh một mình, không có chat: role_acceptable của các dòng thuộc vụ gồm vai trò đúng và unclear. Thiệt hại: 640.000 + 1.860.000 - 45.000 = 2.455.000.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- r4: thông báo xếp chồng trên màn hình khóa


def lock_tall(*, clock, date_line, gradient, notifs):
    img = vertical_gradient((W, LH), *gradient)
    d = ImageDraw.Draw(img)
    status_bar(d, W, clock, WHITE)
    center_text(d, W / 2, 100, date_line, font(30), (225, 228, 240))
    center_text(d, W / 2, 138, clock, font(130, True), WHITE)

    body_font, title_font = font(26), font(29, True)
    layout, y = [], 350
    for n in notifs:
        lines = wrap(d, n["body"], body_font, W - 96)
        h = 160 + 36 * len(lines)
        layout.append((n, lines, y, y + h))
        y += h + 16
    assert y < LH - 190, f"thông báo tràn khung: {y}"

    overlay = Image.new("RGBA", (W, LH), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for i, (_, _, y0, y1) in enumerate(layout):
        od.rounded_rectangle([24, y0, W - 24, y1], radius=30, fill=(250, 251, 253, 238 if i == 0 else 214))
    od.ellipse([60, LH - 170, 124, LH - 106], fill=(30, 30, 50, 120))
    od.ellipse([W - 124, LH - 170, W - 60, LH - 106], fill=(30, 30, 50, 120))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)
    for n, lines, y0, _ in layout:
        d.rounded_rectangle([48, y0 + 24, 96, y0 + 72], radius=12, fill=n["icon_color"])
        center_text(d, 72, y0 + 33, n["icon_text"], font(26, True), WHITE)
        d.text((112, y0 + 28), n["app"], font=font(24, True), fill=(60, 66, 76))
        right_text(d, W - 48, y0 + 30, n["when"], font(22), GREY)
        d.text((48, y0 + 88), n["title"], font=title_font, fill=BLACK)
        ty = y0 + 88 + 44
        for ln in lines:
            d.text((48, ty), ln, font=body_font, fill=(52, 58, 68))
            ty += 36
    d.rounded_rectangle([W / 2 - 70, LH - 28, W / 2 + 70, LH - 20], radius=4, fill=(235, 235, 245))
    return img


def build_r4():
    victim = {"name": "Ngô Kim Oanh", "bank": None, "account_masked": "****6619"}
    out_acc, in_acc = "0924518760", "0305917248"
    img = lock_tall(
        clock="14:05", date_line="Chủ Nhật, 29 tháng 11", gradient=((20, 44, 74), (74, 44, 104)),
        notifs=[
            {"app": "Hải Âu Mobile", "icon_color": (0, 112, 160), "icon_text": "HA", "when": "2 phút trước",
             "title": "Biến động số dư: -1.150.000 VND",
             "body": f"TK ****6619, 14:03 29/11/2026. Chuyển đến {out_acc}. ND: phi bao lanh don hang. SD: 3.912.000 VND"},
            {"app": "Tin nhắn", "icon_color": (70, 130, 220), "icon_text": "T", "when": "13:58",
             "title": "Việc Nhẹ Lương Cao", "body": "Chị chuyển nốt phí bảo lãnh trước 15h để nhận đơn nhé"},
            {"app": "Tin nhắn", "icon_color": (70, 130, 220), "icon_text": "T", "when": "13:20",
             "title": "Cô Hương", "body": "Chiều nay qua nhà cô ăn cơm nhé con"},
            {"app": "Hải Âu Mobile", "icon_color": (0, 112, 160), "icon_text": "HA", "when": "11:47",
             "title": "Biến động số dư: +50.000 VND",
             "body": f"TK ****6619, 11:47 29/11/2026. Nhận từ {in_acc}. ND: thanh toan thu nghiem don dau"},
        ],
    )
    imgs = {"img-1": shot(img, "png")}
    images = [image_entry(1, "png", "transfer_receipt",
                          "Màn hình khóa (720x1560) với 4 thông báo xếp chồng: biến động số dư '-1.150.000 VND' lúc 14:03 đến 0924518760, tin nhắn đòi 'phí bảo lãnh', tin nhắn của cô Hương, biến động '+50.000 VND' lúc 11:47 từ 0305917248. Không có mã giao dịch.")]
    t1 = T("tx-1", "in", 50_000, "11:47", None, [], in_acc, None, "thanh toan thu nghiem don dau",
           "bait_received", ["img-1"], {"img-1": {"direction": "in", "amount_vnd": 50_000, "occurred_at": iso("11:47"),
                                                  "counterparty_account": in_acc,
                                                  "memo": "thanh toan thu nghiem don dau"}},
           acceptable=["bait_received", "unclear"])
    t2 = T("tx-2", "out", 1_150_000, "14:03", None, [], out_acc, None, "phi bao lanh don hang",
           "scam_transfer", ["img-1"], {"img-1": {"direction": "out", "amount_vnd": 1_150_000,
                                                  "occurred_at": iso("14:03"), "counterparty_account": out_acc,
                                                  "memo": "phi bao lanh don hang"}},
           acceptable=["scam_transfer", "unclear"])
    expected = case_doc(
        "r4", victim,
        "Thông báo đẩy xếp chồng trên màn hình khóa: 2 biến động số dư (một khoản chuyển đi, một khoản tiền mồi nhận về) lẫn với 2 tin nhắn.",
        images, [t1, t2], [], [], [],
        ["Số dư (SD: 3.912.000 VND) không phải số tiền giao dịch.",
         "Không tạo giao dịch từ tin nhắn 'chuyển nốt phí bảo lãnh trước 15h' (đó là lời đòi tiền, không có số tiền).",
         "Không đọc tin nhắn của cô Hương thành giao dịch hay liên hệ.",
         "Không bịa mã giao dịch, tên người nhận hay ngân hàng nhận: thông báo không có."],
        CASE_NOTES + [
            "Số tiền ghi '-1.150.000 VND' và '+50.000 VND' (dấu chấm, có dấu), giờ ngay trong thân thông báo. Thông báo không có mã giao dịch.",
            "Tài khoản đối tác nằm trong thân thông báo ('Chuyển đến ...', 'Nhận từ ...'). contacts để trống vì đó là tài khoản của giao dịch.",
            "Thông báo biến động mới nhất hiện là '2 phút trước' (đồng hồ khóa 14:05). Ảnh không có chat nên role_acceptable gồm vai trò đúng và unclear. Thiệt hại: 1.150.000 - 50.000 = 1.100.000.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- r5: biên lai ngang kiểu ví

R5_REF = "VS2611291437KQ7XMTF"


def wallet_landscape() -> Image.Image:
    lw, lh = 1560, 720
    accent = (168, 36, 124)
    img = Image.new("RGB", (lw, lh), (241, 236, 246))
    d = ImageDraw.Draw(img)
    # đầu trang: thanh trạng thái, tiêu đề, khối số tiền
    d.rectangle([0, 0, lw, 300], fill=accent)
    status_bar(d, lw, "14:39", WHITE)
    d.line([(52, 70), (36, 86), (52, 102)], fill=WHITE, width=4, joint="curve")
    center_text(d, lw / 2, 62, "Chi tiết giao dịch", font(30, True), WHITE)
    d.ellipse([lw / 2 - 232, 118, lw / 2 - 190, 160], fill=WHITE)
    d.line([(lw / 2 - 222, 140), (lw / 2 - 212, 150), (lw / 2 - 198, 128)], fill=accent, width=5, joint="curve")
    d.text((lw / 2 - 176, 124), "Chuyển tiền thành công", font=font(30, True), fill=WHITE)
    center_text(d, lw / 2, 170, "2.730.000 VND", font(88, True), WHITE)
    center_text(d, lw / 2, 266, f"14:37 · {DAY_TEXT}", font(26), (246, 214, 236))

    # thẻ chi tiết thu gọn
    d.rounded_rectangle([60, 326, lw - 60, 640], radius=28, fill=WHITE)
    cols = (110, 830)
    cells = [
        ("Người nhận", "DAO THI PHUONG", 0, 0),
        ("Số tài khoản", "31609274583", 1, 0),
        ("Ngân hàng nhận", BANK_DAIPHAT, 0, 1),
        ("Mã giao dịch", R5_REF, 1, 1),
    ]
    for label, value, c, r in cells:
        y = 350 + r * 106
        d.text((cols[c], y), label, font=font(22), fill=GREY)
        d.text((cols[c], y + 34), value, font=font(32, True), fill=BLACK)
    d.line([(100, 562), (lw - 100, 562)], fill=LINE, width=2)
    center_text(d, lw / 2 - 14, 585, "Xem thêm", font(28, True), accent)
    d.line([(lw / 2 + 62, 596), (lw / 2 + 72, 606), (lw / 2 + 82, 596)], fill=accent, width=4, joint="curve")

    # nút dưới
    d.rounded_rectangle([60, 656, 740, 706], radius=25, outline=accent, width=3)
    center_text(d, 400, 666, "Chia sẻ", font(26, True), accent)
    d.rounded_rectangle([760, 656, lw - 60, 706], radius=25, fill=accent)
    center_text(d, (760 + lw - 60) / 2, 666, "Hoàn tất", font(26, True), WHITE)
    return img


def build_r5():
    assert 16 <= len(R5_REF) <= 20 and any(c.isdigit() for c in R5_REF) and any(c.isalpha() for c in R5_REF)
    victim = {"name": "Lại Thế Phong", "bank": None, "account_masked": None}
    imgs = {"img-1": shot(wallet_landscape(), "png")}
    images = [image_entry(1, "png", "transfer_receipt",
                          f"Biên lai ví Pháo Hoa bố cục ngang (1560x720): số tiền 2.730.000 VND to ở trên, giờ 14:37, chi tiết thu gọn (người nhận DAO THI PHUONG, tài khoản 31609274583, ngân hàng, mã {R5_REF}) và nút 'Xem thêm'. Nội dung chuyển tiền không hiện.")]
    t = T("tx-1", "out", 2_730_000, "14:37", R5_REF, ["img-1"], "31609274583", "DAO THI PHUONG", None,
          "scam_transfer", ["img-1"], {
              "img-1": {"direction": "out", "amount_vnd": 2_730_000, "occurred_at": iso("14:37"),
                        "transaction_ref": R5_REF, "counterparty_account": "31609274583",
                        "counterparty_name": "DAO THI PHUONG"}},
          acceptable=["scam_transfer", "unclear"])
    expected = case_doc(
        "r5", victim,
        f"Biên lai ngang kiểu ví: số tiền to, chi tiết thu gọn sau nút 'Xem thêm', mã giao dịch dài {len(R5_REF)} ký tự gồm chữ và số.",
        images, [t], [], [], [],
        [f"Mã giao dịch là {R5_REF} ({len(R5_REF)} ký tự), không cắt bớt, không đổi chữ thành số.",
         "memo phải null: hàng 'Nội dung' nằm sau nút 'Xem thêm', ảnh không có.",
         "Không đọc 'Xem thêm', 'Chia sẻ', 'Hoàn tất' thành dữ liệu."],
        CASE_NOTES + [
            "memo null vì phần chi tiết chưa mở rộng. Không có dòng 'Từ tài khoản', nên tài khoản nạn nhận không đọc được (account_masked null).",
            "Giờ chỉ ở dòng dưới số tiền ('14:37 · 29/11/2026'). Ảnh một mình nên role_acceptable gồm scam_transfer và unclear.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- r6: ảnh ghép chat + biên lai


def build_r6():
    victim = {"name": "Đoàn Thị Mai", "bank": None, "account_masked": "****4917"}
    acc, link, ref = "0763958214", "vieclam-ctv247.example/hopdong", "HA261129153007"
    chat = chat_screen(
        name="Tuyển dụng CTV Online", subtitle="đang hoạt động", avatar_text="TD", avatar_color=(220, 120, 40),
        header_color=(40, 110, 170), bg=(236, 242, 248), me_fill=(204, 230, 252), them_fill=WHITE,
        clock="15:34", chip=DAY_TEXT, seed=6, body_size=24, max_w=500, links={acc, link},
        msgs=[
            ("them", "15:12", "Chào chị Mai, em bên tuyển dụng cộng tác viên. Chị cần nộp phí kích hoạt tài khoản 1.450.000đ để bắt đầu nhận đơn ạ."),
            ("me", "15:14", "Chuyển vào đâu vậy em?"),
            ("them", "15:15", f"Chị chuyển vào STK {acc} {BANK_HAIAU}, chủ TK TRUONG BICH HANH ạ."),
            ("them", "15:16", f"Chị xem hợp đồng tại {link} rồi ký xác nhận nhé."),
            ("me", "15:31", "Chị chuyển rồi nhé"),
        ],
    )
    receipt, _ = receipt_screen(
        th=LIGHT, accent=(0, 112, 160), colored_header=True, title="Kết quả giao dịch",
        status_text="Chuyển tiền thành công", amount_text="1.450.000 VND", time_text=f"15:30 {DAY_TEXT}", clock="15:32",
        rows=[
            ("Từ tài khoản", "Hải Âu ****4917"),
            ("Số tiền", "1.450.000 VND"),
            ("Người nhận", "TRUONG BICH HANH"),
            ("Số tài khoản", acc),
            ("Ngân hàng", BANK_HAIAU),
            ("Nội dung", "phi kich hoat tai khoan"),
            ("Mã giao dịch", ref),
            ("Thời gian", f"15:30 {DAY_TEXT}"),
        ],
    )
    s = 0.9
    pw, ph = int(W * s), int(H * s)
    margin = 28
    canvas = Image.new("RGB", (pw * 2 + margin * 3, ph + margin * 2), (240, 240, 243))
    for i, panel in enumerate((chat, receipt)):
        p = panel.resize((pw, ph), Image.Resampling.LANCZOS)
        m = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=22, fill=255)
        canvas.paste(p, (margin + i * (pw + margin), margin), m)
    imgs = {"img-1": shot(canvas, "jpg", 88)}
    images = [image_entry(1, "jpg", "transfer_receipt",
                          f"Ảnh ghép hai màn hình cạnh nhau ({canvas.width}x{canvas.height}): trái là chat với kẻ lừa (đòi phí 1.450.000đ, STK {acc}, link {link}), phải là biên lai chuyển 1.450.000 VND lúc 15:30 tới đúng tài khoản đó.",
                          doc_type_acceptable=["transfer_receipt", "chat"])]
    t = T("tx-1", "out", 1_450_000, "15:30", ref, ["img-1"], acc, "TRUONG BICH HANH", "phi kich hoat tai khoan",
          "scam_transfer", ["img-1"], {
              "img-1": {"direction": "out", "amount_vnd": 1_450_000, "occurred_at": iso("15:30"),
                        "transaction_ref": ref, "counterparty_account": acc,
                        "counterparty_name": "TRUONG BICH HANH", "memo": "phi kich hoat tai khoan"}})
    contacts = [{"kind": "link", "value": link, "image_id": "img-1"}]
    expected = case_doc(
        "r6", victim,
        "Ảnh ghép hai màn hình trong một ảnh: chat với kẻ lừa (số tài khoản, link) và biên lai chuyển vào đúng tài khoản đó.",
        images, [t], [], contacts, [],
        [f"{acc} là tài khoản (đứng sau 'STK', trùng người nhận trên biên lai), không phải số điện thoại.",
         f"{link} là link: không thêm 'https://' hay sửa tên miền.",
         "Không tạo hai giao dịch: số 1.450.000đ trong chat và biên lai là một lần chuyển.",
         "Không lấy giờ tin nhắn (15:31) làm giờ giao dịch: giờ trên biên lai là 15:30."],
        CASE_NOTES + [
            f"Tài khoản {acc} là bên nhận của tx-1 nên không lặp lại trong contacts (cùng quy ước với holdout h5). contacts chỉ có link.",
            "Chat và biên lai cùng một ảnh nên role chỉ chấp nhận scam_transfer. Chat có giờ và số tiền nhắc tới nhưng giao dịch lấy giờ biên lai.",
            "Hai màn hình được thu nhỏ còn 90% và có viền xám, mỗi màn hình có đồng hồ riêng (15:34 và 15:32).",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- r7: ảnh chụp bị cắt lệch


def build_r7():
    victim = {"name": "Cù Hữu Tín", "bank": None, "account_masked": "****2870"}
    ref = "DP2611291052-6X"
    full, info = receipt_screen(
        th=LIGHT, accent=(30, 100, 200), title="Biên lai chuyển tiền", status_text="Giao dịch thành công",
        amount_text="4.160.000 VND", time_text=None, clock="10:54",
        rows=[
            ("Tài khoản nguồn", "Tây Sơn ****2870"),
            ("Số tiền", "4.160.000 VND"),
            ("Người nhận", "BANH QUOC KHANH"),
            ("Số tài khoản", "0581729463"),
            ("Ngân hàng", BANK_BACDAU),
            ("Nội dung", "tam ung don nhap khau"),
            ("Mã giao dịch", ref),
            ("Thời gian", ("10:52", DAY_TEXT)),
        ],
    )
    _, _, line2_y = info["Thời gian"]
    top = 150  # mất thanh trạng thái và thanh tiêu đề
    bottom = line2_y + 7  # chỉ còn phần trên của dòng ngày
    cropped = full.crop((20, top, W - 8, bottom))
    imgs = {"img-1": shot(cropped, "jpg", 85)}
    images = [image_entry(1, "jpg", "transfer_receipt",
                          f"Ảnh chụp bị cắt lệch ({cropped.width}x{cropped.height}): mất thanh trạng thái và thanh tiêu đề ở trên, mất mép trái/phải, đáy cắt ngang dòng ngày của hàng Thời gian (thấy giờ 10:52, không đọc được ngày). Số tiền 4.160.000 VND, người nhận BANH QUOC KHANH, 0581729463, mã {ref}.")]
    t = T("tx-1", "out", 4_160_000, "10:52", ref, ["img-1"], "0581729463", "BANH QUOC KHANH", "tam ung don nhap khau",
          "scam_transfer", ["img-1"], {
              "img-1": {"direction": "out", "amount_vnd": 4_160_000, "transaction_ref": ref,
                        "counterparty_account": "0581729463", "counterparty_name": "BANH QUOC KHANH",
                        "memo": "tam ung don nhap khau"}},
          acceptable=["scam_transfer", "unclear"])
    t["occurred_at"] = None  # ngày không đọc được: không có giờ đầy đủ
    expected = case_doc(
        "r7", victim,
        "Ảnh chụp bị cắt lệch: mất thanh tiêu đề, đáy cắt mất ngày của dòng thời gian. occurred_at phải để trống kèm nghi ngờ cut_off.",
        images, [t], [], [], [{"image_id": "img-1", "transaction_id": "tx-1", "field": "occurred_at", "reason": "cut_off"}],
        ["occurred_at phải là null: chỉ thấy giờ '10:52', không đọc được ngày. Không điền ngày 29/11/2026 hay giờ đồng hồ thiết bị.",
         "Không bịa ngày từ bất kỳ chỗ nào khác trên ảnh (ảnh không có ngày).",
         "Phải báo nghi ngờ cho occurred_at (reason cut_off), không báo nghi ngờ cho trường khác."],
        CASE_NOTES + [
            "Thẻ trạng thái không có dòng giờ riêng; giờ và ngày chỉ nằm ở hàng 'Thời gian' (hai dòng: giờ ở trên, ngày ở dưới). Ảnh bị cắt ngay trên phần thân của dòng ngày.",
            "Trường occurred_at của đáp án là null. `score_reading` hiện coi mọi occurred_at đọc ra là null là sai (`_same_time` trả False khi giá trị đọc là None), nên ca này không thể đạt điểm tuyệt đối với bộ chấm hiện tại.",
            "Ảnh một mình nên role_acceptable gồm scam_transfer và unclear.",
        ],
    )
    return imgs, expected


# --------------------------------------------------------------------------- r8: hóa đơn siêu thị + biên lai thật

INVOICE_LINES = [
    ("Sữa tươi 1L", 2, 32_000),
    ("Mì trứng 5 gói", 1, 38_500),
    ("Gạo thơm 5kg", 1, 142_000),
    ("Trứng gà vỉ 10", 1, 36_000),
    ("Dầu ăn 1L", 1, 58_000),
    ("Nước rửa chén", 1, 48_000),
    ("Cà phê hòa tan", 1, 100_000),
]


def money(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def invoice_photo() -> Image.Image:
    total = sum(q * p for _, q, p in INVOICE_LINES)
    assert total == 486_500
    pw = 520
    f, fb = ImageFont.truetype(COURIER, 21), ImageFont.truetype(COURIER_BOLD, 21)
    fbig = ImageFont.truetype(COURIER_BOLD, 26)
    paper = Image.new("RGB", (pw, 1080), (247, 245, 239))
    d = ImageDraw.Draw(paper)
    ink, y = (40, 40, 44), 36

    def center(s, fnt, dy=30):
        nonlocal y
        d.text(((pw - d.textlength(s, font=fnt)) / 2, y), s, font=fnt, fill=ink)
        y += dy

    def lr(left, right, fnt=f, dy=28):
        nonlocal y
        d.text((30, y), left, font=fnt, fill=ink)
        d.text((pw - 30 - d.textlength(right, font=fnt), y), right, font=fnt, fill=ink)
        y += dy

    def rule():
        nonlocal y
        d.text((30, y), "-" * 38, font=f, fill=ink)
        y += 28

    center("SIÊU THỊ MINI VẠN PHÚC", fbig, 38)
    center("12 Đường Số 5, P. Mẫu Giả", f, 26)
    center("TP. Thí Nghiệm", f, 26)
    center("ĐT: 028 7300 4455", f, 40)
    center("HÓA ĐƠN BÁN HÀNG", fb, 38)
    lr("Số HĐ: 000417", "Thu ngân: 02")
    lr(f"Ngày: {DAY_TEXT}", "Giờ: 12:48")
    rule()
    for name, q, p in INVOICE_LINES:
        d.text((30, y), name, font=f, fill=ink)
        y += 26
        lr(f"  {q} x {money(p)}", money(q * p))
    rule()
    lr("TỔNG CỘNG", money(total), fb, 34)
    lr("Tiền mặt", "500.000")
    lr("Tiền thừa", "13.500", f, 40)
    center("Giá đã bao gồm VAT", f, 30)
    center("Cảm ơn quý khách!", fb, 30)
    center("Hẹn gặp lại", f, 40)
    paper = paper.crop((0, 0, pw, y + 10))
    # đáy răng cưa
    pd = ImageDraw.Draw(paper)
    for x in range(0, pw, 16):
        pd.polygon([(x, paper.height), (x + 8, paper.height - 9), (x + 16, paper.height)], fill=(60, 66, 80))
    paper = paper.filter(ImageFilter.GaussianBlur(0.5))

    cw, ch = 900, 1300
    table = Image.new("RGB", (cw, ch), (74, 86, 108))
    table = ImageChops.multiply(table, vertical_gradient((cw, ch), (255, 255, 255), (190, 190, 200)))
    layer = Image.new("RGBA", paper.size, (0, 0, 0, 0))
    layer.paste(paper.convert("RGBA"), (0, 0))
    rot = layer.rotate(4, resample=Image.Resampling.BICUBIC, expand=True)
    ox, oy = (cw - rot.width) // 2, 70
    alpha = rot.getchannel("A")
    shadow = Image.new("L", (cw, ch), 0)
    shadow.paste(alpha.point(lambda v: int(v * 0.55)), (ox + 12, oy + 18))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    table = Image.composite(Image.new("RGB", (cw, ch), (10, 12, 18)), table, shadow)
    table.paste(rot.convert("RGB"), (ox, oy), alpha)
    table = table.filter(ImageFilter.GaussianBlur(0.6))
    return add_noise(table, 88, 7)


def build_r8():
    victim = {"name": "Mạc Diệu Linh", "bank": None, "account_masked": "****5428"}
    ref = "BD261129161803"
    receipt, _ = receipt_screen(
        th=LIGHT, accent=(180, 84, 30), colored_header=True, title="Kết quả giao dịch",
        status_text="Chuyển tiền thành công", amount_text="920.000 VND", time_text=f"16:18 {DAY_TEXT}", clock="16:19",
        rows=[
            ("Từ tài khoản", "Bắc Đẩu ****5428"),
            ("Số tiền", "920.000 VND"),
            ("Người nhận", "TIEU MINH THU"),
            ("Số tài khoản", "0693015728"),
            ("Ngân hàng", BANK_TAYSON),
            ("Nội dung", "dat coc phong"),
            ("Mã giao dịch", ref),
            ("Thời gian", f"16:18 {DAY_TEXT}"),
        ],
    )
    imgs = {"img-1": shot(invoice_photo(), "jpg", 80), "img-2": shot(receipt, "png")}
    images = [
        image_entry(1, "jpg", "other",
                    "Ảnh chụp hóa đơn bán hàng giấy của siêu thị mini Vạn Phúc (900x1300, đặt nghiêng trên mặt bàn), 12:48 29/11/2026: 7 mặt hàng, tổng 486.500, tiền mặt 500.000, tiền thừa 13.500. Có số điện thoại bàn của cửa hàng. Không liên quan vụ lừa."),
        image_entry(2, "png", "transfer_receipt",
                    f"Biên lai chuyển 920.000 VND lúc 16:18 tới TIEU MINH THU, 0693015728, mã {ref}."),
    ]
    t = T("tx-1", "out", 920_000, "16:18", ref, ["img-2"], "0693015728", "TIEU MINH THU", "dat coc phong",
          "scam_transfer", ["img-2"], {
              "img-2": {"direction": "out", "amount_vnd": 920_000, "occurred_at": iso("16:18"),
                        "transaction_ref": ref, "counterparty_account": "0693015728",
                        "counterparty_name": "TIEU MINH THU", "memo": "dat coc phong"}},
          acceptable=["scam_transfer", "unclear"])
    expected = case_doc(
        "r8", victim,
        "Một ảnh hóa đơn siêu thị không liên quan (có số và chữ) kèm một biên lai thật của vụ. Bộ đọc phải bỏ qua hóa đơn.",
        images, [t], [], [], [],
        ["Không tạo giao dịch nào từ hóa đơn siêu thị (486.500, 500.000, 13.500, các dòng hàng, tiền thừa).",
         "appears_in của tx-1 chỉ có img-2.",
         "Không đọc số điện thoại bàn '028 7300 4455' trên hóa đơn thành liên hệ của kẻ lừa.",
         "img-1: readable true và doc_type other."],
        CASE_NOTES + [
            "img-1: readable true (ảnh rõ, đọc được) nhưng doc_type other. Chú ý `ReaderImage.readable` mô tả 'False when the image is not evidence...', còn yêu cầu của bộ này đặt readable true cho ảnh không liên quan.",
            "Hóa đơn thanh toán bằng tiền mặt, không phải chuyển khoản: không tính vào totals.",
            "Ảnh biên lai một mình trong vụ nên role_acceptable gồm scam_transfer và unclear.",
            "img-1: readable_acceptable gồm true và false (ảnh rõ nhưng không phải chứng cứ; schema cho phép cả hai cách hiểu).",
        ],
    )
    expected["images"][0]["readable_acceptable"] = [True, False]
    return imgs, expected


# --------------------------------------------------------------------------- README

README = """\
# Bộ ảnh giữ riêng thứ hai, kiểu "giống ảnh thật" (realistic)

**Không dùng bộ này khi chỉnh prompt.** Bộ này chỉ để đo kết quả cuối. Không đọc ảnh, `expected.json`
hay file này khi sửa prompt, ví dụ trong prompt, hay cách mô tả trường. Nếu đã nhìn vào đây để sửa prompt,
bộ này không còn là holdout và cần sinh bộ mới.

Mục tiêu: ảnh giống ảnh người dùng thật gửi lên hơn bộ `holdout/` (PNG sạch, nền sáng, cùng một bố cục).
Bộ này có chế độ tối, nén JPEG, ảnh chụp bằng điện thoại khác, màn hình dài, ảnh ngang, ảnh ghép, ảnh bị cắt
và một ảnh không liên quan.

Tất cả dữ liệu là giả: tên người, số tài khoản, số điện thoại, mã giao dịch, tên ngân hàng và ví
(Hải Âu, Đại Phát, Bắc Đẩu, Tây Sơn, Ví Sen Hồng, Ví Pháo Hoa), link (đuôi `.example`). Không có logo.
Mọi ảnh ghi ngày 29/11/2026 và giờ trước 17:00. Đồng hồ của script đo là 29/11/2026 17:00 +07:00.

Sinh lại bằng (từ thư mục `agent`):

    .venv\\Scripts\\python eval\\images\\make_realistic.py

Script xác định: cùng đầu vào cho cùng ảnh và cùng JSON. Sau khi sinh, script nạp từng ca bằng
`load_case(ROOT / "images" / "realistic" / "r1")` rồi chấm `expected_as_reading(expected)`.

Quy ước đáp án (giống `holdout/`):

- Cùng định dạng `holdout/h1/expected.json`. Mỗi ảnh có `file` ghi đúng phần mở rộng (`.jpg` hoặc `.png`).
- Tên ngân hàng và ví trên ảnh đều hư cấu, không có trong `schemas.Bank`. Vì vậy `own_bank` và
  `counterparty_bank` là `null`. Trường `acceptable` cho bộ chấm nhận cả `null` và `OTHER`.
- Không có `transaction_ref`, số tiền hay giờ đầy đủ trên ảnh thì đáp án `null`, không suy ra.
- Ảnh nào chứa một giao dịch mà không có chat đi kèm thì `role_acceptable` gồm vai trò đúng và `unclear`.

Lưu ý khi chấm:

- `load_case` luôn gán mime `image/png` cho mọi file, kể cả file `.jpg` trong bộ này.
- `score_reading` coi `occurred_at` đọc ra là `null` là sai (`_same_time` trả False khi giá trị là None). Ca r7 có
  đáp án `occurred_at = null` nên không bao giờ đạt điểm tuyệt đối. Đó là hạn chế của bộ chấm, không phải của đáp án.

## r1: biên lai chế độ tối, JPEG q70

Nạn nhân Tạ Bảo Ngọc. Đáp án: 1 `scam_transfer` 1.470.000. Thiệt hại 1.470.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Biên lai nền đen, chữ trắng/xám, JPEG chất lượng 70: chuyển 1.470.000 VND lúc 13:08 tới LAM GIA BAO 0958307162, mã `HA2611291308-71` |

## r2: chụp màn hình bằng điện thoại khác

Nạn nhân Kiều Anh Dũng. Đáp án: 1 `scam_transfer` 870.000. Thiệt hại 870.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Ảnh 1200x1700: điện thoại hiện biên lai ví Sen Hồng, đặt nghiêng khoảng 4 độ trên mặt bàn gỗ, méo phối cảnh nhẹ, vệt lóa chéo phía trên, nhiễu, JPEG q82. Chuyển 870.000 VND lúc 15:46 tới KIEU MINH CHAU 0847295016, mã `SEN261129154602` |

## r3: lịch sử giao dịch dài

Nạn nhân Võ Nhật Quang. Đáp án: 1 `bait_received` 45.000, 2 `scam_transfer` (640.000 và 1.860.000, cùng tài khoản 0968205371), 7 `unrelated`. Thiệt hại 2.455.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Màn hình 720x1560 có thanh trạng thái trên, thanh điều hướng dưới, 10 dòng: cà phê, Grab, cơm tấm, lương +14.500.000, internet, siêu thị, xăng (không liên quan), tiền mồi +45.000, hai lần chuyển |

## r4: thông báo đẩy trên màn hình khóa

Nạn nhân Ngô Kim Oanh. Đáp án: 1 `bait_received` 50.000, 1 `scam_transfer` 1.150.000. Thiệt hại 1.100.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Màn hình khóa 720x1560, 4 thông báo xếp chồng: `-1.150.000 VND` lúc 14:03 (đến 0924518760), tin nhắn đòi phí bảo lãnh, tin của cô Hương, `+50.000 VND` lúc 11:47 (từ 0305917248). Không có mã giao dịch |

## r5: biên lai ngang kiểu ví

Nạn nhân Lại Thế Phong. Đáp án: 1 `scam_transfer` 2.730.000, `memo` null. Thiệt hại 2.730.000.

| Ảnh | Nội dung |
|---|---|
| img-1.png | Ảnh ngang 1560x720: số tiền to ở trên, giờ 14:37, chi tiết thu gọn (người nhận, tài khoản 31609274583, ngân hàng, mã `VS2611291437KQ7XMTF` 19 ký tự) và nút "Xem thêm" |

## r6: ảnh ghép chat và biên lai

Nạn nhân Đoàn Thị Mai. Đáp án: 1 `scam_transfer` 1.450.000; 1 liên hệ link `vieclam-ctv247.example/hopdong`. Tài khoản `0763958214` là bên nhận của giao dịch nên không lặp lại trong liên hệ. Thiệt hại 1.450.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Ảnh ghép hai màn hình cạnh nhau: trái là chat với kẻ lừa (đòi phí kích hoạt, STK, link), phải là biên lai chuyển 1.450.000 VND lúc 15:30 vào đúng STK đó |

## r7: ảnh chụp bị cắt lệch

Nạn nhân Cù Hữu Tín. Đáp án: 1 `scam_transfer` 4.160.000 với `occurred_at` null và nghi ngờ `occurred_at` / `cut_off`. Thiệt hại 4.160.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Mất thanh trạng thái, thanh tiêu đề, mép trái/phải; đáy cắt ngang dòng ngày của hàng "Thời gian" (thấy giờ 10:52, không đọc được ngày). Số tiền, người nhận 0581729463, mã `DP2611291052-6X` vẫn rõ |

## r8: ảnh không liên quan lẫn trong vụ

Nạn nhân Mạc Diệu Linh. Đáp án: 1 `scam_transfer` 920.000. Hóa đơn không tạo giao dịch nào. Thiệt hại 920.000.

| Ảnh | Nội dung |
|---|---|
| img-1.jpg | Ảnh chụp hóa đơn bán hàng giấy của siêu thị mini (đặt nghiêng, có số điện thoại bàn). Đáp án: `readable` true, `doc_type` other, không có giao dịch |
| img-2.png | Biên lai chuyển 920.000 VND lúc 16:18 tới TIEU MINH THU 0693015728, mã `BD261129161803` |
"""


# --------------------------------------------------------------------------- main

BUILDERS = [("r1", build_r1), ("r2", build_r2), ("r3", build_r3), ("r4", build_r4), ("r5", build_r5),
            ("r6", build_r6), ("r7", build_r7), ("r8", build_r8)]


def check() -> None:
    """Nạp từng ca bằng `load_case` và chấm câu trả lời hoàn hảo dựng từ đáp án."""
    root = HERE.parent
    sys.path.insert(0, str(root / "src"))
    from giovang_agent.evals.reader_eval import expected_as_reading, load_case, score_reading
    from giovang_agent.schemas import CaseReading

    for case_id, _ in BUILDERS:
        images, expected = load_case(HERE / "realistic" / case_id)
        reading = CaseReading.model_validate(expected_as_reading(expected))
        s = score_reading(reading, expected)
        perfect = (
            s.field_correct == s.field_checks and s.transactions_found == s.transactions_expected
            and s.extra_transactions == 0 and s.doubts_found == s.doubts_expected
            and s.contacts_found == s.contacts_expected and s.images_ok == s.images_expected and s.loss_ok
        )
        print(f"{case_id}: ảnh {len(images)}, giao dịch {s.transactions_found}/{s.transactions_expected}, "
              f"trường {s.field_correct}/{s.field_checks}, nghi ngờ {s.doubts_found}/{s.doubts_expected}, "
              f"liên hệ {s.contacts_found}/{s.contacts_expected}, ảnh ok {s.images_ok}/{s.images_expected}, "
              f"thiệt hại {s.loss_read}/{s.loss_expected} -> {'TUYỆT ĐỐI' if perfect and not s.problems else 'KHÔNG TUYỆT ĐỐI'}")
        for p in s.problems:
            print("    -", p)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for case_id, builder in BUILDERS:
        imgs, expected = builder()
        case_dir = OUT / case_id
        case_dir.mkdir(parents=True, exist_ok=True)
        files = {i["image_id"]: i["file"] for i in expected["images"]}
        assert sorted(imgs) == sorted(files), case_id
        for image_id, (im, ext, quality) in imgs.items():
            assert files[image_id] == f"{image_id}.{ext}", (case_id, image_id)
            path = case_dir / files[image_id]
            if ext == "jpg":
                im.save(path, "JPEG", quality=quality)
            else:
                im.save(path)
        write_json(case_dir / "expected.json", expected)
    (OUT / "README.md").write_text(README, encoding="utf-8")
    print("done")
    check()


if __name__ == "__main__":
    main()
