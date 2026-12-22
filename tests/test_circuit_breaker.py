import asyncio
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from threading import Event

from tests.helpers import assert_envelope

NUMBER = "27BRKN2014PC481"
HEADERS = {"X-Org-Id": "org_demo"}


def test_outage_opens_after_failed_lookups_and_probe_recovers(wrapper, provider, monkeypatch):
    api = import_module("wrapper.app")
    now = [10.0]
    calls = []
    original = api.fetch
    monkeypatch.setattr(api.breaker, "clock", lambda: now[0])
    monkeypatch.setattr(api, "RETRY_DELAYS", (0, 0))

    async def counted(*args):
        calls.append(args[-1])
        return await original(*args)

    monkeypatch.setattr(api, "fetch", counted)

    def post(submission_id):
        return wrapper.post("/v1/validate", headers={**HEADERS, "X-Submission-Id": submission_id},
                            json={"registration_number": NUMBER})

    assert_envelope(post("cached"), http_status=200, error_code=None, billed=True)
    provider.post("/_mode/outage")
    for i in range(3):
        assert_envelope(post(f"outage-{i}"), http_status=502, error_code="REGISTRY_FAILURE", billed=False)
    assert len(calls) == 10
    assert len(set(calls[1:])) == 3

    assert_envelope(post("blocked"), http_status=503, error_code="REGISTRY_DOWN", billed=False)
    assert_envelope(post("cached"), http_status=200, error_code=None, billed=False, replayed=True)
    assert len(calls) == 10
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["total"] == "6.00"

    now[0] += 10
    assert_envelope(post("failed-probe"), http_status=502, error_code="REGISTRY_FAILURE", billed=False)
    assert_envelope(post("blocked"), http_status=503, error_code="REGISTRY_DOWN", billed=False)
    assert len(calls) == 11  # A half-open probe gets one attempt, not a retry loop.

    provider.post("/_mode/normal")
    now[0] += 10
    entered, release = Event(), Event()

    async def delayed(*args):
        entered.set()
        await asyncio.to_thread(release.wait, 2)
        return await counted(*args)

    monkeypatch.setattr(api, "fetch", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        probe = pool.submit(post, "blocked")
        try:
            assert entered.wait(2)
            assert_envelope(post("parallel"), http_status=503, error_code="REGISTRY_DOWN", billed=False)
        finally:
            release.set()
        assert_envelope(probe.result(timeout=3), http_status=200, error_code=None, billed=True)
    monkeypatch.setattr(api, "fetch", counted)
    assert_envelope(post("after-recovery"), http_status=200, error_code=None, billed=True)
    assert len(calls) == 13
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["total"] == "18.00"


def test_throttling_and_ambiguous_timeout_do_not_open_breaker(wrapper, provider, monkeypatch):
    api = import_module("wrapper.app")
    body = {"registration_number": NUMBER}
    provider.post("/_mode/ratelimit")
    for _ in range(4):
        assert_envelope(wrapper.post("/v1/validate", headers=HEADERS, json=body),
                        http_status=429, error_code="REGISTRY_THROTTLED", billed=False)
    provider.post("/_mode/slow")
    monkeypatch.setattr(api, "ATTEMPT_TIMEOUT", 0.01)
    for _ in range(4):
        assert_envelope(wrapper.post("/v1/validate", headers=HEADERS, json=body),
                        http_status=504, error_code="REGISTRY_TIMEOUT", billed=False)
    assert wrapper.get("/v1/billing", headers=HEADERS).json()["charges"] == []
    provider.post("/_mode/normal")
    monkeypatch.setattr(api, "ATTEMPT_TIMEOUT", 3.5)
    assert_envelope(wrapper.post("/v1/validate", headers=HEADERS, json=body),
                    http_status=200, error_code=None, billed=True)
