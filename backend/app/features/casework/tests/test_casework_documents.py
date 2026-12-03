from contextlib import asynccontextmanager
from dataclasses import replace

from fastapi.testclient import TestClient

from app.core.exceptions import AppException, ErrorCode
from app.features.casework.tests.support import (
    CaseClient,
    assert_envelope,
    build_app,
    build_client,
    create_case,
    error_code,
    ready_case,
    request_documents,
)


def test_documents_require_ready_case_and_valid_request() -> None:
    client, world = build_client()
    case = create_case(client, world)
    early = request_documents(case, ["statement"])
    assert early.status_code == 409
    assert error_code(early) == "INVALID_CASE_STATE"
    ready = ready_case()
    for payload in ({"document_types": []}, {"document_types": ["contract"]}, {}, {"document_types": ["statement"], "x": 1}):
        response = ready.call("POST", "/documents", key="documents-key-0009", json=payload)
        assert response.status_code == 422, payload
    assert ready.call("POST", "/documents", json={"document_types": ["statement"]}).status_code == 400


def test_documents_use_only_confirmed_data_and_include_disclaimer() -> None:
    case = ready_case()
    response = request_documents(case, ["trace_request", "statement", "evidence_index"])
    data = assert_envelope(response)["data"]["items"]
    assert response.status_code == 201
    assert [(item["document_type"], item["bank_name"]) for item in data] == [
        ("trace_request", "Vietcombank"),
        ("statement", None),
        ("evidence_index", None),
    ]
    assert all(item["is_stale"] is False for item in data)
    assert "storage_key" not in response.text
    rendered = {document.sections[1].heading: document for document in case.world.pdf.rendered}
    statement = rendered["ĐƠN TRÌNH BÁO"]
    assert statement.title == "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"
    assert statement.sections[0].heading == "Độc lập - Tự do - Hạnh phúc"
    text = "\n".join(line for section in statement.sections for line in section.lines)
    assert "5.000.000" not in text
    assert "Tổng đã chuyển 1.700.000đ, đã nhận lại 260.000đ, thiệt hại 1.440.000đ" in text
    assert "Một triệu bốn trăm bốn mươi nghìn đồng" in text
    assert "Nguyen Thi Lan" in text and "+84912345678" in text
    assert "Tài khoản 970412345678 tại Vietcombank" in text
    assert "Bi yeu cau nop phi rut tien" in text
    trace = rendered["ĐƠN ĐỀ NGHỊ TRA SOÁT"]
    trace_text = "\n".join(line for section in trace.sections for line in section.lines)
    assert "Kính gửi: Ngân hàng Vietcombank" in trace_text
    assert "Số tiền: 1.500.000đ (Một triệu năm trăm nghìn đồng)" in trace_text
    assert "Tổng số tiền: 1.700.000đ (Một triệu bảy trăm nghìn đồng)" in trace_text
    assert "5.000.000" not in trace_text
    for document in case.world.pdf.rendered:
        assert document.footer == "Tài liệu do Giờ Vàng hỗ trợ soạn, chưa phải đơn đã được gửi hoặc tiếp nhận chính thức."
    index = "\n".join(line for section in rendered["Chứng cứ đã lưu"].sections for line in section.lines)
    assert "SHA-256" in index
    assert len(case.world.storage.objects) == 1 + 3


def test_documents_are_idempotent_and_reuse_identical_snapshots() -> None:
    case = ready_case()
    first = assert_envelope(request_documents(case, ["statement"]))["data"]
    replay = assert_envelope(request_documents(case, ["statement"]))["data"]
    assert replay == first
    assert len(case.world.pdf.rendered) == 1
    same_snapshot = assert_envelope(request_documents(case, ["statement"], key="documents-key-0002"))["data"]
    assert same_snapshot["items"][0]["id"] == first["items"][0]["id"]
    assert len(case.world.store.state.documents) == 1
    assert len(case.world.pdf.rendered) == 1
    other = request_documents(case, ["statement", "evidence_index"], key="documents-key-0001")
    assert other.status_code == 409
    assert error_code(other) == "IDEMPOTENCY_KEY_REUSED"


def test_document_content_is_short_lived_and_scoped() -> None:
    case = ready_case()
    document_id = assert_envelope(request_documents(case, ["statement"]))["data"]["items"][0]["id"]
    response = case.call("GET", f"/documents/{document_id}/content")
    data = assert_envelope(response)["data"]
    assert response.status_code == 200
    assert data["expires_in_seconds"] <= 300 and data["content_type"] == "application/pdf"
    assert "chưa phải đơn đã được gửi" in data["disclaimer"]
    assert "documents/" not in response.text
    other_client, other_world = build_client()
    stranger = create_case(other_client, other_world)
    denied = stranger.call("GET", f"/documents/{document_id}/content")
    assert denied.status_code == 404
    assert error_code(denied) == "RESOURCE_NOT_FOUND"
    missing = case.call("GET", "/documents/00000000-0000-4000-8000-000000000000/content")
    assert missing.status_code == 404


def test_incomplete_inputs_are_reported_without_side_effects() -> None:
    case = ready_case(bank_names=False)
    response = request_documents(case, ["trace_request"])
    assert response.status_code == 422
    assert error_code(response) == "DOCUMENT_INPUT_INCOMPLETE"
    assert {item["field"] for item in response.json()["error"]["details"]} == {"transactions.bank_name"}
    assert case.world.store.state.documents == {} and len(case.world.storage.objects) == 1
    assert case.world.pdf.rendered == []


def test_render_failure_removes_partial_objects_and_metadata() -> None:
    case = ready_case()
    baseline = set(case.world.storage.objects)
    original = case.world.pdf.render
    calls = {"count": 0}

    async def fail_second(document):
        calls["count"] += 1
        if calls["count"] == 2:
            case.world.pdf.fail = True
        return await original(document)

    case.world.pdf.render = fail_second
    response = request_documents(case, ["trace_request", "statement", "evidence_index"], key="documents-key-0004")
    assert response.status_code == 503
    assert error_code(response) == "SERVICE_UNAVAILABLE"
    assert case.world.store.state.documents == {}
    assert set(case.world.storage.objects) == baseline
    assert "Traceback" not in response.text


def test_database_failure_removes_rendered_objects() -> None:
    case = ready_case()
    baseline = set(case.world.storage.objects)
    original = case.world.runtime.transaction


    class FailingDocuments:
        def __init__(self, inner) -> None:
            self.inner = inner

        async def add(self, document):
            raise AppException(ErrorCode.DATABASE_UNAVAILABLE)

        def __getattr__(self, name):
            return getattr(self.inner, name)

    @asynccontextmanager
    async def scope():
        async with original() as repos:
            yield replace(repos, documents=FailingDocuments(repos.documents))

    runtime = replace(case.world.runtime, transaction=lambda: scope())
    flaky = TestClient(build_app(runtime), raise_server_exceptions=False)
    failing = CaseClient(client=flaky, case_id=case.case_id, token=case.token, world=case.world)
    response = request_documents(failing, ["statement"], key="documents-key-0005")
    assert response.status_code == 503
    assert set(case.world.storage.objects) == baseline
    assert case.world.store.state.documents == {}
