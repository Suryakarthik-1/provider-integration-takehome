"""The customer-facing validation and billing API."""

import asyncio
import os
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import uuid4

import httpx
from fastapi import FastAPI, Header, Request

from common.registry import FAILURE, TIMEOUT, fetch, interpret
from common.validation import MALFORMED, Submissions, read_body, respond
from wrapper.breaker import CircuitBreaker

PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://127.0.0.1:9000")
PRICE = Decimal("6.00")
ATTEMPT_TIMEOUT = 3.5
REQUEST_BUDGET = 11.0
RETRY_DELAYS = (0.1, 0.2)
http = httpx.AsyncClient(timeout=None, trust_env=False)
submissions = Submissions()
breaker = CircuitBreaker()
ledger: dict[str, list[dict]] = {}


@asynccontextmanager
async def lifespan(_app):
    async with http:
        yield


app = FastAPI(title="Registry validation API", lifespan=lifespan)


async def lookup(number: str):
    permit = breaker.admit()
    if permit is None:
        return "REGISTRY_DOWN", None

    available = None
    delays = () if permit[1] else RETRY_DELAYS
    call_id = uuid4().hex
    try:
        for attempt in range(len(delays) + 1):
            try:
                async with asyncio.timeout(ATTEMPT_TIMEOUT):
                    response = await fetch(http, PROVIDER_URL, number, call_id)
            except httpx.ConnectTimeout:
                code, available = TIMEOUT, False
            except httpx.PoolTimeout:
                code, available = TIMEOUT, None  # Local contention is not a provider outage.
            except httpx.ConnectError:
                code, available = FAILURE, False
            except (TimeoutError, httpx.TimeoutException):
                # The mock can count a lookup before the reply arrives.
                available = None
                return TIMEOUT, None
            except httpx.RequestError:
                available = None
                return FAILURE, None
            else:
                if response.status_code not in (502, 503):
                    available = True
                    code, data = interpret(response)
                    if data is not None:
                        data["registration_number_masked"] = f"{number[:2]}**********{number[-3:]}"
                    return code, data
                # The local mock's gateway and outage responses never count a lookup.
                code, available = FAILURE, False
            if attempt < len(delays):
                await asyncio.sleep(delays[attempt])
        return code, None
    finally:
        breaker.finish(permit, available)


@app.post("/v1/validate")
async def validate(request: Request, x_org_id: str | None = Header(None), x_submission_id: str | None = Header(None)):
    def charge(code):
        ledger.setdefault(x_org_id, []).append({
            "submission_id": x_submission_id, "error_code": code, "amount": str(PRICE),
        })

    try:
        async with asyncio.timeout(REQUEST_BUDGET):
            try:
                number, body = await read_body(request, x_org_id, "purpose")
            except (ValueError, RecursionError):
                return respond(MALFORMED)
            return await submissions.run(x_org_id, x_submission_id, body, lambda: lookup(number), charge)
    except TimeoutError:
        return respond(TIMEOUT)


@app.get("/v1/billing")
async def billing(x_org_id: str | None = Header(None)):
    if not x_org_id or not x_org_id.strip():
        return respond(MALFORMED)
    charges = ledger.get(x_org_id, [])
    return {
        "org_id": x_org_id, "currency": "INR",
        "total": str(PRICE * len(charges)), "charges": charges,
    }
