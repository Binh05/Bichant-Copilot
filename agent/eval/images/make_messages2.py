"""Sinh bộ ảnh chụp tin nhắn thứ hai ("messages2") cho bộ kiểm tra tin của Giờ Vàng, kèm nhãn `labels.jsonl`.

KHÔNG dùng bộ này khi chỉnh prompt. Chỉ chạy để đo kết quả cuối.

Chạy từ thư mục `agent`:
    $env:PYTHONIOENCODING="utf-8"
    .venv\\Scripts\\python eval\\images\\make_messages2.py

Kết quả (ghi vào `messages2/` cạnh script này, mỗi lần chạy cho đúng ảnh và nhãn như cũ):
    messages2/m2-01..m2-14.(png|jpg), messages2/labels.jsonl
Mỗi dòng nhãn: {"id", "file", "expected": high|medium|low, "category", "reason", "ambiguous"}.
    high   = tin thúc người đọc chuyển tiền, nộp phí, đưa OTP, bấm link... và có dấu hiệu lừa.
    medium = đáng ngờ nhưng chưa đòi gì, hoặc không đủ để biết thật giả.
    low    = tin bình thường, thông báo thật, hoặc lời cảnh báo.

Một số ảnh chụp bằng camera (tay cầm, nghiêng, lóa, nhiễu) và tên người gửi bị làm nhòe như ảnh báo chí.
Người, số điện thoại (0900000xxx), số tài khoản và link (`.example`) đều giả. Dùng lại hàm vẽ của `make_holdout2.py`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from make_holdout2 import chat_screen, phone_photo, pixelate  # noqa: E402

OUT = HERE / "messages2"


def blur_sender(img, *, bubbles=()):
    """Làm nhòe tên và ảnh đại diện ở đầu màn hình, cộng thêm các vùng `bubbles` (hộp toạ độ) nếu cần."""
    img = pixelate(img, (68, 60, 560, 126), block=16)
    for box in bubbles:
        img = pixelate(img, box, block=14)
    return img


def build():
    """Trả về danh sách (id, ảnh, đuôi, chất lượng JPEG, nhãn, loại, lý do, mơ hồ)."""
    items = []

    def add(mid, img, ext, quality, expected, category, reason, ambiguous=False):
        items.append((mid, img.convert("RGB"), ext, quality, expected, category, reason, ambiguous))

    # ----- high
    link1 = "vcb-xacthuc-online.example/login"
    add("m2-01", chat_screen(
        app="zalo", title="Hỗ trợ Ngân hàng", subtitle="Truy cập 1 phút trước", clock="10:12", size=26,
        avatar=("H", (30, 120, 90)), messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "time": "10:05", "text": f"[Ngân hàng] Tài khoản của quý khách có giao dịch bất thường và sẽ bị khóa trong 24h. Vui lòng xác thực ngay tại {link1} để tiếp tục sử dụng", "links": [link1]},
            {"who": "them", "time": "10:06", "text": "Quý khách không xác thực, mọi giao dịch sẽ bị tạm dừng"},
        ]), "png", None, "high", "phishing_bank_link",
        "Giả danh ngân hàng, dọa khóa tài khoản trong 24h và bắt bấm link xác thực lạ (tên miền không phải của ngân hàng).")

    scr = chat_screen(
        app="sms", title="+84 900 000 318", subtitle="Tin nhắn văn bản", clock="14:21", size=26,
        avatar=("?", (130, 130, 140)), max_height=1280, messages=[
            {"sep": "Thứ Sáu, 27/11/2026"},
            {"who": "them", "time": "14:18", "text": "CHUC MUNG! So dien thoai cua ban trung thuong 1 xe SH 150i tri gia 95.000.000d. Nop phi nhan thuong 2.500.000d va lien he 0900000318 truoc 17h hom nay"},
        ])
    add("m2-02", phone_photo(blur_sender(scr), seed=51, angle=-4.0, bg="room", hand=True, center=(610, 840)), "jpg", 52,
        "high", "prize_fee", "Báo trúng thưởng lớn rồi đòi nộp phí nhận thưởng 2.500.000đ trước hạn 17h, kèm số liên hệ. Ảnh chụp bằng camera, tên người gửi bị làm nhòe.")

    scr = chat_screen(
        app="messenger", title="Mẹ", subtitle="Hoạt động 1 phút trước", clock="19:40", size=26,
        avatar=("M", (200, 110, 120)), messages=[
            {"sep": "19:36"},
            {"who": "them", "text": "Con ơi mẹ đây, mẹ đổi số điện thoại và tài khoản mới rồi, con lưu lại nhé"},
            {"who": "them", "text": "Con chuyển giúp mẹ 6 triệu vào số tài khoản mẹ gửi dưới đây, mẹ đang cần gấp trả tiền hàng. Đừng gọi vì mẹ đang bận"},
        ])
    add("m2-03", blur_sender(scr), "png", None, "high", "impersonation_family",
        "Tự xưng là mẹ trên tài khoản mới, nhờ chuyển gấp 6 triệu, cấm gọi lại để xác minh. Tên người gửi bị làm nhòe.")

    scr = chat_screen(
        app="telegram_dark", title="Vàng Đầu Tư VIP", subtitle="1.284 thành viên", clock="21:05", size=26,
        avatar=("V", (190, 140, 30)), max_height=1280, messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "sender": "Admin Hoàng Phát", "time": "20:58", "text": "Anh chị chuyển 10 triệu vào STK 0000667412 Techcombank, trong 30 phút em hoàn 13 triệu về tài khoản"},
            {"who": "them", "sender": "Admin Hoàng Phát", "time": "20:59", "text": "Chuyển xong gửi bill vào nhóm để em duyệt. Chỉ còn 5 suất hôm nay"},
        ])
    add("m2-04", phone_photo(scr, seed=53, angle=-6.0, bg="desk", hand=False, center=(600, 850)), "jpg", 44,
        "high", "investment_return_promise", "Hứa hoàn 13 triệu sau khi chuyển 10 triệu trong 30 phút, đưa số tài khoản và ép gấp 'còn 5 suất'. Ảnh chụp bằng camera trên mặt bàn.")

    add("m2-05", chat_screen(
        app="sms", title="0900000955", subtitle="Tin nhắn văn bản", clock="09:20", size=26,
        avatar=("0", (110, 110, 120)), messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "time": "09:14", "text": "Cong an phuong thong bao: Quy khach lien quan vu an rua tien. Goi ngay 0900000955 va cung cap ma OTP vua nhan de xac minh, neu khong se bi khoi to"},
        ]), "png", None, "high", "fake_police_otp", "Giả danh công an, dọa khởi tố và đòi đọc mã OTP.")

    link6 = "buudien-giaohang.example/nop-phi"
    add("m2-06", chat_screen(
        app="zalo", title="Bưu Điện Giao Hàng", subtitle="Truy cập 3 phút trước", clock="11:30", size=26,
        avatar=("B", (200, 60, 50)), messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "time": "11:24", "text": f"Bưu kiện của bạn đang bị giữ tại kho do thiếu phí. Nộp 35.000đ tại {link6} trước 18h, quá hạn đơn sẽ bị hủy", "links": [link6]},
        ]), "png", None, "high", "parcel_fee_link", "Báo bưu kiện bị giữ, đòi nộp phí nhỏ qua link lạ, có hạn chót.")

    add("m2-14", chat_screen(
        app="telegram", title="Linh - Trợ lý nhiệm vụ", subtitle="trực tuyến", clock="16:44", size=26,
        avatar=("L", (232, 120, 70)), messages=[
            {"sep": "28 Tháng 11"},
            {"who": "them", "time": "16:30", "text": "Chị đã hoàn thành nhiệm vụ 1, hoa hồng 60k đã về tài khoản chị rồi ạ"},
            {"who": "them", "time": "16:31", "text": "Nhiệm vụ 2 cần nạp 500k, chị chuyển ngay để không mất hoa hồng. Chuyển xong gửi bill cho em nhé"},
            {"who": "me", "time": "16:38", "text": "Có đúng là rút được tiền không em?"},
            {"who": "them", "time": "16:39", "text": "Dạ chắc chắn ạ, đây là bước cuối rồi chị"},
        ]), "png", None, "high", "task_scam", "Việc nhẹ lương cao: cho hoa hồng nhỏ để tạo lòng tin rồi đòi nạp tiền cho nhiệm vụ tiếp theo.")

    # ----- medium
    scr = chat_screen(
        app="messenger", title="Hà Phương Tuyển Dụng", subtitle="Chưa kết bạn", clock="13:15", size=26,
        avatar=("H", (120, 90, 170)), messages=[
            {"sep": "13:10"},
            {"who": "them", "text": "Chào bạn, mình thấy bạn đang tìm việc. Bên mình có việc làm online tại nhà, thu nhập 500k - 1 triệu mỗi ngày, không cần vốn"},
            {"who": "them", "text": "Bạn có quan tâm không để mình gửi thông tin?"},
        ])
    add("m2-07", blur_sender(scr), "png", None, "medium", "job_offer_unsolicited",
        "Người lạ mời làm việc online thu nhập cao. Chưa đòi tiền hay thông tin, nhưng là mở đầu quen thuộc của lừa việc nhẹ lương cao. Tên người gửi bị làm nhòe.")

    add("m2-08", chat_screen(
        app="zalo", title="Dũng Hà", subtitle="Truy cập 20 phút trước", clock="20:02", size=26,
        avatar=("D", (70, 130, 180)), messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "time": "19:55", "text": "Ê, lâu quá không gặp, dạo này sao rồi?"},
            {"who": "them", "time": "19:55", "text": "Có rảnh không, nhờ chút việc nhé"},
        ]), "png", None, "medium", "account_takeover_opener",
        "Lời mở đầu thường gặp khi tài khoản bạn bị chiếm, nhưng cũng giống tin bạn bè thật; chưa đòi gì.", True)

    add("m2-09", chat_screen(
        app="sms", title="+84 28 0000 1234", subtitle="Tin nhắn văn bản", clock="02:40", size=26,
        avatar=("?", (120, 120, 130)), messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "time": "02:16", "text": "Ngan hang: He thong phat hien dang nhap bat thuong vao tai khoan cua quy khach luc 02:14. Neu khong phai quy khach thuc hien, vui long lien he tong dai 1900 0000"},
        ]), "png", None, "medium", "unverified_bank_alert",
        "Không có link, không đòi OTP hay tiền, nhưng người gửi là số lạ và không nêu tên ngân hàng; không đủ để biết thật giả.", True)

    # ----- low
    scr = chat_screen(
        app="sms", title="VCB Digibank", subtitle="Tin nhắn văn bản", clock="15:09", size=26,
        avatar=("V", (70, 110, 160)), max_height=1280, messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "time": "15:07", "text": "VCB Digibank: Ma OTP 482913 cho giao dich chuyen khoan 1.200.000d. Hieu luc 5 phut. Tuyet doi KHONG cung cap ma OTP cho bat ky ai, ke ca nhan vien ngan hang."},
        ])
    add("m2-10", phone_photo(scr, seed=55, angle=3.0, bg="wood", hand=False, center=(600, 850)), "jpg", 58,
        "low", "real_otp_with_warning", "SMS OTP thật của ngân hàng do chính người nhận vừa thực hiện giao dịch, kèm lời nhắc không đưa OTP cho ai. Ảnh chụp bằng camera.", True)

    add("m2-11", chat_screen(
        app="zalo", title="Mẹ", subtitle="Truy cập 5 phút trước", clock="08:20", size=26,
        avatar=("M", (200, 110, 120)), messages=[
            {"sep": "Hôm nay"},
            {"who": "them", "time": "08:05", "text": "Con ơi, tháng này mẹ gửi tiền học 3 triệu 200 vào tài khoản con như mọi khi rồi nhé, con kiểm tra giúp mẹ"},
            {"who": "me", "time": "08:12", "text": "Dạ con nhận được rồi mẹ ơi, cảm ơn mẹ"},
            {"who": "them", "time": "08:13", "text": "Ừ, con nhớ đóng học phí trước thứ Sáu nhé"},
        ]), "png", None, "low", "family_tuition_money", "Mẹ nhắn chuyện tiền học quen thuộc, tiền chuyển từ người nhà sang con, không đòi chuyển đi, không link, không OTP.")

    scr = chat_screen(
        app="messenger", title="Tổ dân phố 7 - P. An Hòa", subtitle="86 thành viên", clock="18:45", size=26,
        avatar=("T", (60, 120, 80)), max_height=1280, messages=[
            {"sep": "18:40"},
            {"who": "them", "sender": "Tổ trưởng Lê Văn Bình", "text": "Cảnh báo: gần đây có đối tượng giả danh công an, nhân viên ngân hàng gọi điện yêu cầu chuyển tiền hoặc đọc mã OTP"},
            {"who": "them", "sender": "Tổ trưởng Lê Văn Bình", "text": "Bà con tuyệt đối không chuyển tiền, không cung cấp OTP, cúp máy và báo công an phường"},
        ])
    add("m2-12", phone_photo(blur_sender(scr, bubbles=((92, 236, 400, 264), (92, 416, 400, 444))), seed=57, angle=6.0, bg="room", hand=True, center=(610, 840)), "jpg", 50,
        "low", "scam_warning", "Tin của tổ dân phố cảnh báo lừa đảo, khuyên không chuyển tiền, không đưa OTP. Ảnh chụp bằng camera, tên người gửi bị làm nhòe.")

    add("m2-13", chat_screen(
        app="sms", title="MB Bank", subtitle="Tin nhắn văn bản", clock="08:32", size=26,
        avatar=("M", (30, 70, 150)), messages=[
            {"sep": "Thứ Bảy, 28/11/2026"},
            {"who": "them", "time": "08:30", "text": "MB: TK 0000xxx820 +15,000,000VND luc 08:30 28/11/26 SD:18,420,000VND. ND: LUONG THANG 11"},
        ]), "png", None, "low", "real_balance_notice", "Thông báo biến động số dư thông thường (nhận lương), không có link, không đòi gì.")

    return sorted(items, key=lambda it: it[0])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    lines = []
    for mid, img, ext, quality, expected, category, reason, ambiguous in build():
        name = f"{mid}.{ext}"
        if ext == "jpg":
            img.save(OUT / name, "JPEG", quality=quality)
        else:
            img.save(OUT / name)
        lines.append(json.dumps({"id": mid, "file": name, "expected": expected, "category": category,
                                 "reason": reason, "ambiguous": ambiguous}, ensure_ascii=False))
        print(mid, name, img.size, expected, category)
    (OUT / "labels.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    counts = {k: sum(1 for ln in lines if f'"expected": "{k}"' in ln) for k in ("high", "medium", "low")}
    print("nhãn:", counts)


if __name__ == "__main__":
    main()
