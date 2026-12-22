import logging

import pytest

from tests.helpers import assert_envelope

HEADERS = {"X-Org-Id": "org_demo", "X-Submission-Id": "s-1"}
PC = "27BRKN2014PC481"
LL = "27BRKN2014LL481"


def check(service, number=PC, *, headers=HEADERS, **fields):
    return service.post("/screen", headers=headers, json={"registration_number": number, **fields})


def test_llp_uses_legacy_response_shape(service):
    body = assert_envelope(check(service, LL), http_status=200, error_code=None, billed=True)
    assert body["data"] == {
        "registration_number": LL,
        "entity_name": "QUORVIN TEXTILES LLP",
        "incorporated_on": "17/03/2014",
        "entity_status": "LIVE",
    }
    assert service.get("/charge-log", headers=HEADERS).json() == [
        {"org_id": "org_demo", "submission_id": "s-1", "amount": 6.00},
    ]


def test_failed_business_result_never_bills(service):
    response = check(service, "27BRKN2014PC777")
    assert_envelope(response, http_status=502, error_code="REGISTRY_FAILURE", billed=False)
    assert service.get("/charge-log", headers=HEADERS).json() == []


def test_successful_retry_is_replayed_without_second_call(service, provider):
    first = check(service)
    second = check(service)
    assert first.status_code == second.status_code == 200
    assert second.json() == {**first.json(), "billed": False, "replayed": True}
    assert provider.get("/_usage").json()["billable_calls"] == 1
    assert len(service.get("/charge-log", headers=HEADERS).json()) == 1


def test_normalized_number_and_director_conflict(service):
    response = check(service, f" {PC.lower()} ", director_name="Synthetic Director")
    assert_envelope(response, http_status=200, error_code=None, billed=True)
    assert response.json()["data"]["registration_number"] == PC
    conflict = check(service, director_name="Another Synthetic Director")
    assert_envelope(conflict, http_status=409, error_code="SUBMISSION_CONFLICT", billed=False)
    assert len(service.get("/charge-log", headers=HEADERS).json()) == 1


def test_runtime_logs_omit_request_and_provider_fields(service, caplog):
    with caplog.at_level(logging.INFO, logger="regcheck"):
        assert check(service, director_name="Synthetic Director").status_code == 200
    for sensitive in (PC, "Synthetic Director", "EntityName", "HCD-PC481"):
        assert sensitive not in caplog.text


@pytest.mark.parametrize(("mode", "number", "status", "code"), [
    ("malformed", PC, 502, "REGISTRY_FAILURE"),
    ("ratelimit", PC, 429, "REGISTRY_THROTTLED"),
    ("normal", "00BRKN2014PC481", 400, "MALFORMED_REQUEST"),
])
def test_provider_error_contract(service, provider, mode, number, status, code):
    provider.post(f"/_mode/{mode}")
    assert_envelope(check(service, number), http_status=status, error_code=code, billed=False)
    assert service.get("/charge-log", headers=HEADERS).json() == []


@pytest.mark.parametrize("request_args", [
    {"json": {"registration_number": PC}, "headers": {}},
    {"json": {"registration_number": "bad"}, "headers": HEADERS},
    {"json": {"registration_number": PC, "director_name": 123}, "headers": HEADERS},
    {"headers": HEADERS},
    {"content": "not JSON", "headers": {**HEADERS, "Content-Type": "application/json"}},
    {"content": '{"registration_number": "27BRKN2014PC481"}', "headers": {**HEADERS, "Content-Type": "text/plain"}},
])
def test_local_errors_use_envelope_and_skip_provider(service, provider, request_args):
    response = service.post("/screen", **request_args)
    assert_envelope(response, http_status=400, error_code="MALFORMED_REQUEST", billed=False)
    assert provider.get("/_usage").json()["billable_calls"] == 0
    assert service.get("/charge-log", headers=HEADERS).json() == []


def test_outage_remains_unbilled_and_submission_can_succeed_afterward(service, provider):
    provider.post("/_mode/outage")
    assert_envelope(check(service), http_status=502, error_code="REGISTRY_FAILURE", billed=False)
    assert service.get("/charge-log", headers=HEADERS).json() == []
    provider.post("/_mode/normal")
    assert_envelope(check(service), http_status=200, error_code=None, billed=True)
