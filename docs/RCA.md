# Ticket 5823 | Registry errors and incorrect charges

The log shows two independent sources of failed checks: temporary registry unavailability and our handling of registry replies. Our code also booked charges before it knew whether a validation had succeeded. Short-interval retries repeated both the calls and the billing defect. The extract shows successful requests inside both overnight windows and similar parsing and billing failures during the day.

## Timeline and evidence

Times are from the log. Its timezone is unspecified. Code line numbers refer to baseline commit `527f4fb`.

| When | Evidence |
|---|---|
| Nov 25, 18:32 | Service version 2.9.4 starts with one worker ([log line 1](../support/service.log#L1)). |
| Nov 26, 00:50–03:27 | Sorrel's batch includes successful checks, two runs of five registry HTTP 503s ([lines 30–59](../support/service.log#L30-L59)), and five HTTP 200 replies with a business failure, `FAILED/E214` ([lines 64–83](../support/service.log#L64-L83)). The service returned 502 for both cases and billed only the E214 calls. |
| Nov 27, 00:54–03:47 | Starting at 01:03, six submissions got `DONE` with snake-case entity fields. All five attempts for each crashed and booked charges. SRL-7430 shows the reply, charge, traceback and 500 ([lines 181–225](../support/service.log#L181-L225)). SRL-7442 instead got five upstream 503s and five unbilled 502s ([lines 279–293](../support/service.log#L279-L293)). Another submission had five billed E214 failures ([lines 354–373](../support/service.log#L354-L373)). |
| Nov 27, 10:09–15:53 | Brightferry had two billed schema crashes and one billed E214 failure ([lines 488–513](../support/service.log#L488-L513)). |
| Nov 28, 11:40 | Sorrel reports 44 charges for an 18-business batch and a client that retries each failure up to four times at one-second intervals. |

## Impact and reconciliation

Counts pair each request with the response and charge records immediately below it in this extract. Group by date, organization and submission ID. Count observed HTTP 200 found/no-match checks as valid and reverse charges tied to failed responses. Amounts are INR at 6.00 per booked check.

| Window | Org | Calls / unique submissions | HTTP 200 / 500 / 502 | Booked | Valid | Proposed reversal |
|---|---|---:|---:|---:|---:|---:|
| Nov 26 overnight | Sorrel | 28 / 16 | 13 / 0 / 15 | 18 / 108.00 | 13 / 78.00 | 5 / 30.00 |
| Nov 27 overnight | Sorrel | 54 / 18 | 9 / 30 / 15 | 44 / 264.00 | 9 / 54.00 | 35 / 210.00 |
| Nov 27 daytime | Brightferry | 7 / 7 | 4 / 2 / 1 | 7 / 42.00 | 4 / 24.00 | 3 / 18.00 |

The Nov 26 Brightferry block had six successful calls and six valid charges. Across the extract, two organizations saw 48 failed calls, of which 43 were billed, for INR 258.00 to reconcile. Sorrel's Friday figure is 44 bookings for 18 submissions, with only nine successful responses. The upstream 503s account for 20 failed calls across the two nights and zero incorrect charges.

## Causes and fixes

1. **Entity schema handling.** The first Nov 27 snake-case reply shows `entity_name`, `incorp_date` and `entity_status` ([log lines 132–140](../support/service.log#L132-L140)). Original `service/app.py:59–65` indexed `EntityName`, `IncorpDate` and `EntityStatus`, so the first missing key raised an uncaught exception. Accept both observed shapes, validate the date and required fields, and preserve the legacy date format. Invalid replies return a 502 envelope.
2. **Billing on HTTP success.** Original lines 51–68 booked a charge in `finally` for parsed HTTP 200 replies, even when parsing the entity failed or the reply had `state=FAILED`. The E214 replies explicitly returned `billed: true` and a 502 (lines 53–54). Charge only after a validated found or no-match result. The log shows E214's duplicate-submission message even on the first observed attempt of a group. It does not establish why the registry produced that result.
3. **Every retry reached the registry.** Original lines 42–46 and 67–68 used the submission ID for logging and accounting only. SRL-7430 had five calls and five bookings. Scope replay to the organization and submission ID, compare normalized validated bodies and share in-flight results. Verified successes replay without a second charge. Failed attempts remain eligible for a new lookup.
4. **Intermittent upstream unavailability.** HTTP 503 replies reached the service and were mapped to an unbilled 502 by original lines 49–50. Keep that behavior for the legacy API. This patch cannot restore the registry itself. The extract shows no scheduled maintenance event and does not establish the upstream outage's cause.
5. **Excessive logging.** Original lines 43–48 logged full registration numbers, director names and raw replies on routine requests. The request and reply entries for SRL-7430 are examples. Remove these fields from runtime logs and retain only safe event and outcome information.

## Follow-up

Before rollout, run both schema variants, failed HTTP 200 replies, outage, retry and log checks through the API. Track upstream status and application outcome independently, and alert if any failed response correlates with a booked charge. Review access to historical logs and apply the normal retention and remediation process. Reconcile the 43 observed billing entries with finance before communicating a credit. Use durable and transactional idempotency and billing storage before deploying multiple workers. Confirm rollout and the credit plan before sending the customer reply.
