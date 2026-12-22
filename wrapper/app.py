"""The customer-facing validation and billing API."""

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
http = httpx.AsyncClient(timeout=45, trust_env=False)
submissions = Submissions()
ledger: dict[str, list[dict]] = {}


@asynccontextmanager
async def lifespan(_app):
    async with http:
        yield


app = FastAPI(title="Registry validation API", lifespan=lifespan)


async def lookup(number: str):
    try:
        code, data = interpret(await fetch(http, PROVIDER_URL, number, uuid4().hex))
    except httpx.TimeoutException:
        return TIMEOUT, None
    except httpx.RequestError:
        return FAILURE, None
    if data is not None:
        data["registration_number_masked"] = f"{number[:2]}**********{number[-3:]}"
    return code, data


@app.post("/v1/validate")
async def validate(request: Request, x_org_id: str | None = Header(None), x_submission_id: str | None = Header(None)):
    try:
        number, body = await read_body(request, x_org_id, "purpose")
    except (ValueError, RecursionError):
        return respond(MALFORMED)

    def charge(code):
        ledger.setdefault(x_org_id, []).append({
            "submission_id": x_submission_id, "error_code": code, "amount": str(PRICE),
        })

    return await submissions.run(x_org_id, x_submission_id, body, lambda: lookup(number), charge)


@app.get("/v1/billing")
async def billing(x_org_id: str | None = Header(None)):
    if not x_org_id or not x_org_id.strip():
        return respond(MALFORMED)
    charges = ledger.get(x_org_id, [])
    return {
        "org_id": x_org_id, "currency": "INR",
        "total": str(PRICE * len(charges)), "charges": charges,
    }
