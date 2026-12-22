# Provider integration take-home

The wrapper exposes `/v1/validate` and `/v1/billing`. The legacy service exposes `/screen` and `/charge-log`. Both use the bundled synthetic provider.

## API demo

[Watch the 31-second demo (MP4)](docs/demo/provider-api-demo.mp4?raw=true). It uses responses captured from the wrapper and mock on localhost with synthetic data.

| Company lookup | Safe retry |
| --- | --- |
| ![HTTP 200 with a masked registration number and billed true](docs/demo/company-check.png) | ![HTTP 200 with replayed true and billed false](docs/demo/safe-retry.png) |

The [billing ledger](docs/demo/single-charge.png) shows one INR 6.00 charge. The [slow-provider check](docs/demo/provider-timeout.png) returns HTTP 504 with no new charge. The video has on-screen captions and no audio.

## Run locally

From the repository root, use Python 3.11 or newer.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
```

Dependency installation may need package-index access. The tests use the mock in process and need no listening servers or external provider access. The pinned Starlette version emits its known TestClient deprecation warning.

Start each server in a separate terminal with the virtual environment activated.

```sh
uvicorn provider.mock_provider:app --host 127.0.0.1 --port 9000
PROVIDER_URL=http://127.0.0.1:9000 uvicorn service.app:app --host 127.0.0.1 --port 8000
PROVIDER_URL=http://127.0.0.1:9000 uvicorn wrapper.app:app --host 127.0.0.1 --port 8001
```

```sh
curl -sS http://127.0.0.1:8001/v1/validate \
  -H 'X-Org-Id: org_demo' -H 'X-Submission-Id: s-1' \
  -H 'Content-Type: application/json' \
  -d '{"registration_number":"27BRKN2014LL481","purpose":"onboarding"}'
curl -sS http://127.0.0.1:8001/v1/billing -H 'X-Org-Id: org_demo'
curl -sS http://127.0.0.1:8000/screen \
  -H 'X-Org-Id: org_demo' -H 'X-Submission-Id: legacy-1' \
  -H 'Content-Type: application/json' -d '{"registration_number":"27BRKN2014LL481"}'
curl -sS http://127.0.0.1:8000/charge-log -H 'X-Org-Id: org_demo'
curl -sS -X POST http://127.0.0.1:9000/_mode/flaky
curl -sS -X POST http://127.0.0.1:9000/_reset
```

## Design and assumptions

- Validate JSON and the organization header before consulting the submission cache. Compare every JSON field after normalizing the registration number. Object key order and whitespace outside values are ignored. An omitted field and an explicit null differ.
- Scope submission IDs to an organization within each API. A concurrent repeat with the same body waits for the active attempt. A different body returns 409. A finished billable result replays without another provider call or charge. After a failed attempt, a waiter can take over and try again.
- Decode the two observed registry entity formats centrally. The wrapper masks the number and returns an ISO date. The legacy API returns the normalized number and its existing day/month/year format. Optional customer fields stay inside the API.
- Generate an opaque provider call ID per logical lookup, independent of the customer's submission ID. This avoids collisions across organizations and avoids leaving customer identifiers in provider keys. A new incoming request after a failed response begins a new logical lookup.
- State lives in one process. Run one worker. Restarting the API clears charges and replay state. A production deployment would need durable charge and idempotency storage and authenticated organization identity. The exercise treats `X-Org-Id` as a trusted caller header.

## Wrapper deadlines and retries

Each provider attempt has a 3.5-second deadline. The wrapper's 11-second deadline covers request parsing, any wait on an active submission, provider calls and backoff.

The wrapper makes up to three attempts with 0.1s and 0.2s backoff. It retries connection and pool failures before dispatch, and the local mock's HTTP 502/503 replies, which occur before any provider charge. It keeps the same opaque call ID for these attempts. It returns throttling immediately because the provider counts each throttled call. It also returns a read or wall-clock attempt timeout immediately because the provider may have counted the lookup before the response reached us. Malformed replies and business failures are returned immediately. Only a validated found or no-match response creates a customer charge.

The mock increments usage before a slow response returns. The partner notes describe retaining the dedupe key after delivery. Replaying a timed-out lookup with a different key could therefore double-charge in the mock, and a stable key alone cannot prove dedupe on a real timed-out call under the stated contract. The wrapper leaves that retry to an explicit client request. After three failed lookups that end in a connection failure or provider HTTP 502/503, the circuit breaker returns HTTP 503 with `REGISTRY_DOWN` without calling the mock. After a 10-second cooldown, one fresh lookup probes the provider with no retries. A reachable response closes the circuit; a failed or inconclusive probe reopens it. Existing cached submissions still replay.

## Legacy regression runs

Same test file and command for both runs, with the original service preserved in `527f4fb`.

```sh
python -m pytest -q --tb=short tests/test_service_regressions.py
```

Before, pytest reported the following short summary. An abbreviated diagnosis follows so the README does not repeat the old raw request or reply logs.

```text
=
FAILED tests/test_service_regressions.py::test_llp_uses_legacy_response_shape
FAILED tests/test_service_regressions.py::test_failed_business_result_never_bills
FAILED tests/test_service_regressions.py::test_successful_retry_is_replayed_without_second_call
FAILED tests/test_service_regressions.py::test_normalized_number_and_director_conflict
FAILED tests/test_service_regressions.py::test_runtime_logs_omit_request_and_provider_fields
FAILED tests/test_service_regressions.py::test_provider_error_contract[malformed-27BRKN2014PC481-502-REGISTRY_FAILURE]
FAILED tests/test_service_regressions.py::test_provider_error_contract[ratelimit-27BRKN2014PC481-429-REGISTRY_THROTTLED]
FAILED tests/test_service_regressions.py::test_provider_error_contract[normal-00BRKN2014PC481-400-MALFORMED_REQUEST]
FAILED tests/test_service_regressions.py::test_local_errors_use_envelope_and_skip_provider[request_args0]
FAILED tests/test_service_regressions.py::test_local_errors_use_envelope_and_skip_provider[request_args1]
FAILED tests/test_service_regressions.py::test_local_errors_use_envelope_and_skip_provider[request_args2]
FAILED tests/test_service_regressions.py::test_local_errors_use_envelope_and_skip_provider[request_args3]
FAILED tests/test_service_regressions.py::test_local_errors_use_envelope_and_skip_provider[request_args4]
FAILED tests/test_service_regressions.py::test_local_errors_use_envelope_and_skip_provider[request_args5]
14 failed, 1 passed, 1 warning in 1.80s
```

The LLP returned 500. The E214 response returned 502 with `billed: true`. A repeat retained `billed: true` and omitted `replayed`. The original echoed the unnormalized number, logged request and response fields, and returned incorrect status or body shapes for invalid inputs and several provider errors. The upstream-outage compatibility test already passed.

After, pytest reported:

```text
15 passed, 1 warning in 1.33s
```

See the [incident report](docs/RCA.md) and [draft customer reply](docs/CUSTOMER_REPLY.md).

## Live review walkthrough

1. Start the mock and both APIs. Send an LLP check to each. In `common/registry.py`, follow the two provider schemas into one normalized entity. Compare the masked ISO-date wrapper output with the legacy response.
2. Run the same wrapper submission twice and read `/v1/billing`. In `common/validation.py`, trace validation, organization scope, the in-flight event, billing and the replay flag. Explain why a 502 remains eligible for a fresh attempt and why a second customer can reuse the same ID.
3. Switch the mock to `slow` and use a new submission ID. Follow the deadline in `wrapper/app.py`. Compare `/_usage` with the customer ledger. Then switch back to `normal`. To practice changing behavior, pick one mapping in `common/registry.py` and first make a focused test assert the intended outcome.
4. Walk through SRL-7430, SRL-7442 and the Friday charge total in the RCA. Explain why the outage and the schema crash both looked like server errors from the customer's side, and why only some errors were billed.

## Time and verification

Codex began archive inspection at about 11:03 IST on 22 December 2026. By the final review at about 14:08 IST, roughly 3 hours and 5 minutes had elapsed, including tool and approval waits. This measures the Codex session. Surya's independent review and time record are pending.

The pinned suite ran with Python 3.15.2 and reported 46 passed, including circuit-breaker outage, recovery, and billing tests. A separate localhost check confirmed three HTTP 502 responses, an unbilled HTTP 503, and a successful lookup after the cooldown. All three Uvicorn apps also passed a TCP smoke test on temporary localhost ports. In the mock's slow mode the wrapper returned an unbilled HTTP 504 in 3.50 seconds, with one provider usage increment.

## Deliverables

- [API reference](docs/API.md)
- [AI use](docs/AI_USE.md) and [work log](docs/STUCK_LOG.md)
- [Project guidance](AGENTS.md)

No outreach, deployment or credits were performed. The customer reply is a draft for review after rollout and finance confirmation.
