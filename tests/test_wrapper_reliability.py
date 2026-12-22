import asyncio
import json
import random

import httpx

from provider import mock_provider
from tests.helpers import assert_envelope
from tests.test_wrapper import HEADERS, NUMBER
from wrapper import app as wrapper_app


def validate(wrapper, headers=HEADERS):
    return wrapper.post("/v1/validate", headers=headers, json={
        "registration_number": NUMBER, "purpose": "vendor onboarding",
    })


def stub_provider(monkeypatch, handler):
    monkeypatch.setattr(wrapper_app, "http", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_flaky_provider_retry_uses_same_opaque_key(wrapper, provider, monkeypatch):
    mock_provider.state["rng"] = random.Random(1)
    provider.post("/_mode/flaky")
    upstream = wrapper_app.http
    calls = []

    async def handle(request):
        calls.append(request)
        return await upstream.send(request)

    stub_provider(monkeypatch, handle)
    response = validate(wrapper)
    assert_envelope(response, http_status=200, error_code=None, billed=True)
    assert len(calls) == 2
    key = calls[0].headers["X-Call-Id"]
    assert key == calls[1].headers["X-Call-Id"]
    assert HEADERS["X-Org-Id"] not in key and HEADERS["X-Submission-Id"] not in key
    assert all(json.loads(call.content) == {"brn": NUMBER} for call in calls)
    assert provider.get("/_usage").json()["billable_calls"] == 1
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["total"] == "6.00"


def test_throttling_is_not_retried(wrapper, provider):
    provider.post("/_mode/ratelimit")
    assert_envelope(validate(wrapper), http_status=429, error_code="REGISTRY_THROTTLED", billed=False)
    assert provider.get("/_usage").json()["billable_calls"] == 1
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["total"] == "0.00"


def test_connect_failure_retries_are_bounded(wrapper, monkeypatch):
    calls = []

    def handle(request):
        calls.append(request)
        raise httpx.ConnectError("mock connection refused", request=request)

    stub_provider(monkeypatch, handle)
    assert_envelope(validate(wrapper), http_status=502, error_code="REGISTRY_FAILURE", billed=False)
    assert len(calls) == 3
    assert len({call.headers["X-Call-Id"] for call in calls}) == 1


def test_read_timeout_is_not_retried(wrapper, monkeypatch):
    calls = []

    def handle(request):
        calls.append(request)
        raise httpx.ReadTimeout("mock read timeout", request=request)

    stub_provider(monkeypatch, handle)
    assert_envelope(validate(wrapper), http_status=504, error_code="REGISTRY_TIMEOUT", billed=False)
    assert len(calls) == 1
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["charges"] == []


def test_attempt_deadline_stops_slow_mock_after_one_dispatch(wrapper, provider, monkeypatch):
    provider.post("/_mode/slow")
    monkeypatch.setattr(wrapper_app, "ATTEMPT_TIMEOUT", 0.05)
    monkeypatch.setattr(wrapper_app, "REQUEST_BUDGET", 0.5)
    assert_envelope(validate(wrapper), http_status=504, error_code="REGISTRY_TIMEOUT", billed=False)
    assert provider.get("/_usage").json()["billable_calls"] == 1
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["charges"] == []


def test_request_budget_includes_retry_delay_and_releases_submission(wrapper, monkeypatch):
    attempts = []
    monkeypatch.setattr(wrapper_app, "REQUEST_BUDGET", 0.05)
    monkeypatch.setattr(wrapper_app, "RETRY_DELAYS", (1.0, 1.0))
    upstream = wrapper_app.http

    async def handle(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(503)
        return await upstream.send(request)

    stub_provider(monkeypatch, handle)
    assert_envelope(validate(wrapper), http_status=504, error_code="REGISTRY_TIMEOUT", billed=False)
    assert len(attempts) == 1
    monkeypatch.setattr(wrapper_app, "REQUEST_BUDGET", 1.0)
    assert_envelope(validate(wrapper), http_status=200, error_code=None, billed=True)
    assert len(attempts) == 2
    assert attempts[0].headers["X-Call-Id"] != attempts[1].headers["X-Call-Id"]


def test_waiter_gets_fresh_attempt_after_failure(wrapper, provider, monkeypatch):
    started, release = asyncio.Event(), asyncio.Event()
    upstream = wrapper_app.http
    calls = []

    async def handle(request):
        calls.append(request)
        if len(calls) == 1:
            started.set()
            await release.wait()
            return httpx.Response(200, json={"state": "FAILED", "code": "E214"})
        return await upstream.send(request)

    stub_provider(monkeypatch, handle)

    async def requests():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wrapper_app.app), base_url="http://testserver",
        ) as client:
            body = {"registration_number": NUMBER}
            first = asyncio.create_task(client.post("/v1/validate", headers=HEADERS, json=body))
            await asyncio.wait_for(started.wait(), timeout=1)
            try:
                changed = await asyncio.wait_for(client.post(
                    "/v1/validate", headers=HEADERS, json={**body, "purpose": "different request"},
                ), timeout=0.5)
                assert_envelope(changed, http_status=409, error_code="SUBMISSION_CONFLICT", billed=False)
                second = asyncio.create_task(client.post("/v1/validate", headers=HEADERS, json=body))
                await asyncio.sleep(0)
                assert len(calls) == 1
            finally:
                release.set()
                failed = await first
            return failed, await asyncio.wait_for(second, timeout=2)

    failed, succeeded = wrapper.portal.call(requests)
    assert_envelope(failed, http_status=502, error_code="REGISTRY_FAILURE", billed=False)
    assert_envelope(succeeded, http_status=200, error_code=None, billed=True)
    assert len(calls) == 2
    assert provider.get("/_usage").json()["billable_calls"] == 1
