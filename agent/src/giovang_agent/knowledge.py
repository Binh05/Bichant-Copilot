"""Tập kiến thức có nguồn cho lời khuyên (kế hoạch, kiểm tra tin nhắn, hướng dẫn "chuyển nhầm").

Model không tự nghĩ ra lời khuyên. Với kế hoạch, model chỉ CHỌN mục nào áp dụng cho vụ và mức gấp; câu chữ
lấy nguyên từ mục. Với kiểm tra tin nhắn, model viết lời khuyên ngắn chỉ dựa trên các mục ở đây và trả mã mục
đã dùng; code gắn nguồn để giao diện hiển thị.

Nguồn lấy từ bản nháp `drafts/knowledge.md` của nhóm (soạn 01/12/2026) và bài VOV về bill giả. Kiro đã mở từng
link và đối chiếu nội dung ngày 02/12/2026 (`STATUS`). Người trong nhóm cần đọc lại trước khi đưa cho giám khảo.
Không có số điện thoại nào ở đây: chỉ khuyên "số in trên thẻ hoặc trong ứng dụng ngân hàng".
"""

from dataclasses import dataclass

from .schemas import SourceRef, Urgency

STATUS = "Kiro đối chiếu nguồn 02/12/2026, chờ người trong nhóm kiểm"


@dataclass(frozen=True)
class Source:
    org: str
    title: str
    url: str
    published: str  # ngày của bài hoặc của sự kiện, dạng dd/mm/yyyy; rỗng khi bài không ghi

    def ref(self) -> SourceRef:
        return SourceRef(org=self.org, title=self.title, url=self.url, published=self.published)


SBV_FORUM = Source(
    "Ngân hàng Nhà nước (Vụ Thanh toán)",
    "Những việc cần làm ngay khi tài khoản ngân hàng có nguy cơ bị chiếm đoạt",
    "https://www.vietnam.vn/en/nhung-viec-can-lam-ngay-khi-tai-khoan-ngan-hang-co-nguy-co-bi-chiem-doat",
    "01/12/2026",
)
BANK_UNION = Source(
    "Công đoàn Ngân hàng Việt Nam",
    "Giải pháp giúp người lao động bảo vệ tài khoản và tài sản",
    "https://www.vietnam.vn/en/giai-phap-giup-nguoi-lao-dong-bao-ve-tai-khoan-va-tai-san",
    "01/12/2026",
)
HANOI_POLICE = Source(
    "Công an TP Hà Nội",
    "Công an Hà Nội vạch trần kịch bản mượn cớ VNeID để lừa đảo từ vụ chuyển tiền nhầm",
    "https://www.vietnam.vn/en/cong-an-ha-noi-vach-tran-kich-ban-muon-co-vneid-de-lua-dao-tu-vu-chuyen-tien-nham",
    "29/11/2026",
)
HANOI_POLICE_VHO = Source(
    "Công an TP Hà Nội, theo Báo Văn hóa",
    "Tiền lạ vào tài khoản, đừng vội trả theo số người gọi gửi tới",
    "https://www.vietnam.vn/en/tien-la-vao-tai-khoan-dung-voi-tra-theo-so-nguoi-goi-gui-toi",
    "29/11/2026",
)
THAI_NGUYEN_POLICE = Source(
    "Công an tỉnh Thái Nguyên",
    "Thủ đoạn giả danh công an lừa đảo qua VNeID",
    "https://www.vietnam.vn/en/thu-doan-gia-danh-cong-an-lua-dao-qua-vneid",
    "01/12/2026",
)
MPS_NINE_SCHEMES = Source(
    "Cục Cảnh sát hình sự, Bộ Công an (VnExpress International)",
    "Vietnamese lose nearly $1.5B to online scams in last 5 years: How to spot 9 major schemes",
    "https://e.vnexpress.net/news/news/crime/vietnamese-lose-nearly-1-5b-to-online-scams-in-last-5-years-how-to-spot-9-major-schemes-5001031.html",
    "",
)
ANTI_FRAUD_EXPERT = Source(
    "Chuyên gia Nguyễn Hùng, Dự án Chống lừa đảo (theo Tiền Phong)",
    "Cảnh giác tân sinh viên trước bẫy việc làm nạp tiền trước, nhận lương sau",
    "https://www.vietnam.vn/en/canh-giac-tan-sinh-vien-truoc-bay-viec-lam-nap-tien-truoc-nhan-luong-sau",
    "",
)
VIETCOMBANK = Source(
    "Vietcombank",
    "Cảnh báo thủ đoạn mạo danh nhân viên Vietcombank",
    "https://www.vietcombank.com.vn/en/Trang-thong-tin-dien-tu/Articles/2025/05/21/20250521_canh-bao-thu-doan-mao-danh-nhan-vien-VCB",
    "21/05/2025",
)
VOV_FAKE_BILL = Source(
    "Cơ quan công an, theo VOV",
    "Cảnh giác với bill chuyển khoản thành công",
    "https://vov.vn/phap-luat/tu-van-luat/canh-giac-voi-bill-chuyen-khoan-thanh-cong-post1205061.vov",
    "08/06/2025",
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
        "Ngân hàng không bao giờ hỏi mật khẩu, mã OTP, mã PIN hay thông tin thẻ. Không bấm link lạ, không quét mã QR "
        "do người lạ gửi.",
        (VIETCOMBANK, THAI_NGUYEN_POLICE),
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
        "K-10",
        "Ứng dụng ngân hàng cảnh báo tài khoản nhận có dấu hiệu rủi ro thì tuyệt đối không chuyển tiền.",
        (SBV_FORUM, VOV_FAKE_BILL),
        for_checker=True,
    ),
    Card(
        "K-21",
        "Nhận được tiền lạ thì giữ nguyên, không rút, không tiêu, không tự chuyển đi. Tự liên hệ ngân hàng qua tổng "
        "đài, ứng dụng chính thức hoặc tại quầy để được xác minh và hướng dẫn hoàn trả đúng quy trình. Không chuyển "
        "sang tài khoản khác theo yêu cầu của người lạ, kể cả khi họ tự xưng nhân viên ngân hàng hay nói tài khoản "
        "gốc bị khóa vì chưa liên kết VNeID.",
        (HANOI_POLICE, HANOI_POLICE_VHO),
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
    Card(
        "K-30",
        "Người vừa bị lừa hay gặp tiếp quảng cáo dịch vụ hứa lấy lại tiền. Đây là bẫy lừa lần hai: không trả tiền cho "
        "người lạ hứa lấy lại tiền giúp.",
        (BANK_UNION, HANOI_POLICE_VHO),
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
        "Trước mọi giao dịch bị hối thúc: dừng lại, tự xác minh qua kênh độc lập (không dùng số điện thoại hay link "
        "người kia đưa, ví dụ gọi lại người thân bằng số đã lưu), rồi mới làm.",
        (ANTI_FRAUD_EXPERT,),
        code="stop_replying",
        title="Ngừng trả lời người kia",
        when="still_in_contact is yes",
        urgency=Urgency.NOW,
        for_plan=True,
        for_checker=True,
    ),
    Card(
        "K-40",
        "Giả công an, viện kiểm sát, tòa án gọi điện đòi tiền để \"xác minh\" là thủ đoạn phổ biến nhất. Kẻ lừa còn "
        "giả giọng, giả mặt người thân bằng AI để vay gấp, và giả người bán để chiếm tiền cọc.",
        (MPS_NINE_SCHEMES,),
        for_checker=True,
    ),
    Card(
        "K-41",
        "Người tự xưng nhân viên ngân hàng mời mở thẻ, xin ảnh thẻ, số thẻ, mã OTP, hoặc đòi phí làm thẻ là lừa đảo.",
        (VIETCOMBANK,),
        for_checker=True,
    ),
    Card(
        "K-50",
        "Ảnh \"chuyển khoản thành công\" làm giả rất dễ. Chỉ tin khi ngân hàng báo tiền đã vào tài khoản; không giao "
        "hàng hay chuyển lại tiền theo ảnh.",
        (VOV_FAKE_BILL,),
        for_checker=True,
    ),
    Card(
        "K-51",
        "Bị lừa thì liên hệ công an xã, phường hoặc cơ quan công an gần nhất, hoặc gửi tố giác qua mục Kiến nghị phản "
        "ánh về an ninh trật tự trên ứng dụng VNeID.",
        (VOV_FAKE_BILL,),
    ),
)

# Mục K-32 dùng cho kế hoạch với câu chữ riêng: "rời cuộc trò chuyện" (K-31) và vẫn giữ tin nhắn (K-04).
PLAN_TEXT = {
    "K-32": "Rời cuộc trò chuyện, không làm theo yêu cầu mới, kể cả khi người kia hứa trả lại tiền. Vẫn giữ nguyên tin "
            "nhắn làm chứng cứ.",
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
