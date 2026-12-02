import asyncio
import dataclasses
from contextlib import asynccontextmanager
from dataclasses import replace
from uuid import UUID

import pytest

from app.features.casework.application import confirmed_reads, facade
from app.features.casework.contracts import ConfirmedCaseDto
from app.features.casework.domain.states import FieldStatus
from app.features.casework.tests.fakes import World
from app.features.casework.tests.support import ready_case
from app.features.casework.tests.test_casework_graph_facade import (
    FORBIDDEN_FIELD_NAMES,
    ready_cases,
)

SUMMARY = "Bi yeu cau nop phi rut tien"


def read(world: World, case_id: str) -> ConfirmedCaseDto:
    dto = asyncio.run(confirmed_reads.read_confirmed_case(world.runtime, UUID(case_id)))
    assert dto is not None
    return dto


def summary_field_id(world: World, case_id: str) -> UUID:
    return next(
        item.id
        for item in world.store.state.fields.values()
        if item.field_key == "incident.summary" and str(item.case_id) == case_id
    )


def set_field(world: World, field_id: UUID, **changes: object) -> None:
    world.store.state.fields[field_id] = replace(world.store.state.fields[field_id], **changes)


def test_confirmed_summary_is_included_in_the_case_and_the_page() -> None:
    case = ready_case()
    dto = read(case.world, case.case_id)
    assert dto.incident_summary == SUMMARY
    page = asyncio.run(confirmed_reads.list_confirmed_cases(case.world.runtime, 10, None))
    assert [item.incident_summary for item in page.items] == [SUMMARY]


def test_unconfirmed_summary_and_raw_value_are_excluded() -> None:
    world, _, (first, _) = ready_cases()
    dto = read(world, first.case_id)
    stored = world.store.state.fields[summary_field_id(world, first.case_id)]
    assert stored.status is FieldStatus.EXTRACTED and stored.raw_value is not None
    assert dto.incident_summary is None
    assert SUMMARY not in repr(dto)


def test_case_column_is_never_the_source_of_the_summary() -> None:
    world, _, (first, _) = ready_cases()
    case, token_hash = world.store.state.cases[UUID(first.case_id)]
    world.store.state.cases[case.id] = (replace(case, incident_summary="column only"), token_hash)
    dto = read(world, first.case_id)
    assert dto.incident_summary is None
    assert "column only" not in repr(dto)


def test_rejected_field_and_non_text_values_are_excluded() -> None:
    case = ready_case()
    field_id = summary_field_id(case.world, case.case_id)
    set_field(case.world, field_id, status=FieldStatus.REJECTED)
    assert read(case.world, case.case_id).incident_summary is None
    set_field(case.world, field_id, status=FieldStatus.CONFIRMED, confirmed_value=12345)
    assert read(case.world, case.case_id).incident_summary is None
    set_field(case.world, field_id, confirmed_value=None)
    assert read(case.world, case.case_id).incident_summary is None
    set_field(case.world, field_id, confirmed_value="  \u202e\x00  ")
    assert read(case.world, case.case_id).incident_summary is None


def test_summary_is_sanitized_and_length_limited() -> None:
    case = ready_case()
    field_id = summary_field_id(case.world, case.case_id)
    set_field(case.world, field_id, confirmed_value="x" * 5000)
    clipped = read(case.world, case.case_id).incident_summary
    assert clipped == "x" * confirmed_reads.SUMMARY_MAX_CHARS
    set_field(case.world, field_id, confirmed_value="  Dong 1\x00\u202e\nDong 2  ")
    assert read(case.world, case.case_id).incident_summary == "Dong 1\nDong 2"
    set_field(case.world, field_id, confirmed_value="y" * 499 + " " + "z" * 10)
    assert read(case.world, case.case_id).incident_summary == "y" * 499


def test_summary_follows_later_confirmed_edits_and_does_not_need_the_case_column() -> None:
    case = ready_case()
    field_id = summary_field_id(case.world, case.case_id)
    set_field(case.world, field_id, confirmed_value="Noi dung da sua")
    stored_case, _ = case.world.store.state.cases[UUID(case.case_id)]
    assert stored_case.incident_summary == SUMMARY
    assert read(case.world, case.case_id).incident_summary == "Noi dung da sua"


def test_facade_returns_the_summary_through_the_standalone_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    case = ready_case()

    @asynccontextmanager
    async def standalone():
        yield case.world.runtime

    monkeypatch.setattr(facade, "standalone_runtime", standalone)
    dto = asyncio.run(facade.get_confirmed_case(UUID(case.case_id)))
    assert dto is not None and dto.incident_summary == SUMMARY
    assert asyncio.run(facade.list_confirmed_cases(limit=5)).items == (dto,)


def test_case_dto_stays_frozen_and_has_no_sensitive_field_names() -> None:
    case = ready_case()
    dto = read(case.world, case.case_id)
    names = {field.name for field in dataclasses.fields(dto)}
    assert "incident_summary" in names
    assert not names & FORBIDDEN_FIELD_NAMES
    assert not names & {"victim_profile", "helper_info", "raw_ocr", "evidence"}
    assert dto.__dataclass_params__.frozen
    with pytest.raises(dataclasses.FrozenInstanceError):
        dto.incident_summary = "changed"
    rendered = repr(dto)
    assert "Nguyen" not in rendered and "0912" not in rendered and "970412345678" not in rendered
    assert "gv_case_" not in rendered
