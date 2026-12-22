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

PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://127.0.0.1:9000")
PRICE = Decimal("6.00")
ATTEMPT_TIMEOUT = 3.5
REQUEST_BUDGET = 11.0
RETRY_DELAYS = (0.1, 0.2)
http = httpx.AsyncClient(timeout=None, trust_env=False)
submissions = Submissions()
ledger: dict[str, list[dict]] = {}


@asynccontextmanager
async def lifespan(_app):
    async with http:
        yield


app = FastAPI(title="Registry validation API", lifespan=lifespan)


async def lookup(number: str):
    call_id = uuid4().hex
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            async with asyncio.timeout(ATTEMPT_TIMEOUT):
                response = await fetch(http, PROVIDER_URL, number, call_id)
        except (httpx.ConnectTimeout, httpx.PoolTimeout):
            code = TIMEOUT
        except httpx.ConnectError:
            code = FAILURE
        except (TimeoutError, httpx.TimeoutException):
            # The mock can count a lookup before the reply arrives.
            return TIMEOUT, None
        except httpx.RequestError:
            return FAILURE, None
        else:
            if response.status_code not in (502, 503):
                code, data = interpret(response)
                if data is not None:
                    data["registration_number_masked"] = f"{number[:2]}**********{number[-3:]}"
                return code, data
            # The local mock's gateway and outage responses never count a lookup.
            code = FAILURE
        if attempt < len(RETRY_DELAYS):
            await asyncio.sleep(RETRY_DELAYS[attempt])
    return code, None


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
