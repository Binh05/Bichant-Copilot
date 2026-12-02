from app.features.casework.tests.support import (
    ACCOUNT,
    assert_envelope,
    build_client,
    create_case,
    error_code,
    png_bytes,
)
from app.platform.llm.schemas import VisionExtraction

REFUND_ACCOUNT = {"account_number": "555566667777", "bank_code": "TCB"}


def refund_extraction() -> VisionExtraction:
    return VisionExtraction.model_validate(
        {
            "fields": [],
            "transactions": [
                {
                    "direction": "outgoing",
                    "amount_vnd": 1_000_000,
                    "occurred_at": "2026-11-29T14:05:00+07:00",
                    "transaction_code": "FT1001",
                    "bank_name": "Vietcombank",
                    "counterparty_name": "NGUYEN VAN B",
                    "counterparty_account": ACCOUNT,
                    "confidence": 0.9,
                },
                {
                    "direction": "incoming",
                    "amount_vnd": 100_000,
                    "occurred_at": "2026-11-29T14:15:00+07:00",
                    "transaction_code": "FT1002",
                    "bank_name": "Techcombank",
                    "counterparty_name": "TRAN VAN C",
                    "counterparty_account": REFUND_ACCOUNT,
                    "confidence": 0.9,
                },
            ],
        }
    )


def test_review_lists_short_lived_urls_only_for_images_that_produced_data() -> None:
    client, world = build_client()
    case = create_case(client, world)
    assert case.upload(png_bytes(b"source-a"), png_bytes(b"source-b")).status_code == 201
    assert case.call("POST", "/evidence/text", json={"content": "Lien he 0912 345 678"}).status_code == 201
    assert case.process().status_code == 200
    review = case.review()
    sources = review["source_images"]
    evidence_ids = {item["evidence_id"] for item in review["fields"] + review["transactions"] if item["evidence_id"]}
    image_ids = {item["id"] for item in case.call("GET", "/evidence").json()["data"]["items"] if item["evidence_type"] == "image"}
    assert sources
    assert {item["evidence_id"] for item in sources} == evidence_ids & image_ids
    for item in sources:
        assert set(item) == {"evidence_id", "url", "expires_at", "expires_in_seconds"}
        assert 0 < item["expires_in_seconds"] <= 300
    assert not any(key in str(review) for key in world.storage.objects)


def test_review_without_extracted_images_has_no_source_urls() -> None:
    client, world = build_client(fields=False, transactions=())
    case = create_case(client, world)
    assert case.upload(png_bytes(b"empty-source")).status_code == 201
    assert case.process().status_code == 200
    assert case.review()["source_images"] == []


def test_review_source_urls_require_the_owning_token() -> None:
    client, world = build_client()
    owner = create_case(client, world)
    owner.upload(png_bytes(b"owned"))
    owner.process()
    other = create_case(client, world, key="create-key-0002")
    response = client.get(owner.path("/review"), headers=other.headers)
    assert response.status_code == 404
    assert error_code(response) == "CASE_NOT_FOUND"
    assert assert_envelope(response)["data"] is None


def test_incoming_counterparty_is_never_proposed_as_the_recipient() -> None:
    client, world = build_client()
    world.vision.output = refund_extraction()
    case = create_case(client, world)
    case.upload(png_bytes(b"refund"))
    assert case.process().status_code == 200
    review = case.review()
    recipients = [item["raw_value"] for item in review["fields"] if item["field_key"] == "recipient.account_number"]
    assert recipients == [{"account_number": ACCOUNT["account_number"], "bank_code": ACCOUNT["bank_code"]}]
    assert {item["direction"] for item in review["transactions"]} == {"outgoing", "incoming"}
