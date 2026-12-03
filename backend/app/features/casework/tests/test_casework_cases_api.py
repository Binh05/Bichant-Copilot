from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta

from fastapi.testclient import TestClient

from app.core.security import hash_case_token
from app.features.casework.tests.fakes import START, MemoryScope, build_world
from app.features.casework.tests.support import (
    API_PREFIX,
    CONSENT,
    assert_envelope,
    build_app,
    build_client,
    create_case,
    error_code,
    png_bytes,
)


def post_case(client, key: str | None = "create-key-0001", **overrides):
    body = {"reporter_role": "victim", "helper_info": None, "consent": CONSENT, **overrides}
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(f"{API_PREFIX}/cases", json=body, headers=headers)


def test_create_case_returns_envelope_token_once_and_hashed_storage() -> None:
    client, world = build_client()
    response = post_case(client)
    body = assert_envelope(response)
    assert response.status_code == 201
    case = body["data"]["case"]
    token = body["data"]["access_token"]
    assert token.startswith("gv_case_") and len(token) >= 40
    assert case["status"] == "created"
    assert case["allowed_actions"] == ["upload_evidence", "delete_case"]
    stored_case, stored_hash = next(iter(world.store.state.cases.values()))
    assert stored_hash == hash_case_token(token)
    assert token.encode() not in stored_hash
    assert stored_case.expires_at - stored_case.created_at == timedelta(hours=24)
    assert stored_case.created_at == START
    assert token not in str(world.store.state.idempotency)
    read = client.get(f"{API_PREFIX}/cases/{case['id']}", headers={"Authorization": f"Bearer {token}"})
    assert "access_token" not in str(assert_envelope(read)["data"])
    assert read.headers["Cache-Control"] == "no-store"


def test_create_requires_accepted_consent_and_valid_body() -> None:
    client, world = build_client()
    refused = post_case(client, consent={"accepted": False, "version": "v1"})
    assert refused.status_code == 422
    assert error_code(refused) == "CONSENT_REQUIRED"
    assert world.store.state.cases == {}
    for body in (
        {"reporter_role": "victim", "consent": {"version": "v1"}},
        {"reporter_role": "ghost", "consent": CONSENT},
        {"reporter_role": "helper", "consent": CONSENT},
        {"reporter_role": "victim", "helper_info": {"name": "x", "relationship": "y"}, "consent": CONSENT},
        {"reporter_role": "victim", "consent": CONSENT, "status": "ready"},
    ):
        response = client.post(f"{API_PREFIX}/cases", json=body, headers={"Idempotency-Key": "create-key-0002"})
        assert response.status_code == 422, body
        assert error_code(response) == "VALIDATION_ERROR"
    assert world.store.state.cases == {}


def test_create_helper_case_and_idempotency_key_rules() -> None:
    client, world = build_client()
    helper = post_case(
        client,
        reporter_role="helper",
        helper_info={"name": "Tran An", "relationship": "con trai"},
    )
    assert helper.status_code == 201
    stored_case, _ = next(iter(world.store.state.cases.values()))
    assert stored_case.helper_info == {"name": "Tran An", "relationship": "con trai"}
    missing = post_case(client, key=None)
    assert missing.status_code == 400
    assert error_code(missing) == "INVALID_REQUEST"
    malformed = post_case(client, key="short")
    assert malformed.status_code == 400


def test_create_replay_never_returns_the_token_again_and_creates_no_row() -> None:
    client, world = build_client()
    created = post_case(client)
    assert created.status_code == 201
    first = assert_envelope(created)["data"]
    replay = post_case(client)
    assert replay.status_code == 409
    assert error_code(replay) == "IDEMPOTENCY_KEY_REUSED"
    assert first["access_token"] not in replay.text
    assert len(world.store.state.cases) == 1
    stored = str(world.store.state.idempotency)
    assert "nonce" not in stored and first["access_token"] not in stored
    conflict = post_case(client, reporter_role="helper", helper_info={"name": "A", "relationship": "B"})
    assert conflict.status_code == 409
    assert error_code(conflict) == "IDEMPOTENCY_KEY_REUSED"
    other = assert_envelope(post_case(client, key="create-key-0002"))["data"]
    assert other["access_token"] != first["access_token"]
    assert len(world.store.state.cases) == 2


def test_create_replay_after_case_deletion_is_still_rejected() -> None:
    client, world = build_client()
    case = create_case(client, world)
    assert case.call("DELETE").status_code == 200
    replay = post_case(client)
    assert replay.status_code == 409
    assert error_code(replay) == "IDEMPOTENCY_KEY_REUSED"
    assert world.store.state.cases == {}


def test_get_case_requires_matching_token_and_hides_internals() -> None:
    client, world = build_client()
    first = create_case(client, world, "create-key-0001")
    second = create_case(client, world, "create-key-0002")
    ok = first.call("GET")
    data = assert_envelope(ok)["data"]
    assert ok.status_code == 200
    assert data["progress"] == {
        "image_count": 0,
        "text_evidence_count": 0,
        "pending_field_count": 0,
        "pending_question_count": 0,
        "document_count": 0,
    }
    assert data["urgent_score"] == 0
    assert "access_token_hash" not in str(data) and "storage_key" not in str(data)
    unauthenticated = client.get(first.path())
    assert unauthenticated.status_code == 401
    assert error_code(unauthenticated) == "AUTHENTICATION_REQUIRED"
    for token in (second.token, "gv_case_" + "x" * 43, "not-a-case-token"):
        response = client.get(first.path(), headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 404
        assert error_code(response) == "CASE_NOT_FOUND"
    missing = client.get(f"{API_PREFIX}/cases/00000000-0000-4000-8000-000000000000", headers=first.headers)
    assert missing.status_code == 404
    assert error_code(missing) == "CASE_NOT_FOUND"
    invalid = client.get(f"{API_PREFIX}/cases/not-a-uuid", headers=first.headers)
    assert invalid.status_code == 422
    assert error_code(invalid) == "VALIDATION_ERROR"


def test_expired_case_is_indistinguishable_from_missing() -> None:
    client, world = build_client()
    case = create_case(client, world)
    world.clock.advance(timedelta(hours=24, seconds=1))
    for method, suffix in (("GET", ""), ("DELETE", ""), ("GET", "/evidence"), ("GET", "/timeline")):
        response = case.call(method, suffix)
        assert response.status_code == 404
        assert error_code(response) == "CASE_NOT_FOUND"


def test_child_resources_are_scoped_to_the_owning_case() -> None:
    client, world = build_client()
    first = create_case(client, world, "create-key-0001")
    second = create_case(client, world, "create-key-0002")
    assert first.upload(png_bytes(b"one")).status_code == 201
    evidence_id = assert_envelope(first.call("GET", "/evidence"))["data"]["items"][0]["id"]
    for method, suffix in (
        ("GET", f"/evidence/{evidence_id}/content"),
        ("DELETE", f"/evidence/{evidence_id}"),
        ("POST", f"/evidence/{evidence_id}/retry"),
    ):
        response = second.call(method, suffix)
        assert response.status_code == 404, suffix
        assert error_code(response) == "RESOURCE_NOT_FOUND"
    cross_token = client.get(first.path("/evidence"), headers=second.headers)
    assert cross_token.status_code == 404
    assert error_code(cross_token) == "CASE_NOT_FOUND"
    assert len(world.store.state.evidence) == 1


def test_method_not_allowed_uses_the_shared_envelope() -> None:
    client, world = build_client()
    case = create_case(client, world)
    response = case.call("PUT", "")
    assert response.status_code == 405
    assert error_code(response) == "METHOD_NOT_ALLOWED"


def test_unhandled_failures_use_the_global_pipeline_without_leaking() -> None:
    world = build_world()

    class Exploding:
        async def load(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("secret connection string host=db.internal")

    base_scope = MemoryScope(world.store)

    @asynccontextmanager
    async def broken():
        async with base_scope() as repos:
            yield replace(repos, cases=Exploding())

    runtime = replace(world.runtime, transaction=lambda: broken())
    client = TestClient(build_app(runtime), raise_server_exceptions=False)
    response = client.get(
        f"{API_PREFIX}/cases/00000000-0000-4000-8000-000000000000",
        headers={"Authorization": "Bearer gv_case_" + "a" * 43},
    )
    body = assert_envelope(response)
    assert response.status_code == 500
    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "secret" not in response.text and "db.internal" not in response.text

