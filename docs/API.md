# Registry check API

Send JSON to the validation endpoints with `Content-Type: application/json` and your assigned `X-Org-Id`. For calls that may be retried, supply an `X-Submission-Id` unique to each logical check in your organization.

## POST /v1/validate

```http
POST /v1/validate
Content-Type: application/json
X-Org-Id: org_demo
X-Submission-Id: s-1

{"registration_number":"27BRKN2014PC481","purpose":"vendor onboarding"}
```

`registration_number` is required. The API trims and uppercases it, then expects two digits, four letters, four digits, two letters and three digits. `purpose` is optional text for your own workflow.

```json
{
  "status": "success",
  "error_code": null,
  "message": "Company found.",
  "data": {
    "registration_number_masked": "27**********481",
    "entity_name": "QUORVIN TEXTILES PRIVATE LIMITED",
    "incorporated_on": "2014-03-17",
    "entity_status": "LIVE"
  },
  "billed": true
}
```

A well-formed number with no matching company also returns 200. It has `status: "success"`, `error_code: "NO_MATCH"`, `data: null` and `billed: true` on the first completed check. Application errors use the same envelope with `status: "error"`, `data: null` and `billed: false`.

| HTTP | `error_code` | Meaning |
|---|---|---|
| 200 | `null` | Company found |
| 200 | `NO_MATCH` | Completed check with no match |
| 400 | `MALFORMED_REQUEST` | Missing organization, invalid JSON or invalid registration number |
| 409 | `SUBMISSION_CONFLICT` | An active or completed submission ID belongs to a different request body |
| 429 | `REGISTRY_THROTTLED` | Registry request limit reached |
| 502 | `REGISTRY_FAILURE` | Registry failure or unusable reply |
| 503 | `REGISTRY_DOWN` | Registry temporarily unavailable; fresh lookup skipped |
| 504 | `REGISTRY_TIMEOUT` | Attempt or overall request deadline expired |

The first found or no-match result costs INR 6.00. If you retry with the same organization, submission ID and body, a saved result adds `"replayed": true` and uses `"billed": false`. A concurrent repeat waits for the first check within its own deadline. A failed attempt is eligible for a fresh check. Every JSON field except the normalized spelling of the registration number must match on replay. Reuse the ID when retrying the same check and use a new ID for a changed request. Calls without submission IDs are independent.

The wrapper caps each outbound attempt at 3.5 seconds and the full request at 11 seconds. It can make up to three attempts on a connection or pool failure before dispatch or on the mock's nonbillable gateway failures, with 0.1s and 0.2s backoff. It returns throttling, invalid replies, business errors and ambiguous read timeouts without automatically resubmitting. For a temporary failure, use backoff and keep your submission ID stable. Correct invalid input before sending it again.

The wrapper opens a per-process circuit after three completed lookups ending in a connection failure or HTTP 502/503 with no reachable response in between. It counts a lookup once after retries, not once per attempt. Throttling shows the provider is reachable; an ambiguous read timeout or local pool timeout is not outage evidence. After 10 seconds one fresh lookup probes with no retry. While open or probing, a fresh lookup gets an unbilled 503; previously billed results can still replay. For a 503, wait before retrying with the same submission ID.

## GET /v1/billing

```http
GET /v1/billing
X-Org-Id: org_demo
```

The response shows charges for the supplied organization. Its values use INR with two decimal places. A missing organization header returns the 400 error envelope.

```json
{
  "org_id": "org_demo",
  "currency": "INR",
  "total": "6.00",
  "charges": [
    {"submission_id": "s-1", "error_code": null, "amount": "6.00"}
  ]
}
```

## Existing clients

`POST /screen` accepts the same headers, the registration number and optional `director_name` text. It uses the same error and replay rules. A found result preserves the existing fields.

```json
{
  "status": "success",
  "error_code": null,
  "message": "Company found.",
  "data": {
    "registration_number": "27BRKN2014PC481",
    "entity_name": "QUORVIN TEXTILES PRIVATE LIMITED",
    "incorporated_on": "17/03/2014",
    "entity_status": "LIVE"
  },
  "billed": true
}
```

`GET /charge-log` accepts `X-Org-Id` and returns a list such as `[{"org_id":"org_demo","submission_id":"s-1","amount":6.0}]`. A missing header returns the existing 422 response with `detail`. The wrapper's retry policy and total deadline apply only to `/v1/validate`.

This exercise uses one API process per service. Each service's billing and replay state clears when that process restarts.
