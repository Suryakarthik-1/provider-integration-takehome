from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.helpers import assert_envelope

NUMBER = "27BRKN2014PC481"
HEADERS = {"X-Org-Id": "org_demo", "X-Submission-Id": "s-1"}


@pytest.mark.parametrize(("number", "name"), [
    (NUMBER, "QUORVIN TEXTILES PRIVATE LIMITED"),
    ("27BRKN2014LL481", "QUORVIN TEXTILES LLP"),
])
def test_company_found(wrapper, provider, number, name):
    response = wrapper.post("/v1/validate", headers=HEADERS, json={
        "registration_number": f" {number.lower()} ", "purpose": "vendor onboarding",
    })
    body = assert_envelope(response, http_status=200, error_code=None, billed=True)
    assert body["data"] == {
        "registration_number_masked": "27**********481",
        "entity_name": name,
        "incorporated_on": "2014-03-17",
        "entity_status": "LIVE",
    }
    assert provider.get("/_usage").json()["billable_calls"] == 1


def test_no_match_is_charged_and_replayed(wrapper, provider):
    request = {"registration_number": "27BRKN2014PC310"}
    response = wrapper.post("/v1/validate", headers=HEADERS, json=request)
    original = assert_envelope(response, http_status=200, error_code="NO_MATCH", billed=True)
    assert original["data"] is None
    replay = wrapper.post("/v1/validate", headers=HEADERS, json=request)
    assert replay.json() == {**original, "billed": False, "replayed": True}
    no_id = {"X-Org-Id": "org_demo"}
    assert wrapper.post("/v1/validate", headers=no_id, json=request).json()["billed"]
    assert wrapper.get("/v1/billing", headers=HEADERS).json() == {
        "org_id": "org_demo", "currency": "INR", "total": "12.00",
        "charges": [
            {"submission_id": "s-1", "error_code": "NO_MATCH", "amount": "6.00"},
            {"submission_id": None, "error_code": "NO_MATCH", "amount": "6.00"},
        ],
    }
    assert provider.get("/_usage").json()["billable_calls"] == 2


@pytest.mark.parametrize("request_args", [
    {"json": {"registration_number": "bad"}},
    {"json": {"registration_number": 12}},
    {"json": {"registration_number": NUMBER, "purpose": 12}},
    {"json": []},
    {"content": '{"registration_number":', "headers": {"Content-Type": "application/json"}},
    {"content": f'{{"registration_number":"{NUMBER}"}}', "headers": {"Content-Type": "text/plain"}},
    {},
])
def test_local_input_errors(wrapper, provider, request_args):
    args = dict(request_args)
    headers = {**HEADERS, **args.pop("headers", {})}
    response = wrapper.post("/v1/validate", headers=headers, **args)
    assert_envelope(response, http_status=400, error_code="MALFORMED_REQUEST", billed=False)
    assert provider.get("/_usage").json()["billable_calls"] == 0


def test_org_header_required(wrapper):
    for response in (
        wrapper.post("/v1/validate", json={"registration_number": NUMBER}),
        wrapper.get("/v1/billing"),
    ):
        assert_envelope(response, http_status=400, error_code="MALFORMED_REQUEST", billed=False)


@pytest.mark.parametrize(("mode", "number", "status", "code"), [
    ("normal", "00BRKN2014PC481", 400, "MALFORMED_REQUEST"),
    ("normal", "27BRKN2014PC777", 502, "REGISTRY_FAILURE"),
    ("malformed", NUMBER, 502, "REGISTRY_FAILURE"),
    ("outage", NUMBER, 502, "REGISTRY_FAILURE"),
    ("ratelimit", NUMBER, 429, "REGISTRY_THROTTLED"),
])
def test_provider_errors_are_not_charged(wrapper, provider, mode, number, status, code):
    provider.post(f"/_mode/{mode}")
    response = wrapper.post("/v1/validate", headers=HEADERS, json={"registration_number": number})
    assert_envelope(response, http_status=status, error_code=code, billed=False)
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["charges"] == []


def test_submission_replay_conflict_and_org_scope(wrapper, provider):
    def post(body, headers=HEADERS):
        return wrapper.post("/v1/validate", json=body, headers=headers)

    body = {"registration_number": NUMBER, "purpose": "Review"}
    assert_envelope(post(body), http_status=200, error_code=None, billed=True)
    replay = post({**body, "registration_number": f" {NUMBER.lower()} "})
    assert_envelope(replay, http_status=200, error_code=None, billed=False, replayed=True)
    for changed in ({"purpose": "review"}, {"metadata": True}):
        assert_envelope(post({**body, **changed}), http_status=409, error_code="SUBMISSION_CONFLICT", billed=False)
    invalid = post({**body, "registration_number": "bad"})
    assert_envelope(invalid, http_status=400, error_code="MALFORMED_REQUEST", billed=False)
    other = {**HEADERS, "X-Org-Id": "org_other"}
    response = post({"registration_number": "27BRKN2014PC310"}, other)
    assert_envelope(response, http_status=200, error_code="NO_MATCH", billed=True)
    assert provider.get("/_usage").json()["billable_calls"] == 2
    assert wrapper.get("/v1/billing", headers=other).json()["total"] == "6.00"


def test_fresh_attempt_after_error(wrapper, provider):
    provider.post("/_mode/ratelimit")
    body = {"registration_number": NUMBER}
    assert wrapper.post("/v1/validate", headers=HEADERS, json=body).status_code == 429
    provider.post("/_mode/normal")
    response = wrapper.post("/v1/validate", headers=HEADERS, json=body)
    assert_envelope(response, http_status=200, error_code=None, billed=True)


def test_simultaneous_repeats_share_one_charge(wrapper, provider):
    def post():
        return wrapper.post("/v1/validate", headers=HEADERS, json={"registration_number": NUMBER})

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(post), pool.submit(post)
        responses = sorted((first.result(), second.result()), key=lambda response: not response.json()["billed"])
    assert_envelope(responses[0], http_status=200, error_code=None, billed=True)
    assert_envelope(responses[1], http_status=200, error_code=None, billed=False, replayed=True)
    assert provider.get("/_usage").json()["billable_calls"] == 1
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["total"] == "6.00"
