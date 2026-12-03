"""Tóm tắt cụm vụ và soạn đề nghị phối hợp cho Bàn điều tra (F-12).

B gom cụm trên đồ thị (F-11) rồi gọi `summarize_cluster`. Code tính mọi con số (`ClusterFacts`)
và chép định danh (tài khoản, số điện thoại, link) vào đề nghị. Model chỉ thấy dữ kiện dạng số
và enum, viết phần lời. Vi phạm lớp chặn số liệu hoặc model lỗi thì dùng mẫu. Nhân viên duyệt
trước khi gửi (`approved` do B đặt).
"""

import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from ..llm import Budget, LLMClient, LLMError, structured_call
from ..llm.content import user
from ..policy import require_clean, unknown_numbers
from ..schemas import (
    Bank,
    Cluster,
    ClusterCase,
    ClusterFacts,
    ClusterLink,
    ClusterSummary,
    ContactKind,
    CoordinationRequest,
)
from ..tools import format_vnd, sanitize_text
from ..tools._time import GOLDEN_WINDOW, require_aware, to_vn
from ..tools.plan import REDACTED

CLUSTER_TOOL = "submit_cluster_summary"

CLUSTER_SYSTEM = """You assist a fraud analyst at a Vietnamese e-wallet. You get facts about a cluster of scam reports
that share receiving accounts, phone numbers or links. Write in formal Vietnamese with full diacritics.

1. summary: 2 or 3 short paragraphs for the analyst: how many victims and how much money, the dominant scam type
   and channel, how recent the reports are and how many are still within the 30-minute golden window, and why this
   cluster should or should not be handled first.
2. request_paragraphs: 1 or 2 paragraphs for a coordination request to the receiving bank: state that the listed
   accounts received money in several reported scam cases and ask the bank to review them and consider temporarily
   holding the remaining balance according to its procedures. The system adds the greeting ("Kính gửi"), the bank
   name, the list of identifiers and the signature: start directly with the content.

Rules: use only numbers from the facts, in digits with dots between thousands followed by "đồng". Never invent account numbers, phone
numbers, names, links or case details. Do not claim any person is guilty: these are reports under review.
"""


class ClusterDraft(BaseModel):
    summary: list[Annotated[str, StringConstraints(min_length=20, max_length=1200)]] = Field(min_length=1, max_length=3)
    request_paragraphs: list[Annotated[str, StringConstraints(min_length=20, max_length=1200)]] = Field(
        min_length=1, max_length=2
    )


def _parse_draft(raw: object) -> ClusterDraft:
    draft = ClusterDraft.model_validate(raw)
    require_clean([*draft.summary, *draft.request_paragraphs])
    return draft


def cluster_facts(cluster: Cluster, *, now: datetime) -> ClusterFacts:
    require_aware(now)
    cases = cluster.cases
    losses = [c.net_loss_vnd for c in cases]
    in_window = sum(1 for c in cases if c.last_transfer_at and now - c.last_transfer_at <= GOLDEN_WINDOW
                    and c.last_transfer_at <= now)
    banks = list(dict.fromkeys(link.bank for link in cluster.links if link.kind is ContactKind.ACCOUNT and link.bank))
    return ClusterFacts(
        case_count=len(cases),
        total_loss_vnd=sum(losses),
        largest_loss_vnd=max(losses),
        first_reported_at=to_vn(min(c.reported_at for c in cases)),
        last_reported_at=to_vn(max(c.reported_at for c in cases)),
        cases_in_golden_window=in_window,
        scam_types=dict(Counter(c.scam_type.value for c in cases).most_common()),
        channels=dict(Counter(c.channel.value for c in cases).most_common()),
        shared_identifiers=dict(Counter(link.kind.value for link in cluster.links if len(link.case_ids) > 1)),
        receiving_banks=banks,
    )


def _allowed(cluster: Cluster, facts: ClusterFacts) -> set[int]:
    allowed = {facts.case_count, facts.total_loss_vnd, facts.largest_loss_vnd, facts.cases_in_golden_window,
               *facts.scam_types.values(), *facts.channels.values(), *facts.shared_identifiers.values(),
               len(cluster.links), len(facts.receiving_banks)}
    allowed |= {c.net_loss_vnd for c in cluster.cases} | {c.transfer_count for c in cluster.cases}
    allowed |= {to_vn(facts.first_reported_at).year, to_vn(facts.last_reported_at).year}
    return allowed


SCAM_TYPE_LABEL = {
    "task": "làm nhiệm vụ", "investment": "đầu tư", "impersonation_authority": "giả danh cơ quan chức năng",
    "impersonation_bank": "giả danh ngân hàng, ví", "mistaken_transfer": "chuyển nhầm", "loan": "cho vay",
    "romance": "tình cảm", "shopping": "mua bán", "job": "việc làm", "prize": "trúng thưởng",
    "impersonation_acquaintance": "giả danh người quen", "recovery_service": "dịch vụ lấy lại tiền",
    "other": "khác", "unknown": "chưa rõ",
}


CHANNEL_LABEL = {
    "zalo": "Zalo", "telegram": "Telegram", "facebook": "Facebook", "tiktok": "TikTok", "phone_call": "gọi điện thoại", "sms": "tin nhắn SMS",
    "website_app": "website hoặc ứng dụng", "other": "kênh khác", "unknown": "chưa rõ",
}


def _facts_for_model(facts: ClusterFacts) -> str:
    """Dữ kiện kèm nhãn tiếng Việt cho kiểu lừa và kênh, để model không chép tên enum vào văn bản."""
    data = facts.model_dump(mode="json")
    data["scam_types"] = {SCAM_TYPE_LABEL.get(k, k): v for k, v in facts.scam_types.items()}
    data["channels"] = {CHANNEL_LABEL.get(k, k): v for k, v in facts.channels.items()}
    return json.dumps(data, ensure_ascii=False)


def _template(facts: ClusterFacts) -> ClusterDraft:
    top_type = SCAM_TYPE_LABEL.get(next(iter(facts.scam_types), "unknown"), "chưa rõ")
    return ClusterDraft(
        summary=[
            f"Cụm gồm {facts.case_count} vụ được báo cáo, tổng thiệt hại {format_vnd(facts.total_loss_vnd)}, "
            f"vụ lớn nhất {format_vnd(facts.largest_loss_vnd)}. Kiểu lừa phổ biến nhất: {top_type}.",
            f"Có {facts.cases_in_golden_window} vụ còn trong khung giờ vàng 30 phút. "
            "Các vụ dùng chung tài khoản nhận, số điện thoại hoặc đường link.",
        ],
        request_paragraphs=[
            "Các tài khoản dưới đây đã nhận tiền trong nhiều vụ lừa đảo được người dùng báo cáo. Đề nghị quý ngân "
            "hàng xem xét và cân nhắc tạm giữ số dư còn lại theo quy trình của ngân hàng.",
        ],
    )


def _requests(cluster: Cluster, draft: ClusterDraft, facts: ClusterFacts) -> list[CoordinationRequest]:
    shared = [link for link in cluster.links if link.kind is not ContactKind.ACCOUNT]
    has_accounts = any(link.kind is ContactKind.ACCOUNT for link in cluster.links)
    if not has_accounts:
        return []  # không có tài khoản nhận thì không có gì để ngân hàng tạm giữ
    banks: list[Bank | None] = list(facts.receiving_banks)
    if any(link.kind is ContactKind.ACCOUNT and link.bank is None for link in cluster.links):
        banks.append(None)
    requests = []
    for bank in banks:
        accounts = [link for link in cluster.links if link.kind is ContactKind.ACCOUNT and link.bank == bank]
        greeting = f"Kính gửi: Ngân hàng {bank.value}" if bank else "Kính gửi: Ngân hàng nhận tiền"
        requests.append(CoordinationRequest(
            to_bank=bank,
            paragraphs=[greeting, *draft.request_paragraphs,
                        "Đề nghị này do nhân viên chống gian lận đã xem xét trước khi gửi."],
            identifiers=[*accounts, *shared],
        ))
    return requests


def identifier_key(kind: str, value: str) -> tuple[str, str]:
    """Khóa so khớp của một định danh. Giá trị gốc vẫn được giữ để hiển thị.

    - Số điện thoại: chỉ chữ số, +84/84 thành 0. Số tài khoản: chỉ chữ số.
    - Link: bỏ http(s)://, www., dấu / cuối; tên miền chữ thường, đường dẫn giữ nguyên hoa thường.
    - Tài khoản mạng xã hội: bỏ @ đầu, chữ thường.
    Số ví điện tử trùng số điện thoại được coi là cùng định danh (khóa loại "phone").
    """
    v = value.strip()
    if kind in ("phone", "account"):
        digits = "".join(ch for ch in v if ch.isdigit())
        if v.startswith("+84") or (kind == "phone" and digits.startswith("84") and len(digits) == 11):
            digits = "0" + digits[2:]
        if kind == "account" and len(digits) == 10 and digits.startswith("0") and digits[1] in "35789":
            return ("phone", digits)  # ví điện tử dùng số điện thoại làm số tài khoản
        return (kind, digits)
    if kind == "link":
        v = re.sub(r"^https?://", "", v, flags=re.IGNORECASE)
        v = re.sub(r"^www\.", "", v, flags=re.IGNORECASE).rstrip("/")
        host, _, path = v.partition("/")
        return ("link", host.lower() + ("/" + path if path else ""))
    return (kind, v.lstrip("@").lower())


def case_from_state(state) -> dict:
    """Vụ thật (`CaseState`) thành dict cho `group_cases`. Chỉ lấy giao dịch đã xác nhận được tính tiền.

    Liên hệ của kẻ lừa (số điện thoại, link) lấy từ `Evidence.contacts`: bộ đọc tìm ra, chưa có bước xác nhận;
    nhân viên duyệt cụm trước khi công bố (US-14).
    """
    from ..tools import compute_damage, select_counted

    counted, _ = select_counted(state.transactions, confirmed_only=True)
    out = [tx for tx in counted if tx.direction.value == "out"]
    last = max((tx.occurred_at.value for tx in out if tx.occurred_at.value), default=None)
    damage = compute_damage(state.transactions, confirmed_only=True)
    return {
        "case_id": state.case_id,
        "reported_at": state.created_at.isoformat(),
        "last_transfer_at": last.isoformat() if last else None,
        "scam_type": state.narrative.scam_type.value if state.narrative else "unknown",
        "channel": state.narrative.channel.value if state.narrative else "unknown",
        "transfers": [{"amount_vnd": tx.amount_vnd.value, "account": tx.counterparty_account.value,
                       "bank": tx.counterparty_bank.value.value if tx.counterparty_bank.value else None}
                      for tx in out],
        "received_back_vnd": damage.total_in_vnd,
        "contacts": [{"kind": c.kind.value, "value": c.value.value} for e in state.evidence for c in e.contacts
                     if c.value.value and c.kind.value != "account"],
    }


def group_cases(cases: list[dict], *, min_size: int = 2) -> list[Cluster]:
    """Gom cụm tham chiếu (F-11): hai vụ cùng cụm khi chung một tài khoản nhận, số điện thoại, link hay tài khoản
    mạng xã hội, kể cả bắc cầu qua vụ khác. B có thể dùng hàm này hoặc tự làm trên đồ thị.

    Mỗi vụ là dict như `eval/cases/cases.jsonl`: case_id, reported_at, last_transfer_at, scam_type, channel,
    transfers [{amount_vnd, account, bank}], contacts [{kind, value}], received_back_vnd (tùy chọn).
    """
    parent = {c["case_id"]: c["case_id"] for c in cases}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owners: dict[tuple[str, str], list[str]] = defaultdict(list)
    shown: dict[tuple[str, str], str] = {}  # giá trị gốc để hiển thị và gửi ngân hàng
    banks: dict[str, set[str]] = defaultdict(set)
    account_keys: set[tuple[str, str]] = set()  # khóa từng là số tài khoản nhận (kể cả số ví trùng số điện thoại)
    for c in cases:
        raw = [("account", t["account"]) for t in c["transfers"] if t.get("account")]
        raw += [(k["kind"], k["value"]) for k in c["contacts"] if k.get("value")]
        keys = set()
        for kind, value in raw:
            key = identifier_key(kind, value)
            keys.add(key)
            shown.setdefault(key, value.strip())
            if kind == "account":
                account_keys.add(key)
        for t in c["transfers"]:
            if t.get("account") and t.get("bank"):
                banks[identifier_key("account", t["account"])[1]].add(t["bank"])
        for key in keys:
            owners[key].append(c["case_id"])
    for ids in owners.values():
        for other in ids[1:]:
            parent[find(other)] = find(ids[0])

    groups: dict[str, list[dict]] = defaultdict(list)
    for c in cases:
        groups[find(c["case_id"])].append(c)
    clusters = []
    for members in groups.values():
        if len(members) < min_size:
            continue
        member_ids = {c["case_id"] for c in members}
        links = []
        for (kind, key), ids in sorted(owners.items(), key=lambda kv: (-len(set(kv[1])), kv[0])):
            if not set(ids) & member_ids:
                continue
            is_account = (kind, key) in account_keys
            account_banks = sorted(banks.get(key, ())) if is_account else []
            shown_kind = ContactKind.ACCOUNT if is_account else ContactKind(kind)
            for bank in account_banks or [None]:  # cùng số ở hai ngân hàng: mỗi ngân hàng một dòng
                links.append(ClusterLink(kind=shown_kind, value=shown[(kind, key)], case_ids=sorted(set(ids)),
                                         bank=Bank(bank) if bank else None))
        cluster_cases = [
            ClusterCase(
                case_id=c["case_id"],
                reported_at=c["reported_at"],
                last_transfer_at=c.get("last_transfer_at") or None,
                net_loss_vnd=max(0, sum(t["amount_vnd"] for t in c["transfers"]) - c.get("received_back_vnd", 0)),
                transfer_count=len(c["transfers"]),
                scam_type=c.get("scam_type", "unknown"),
                channel=c.get("channel", "unknown"),
            )
            for c in sorted(members, key=lambda c: c["reported_at"])
        ]
        first = min(member_ids)
        clusters.append(Cluster(cluster_id=f"cl-{first}"[:40], cases=cluster_cases, links=links))
    return sorted(clusters, key=lambda cl: -sum(c.net_loss_vnd for c in cl.cases))


def summarize_cluster(
    client: LLMClient | None,
    cluster: Cluster,
    *,
    now: datetime,
    model: str | None = None,
    budget: Budget | None = None,
) -> tuple[ClusterSummary, list[str]]:
    """Tóm tắt cụm và đề nghị phối hợp. Không ném `LLMError`: model lỗi thì dùng mẫu."""
    from ..config import model_for

    facts = cluster_facts(cluster, now=now)
    draft, source, warnings = None, "template", []
    if client is not None:
        try:
            draft = structured_call(
                client,
                model=model or model_for("agent"),
                system=CLUSTER_SYSTEM,
                messages=[user("Cluster facts (JSON):\n" + _facts_for_model(facts))],
                schema=ClusterDraft,
                parse=_parse_draft,
                tool_name=CLUSTER_TOOL,
                tool_description="Submit the cluster summary and the coordination request text.",
                max_tokens=2000,
                case_id=cluster.cluster_id,
                purpose="cluster",
                budget=budget,
                temperature=0,
            ).value
        except LLMError as exc:
            warnings.append(f"cluster_model_error:{exc.code}")
    if draft is not None:
        texts = [sanitize_text(t) for t in (*draft.summary, *draft.request_paragraphs)]
        bad = [n for t in texts for n in unknown_numbers(t, _allowed(cluster, facts))]
        if bad or any(REDACTED in t for t in texts):
            warnings.append(f"cluster_rejected:{','.join(bad) or 'contact'}")
            draft = None
        else:
            draft = ClusterDraft(summary=texts[: len(draft.summary)], request_paragraphs=texts[len(draft.summary):])
            source = "model"
    draft = draft or _template(facts)
    summary = ClusterSummary(
        cluster_id=cluster.cluster_id,
        generated_at=to_vn(now),
        facts=facts,
        summary=draft.summary,
        requests=_requests(cluster, draft, facts),
        request_paragraphs=draft.request_paragraphs,
        source=source,
    )
    return summary, warnings


__all__ = ["CLUSTER_SYSTEM", "case_from_state", "cluster_facts", "group_cases", "summarize_cluster"]
