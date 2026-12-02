"""Tập kiến thức có nguồn cho lời khuyên (kế hoạch, kiểm tra tin nhắn, hướng dẫn "chuyển nhầm").

Model không tự nghĩ ra lời khuyên. Với kế hoạch, model chỉ CHỌN mục nào áp dụng cho vụ và mức gấp; câu chữ
lấy nguyên từ mục. Với kiểm tra tin nhắn, model viết lời khuyên ngắn chỉ dựa trên các mục ở đây và trả mã mục
đã dùng; code gắn nguồn để giao diện hiển thị.

Nguồn: bản nháp `drafts/knowledge.md` của nhóm (01/12/2026) và các bài nhóm tìm thêm ngày 02/12/2026. Kiro đã
mở từng link và đối chiếu nội dung (`STATUS`, bảng trong `docs/knowledge-sources.md`). Người trong nhóm cần đọc
lại trước khi đưa cho giám khảo. Không có số điện thoại nào ở đây: chỉ khuyên "số in trên thẻ hoặc trong ứng
dụng ngân hàng", vì kẻ lừa từng dùng số dạng 1900 giả tổng đài.
"""

from dataclasses import dataclass

from .schemas import SourceRef, Urgency

STATUS = "Kiro đối chiếu nguồn 02/12/2026, chờ người trong nhóm kiểm"


@dataclass(frozen=True)
class Source:
    org: str
    title: str
    url: str
    published: str  # ngày của bài, dạng dd/mm/yyyy; rỗng khi bài không ghi

    @property
    def label(self) -> str:
        """Tên ngắn: bỏ phần "(theo báo ...)" và phần sau dấu phẩy. "Ngân hàng Nhà nước, Vụ Thanh toán (...)" thành
        "Ngân hàng Nhà nước"."""
        return self.org.split(" (theo")[0].split(",")[0].strip()

    def ref(self) -> SourceRef:
        return SourceRef(org=self.org, label=self.label, title=self.title, url=self.url, published=self.published)


# ---------------------------------------------------------------------------
# Nguồn (ưu tiên bài gốc tiếng Việt)
# ---------------------------------------------------------------------------

HCMC_POLICE_30MIN = Source(
    "Công an TP.HCM (theo Tuổi Trẻ)",
    "Khi nghi ngờ bị lừa đảo, trong 30 phút đầu người dân cần làm gì?",
    "https://tuoitre.vn/khi-nghi-ngo-bi-lua-dao-trong-30-phut-dau-nguoi-dan-can-lam-gi-100261009105320182.htm",
    "09/10/2026",
)
SBV_FORUM = Source(
    "Ngân hàng Nhà nước, Vụ Thanh toán (theo Báo Công đoàn Việt Nam)",
    "Những việc cần làm ngay khi tài khoản ngân hàng có nguy cơ bị chiếm đoạt",
    "https://congdoanvietnam.vn/giao-luu-truc-tuyen/nhung-viec-can-lam-ngay-khi-tai-khoan-ngan-hang-co-nguy-co-bi-chiem-doat-49423.tld",
    "01/12/2026",
)
BANK_UNION = Source(
    "Công đoàn Ngân hàng Việt Nam",
    "Giải pháp giúp người lao động bảo vệ tài khoản và tài sản",
    "https://www.vietnam.vn/en/giai-phap-giup-nguoi-lao-dong-bao-ve-tai-khoan-va-tai-san",
    "01/12/2026",
)
HANOI_POLICE = Source(
    "Công an TP Hà Nội (theo Báo Văn hóa)",
    "Tiền lạ vào tài khoản, đừng vội trả theo số người gọi gửi tới",
    "https://baovanhoa.vn/tien-la-vao-tai-khoan-dung-voi-tra-theo-so-nguoi-goi-gui-toi.html",
    "30/11/2026",
)
THAI_NGUYEN_POLICE = Source(
    "Công an tỉnh Thái Nguyên (theo Khoa học và Đời sống)",
    "Thủ đoạn giả danh Công an lừa đảo qua VNeID",
    "https://khoahocdoisong.vn/thu-doan-gia-danh-cong-an-lua-dao-qua-vneid-post2149133226.html",
    "",
)
MPS_NO_PHONE = Source(
    "Bộ Công an (theo Báo Thanh tra)",
    "Cơ quan công an không làm việc thông qua điện thoại và mạng xã hội",
    "https://thanhtra.com.vn/phap-luat/an-ninh-trat-tu/co-quan-cong-an-khong-lam-viec-thong-qua-dien-thoai-va-mang-xa-hoi-204581.html",
    "",
)
BMT_POLICE = Source(
    "Công an phường Buôn Ma Thuột (theo Kiến Thức)",
    "Công an cảnh báo cuộc gọi giả danh điều tra, yêu cầu chuyển tiền",
    "https://kienthuc.net.vn/cong-an-canh-bao-cuoc-goi-gia-danh-dieu-tra-yeu-cau-chuyen-tien-post1645564.html",
    "",
)
MPS_NINE_SCHEMES = Source(
    "Cục Cảnh sát hình sự, Bộ Công an (theo VnExpress International)",
    "Vietnamese lose nearly $1.5B to online scams in last 5 years: How to spot 9 major schemes",
    "https://e.vnexpress.net/news/news/crime/vietnamese-lose-nearly-1-5b-to-online-scams-in-last-5-years-how-to-spot-9-major-schemes-5001031.html",
    "",
)
BANK_PROCEDURE = Source(
    "Kinh tế Chứng khoán Việt Nam",
    "Bị lừa chuyển tiền, ngân hàng hỗ trợ tra soát và phong tỏa tài khoản như thế nào?",
    "https://kinhtechungkhoan.vn/bi-lua-chuyen-tien-ngan-hang-ho-tro-tra-soat-va-phong-toa-tai-khoan-nhu-the-nao-1409266.html",
    "",
)
ANTI_FRAUD_EXPERT = Source(
    "Chuyên gia Dự án Chống lừa đảo (theo Hoa Học Trò, Tiền Phong)",
    "Cảnh giác tân sinh viên trước “bẫy việc làm” nạp tiền trước, nhận lương sau",
    "https://hoahoctro.tienphong.vn/canh-giac-tan-sinh-vien-truoc-bay-viec-lam-nap-tien-truoc-nhan-luong-sau-post1899293.tpo",
    "",
)
# Cùng bài với ANTI_FRAUD_EXPERT; lời khuyên nói với người thân là của Hiệu trưởng ĐH Ngân hàng TP.HCM.
BANKING_RECTOR = Source(
    "GS.TS Nguyễn Đức Trung, Hiệu trưởng ĐH Ngân hàng TP.HCM (theo Hoa Học Trò, Tiền Phong)",
    ANTI_FRAUD_EXPERT.title,
    ANTI_FRAUD_EXPERT.url,
    "",
)
VIETCOMBANK = Source(
    "Vietcombank",
    "Cảnh báo thủ đoạn mạo danh nhân viên Vietcombank",
    "https://www.vietcombank.com.vn/en/Trang-thong-tin-dien-tu/Articles/2025/05/21/20250521_canh-bao-thu-doan-mao-danh-nhan-vien-VCB",
    "21/05/2025",
)
VOV_FAKE_BILL = Source(
    "Cơ quan công an (theo VOV)",
    "Cảnh giác với bill chuyển khoản thành công",
    "https://vov.vn/phap-luat/tu-van-luat/canh-giac-voi-bill-chuyen-khoan-thanh-cong-post1205061.vov",
    "08/06/2025",
)
MOMO_REPORT = Source(
    "MoMo",
    "Báo Cáo Lừa Đảo - Một người báo cáo, Triệu người được bảo vệ",
    "https://www.momo.vn/an-toan-bao-mat/bao-cao-lua-dao",
    "",
)
MOMO_CHECK_FIRST = Source(
    "MoMo",
    "MoMo đồng hành cùng các cơ quan chính phủ xây dựng phản xạ Kiểm trước tin sau",
    "https://www.momo.vn/tin-tuc/thong-cao-bao-chi/momo-cung-chinh-phu-xay-dung-phan-xa-kiem-truoc-8964",
    "",
)
MOMO_VNEXPRESS = Source(
    "MoMo (theo VnExpress)",
    "MoMo cảnh báo nguy cơ lừa đảo trước khi chuyển tiền",
    "https://vnexpress.net/momo-canh-bao-nguy-co-lua-dao-truoc-khi-chuyen-tien-5105527.html",
    "31/07/2026",
)


@dataclass(frozen=True)
class Card:
    id: str  # "K-06"
    text: str  # lời khuyên tiếng Việt, câu ngắn, viết cho người đang hoảng
    sources: tuple[Source, ...]
    # Chỉ với mục kế hoạch model được chọn:
    code: str = ""  # mã việc trong kế hoạch, ví dụ "lock_vneid"
    title: str = ""  # tiêu đề việc
    when: str = ""  # điều kiện, tiếng Anh, theo tên trường mà agent thấy
    urgency: Urgency = Urgency.TODAY
    for_plan: bool = False
    for_checker: bool = False


CARDS: tuple[Card, ...] = (
    # --- Ngay sau khi bị lừa -------------------------------------------------
    Card(
        "K-01",
        "Đã lỡ chuyển tiền, đọc mã OTP hay cài ứng dụng lạ thì báo ngay ngân hàng qua số tổng đài in trên thẻ hoặc "
        "trong ứng dụng ngân hàng, nói rõ thủ đoạn, thời điểm và các giao dịch lạ.",
        (SBV_FORUM, BANK_UNION),
        for_checker=True,
    ),
    Card(
        "K-02",
        "Kẻ lừa có thể vẫn vào được tài khoản của bạn. Bạn yêu cầu ngân hàng tạm ngừng ngân hàng điện tử, rồi ra chi "
        "nhánh để được hướng dẫn bảo vệ tài khoản.",
        (SBV_FORUM,),
        code="pause_ebanking",
        title="Tạm dừng ngân hàng điện tử",
        when="shared_otp_or_password, shared_card_details or installed_unknown_app is yes",
        urgency=Urgency.NOW,
        for_plan=True,
    ),
    Card(
        "K-03",
        "Trình báo công an và cung cấp thông tin về kẻ lừa. Báo sớm giúp công an xác minh và ngăn kẻ lừa tiếp tục.",
        (SBV_FORUM, BANK_UNION),
    ),
    Card(
        "K-04",
        "Giữ tin nhắn, số tài khoản đã nhận tiền, biên lai giao dịch và số điện thoại liên quan. Không xóa cuộc trò "
        "chuyện.",
        (BANK_UNION, HANOI_POLICE),
    ),
    Card(
        "K-05",
        "Không đưa mật khẩu, mã OTP, mã PIN hay thông tin thẻ cho bất kỳ ai, kể cả người tự xưng nhân viên ngân hàng "
        "hay công an. Không bấm link lạ, không quét mã QR lạ, không cài ứng dụng không rõ nguồn gốc.",
        (HCMC_POLICE_30MIN, VIETCOMBANK, THAI_NGUYEN_POLICE),
        for_checker=True,
    ),
    Card(
        "K-06",
        "Đã cài ứng dụng lạ hoặc mất điện thoại thì yêu cầu khóa tài khoản định danh VNeID qua ứng dụng VNeID, cổng "
        "trực tuyến hoặc cơ quan công an, đồng thời báo ngân hàng. Không cài ứng dụng theo hướng dẫn của người lạ, kể "
        "cả khi họ tự xưng công an và nói cần cập nhật VNeID.",
        (THAI_NGUYEN_POLICE,),
        code="lock_vneid",
        title="Khóa tài khoản định danh VNeID",
        when="installed_unknown_app is yes",
        urgency=Urgency.NOW,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-07",
        "Bình tĩnh, nói ngay với người thân để được giúp, đừng âm thầm chịu đựng vì ngại.",
        (BANKING_RECTOR, MPS_NO_PHONE),
        for_checker=True,
    ),
    Card(
        "K-10",
        "Ứng dụng ngân hàng hoặc ví điện tử cảnh báo tài khoản nhận có dấu hiệu rủi ro thì dừng lại, tuyệt đối không "
        "chuyển tiền.",
        (SBV_FORUM, MOMO_CHECK_FIRST, MOMO_VNEXPRESS),
        for_checker=True,
    ),
    # --- Nhận tiền "chuyển nhầm" ---------------------------------------------
    Card(
        "K-21",
        "Nhận được tiền lạ thì giữ nguyên, không rút, không tiêu, không tự chuyển đi. Tự liên hệ ngân hàng qua tổng "
        "đài, ứng dụng chính thức hoặc tại quầy để được tra soát và hướng dẫn hoàn trả đúng quy trình. Không chuyển "
        "sang tài khoản khác theo yêu cầu của người lạ, kể cả khi họ tự xưng nhân viên ngân hàng hay nói tài khoản "
        "gốc bị khóa vì chưa liên kết VNeID.",
        (HANOI_POLICE,),
        code="keep_unknown_money",
        title="Giữ nguyên khoản tiền lạ đã nhận",
        when="scam_type is mistaken_transfer",
        urgency=Urgency.TODAY,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-22",
        "Sau khi bạn trả khoản tiền \"chuyển nhầm\", kẻ lừa có thể giả nhân viên công ty tài chính, nói đó là khoản "
        "vay và đòi lãi. Đừng trả, hãy báo công an.",
        (MPS_NINE_SCHEMES, HANOI_POLICE),
        code="ignore_fake_debt",
        title="Không trả \"lãi\" cho người tự xưng đòi nợ",
        when="scam_type is mistaken_transfer",
        urgency=Urgency.LATER,
        for_plan=True,
        for_checker=True,
    ),
    # --- Lừa lần hai, dừng lại và xác minh ------------------------------------
    Card(
        "K-30",
        "Chỉ ngân hàng và công an mới có quyền phong tỏa, điều tra giao dịch lừa đảo. Quảng cáo \"dịch vụ thu hồi "
        "tiền\", \"mở khóa tài khoản\" là bẫy lừa lần hai: không trả tiền cho người lạ hứa lấy lại tiền giúp.",
        (BANK_PROCEDURE, BANK_UNION, HANOI_POLICE),
        code="beware_recovery_scam",
        title="Cảnh giác \"dịch vụ lấy lại tiền\"",
        when="scam_type is task, investment, romance or recovery_service",
        urgency=Urgency.TODAY,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-31",
        "Bị yêu cầu chuyển tiền trước để nhận việc, nhận thưởng, rút tiền hay hoàn tất thủ tục thì dừng lại ngay và rời "
        "cuộc trò chuyện. Rút được tiền vài lần đầu không chứng minh nơi đó đáng tin.",
        (ANTI_FRAUD_EXPERT, MPS_NINE_SCHEMES),
        for_checker=True,
    ),
    Card(
        "K-32",
        "Tin nhắn nhờ chuyển tiền, vay tiền hay mượn tài khoản, kể cả từ người quen: tuyệt đối không làm theo ngay. Gọi "
        "điện nói chuyện trực tiếp với người đó bằng số đã lưu để kiểm tra, không dùng số hay link trong tin. Trước mọi "
        "giao dịch bị hối thúc: dừng lại, kiểm chứng, rồi mới làm.",
        (MPS_NO_PHONE, ANTI_FRAUD_EXPERT),
        code="stop_replying",
        title="Ngừng trả lời người kia",
        when="still_in_contact is yes",
        urgency=Urgency.NOW,
        for_plan=True,
        for_checker=True,
    ),
    # --- Nhận diện thủ đoạn -------------------------------------------------
    Card(
        "K-40",
        "Các thủ đoạn phổ biến: giả công an, viện kiểm sát, tòa án; giả người thân mượn tiền, kể cả giả giọng, giả mặt "
        "bằng AI; việc nhẹ lương cao, đầu tư; ứng dụng giả; giả người bán, shipper để chiếm tiền cọc.",
        (HCMC_POLICE_30MIN, MPS_NINE_SCHEMES),
        for_checker=True,
    ),
    Card(
        "K-41",
        "Người tự xưng nhân viên ngân hàng mời mở thẻ, xin ảnh thẻ, số thẻ, mã OTP, hoặc đòi phí làm thẻ là lừa đảo.",
        (VIETCOMBANK,),
        for_checker=True,
    ),
    Card(
        "K-42",
        "Công an không làm việc qua điện thoại hay mạng xã hội: khi cần sẽ có cán bộ đến trực tiếp hoặc gửi giấy triệu "
        "tập. Không chuyển tiền để \"xác minh\", \"chứng minh vô tội\". Nghi ngờ thì dừng cuộc gọi, tự đến trụ sở công "
        "an gần nhất để hỏi.",
        (MPS_NO_PHONE, BMT_POLICE),
        code="ignore_fake_police",
        title="Dừng liên lạc với người tự xưng công an",
        when="scam_type is impersonation_authority",
        urgency=Urgency.NOW,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-50",
        "Ảnh \"chuyển khoản thành công\" làm giả rất dễ. Chỉ tin khi ngân hàng báo tiền đã vào tài khoản; không giao "
        "hàng hay chuyển lại tiền theo ảnh.",
        (VOV_FAKE_BILL,),
        for_checker=True,
    ),
    # --- Trình báo, khung giờ vàng, MoMo --------------------------------------
    Card(
        "K-51",
        "Bị lừa thì liên hệ công an xã, phường hoặc cơ quan công an gần nhất, hoặc gửi tố giác qua mục Kiến nghị phản "
        "ánh về an ninh trật tự trên ứng dụng VNeID.",
        (VOV_FAKE_BILL, MPS_NO_PHONE),
    ),
    Card(
        "K-52",
        "Khi trình báo công an, mang theo căn cước, sao kê giao dịch và bằng chứng: tin nhắn, hình ảnh, nội dung chuyển "
        "tiền.",
        (BANK_PROCEDURE,),
    ),
    Card(
        "K-60",
        "Công an TP.HCM: 30 phút đầu khi nghi bị lừa là \"khung giờ vàng\". Cần nhanh chóng khóa thẻ ngân hàng, đổi "
        "mật khẩu, gỡ ứng dụng lạ và báo công an.",
        (HCMC_POLICE_30MIN,),
        for_checker=True,
    ),
    Card(
        "K-61",
        "Đổi mật khẩu ứng dụng ngân hàng, ví điện tử và các tài khoản liên quan, sau khi đã báo ngân hàng.",
        (HCMC_POLICE_30MIN, THAI_NGUYEN_POLICE),
        code="change_passwords",
        title="Đổi mật khẩu ngân hàng và ví",
        when="shared_otp_or_password is yes or installed_unknown_app is yes",
        urgency=Urgency.NOW,
        for_plan=True,
    ),
    Card(
        "K-62",
        "Gỡ ứng dụng lạ mà người kia bảo bạn cài, vì ứng dụng giả có thể chiếm quyền điều khiển điện thoại.",
        (HCMC_POLICE_30MIN, THAI_NGUYEN_POLICE),
        code="remove_unknown_app",
        title="Gỡ ứng dụng lạ đã cài",
        when="installed_unknown_app is yes",
        urgency=Urgency.NOW,
        for_plan=True,
    ),
    Card(
        "K-63",
        "Báo tài khoản đã lừa bạn bằng mục Báo cáo lừa đảo trong ứng dụng MoMo: 2 bước, gửi ẩn danh, giúp cảnh báo "
        "người khác.",
        (MOMO_REPORT, MOMO_VNEXPRESS),
        code="report_on_momo",
        title="Báo cáo lừa đảo trên ứng dụng MoMo",
        when="own_bank or counterparty_bank of a transfer is MOMO",
        urgency=Urgency.TODAY,
        for_plan=True,
        for_checker=True,
    ),
)

# Câu chữ riêng cho kế hoạch: một việc trên màn hình chỉ vài câu (tối đa 35 chữ), cùng ý với mục. K-32 trong kế
# hoạch là rời cuộc trò chuyện (K-31) mà vẫn giữ tin nhắn (K-04), nên dùng nguồn riêng ở PLAN_SOURCES.
PLAN_TEXT = {
    "K-06": "Yêu cầu khóa qua ứng dụng VNeID, cổng trực tuyến hoặc tại cơ quan công an. Không cài thêm ứng dụng nào theo "
            "hướng dẫn của người lạ.",
    "K-21": "Không rút, không tiêu, không tự chuyển trả theo lời người gọi đến. Tự liên hệ ngân hàng qua tổng đài hoặc "
            "tại quầy để được tra soát và hướng dẫn hoàn trả.",
    "K-30": "Chỉ ngân hàng và công an mới phong tỏa được giao dịch lừa đảo. Người lạ hứa lấy lại tiền giúp là bẫy lừa "
            "lần hai, đừng trả tiền cho họ.",
    "K-32": "Rời cuộc trò chuyện, không làm theo yêu cầu mới, kể cả khi người kia hứa trả lại tiền. Vẫn giữ nguyên tin "
            "nhắn làm chứng cứ.",
    "K-42": "Công an không làm việc qua điện thoại hay mạng xã hội, khi cần sẽ gửi giấy triệu tập. Cần hỏi thì tự đến "
            "trụ sở công an gần nhất.",
}
PLAN_SOURCES = {"K-32": (ANTI_FRAUD_EXPERT, BANK_UNION)}

BY_ID: dict[str, Card] = {card.id: card for card in CARDS}
PLAN_CARDS: tuple[Card, ...] = tuple(card for card in CARDS if card.for_plan)
CHECKER_CARDS: tuple[Card, ...] = tuple(card for card in CARDS if card.for_checker)


def plan_text(card: Card) -> str:
    return PLAN_TEXT.get(card.id, card.text)


def source_refs(card_ids, *, for_plan: bool = False) -> list[SourceRef]:
    """Nguồn của các mục, bỏ trùng theo link, giữ thứ tự."""
    seen: dict[str, SourceRef] = {}
    for card_id in card_ids:
        card = BY_ID.get(card_id)
        if card is None:
            continue
        sources = PLAN_SOURCES.get(card_id, card.sources) if for_plan else card.sources
        for source in sources:
            seen.setdefault(source.url, source.ref())
    return list(seen.values())


def plan_menu() -> str:
    """Danh sách cho agent: mã, điều kiện, việc. Không có câu chữ để agent chép lại."""
    return "\n".join(f"   - {c.id} ({c.title}): when {c.when}" for c in PLAN_CARDS)


def checker_notes() -> str:
    return "\n".join(f"- {c.id}: {c.text}" for c in CHECKER_CARDS)
