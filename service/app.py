"""Legacy registry check API with the original response and charge-log shapes."""

import logging
import os
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fastapi import FastAPI, Header, Request

from common.registry import FAILURE, TIMEOUT, fetch, interpret
from common.validation import MALFORMED, Submissions, read_body, respond

PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://127.0.0.1:9000")
PRICE_PER_CHECK = 6.00
log = logging.getLogger("regcheck")
http = httpx.AsyncClient(timeout=45, trust_env=False)
LEDGER: list[dict] = []
submissions = Submissions()


@asynccontextmanager
async def lifespan(_app):
    async with http:
        yield


app = FastAPI(title="Registry check service v2", lifespan=lifespan)


async def lookup(number: str):
    try:
        code, data = interpret(await fetch(http, PROVIDER_URL, number, uuid4().hex))
    except httpx.TimeoutException:
        return TIMEOUT, None
    except httpx.RequestError:
        return FAILURE, None
    if data is not None:
        year, month, day = data["incorporated_on"].split("-")
        data["incorporated_on"] = f"{day}/{month}/{year}"
        data["registration_number"] = number
    return code, data


@app.post("/screen")
async def check(request: Request, x_org_id: str | None = Header(None), x_submission_id: str | None = Header(None)):
    try:
        number, body = await read_body(request, x_org_id, "director_name")
    except (ValueError, RecursionError):
        return respond(MALFORMED)

    def charge(_code):
        LEDGER.append({"org_id": x_org_id, "submission_id": x_submission_id, "amount": PRICE_PER_CHECK})
        log.info("charge_booked amount=%.2f", PRICE_PER_CHECK)

    return await submissions.run(x_org_id, x_submission_id, body, lambda: lookup(number), charge)


@app.get("/charge-log")
async def charges(x_org_id: str = Header(...)):
    return [row for row in LEDGER if row["org_id"] == x_org_id]
