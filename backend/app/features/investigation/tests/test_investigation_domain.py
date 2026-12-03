import random
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest

from app.features.investigation.domain.brief import (
    BriefFacts,
    compute_facts,
    format_vnd,
    render_coordination_draft,
    render_summary,
)
from app.features.investigation.domain.component_version import (
    CaseNode as ComponentCaseDto,
)
from app.features.investigation.domain.component_version import (
    EdgeNode as ComponentEdgeDto,
)
from app.features.investigation.domain.component_version import (
    EntityNode as ComponentEntityDto,
)
from app.features.investigation.domain.component_version import (
    canonical_order,
    compute_version,
)
from app.features.investigation.domain.queue_order import (
    CASE_STATUSES,
    DEFAULT_STATUSES,
    InvalidQueueFilter,
    clamp_score,
    parse_min_score,
    parse_statuses,
    sort_key,
)

NOW = datetime(2026, 11, 29, 7, 0, tzinfo=UTC)


def sample_component():
    cases = [
        ComponentCaseDto(UUID(int=2), 2_000_000, None),
        ComponentCaseDto(UUID(int=1), 6_440_000, NOW),
    ]
    entities = [
        ComponentEntityDto(UUID(int=20), "phone", "09••••5678", 1, 0, ("contact", "sender")),
        ComponentEntityDto(UUID(int=10), "bank_account", "VCB •••• 1234", 2, 2, ("recipient",)),
    ]
    edges = [
        ComponentEdgeDto(UUID(int=2), UUID(int=10), "recipient"),
        ComponentEdgeDto(UUID(int=1), UUID(int=10), "recipient"),
        ComponentEdgeDto(UUID(int=2), UUID(int=20), "contact"),
    ]
    return cases, entities, edges


def test_component_version_ignores_input_order_and_role_order() -> None:
    cases, entities, edges = sample_component()
    expected = compute_version(cases, entities, edges)
    generator = random.Random(7)
    for _ in range(20):
        generator.shuffle(cases)
        generator.shuffle(entities)
        generator.shuffle(edges)
        shuffled_entities = [
            ComponentEntityDto(
                item.entity_id,
                item.entity_type,
                item.masked_value,
                item.supporting_case_count,
                item.recipient_case_count,
                tuple(reversed(item.roles)),
            )
            for item in entities
        ]
        assert compute_version(cases, shuffled_entities, edges) == expected
    assert expected.startswith("sha256:") and len(expected) == len("sha256:") + 64


def test_component_version_is_stable_across_timezone_representations() -> None:
    cases, entities, edges = sample_component()
    shifted = [
        ComponentCaseDto(item.case_id, item.loss_vnd, None if item.incident_at is None else item.incident_at.astimezone(timezone(timedelta(hours=7))))
        for item in cases
    ]
    assert compute_version(shifted, entities, edges) == compute_version(cases, entities, edges)


@pytest.mark.parametrize("mutation", ["loss", "edge", "entity", "role", "support", "incident"])
def test_component_version_changes_with_every_input(mutation: str) -> None:
    cases, entities, edges = sample_component()
    baseline = compute_version(cases, entities, edges)
    if mutation == "loss":
        cases[0] = ComponentCaseDto(cases[0].case_id, cases[0].loss_vnd + 1, cases[0].incident_at)
    elif mutation == "edge":
        edges.append(ComponentEdgeDto(UUID(int=1), UUID(int=20), "contact"))
    elif mutation == "entity":
        entities.pop()
    elif mutation == "role":
        edges[0] = ComponentEdgeDto(edges[0].case_id, edges[0].entity_id, "sender")
    elif mutation == "support":
        first = entities[0]
        entities[0] = ComponentEntityDto(
            first.entity_id, first.entity_type, first.masked_value, 5, first.recipient_case_count, first.roles
        )
    else:
        cases[0] = ComponentCaseDto(cases[0].case_id, cases[0].loss_vnd, NOW)
    assert compute_version(cases, entities, edges) != baseline


def test_component_version_matches_the_published_golden_value() -> None:
    cases, entities, edges = sample_component()
    assert compute_version(cases, entities, edges) == (
        "sha256:ffae518d59d8140a9644437b69862ca53490f230a819c2db708cad8249bc3688"
    )


def test_canonical_order_is_sorted_and_deduplicates_roles() -> None:
    cases, entities, edges = sample_component()
    ordered_cases, ordered_entities, ordered_edges = canonical_order(cases, entities, edges)
    assert [item.case_id for item in ordered_cases] == [UUID(int=1), UUID(int=2)]
    assert [item.entity_id for item in ordered_entities] == [UUID(int=10), UUID(int=20)]
    assert [(item.case_id, item.entity_id) for item in ordered_edges] == [
        (UUID(int=1), UUID(int=10)),
        (UUID(int=2), UUID(int=10)),
        (UUID(int=2), UUID(int=20)),
    ]


def test_brief_facts_are_integer_sums_from_component() -> None:
    cases, entities, _ = sample_component()
    facts = compute_facts((item.loss_vnd for item in cases), (item.supporting_case_count for item in entities))
    assert facts == BriefFacts(case_count=2, total_confirmed_loss_vnd=8_440_000, common_entity_count=1)
    assert compute_facts([], []) == BriefFacts(0, 0, 0)


def test_vnd_formatting_and_templates_only_use_fact_numbers() -> None:
    assert format_vnd(0) == "0" and format_vnd(999) == "999" and format_vnd(12_440_000) == "12.440.000"
    facts = BriefFacts(case_count=3, total_confirmed_loss_vnd=12_440_000, common_entity_count=1)
    summary = render_summary(facts)
    assert "3 vụ" in summary and "1 định danh" in summary and "12.440.000 đồng" in summary
    assert "chưa phải kết luận" in render_coordination_draft(facts)
    none_shared = render_summary(BriefFacts(1, 5, 0))
    assert "chưa có định danh" in none_shared


def test_clamp_score_bounds() -> None:
    assert [clamp_score(value) for value in (-5, 0, 50, 100, 101)] == [0, 0, 50, 100, 100]


def test_status_parsing_defaults_orders_and_rejects_unknown() -> None:
    assert parse_statuses(None) == DEFAULT_STATUSES == parse_statuses([])
    assert "closed" not in DEFAULT_STATUSES
    assert parse_statuses(["ready,confirmed", "ready"]) == ("confirmed", "ready")
    assert parse_statuses([" closed "]) == ("closed",)
    assert set(CASE_STATUSES) >= {"confirmed", "ready", "closed"}
    for bad in (["nope"], [""], ["ready,"], ["READY"], ["ready"] * 21):
        with pytest.raises(InvalidQueueFilter) as raised:
            parse_statuses(bad)
        assert raised.value.field == "status"


def test_min_score_parsing() -> None:
    assert parse_min_score(None) == 0 and parse_min_score(0) == 0 and parse_min_score(100) == 100
    for bad in (-1, 101, True):
        with pytest.raises(InvalidQueueFilter):
            parse_min_score(bad)


def test_sort_key_orders_score_then_incident_then_created_then_id() -> None:
    early = NOW - timedelta(hours=1)
    keys = {
        "high": sort_key(90, NOW, NOW, UUID(int=9)),
        "early_incident": sort_key(50, early, NOW, UUID(int=3)),
        "late_incident": sort_key(50, NOW, NOW, UUID(int=1)),
        "no_incident": sort_key(50, None, NOW, UUID(int=2)),
        "older_created": sort_key(50, NOW, NOW - timedelta(days=1), UUID(int=5)),
        "id_tiebreak": sort_key(50, NOW, NOW, UUID(int=0)),
        "zero": sort_key(0, early, early, UUID(int=4)),
    }
    ordered = [name for name, _ in sorted(keys.items(), key=lambda item: item[1])]
    assert ordered == [
        "high",
        "early_incident",
        "older_created",
        "id_tiebreak",
        "late_incident",
        "no_incident",
        "zero",
    ]


def test_sort_key_treats_equal_instants_in_other_timezones_as_equal() -> None:
    local = NOW.astimezone(timezone(timedelta(hours=7)))
    assert sort_key(10, local, local, UUID(int=1)) == sort_key(10, NOW, NOW, UUID(int=1))
