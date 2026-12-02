"""Sinh 200 vụ giả lập cho Bàn điều tra (F-10, F-11, F-12) kèm đáp án gom cụm.

    .venv\\Scripts\\python eval\\make_cases.py

Ra `eval/cases/cases.jsonl` (mỗi dòng một vụ: dữ kiện đã xác nhận và định danh của kẻ lừa) và
`eval/cases/clusters.json` (đáp án: các cụm cài sẵn, mỗi cụm là tập case_id). Dữ liệu cố định theo seed.

Cụm cài sẵn:
- lan: vụ chị Lan và 2 vụ khác dùng chung tài khoản 0555666777 (MB) hoặc số 0901234567 (kịch bản giám khảo).
- task_ring: 12 vụ "làm nhiệm vụ" xoay vòng 3 tài khoản và một nhóm Telegram.
- recovery: 6 vụ "dịch vụ thu hồi tiền" chung một số điện thoại, mỗi vụ một tài khoản.
- phishing: 4 vụ chung một link giả ví.
- chain: 5 vụ nối bắc cầu (A-B chung tài khoản, B-C chung số điện thoại, ...): chỉ gom đúng khi đi qua nhiều bước.
Còn lại là vụ lẻ, định danh riêng. Mọi số, link là giả.
"""

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).parent / "cases"
TZ = timezone(timedelta(hours=7))
DAY = datetime(2026, 11, 29, tzinfo=TZ)
CLOCK = DAY.replace(hour=15)  # cùng đồng hồ với eval/demo.py: 15:00, 12 phút sau lần chuyển cuối của chị Lan
BANKS = ["VCB", "TCB", "MBB", "ACB", "BIDV", "VPB", "TPB", "STB", "MOMO", "CAKE"]
TYPES = ["task", "investment", "impersonation_authority", "impersonation_bank", "loan", "shopping", "romance", "prize"]
CHANNELS = ["zalo", "telegram", "facebook", "phone_call", "sms", "website_app"]

rng = random.Random(20261129)
_used: set[str] = set()


def unique(make) -> str:
    while True:
        value = make()
        if value not in _used:
            _used.add(value)
            return value


def account() -> str:
    return unique(lambda: "0" + "".join(rng.choice("0123456789") for _ in range(9)))


def phone() -> str:
    return unique(lambda: rng.choice(["090", "093", "097", "086", "035"]) + "".join(rng.choice("0123456789") for _ in range(7)))


def link() -> str:
    return unique(lambda: f"{rng.choice(['vi', 'hoan-tien', 'nhiemvu', 'qua-tang'])}-{rng.randint(100, 999)}.example")


def handle() -> str:
    return unique(lambda: f"@{rng.choice(['cskh', 'hotro', 'admin', 'nhiemvu'])}_{rng.randint(1000, 9999)}")


def case(case_id, *, minutes_ago, transfers, contacts, scam_type=None, channel=None, times=None):
    """`transfers`: [(số tiền, tài khoản, ngân hàng)]. `contacts`: [(loại, giá trị)]. `minutes_ago` tính từ CLOCK."""
    now = CLOCK
    last = now - timedelta(minutes=minutes_ago)
    times = times or [last - timedelta(minutes=7 * (len(transfers) - 1 - i)) for i in range(len(transfers))]
    last = max(times)
    return {
        "case_id": case_id,
        "reported_at": min(last + timedelta(minutes=rng.randint(3, 40)), now).isoformat(),
        "last_transfer_at": last.isoformat(),
        "scam_type": scam_type or rng.choice(TYPES),
        "channel": channel or rng.choice(CHANNELS),
        "transfers": [{"amount_vnd": a, "account": acc, "bank": bank, "occurred_at": t.isoformat()}
                      for (a, acc, bank), t in zip(transfers, times)],
        "contacts": [{"kind": k, "value": v} for k, v in contacts],
    }


def amount() -> int:
    return rng.choice([200_000, 500_000, 800_000, 1_000_000, 1_500_000, 2_000_000, 3_500_000, 5_000_000, 9_000_000])


def main() -> None:
    _used.update({"0987654321", "0555666777", "0901234567", "t.me/nhiemvu_online_vip", "0911222333"})
    cases: list[dict] = []
    clusters: dict[str, list[str]] = {}

    # Cụm của chị Lan (kịch bản giám khảo bước 4).
    lan = case("case-lan", minutes_ago=12, scam_type="task", channel="telegram",
               transfers=[(200_000, "0987654321", "TCB"), (1_500_000, "0987654321", "TCB"),
                          (5_000_000, "0555666777", "MBB")],
               times=[DAY.replace(hour=14, minute=5), DAY.replace(hour=14, minute=20), DAY.replace(hour=14, minute=48)],
               contacts=[("phone", "0901234567"), ("link", "t.me/nhiemvu_online_vip")])
    lan["received_back_vnd"] = 260_000
    lan_2 = case("case-lan-2", minutes_ago=95, scam_type="task", channel="telegram",
                 transfers=[(3_000_000, "0555666777", "MBB"), (4_500_000, account(), "VPB")],
                 contacts=[("handle", handle())])
    lan_3 = case("case-lan-3", minutes_ago=20, scam_type="task", channel="zalo",
                 transfers=[(2_000_000, account(), "ACB")], contacts=[("phone", "0901234567")])
    cases += [lan, lan_2, lan_3]
    clusters["lan"] = ["case-lan", "case-lan-2", "case-lan-3"]

    ring_accounts = [(account(), b) for b in ("TCB", "MBB", "VPB")]
    group = "t.me/" + handle()[1:]
    ids = []
    for i in range(12):
        acc, bank = ring_accounts[i % 3]
        extra = [(amount(), acc, bank)] + ([(amount(), *ring_accounts[(i + 1) % 3])] if i % 4 == 0 else [])
        c = case(f"case-ring-{i + 1:02d}", minutes_ago=rng.randint(5, 2000), scam_type="task", channel="telegram",
                 transfers=extra, contacts=[("link", group)] if i % 2 == 0 else [])
        cases.append(c)
        ids.append(c["case_id"])
    clusters["task_ring"] = ids

    recovery_phone, ids = phone(), []
    for i in range(6):
        c = case(f"case-rec-{i + 1:02d}", minutes_ago=rng.randint(30, 3000), scam_type="other", channel="phone_call",
                 transfers=[(rng.choice([1_000_000, 2_000_000, 5_000_000]), account(), rng.choice(BANKS))],
                 contacts=[("phone", recovery_phone)])
        cases.append(c)
        ids.append(c["case_id"])
    clusters["recovery"] = ids

    fake_link, ids = "momo-xacthuc-" + str(rng.randint(10, 99)) + ".example", []
    for i in range(4):
        c = case(f"case-phish-{i + 1:02d}", minutes_ago=rng.randint(10, 600), scam_type="impersonation_bank",
                 channel="sms", transfers=[(amount(), account(), rng.choice(BANKS))], contacts=[("link", fake_link)])
        cases.append(c)
        ids.append(c["case_id"])
    clusters["phishing"] = ids

    shared_acc, shared_phone, shared_handle, shared_link, ids = account(), phone(), handle(), link(), []
    chain = [  # mỗi vụ chỉ chung một định danh với vụ kế tiếp
        ([(amount(), shared_acc, "STB")], []),
        ([(amount(), shared_acc, "STB")], [("phone", shared_phone)]),
        ([(amount(), account(), "TPB")], [("phone", shared_phone), ("handle", shared_handle)]),
        ([(amount(), account(), "CAKE")], [("handle", shared_handle), ("link", shared_link)]),
        ([(amount(), account(), "BIDV")], [("link", shared_link)]),
    ]
    for i, (transfers, contacts) in enumerate(chain):
        c = case(f"case-chain-{i + 1:02d}", minutes_ago=rng.randint(40, 4000), scam_type="investment",
                 channel="facebook", transfers=transfers, contacts=contacts)
        cases.append(c)
        ids.append(c["case_id"])
    clusters["chain"] = ids

    n = 1
    while len(cases) < 200:
        transfers = [(amount(), account(), rng.choice(BANKS)) for _ in range(rng.choice([1, 1, 2, 3]))]
        contacts = [(k, maker()) for k, maker in (("phone", phone), ("link", link), ("handle", handle))
                    if rng.random() < 0.4]
        cases.append(case(f"case-solo-{n:03d}", minutes_ago=rng.randint(5, 6000), transfers=transfers,
                          contacts=contacts))
        n += 1

    rng.shuffle(cases)
    OUT.mkdir(exist_ok=True)
    (OUT / "cases.jsonl").write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8")
    (OUT / "clusters.json").write_text(json.dumps({"now": CLOCK.isoformat(), "clusters": clusters},
                                                  ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(cases)} vụ, {len(clusters)} cụm cài sẵn -> {OUT}")


if __name__ == "__main__":
    main()
