"""Tập kiến thức có nguồn cho lời khuyên (kế hoạch, kiểm tra tin nhắn, hướng dẫn "chuyển nhầm").

Model không tự nghĩ ra lời khuyên. Với kế hoạch, model chỉ CHỌN mục nào áp dụng cho vụ và mức gấp; câu chữ
lấy nguyên từ mục. Với kiểm tra tin nhắn, model viết lời khuyên ngắn chỉ dựa trên các mục ở đây và trả mã mục
đã dùng; code gắn nguồn để giao diện hiển thị.

Nguồn: bản nháp `drafts/knowledge.md` của nhóm (01/12/2026) và các bài nhóm tìm thêm ngày 02/12/2026. Ngày
02/12/2026 từng câu được đối chiếu với chữ trong bài nó ghi làm nguồn (ba agent kiểm độc lập, mỗi agent mở lại
bài). Câu nào bài không nói đã được viết lại theo đúng ý của bài; bảng ở `docs/knowledge-sources.md`.

Không có số điện thoại nào ở đây. Lời khuyên có nguồn là liên hệ "kênh chính thức" của ngân hàng; câu chỉ chỗ tìm
số ("in trên thẻ hoặc trong ứng dụng ngân hàng") là của Giờ Vàng, vì kẻ lừa từng dùng số dạng 1900 giả tổng đài.
"""

from dataclasses import dataclass

from .schemas import SourceRef, Urgency

STATUS = "Đối chiếu từng câu với bài nguồn ngày 02/12/2026"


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
    "Công đoàn Ngân hàng Việt Nam (theo vietnam.vn)",
    "Giải pháp giúp người lao động bảo vệ tài khoản và tài sản",
    "https://www.vietnam.vn/giai-phap-giup-nguoi-lao-dong-bao-ve-tai-khoan-va-tai-san",
    "01/12/2026",  # ngày diễn đàn trong bài; trang không in ngày đăng
)
HANOI_POLICE = Source(
    "Công an TP Hà Nội (theo Báo Văn hóa)",
    "Tiền lạ vào tài khoản, đừng vội trả theo số người gọi gửi tới",
    "https://baovanhoa.vn/tien-la-vao-tai-khoan-dung-voi-tra-theo-so-nguoi-goi-gui-toi.html",
    "30/11/2026",
)
# Lời khuyên khóa VNeID là của Công an tỉnh Thái Nguyên; thủ đoạn giả công an bảo "cập nhật VNeID" là cảnh báo của
# Công an TP Hà Nội, cùng bài.
THAI_NGUYEN_POLICE = Source(
    "Công an tỉnh Thái Nguyên, Công an TP Hà Nội (theo Khoa học và Đời sống)",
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
    "Tiếp tục cảnh báo thủ đoạn mạo danh nhân viên Vietcombank chào mời mở thẻ tín dụng",
    "https://www.vietcombank.com.vn/vi-VN/Trang-thong-tin-dien-tu/Articles/2025/05/21/20250521_canh-bao-thu-doan-mao-danh-nhan-vien-VCB",
    "21/05/2025",  # theo đường link; trang không in ngày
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
    "MoMo đồng hành cùng các cơ quan chính phủ xây dựng phản xạ Kiểm trước tin sau: Bước đi chiến lược của trợ thủ "
    "tài chính chủ động bảo vệ người dùng số",
    "https://www.momo.vn/tin-tuc/thong-cao-bao-chi/momo-cung-chinh-phu-xay-dung-phan-xa-kiem-truoc-8964",
    "",
)
MOMO_VNEXPRESS = Source(
    "MoMo (theo VnExpress)",
    "MoMo cảnh báo nguy cơ lừa đảo trước khi chuyển tiền",
    "https://vnexpress.net/momo-canh-bao-nguy-co-lua-dao-truoc-khi-chuyen-tien-5105527.html",
    "31/07/2026",
)

BIDV_PHISHING = Source(
    "BIDV",
    "Cảnh báo thủ đoạn lừa đảo mạo danh trực tuyến",
    "https://bidv.com.vn/bidv/ca-nhan/thong-bao/thay-doi-mang-luoi/canh-bao-lua-dao-mao-danh-truc-tuyen",
    "26/06/2025",
)
MPS_MISTAKEN = Source(
    "Bộ Công an",
    "Cảnh giác thủ đoạn lừa đảo và quy trình xử lý an toàn khi chuyển nhầm tiền qua tài khoản",
    "https://bocongan.gov.vn/bai-viet/canh-giac-thu-doan-lua-dao-va-quy-trinh-xu-ly-an-toan-khi-chuyen-nham-tien-qua-tai-khoan-1770361075",
    "",
)
MPS_RECOVERY = Source(
    "Công an TP Gia Nghĩa (theo Bộ Công an)",
    "Bắt nhóm học sinh dùng thủ đoạn \"hỗ trợ lấy lại tiền bị lừa đảo\" để chiếm đoạt tài sản của nhiều người",
    "https://www.bocongan.gov.vn/bai-viet/bat-nhom-hoc-sinh-dung-thu-doan-ho-tro-lay-lai-tien-bi-lua-dao-de-chiem-doat-tai-san-cua-nhieu-nguoi-d22-t40535",
    "",
)
MPS_TASKS = Source(
    "Công an xã Thạch Hà (theo Bộ Công an)",
    "Kịp thời ngăn chặn người dân chuyển hơn 100 triệu đồng cho đối tượng lừa đảo",
    "https://bocongan.gov.vn/bai-viet/kip-thoi-ngan-chan-nguoi-dan-chuyen-hon-100-trieu-dong-cho-doi-tuong-lua-dao-1792405693",
    "",
)
MPS_IMPERSONATION = Source(
    "Công an TP.HCM (theo Bộ Công an)",
    "Cảnh giác trước thủ đoạn bắt cóc online",
    "https://bocongan.gov.vn/bai-viet/canh-giac-thu-doan-bat-coc-online-gia-danh-cong-an-co-lap-sinh-vien-de-chiem-doat-tien-1791168262",
    "",
)
MPS_VNEID_REPORT = Source(
    "Bộ Công an",
    "Hiệu quả của việc tố giác tội phạm thông qua ứng dụng VNeID",
    "https://www.bocongan.gov.vn/bai-viet/hieu-qua-cua-viec-to-giac-toi-pham-thong-qua-ung-dung-vneid-d22-t36752",
    "",
)
MPS_REFUND = Source(
    "Bộ Công an",
    "Cảnh báo thủ đoạn lừa đảo mới khi mua hàng online",
    "https://www.bocongan.gov.vn/bai-viet/xuat-hien-thu-doan-lua-dao-moi-khi-mua-hang-online-1790562304",
    "",
)
MOMO_EMERGENCY = Source(
    "MoMo",
    "Hướng dẫn kiểm tra khi phát hiện giao dịch bất thường",
    "https://www.momo.vn/hoi-dap/toi-bi-mat-tien-trong-tai-khoan-momo",
    "",
)
MOMO_LOCK = Source(
    "MoMo",
    "Các bước tạm khóa tài khoản tự động qua tổng đài",
    "https://www.momo.vn/hoi-dap/cac-buoc-tam-khoa-tai-khoan-tu-dong-qua-tong-dai",
    "",
)
MOMO_HISTORY = Source(
    "MoMo",
    "Làm thế nào để biết giao dịch đã thành công?",
    "https://www.momo.vn/hoi-dap/lam-the-nao-de-biet-giao-dich-da-thanh-cong",
    "",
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
        "Đã lỡ chuyển tiền, đọc mã OTP hay cài ứng dụng lạ thì báo ngay ngân hàng qua kênh chính thức (số tổng đài "
        "in trên thẻ hoặc trong ứng dụng ngân hàng), nói rõ thủ đoạn, thời điểm và các giao dịch lạ.",
        (SBV_FORUM, BANK_UNION, BANK_PROCEDURE),
        for_checker=True,
    ),
    Card(
        "K-02",
        "Tiền trong tài khoản có thể tiếp tục bị chuyển đi. Bạn có thể tạm dừng giao dịch ngân hàng điện tử và đến "
        "quầy để được hướng dẫn bảo vệ tài khoản.",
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
        (BANK_UNION, HANOI_POLICE, MPS_IMPERSONATION),
    ),
    Card(
        "K-05",
        "Không đưa mật khẩu, mã OTP hay thông tin thẻ cho bất kỳ ai, kể cả người tự xưng nhân viên ngân hàng hay "
        "công an. Không bấm link lạ, không quét mã QR lạ, không cài ứng dụng không rõ nguồn gốc.",
        (HCMC_POLICE_30MIN, VIETCOMBANK, THAI_NGUYEN_POLICE),
        for_checker=True,
    ),
    Card(
        "K-06",
        "Nếu tài khoản VNeID của bạn có dấu hiệu bị chiếm quyền, hãy đề nghị khóa tài khoản. "
        "Nếu thông tin ngân hàng cũng có nguy cơ bị lộ, hãy liên hệ ngân hàng qua kênh chính thức.",
        (THAI_NGUYEN_POLICE,),
        code="lock_vneid",
        title="Khóa tài khoản định danh VNeID",
        when="vneid_access_at_risk is yes",
        urgency=Urgency.NOW,
        for_plan=True,
    ),
    Card(
        "K-07",
        "Bình tĩnh, nói ngay với người thân, bạn bè để được giúp. Đừng âm thầm chịu đựng vì sợ bị trách mắng.",
        (BANKING_RECTOR, MPS_NO_PHONE),
        for_checker=True,
    ),
    Card(
        "K-10",
        "Ứng dụng ngân hàng cảnh báo tài khoản nhận có dấu hiệu lừa đảo thì tuyệt đối không tiếp tục chuyển tiền vào "
        "tài khoản đó. Ví MoMo cũng hiện cảnh báo trước khi chuyển để bạn dừng lại kiểm tra.",
        (SBV_FORUM, MOMO_CHECK_FIRST, MOMO_VNEXPRESS),
        for_checker=True,
    ),
    # --- Nhận tiền "chuyển nhầm" ---------------------------------------------
    Card(
        "K-21",
        "Nhận được tiền lạ thì giữ nguyên, không rút, không tiêu, không tự chuyển đi. Tự liên hệ ngân hàng qua tổng "
        "đài, ứng dụng chính thức hoặc tại quầy để yêu cầu tra soát, và để ngân hàng xác minh khoản tiền trước khi "
        "làm bước tiếp theo. Không chuyển sang tài khoản khác theo yêu cầu của người lạ, kể cả khi họ tự xưng nhân "
        "viên ngân hàng hay nói tài khoản gốc bị khóa vì chưa liên kết VNeID.",
        (MPS_MISTAKEN, HANOI_POLICE),
        code="keep_unknown_money",
        title="Giữ nguyên khoản tiền lạ đã nhận",
        when="received_unexpected_money is yes",
        urgency=Urgency.TODAY,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-22",
        # Thủ đoạn theo Cục Cảnh sát hình sự; việc cần làm khi bị đe dọa theo Công an TP Hà Nội.
        "Kẻ lừa có thể giả công ty tài chính, nói khoản \"chuyển nhầm\" là khoản vay để đòi lãi. Bị đe dọa, ép "
        "chuyển tiền thì lưu tin nhắn và trình báo công an.",
        (MPS_NINE_SCHEMES, HANOI_POLICE),
        code="ignore_fake_debt",
        title="Bị ép trả \"lãi\" thì báo công an",
        when="received_unexpected_money is yes and scam_type is mistaken_transfer",
        urgency=Urgency.LATER,
        for_plan=True,
        for_checker=True,
    ),
    # --- Lừa lần hai, dừng lại và xác minh ------------------------------------
    Card(
        "K-30",
        "Đừng gửi phí hoặc hồ sơ cho người lạ quảng cáo lấy lại tiền bị lừa qua mạng. Nếu đã mất tiền, "
        "hãy trình báo qua kênh chính thức của cơ quan công an.",
        (MPS_RECOVERY,),
        code="beware_recovery_scam",
        title="Cảnh giác \"dịch vụ lấy lại tiền\"",
        when="scam_type is task, investment, romance or recovery_service",
        urgency=Urgency.TODAY,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-31",
        "Bị yêu cầu chuyển tiền trước để nhận nhiệm vụ, nhận việc hay làm thủ tục thì dừng lại ngay và thoát khỏi cuộc "
        "trò chuyện. Rút được tiền vài lần đầu không có nghĩa là nơi đó uy tín.",
        (ANTI_FRAUD_EXPERT, MPS_TASKS),
        for_checker=True,
    ),
    Card(
        "K-32",
        "Tin nhắn nhờ chuyển tiền, vay tiền hay mượn tài khoản, kể cả từ người quen: tuyệt đối không làm theo ngay. Gọi "
        "điện nói chuyện trực tiếp với người đó để kiểm tra, không dùng số hay link do người nhắn đưa. Trước mọi giao "
        "dịch: dừng lại, kiểm chứng, rồi mới làm.",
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
        "bằng AI; việc nhẹ lương cao, đầu tư; ứng dụng giả; giả shipper; mua bán online rồi chiếm tiền cọc.",
        (HCMC_POLICE_30MIN, MPS_NINE_SCHEMES),
        for_checker=True,
    ),
    Card(
        "K-41",
        "Kẻ lừa tự nhận là nhân viên ngân hàng, mời mở thẻ rồi xin ảnh thẻ, số in trên thẻ, mã OTP hoặc đòi phí hồ sơ, "
        "phí phát hành thẻ. Vietcombank khẳng định không yêu cầu khách cung cấp thông tin bảo mật dưới mọi hình thức.",
        (VIETCOMBANK,),
        for_checker=True,
    ),
    Card(
        "K-42",
        "Không chuyển tiền theo lời người tự xưng công an để xác minh hoặc chứng minh vô tội. "
        "Nếu nghi ngờ, hãy dừng cuộc gọi và tự liên hệ cơ quan công an gần nhất để kiểm chứng.",
        (MPS_IMPERSONATION,),
        code="ignore_fake_police",
        title="Dừng liên lạc với người tự xưng công an",
        when="scam_type is impersonation_authority",
        urgency=Urgency.NOW,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-50",
        "Biên lai chuyển khoản có thể bị làm giả. Chỉ tin khi ngân hàng báo tiền đã vào tài khoản của bạn, "
        "không tin ảnh chụp chuyển khoản thành công.",
        (VOV_FAKE_BILL,),
        for_checker=True,
    ),
    # --- Trình báo, khung giờ vàng, MoMo --------------------------------------
    Card(
        "K-51",
        "Bị lừa thì liên hệ công an xã, phường hoặc cơ quan công an gần nhất, hoặc gửi tố giác qua mục Kiến nghị phản "
        "ánh về an ninh trật tự trên ứng dụng VNeID.",
        (VOV_FAKE_BILL, MPS_IMPERSONATION, MPS_VNEID_REPORT),
    ),
    Card(
        "K-52",
        "Khi trình báo công an, mang theo căn cước, sao kê giao dịch và bằng chứng: tin nhắn, hình ảnh, nội dung chuyển "
        "tiền.",
        (BANK_PROCEDURE,),
    ),
    Card(
        "K-53",
        "Càng báo sớm, khả năng phong tỏa càng cao, vì kẻ gian thường rút hoặc tẩu tán tiền ngay sau khi nhận. Thời "
        "gian cứu giao dịch nhiều khi chỉ tính bằng giờ.",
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
        "Đổi mật khẩu của tài khoản có nguy cơ bị lộ. Không đưa mật khẩu hay mã OTP cho bất kỳ ai.",
        (HCMC_POLICE_30MIN, BIDV_PHISHING),
        code="change_passwords",
        title="Đổi mật khẩu các tài khoản",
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
    Card(
        "K-64",
        "Nếu ví MoMo có giao dịch lạ hoặc thông tin đăng nhập có nguy cơ bị lộ, hãy liên hệ MoMo để được "
        "hỗ trợ tạm khóa ví.",
        (MOMO_EMERGENCY, MOMO_LOCK),
        code="contact_momo_emergency",
        title="Liên hệ MoMo để bảo vệ ví",
        when="momo_access_at_risk is yes",
        urgency=Urgency.NOW,
        for_plan=False,
    ),
    Card(
        "K-65",
        "Nếu bạn chỉ mở link lạ, hãy dừng thao tác trên trang đó. Đừng nhập thông tin bảo mật "
        "hoặc tải ứng dụng từ trang này.",
        (BIDV_PHISHING,),
        code="stop_using_suspicious_link",
        title="Dừng thao tác trên trang lạ",
        when="opened_suspicious_link is yes and installed_unknown_app is not yes",
        urgency=Urgency.NOW,
        for_plan=True,
    ),
    Card(
        "K-66",
        "Nếu có yêu cầu hoàn tiền hoặc trả hàng, hãy tự mở ứng dụng nơi bạn mua hàng để xác minh. "
        "Đừng dùng link, quét mã QR hay chuyển tiền theo yêu cầu của người liên hệ để nhận hoàn tiền.",
        (MPS_REFUND,),
        for_checker=True,
    ),
    Card(
        "K-67",
        "Nếu bạn là người gửi nhầm, hãy giữ thông tin giao dịch và tự liên hệ ngân hàng của bạn "
        "qua kênh chính thức để yêu cầu tra soát.",
        (MPS_MISTAKEN,),
    ),
)

# Câu chữ riêng cho kế hoạch: một việc trên màn hình chỉ vài câu (tối đa 35 chữ), cùng ý và cùng nguồn với mục. K-32
# trong kế hoạch là thoát khỏi cuộc trò chuyện (K-31) mà vẫn giữ tin nhắn (K-04), nên dùng nguồn riêng ở PLAN_SOURCES.
PLAN_TEXT = {
    "K-06": "Tài khoản VNeID có dấu hiệu bị chiếm quyền. Hãy đề nghị khóa tài khoản VNeID qua kênh chính thức.",
    "K-21": "Không rút, không tiêu, không tự chuyển trả theo lời người gọi đến. Tự liên hệ ngân hàng qua tổng đài hoặc "
            "tại quầy để yêu cầu tra soát.",
    "K-30": "Đừng gửi phí hoặc hồ sơ cho người lạ hứa lấy lại tiền bị lừa qua mạng.",
    "K-32": "Thoát khỏi cuộc trò chuyện với người kia, không làm theo yêu cầu chuyển tiền nào nữa. Vẫn giữ nguyên tin "
            "nhắn làm chứng cứ.",
    "K-42": "Đừng chuyển tiền để xác minh hoặc chứng minh vô tội. Tự liên hệ cơ quan công an gần nhất để kiểm chứng.",
    "K-64": "Liên hệ MoMo qua kênh chính thức để được hỗ trợ tạm khóa ví khi nghi ví bị chiếm quyền hoặc có giao dịch lạ.",
}
# Nguồn riêng khi mục làm nguồn cho một việc: chỉ giữ bài nói đúng câu của việc đó. Việc "Không chuyển thêm" (K-31)
# là lời chuyên gia Dự án Chống lừa đảo; bài VnExpress International chỉ tả thủ đoạn.
PLAN_SOURCES = {"K-31": (ANTI_FRAUD_EXPERT,), "K-32": (ANTI_FRAUD_EXPERT, BANK_UNION)}

BY_ID: dict[str, Card] = {card.id: card for card in CARDS}
PLAN_CARDS: tuple[Card, ...] = tuple(card for card in CARDS if card.for_plan)
CHECKER_CARDS: tuple[Card, ...] = tuple(card for card in CARDS if card.for_checker)


def plan_text(card: Card) -> str:
    return PLAN_TEXT.get(card.id, card.text)


def source_refs(card_ids, *, for_plan: bool = False) -> list[SourceRef]:
    """Nguồn của các mục, bỏ trùng, giữ thứ tự. Hai người khuyên trong cùng một bài là hai nguồn."""
    seen: dict[tuple[str, str], SourceRef] = {}
    for card_id in card_ids:
        card = BY_ID.get(card_id)
        if card is None:
            continue
        sources = PLAN_SOURCES.get(card_id, card.sources) if for_plan else card.sources
        for source in sources:
            seen.setdefault((source.url, source.org), source.ref())
    return list(seen.values())


def plan_menu() -> str:
    """Danh sách cho agent: mã, điều kiện, việc. Không có câu chữ để agent chép lại."""
    return "\n".join(f"   - {c.id} ({c.title}): when {c.when}" for c in PLAN_CARDS)


def checker_notes() -> str:
    return "\n".join(f"- {c.id}: {c.text}" for c in CHECKER_CARDS)
