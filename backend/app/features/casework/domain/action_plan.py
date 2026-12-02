from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ActionDraft:
    rule_code: str
    title: str
    instructions: str
    priority: int


def build_action_plan(
    *,
    loss_vnd: int,
    outgoing_count: int,
    has_contact_entities: bool,
) -> list[ActionDraft]:
    plan = [
        ActionDraft(
            "STOP_FURTHER_PAYMENT",
            "Không chuyển thêm tiền",
            "Không trả thêm phí rút tiền, xác minh hoặc thu hồi cho bất kỳ ai.",
            100,
        ),
        ActionDraft(
            "PRESERVE_EVIDENCE",
            "Giữ nguyên chứng cứ",
            "Không xóa tin nhắn, ảnh chụp màn hình hoặc mã giao dịch liên quan.",
            80,
        ),
    ]
    if outgoing_count > 0:
        plan.append(
            ActionDraft(
                "CONTACT_PROVIDER_TRACE",
                "Liên hệ ngân hàng hoặc ví để yêu cầu tra soát",
                "Gọi tổng đài hoặc đến chi nhánh, cung cấp mã giao dịch và yêu cầu tiếp nhận tra soát. "
                "Việc thu hồi tiền phụ thuộc vào xử lý của ngân hàng và cơ quan chức năng.",
                90,
            )
        )
        plan.append(
            ActionDraft(
                "REVIEW_TRACE_DOCUMENT",
                "Kiểm tra đề nghị tra soát trước khi gửi",
                "Đọc lại nội dung đề nghị tra soát do Giờ Vàng soạn và tự gửi cho ngân hàng.",
                75,
            )
        )
    if loss_vnd > 0:
        plan.append(
            ActionDraft(
                "REPORT_TO_AUTHORITIES",
                "Chuẩn bị trình báo cơ quan có thẩm quyền",
                "Mang theo bản tường trình và chứng cứ đã xác nhận để trình báo tại cơ quan công an.",
                70,
            )
        )
    if has_contact_entities:
        plan.append(
            ActionDraft(
                "BLOCK_SCAM_CONTACTS",
                "Chặn các liên hệ lừa đảo",
                "Chặn số điện thoại hoặc đường dẫn lạ đã xác nhận trong hồ sơ và không bấm vào liên kết.",
                50,
            )
        )
    return plan
