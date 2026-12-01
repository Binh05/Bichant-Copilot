"""Ảnh trùng và giao dịch trùng.

Một lần chuyển tiền thường xuất hiện trên nhiều ảnh (biên lai, tin báo số dư, sao kê).
Nếu không xử lý, tiền bị tính nhiều lần. Có hai trường hợp:

- Cùng mã giao dịch: luôn gộp thành một bản ghi, vì mã do ngân hàng cấp là duy nhất.
  Trường nào khác nhau được ghi vào `conflicting_fields` để hỏi lại.
- Không có mã để phân biệt: không tự gộp. Các bản ghi giống nhau được gom thành cụm
  nghi trùng. Cho đến khi người dùng trả lời, chỉ bản ghi chính của cụm được tính tiền.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import timedelta

from ..schemas import EXTRACTED_TX_FIELDS, Confidence, Evidence, Extracted, Gap, GapKind, Transaction

# Cùng mã giao dịch: giờ lệch trong mức này coi là khớp (biên lai và sao kê hay lệch vài giây).
TIME_TOLERANCE = timedelta(minutes=2)
# Không có mã: hai bản ghi cùng chiều, cùng số tiền, cách nhau trong mức này thì nghi trùng.
NEAR_DUPLICATE_WINDOW = timedelta(minutes=10)

# Các trường phải khớp giữa những bản ghi cùng mã; khác nhau thì hỏi lại.
CONFLICT_FIELDS: tuple[str, ...] = (
    "direction",
    "amount_vnd",
    "counterparty_account",
    "occurred_at",
    "own_bank",
    "counterparty_bank",
)

_CONFIDENCE_RANK = {Confidence.LOW: 0, Confidence.MEDIUM: 1, Confidence.HIGH: 2}


def ref_key(tx: Transaction) -> str | None:
    ref = tx.transaction_ref.value
    return ref.upper() if ref else None


def values_disagree(field_name: str, values: Sequence) -> bool:
    """So sánh các giá trị đã có của cùng một trường. Thời gian được lệch tối đa 2 phút."""
    present = [v for v in values if v is not None]
    if len(present) < 2:
        return False
    if field_name == "occurred_at":
        return max(present) - min(present) > TIME_TOLERANCE
    return len(set(present)) > 1


def find_duplicate_images(evidence: Iterable[Evidence]) -> list[Gap]:
    by_hash: dict[str, list[str]] = defaultdict(list)
    for item in evidence:
        by_hash[item.sha256].append(item.id)
    return [
        Gap(
            kind=GapKind.DUPLICATE_IMAGE,
            code=f"duplicate_image:{ids[0]}",
            severity=1,
            evidence_ids=ids,
            askable=False,
        )
        for ids in by_hash.values()
        if len(ids) > 1
    ]


# ---------------------------------------------------------------------------
# Cùng mã giao dịch
# ---------------------------------------------------------------------------


def _best(fields: list[Extracted]) -> Extracted:
    """Ưu tiên trường đã xác nhận, rồi trường có giá trị, rồi mức chắc chắn cao, rồi bản ghi đầu."""
    ranked = sorted(
        enumerate(fields),
        key=lambda item: (
            item[1].confirmed,
            item[1].value is not None,
            _CONFIDENCE_RANK[item[1].confidence],
            -item[0],
        ),
        reverse=True,
    )
    return ranked[0][1]


def _unique(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _merge_group(group: list[Transaction]) -> Transaction:
    updates: dict = {
        name: _best([getattr(tx, name) for tx in group]).model_copy() for name in EXTRACTED_TX_FIELDS
    }
    conflicts = [
        name for name in CONFLICT_FIELDS if values_disagree(name, [getattr(tx, name).value for tx in group])
    ]
    updates["conflicting_fields"] = _unique([*conflicts, *(f for tx in group for f in tx.conflicting_fields)])
    updates["source_image_ids"] = _unique(s for tx in group for s in tx.source_image_ids)
    merged_ids = {tx.id for tx in group}
    updates["not_duplicate_of"] = _unique(
        i for tx in group for i in tx.not_duplicate_of if i not in merged_ids
    )
    return group[0].model_copy(update=updates)


def merge_transactions(transactions: Iterable[Transaction]) -> list[Transaction]:
    """Gộp mọi bản ghi cùng mã giao dịch thành một. Thứ tự theo lần xuất hiện đầu tiên."""
    groups: dict[str, list[Transaction]] = {}
    ordered: list[list[Transaction]] = []
    for tx in transactions:
        key = ref_key(tx)
        if key is None:
            ordered.append([tx])
        elif key in groups:
            groups[key].append(tx)
        else:
            groups[key] = [tx]
            ordered.append(groups[key])
    return [group[0] if len(group) == 1 else _merge_group(group) for group in ordered]


# ---------------------------------------------------------------------------
# Không có mã: cụm nghi trùng
# ---------------------------------------------------------------------------


def is_active(tx: Transaction) -> bool:
    """Giao dịch còn nằm trong vụ: chưa bị đánh dấu trùng, chưa bị nói là không liên quan."""
    return tx.duplicate_of is None and tx.related.value is not False


def _maybe_same(a: Transaction, b: Transaction) -> bool:
    if a.id in b.not_duplicate_of or b.id in a.not_duplicate_of:
        return False
    ra, rb = ref_key(a), ref_key(b)
    if ra is not None and rb is not None:
        return ra == rb  # khác mã là hai giao dịch; cùng mã mà chưa gộp thì coi là trùng
    if a.direction.value is None or a.direction.value != b.direction.value:
        return False
    if a.amount_vnd.value is None or a.amount_vnd.value != b.amount_vnd.value:
        return False
    acc_a, acc_b = a.counterparty_account.value, b.counterparty_account.value
    if acc_a is not None and acc_b is not None and acc_a != acc_b:
        return False
    ta, tb = a.occurred_at.value, b.occurred_at.value
    if ta is not None and tb is not None and abs(ta - tb) > NEAR_DUPLICATE_WINDOW:
        return False
    return True


def possible_duplicate_clusters(transactions: Iterable[Transaction]) -> list[list[Transaction]]:
    """Gom các bản ghi có thể là cùng một giao dịch. Mỗi cụm có ít nhất 2 bản ghi."""
    txs = [tx for tx in transactions if is_active(tx)]
    parent = list(range(len(txs)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(txs)):
        for j in range(i + 1, len(txs)):
            if _maybe_same(txs[i], txs[j]):
                parent[find(j)] = find(i)

    clusters: dict[int, list[Transaction]] = defaultdict(list)
    for i, tx in enumerate(txs):
        clusters[find(i)].append(tx)
    return [members for _, members in sorted(clusters.items()) if len(members) > 1]


def cluster_primary(cluster: Sequence[Transaction]) -> Transaction:
    """Bản ghi được tính tiền trong lúc chờ trả lời: có mã, đã xác nhận, có giờ, xuất hiện trước."""
    return max(
        enumerate(cluster),
        key=lambda item: (
            ref_key(item[1]) is not None,
            item[1].amount_vnd.confirmed,
            item[1].occurred_at.value is not None,
            -item[0],
        ),
    )[1]


def unresolved_duplicate_ids(transactions: Iterable[Transaction]) -> set[str]:
    """Id các bản ghi phụ trong cụm nghi trùng: tạm không tính tiền."""
    ids: set[str] = set()
    for cluster in possible_duplicate_clusters(transactions):
        primary = cluster_primary(cluster)
        ids.update(tx.id for tx in cluster if tx.id != primary.id)
    return ids


# ---------------------------------------------------------------------------
# Ghi câu trả lời của người dùng (backend gọi)
# ---------------------------------------------------------------------------


def mark_duplicates(
    transactions: Iterable[Transaction], *, keep_id: str, duplicate_ids: Iterable[str]
) -> list[Transaction]:
    """Người dùng xác nhận các bản ghi `duplicate_ids` là cùng giao dịch với `keep_id`."""
    dupes = set(duplicate_ids) - {keep_id}
    return [tx.model_copy(update={"duplicate_of": keep_id}) if tx.id in dupes else tx for tx in transactions]


def mark_distinct(transactions: Iterable[Transaction], ids: Iterable[str]) -> list[Transaction]:
    """Người dùng xác nhận các bản ghi `ids` là những giao dịch khác nhau."""
    group = set(ids)
    result = []
    for tx in transactions:
        if tx.id in group:
            others = _unique([*tx.not_duplicate_of, *sorted(group - {tx.id})])
            tx = tx.model_copy(update={"not_duplicate_of": others})
        result.append(tx)
    return result
