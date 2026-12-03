import hashlib

from app.features.casework.domain.states import CaseStatus
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    jpeg_bytes,
    png_bytes,
)


def new_case() -> CaseClient:
    client, world = build_client()
    return create_case(client, world)


def test_upload_accepts_png_and_jpeg_and_lists_metadata_without_keys() -> None:
    case = new_case()
    response = case.upload(png_bytes(b"a"), jpeg_bytes(b"b"), names=("one.png", "../../two.jpg"))
    data = assert_envelope(response)["data"]
    assert response.status_code == 201
    assert [item["mime_type"] for item in data["created"]] == ["image/png", "image/jpeg"]
    assert [item["original_filename"] for item in data["created"]] == ["one.png", "two.jpg"]
    assert all(item["processing_status"] == "pending" for item in data["created"])
    assert data["duplicates"] == []
    assert data["remaining_image_slots"] == 8
    listing = assert_envelope(case.call("GET", "/evidence"))["data"]["items"]
    assert len(listing) == 2
    assert "storage_key" not in str(listing) and "content_text" in listing[0]
    assert listing[0]["content_text"] is None
    keys = list(case.world.storage.objects)
    assert len(keys) == 2 and all(key.startswith("evidence/") for key in keys)
    assert case.world.storage.objects[keys[0]] == png_bytes(b"a")


def test_upload_stores_objects_under_random_keys_and_records_hash() -> None:
    case = new_case()
    data = png_bytes(b"hash-me")
    case.upload(data)
    evidence = next(iter(case.world.store.state.evidence.values()))
    assert evidence.sha256 == hashlib.sha256(data).digest()
    assert evidence.storage_key is not None and "shot" not in evidence.storage_key
    assert evidence.size_bytes == len(data)


def test_upload_is_all_or_nothing_for_invalid_files() -> None:
    case = new_case()
    cases = {
        "UNSUPPORTED_MEDIA_TYPE": (415, [png_bytes(b"ok"), b"GIF89a" + b"\x00" * 64]),
        "FILE_TOO_LARGE": (413, [png_bytes(b"ok2"), png_bytes(b"x" * (5 * 1024 * 1024 + 1))]),
    }
    for code, (status, files) in cases.items():
        response = case.upload(*files)
        assert response.status_code == status
        assert error_code(response) == code
    assert case.world.store.state.evidence == {}
    assert case.world.storage.objects == {}


def test_upload_rejects_spoofed_content_type_and_pixel_bombs() -> None:
    case = new_case()
    spoof = case.call("POST", "/evidence/images", files=[("files", ("a.png", b"MZ\x90\x00" + b"\x00" * 32, "image/png"))])
    assert spoof.status_code == 415
    bomb = case.upload(png_bytes(b"", 20_000, 20_000))
    assert bomb.status_code == 413
    assert case.world.store.state.evidence == {}


def test_upload_requires_multipart_with_files() -> None:
    case = new_case()
    wrong_type = case.call("POST", "/evidence/images", json={"files": []})
    assert wrong_type.status_code == 415
    empty = case.call("POST", "/evidence/images", data={"other": "x"}, files=[])
    assert empty.status_code in {400, 415}
    assert error_code(empty) in {"INVALID_REQUEST", "UNSUPPORTED_MEDIA_TYPE"}


def test_upload_enforces_ten_image_limit_without_partial_writes() -> None:
    case = new_case()
    assert case.upload(*[png_bytes(bytes([index])) for index in range(8)]).status_code == 201
    over = case.upload(png_bytes(b"x1"), png_bytes(b"x2"), png_bytes(b"x3"))
    assert over.status_code == 409
    assert error_code(over) == "IMAGE_LIMIT_REACHED"
    assert len(case.world.store.state.evidence) == 8
    assert len(case.world.storage.objects) == 8
    fits = case.upload(png_bytes(b"x1"), png_bytes(b"x2"))
    assert assert_envelope(fits)["data"]["remaining_image_slots"] == 0
    full = case.upload(png_bytes(b"x9"))
    assert full.status_code == 409


def test_duplicate_images_return_existing_resource() -> None:
    case = new_case()
    first = assert_envelope(case.upload(png_bytes(b"same")))["data"]["created"][0]
    again = assert_envelope(case.upload(png_bytes(b"same"), png_bytes(b"new")))["data"]
    assert [item["id"] for item in again["duplicates"]] == [first["id"]]
    assert len(again["created"]) == 1
    assert len(case.world.store.state.evidence) == 2
    twice = assert_envelope(case.upload(png_bytes(b"twin"), png_bytes(b"twin")))["data"]
    assert len(twice["created"]) == 1
    assert len(case.world.storage.objects) == 3


def test_database_failure_after_upload_removes_staged_objects() -> None:
    case = new_case()
    case.world.store.fail_on = "evidence.add"
    response = case.upload(png_bytes(b"a"), png_bytes(b"b"))
    assert response.status_code == 503
    assert error_code(response) == "DATABASE_UNAVAILABLE"
    assert case.world.storage.objects == {}
    assert case.world.store.state.evidence == {}


def test_storage_failure_midway_removes_earlier_objects() -> None:
    case = new_case()
    case.world.storage.fail_put_after = 1
    response = case.upload(png_bytes(b"a"), png_bytes(b"b"))
    assert response.status_code == 503
    assert error_code(response) == "STORAGE_UNAVAILABLE"
    assert case.world.storage.objects == {}
    assert case.world.store.state.evidence == {}


def test_text_evidence_validation_and_duplicates() -> None:
    case = new_case()
    created = case.call("POST", "/evidence/text", json={"content": "  Nop 12 trieu de rut tien  "})
    data = assert_envelope(created)["data"]
    assert created.status_code == 201
    assert data["evidence_type"] == "text" and data["processing_status"] == "pending"
    assert data["content_text"] is None
    duplicate = assert_envelope(case.call("POST", "/evidence/text", json={"content": "Nop 12 trieu de rut tien"}))["data"]
    assert duplicate["id"] == data["id"]
    for payload in ({"content": "   "}, {"content": ""}, {}, {"content": "x", "extra": 1}):
        response = case.call("POST", "/evidence/text", json=payload)
        assert response.status_code == 422, payload
        assert error_code(response) == "VALIDATION_ERROR"
    too_big = case.call("POST", "/evidence/text", json={"content": "đ" * 60_000})
    assert too_big.status_code == 413
    assert error_code(too_big) == "REQUEST_TOO_LARGE"
    listing = assert_envelope(case.call("GET", "/evidence?include=text_content"))["data"]["items"]
    assert listing[0]["content_text"] == "Nop 12 trieu de rut tien"
    content = assert_envelope(case.call("GET", f"/evidence/{data['id']}/content"))["data"]
    assert content["kind"] == "text" and content["text"] == "Nop 12 trieu de rut tien"
    assert case.call("GET", "/evidence?include=everything").status_code == 422


def test_image_content_is_a_short_lived_signed_url() -> None:
    case = new_case()
    evidence_id = assert_envelope(case.upload(png_bytes(b"view")))["data"]["created"][0]["id"]
    response = case.call("GET", f"/evidence/{evidence_id}/content")
    data = assert_envelope(response)["data"]
    assert data["kind"] == "signed_url" and data["expires_in_seconds"] <= 300
    assert data["text"] is None and data["url"].startswith("https://")
    assert "evidence/" not in response.text
    assert response.headers["Cache-Control"] == "no-store"


def test_delete_evidence_removes_object_and_reopens_ready_case() -> None:
    case = new_case()
    evidence_id = assert_envelope(case.upload(png_bytes(b"gone")))["data"]["created"][0]["id"]
    response = case.call("DELETE", f"/evidence/{evidence_id}")
    assert response.status_code == 200
    assert assert_envelope(response)["data"] == {"deleted": True}
    assert case.world.storage.objects == {} and case.world.store.state.evidence == {}
    missing = case.call("DELETE", f"/evidence/{evidence_id}")
    assert missing.status_code == 404
    assert error_code(missing) == "RESOURCE_NOT_FOUND"


def test_delete_evidence_keeps_database_when_storage_fails() -> None:
    case = new_case()
    evidence_id = assert_envelope(case.upload(png_bytes(b"stay")))["data"]["created"][0]["id"]
    case.world.storage.fail_delete = True
    response = case.call("DELETE", f"/evidence/{evidence_id}")
    assert response.status_code == 503
    assert error_code(response) == "STORAGE_DELETE_FAILED"
    assert len(case.world.store.state.evidence) == 1
    case.world.storage.fail_delete = False
    assert case.call("DELETE", f"/evidence/{evidence_id}").status_code == 200


def test_evidence_changes_reopen_a_ready_case() -> None:
    case = new_case()
    case.reach_ready()
    case_id = next(iter(case.world.store.state.cases))
    assert case.world.store.state.cases[case_id][0].status is CaseStatus.READY
    assert case.upload(png_bytes(b"extra")).status_code == 201
    assert case.world.store.state.cases[case_id][0].status is CaseStatus.PROCESSING
    assert assert_envelope(case.call("GET"))["data"]["status"] == "processing"
