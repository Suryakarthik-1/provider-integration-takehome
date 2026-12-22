"""Input validation and per-process submission handling for both APIs."""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable

from fastapi import Request

from common.envelope import SUCCESS_CODES, envelope

REGISTRATION = re.compile(r"[0-9]{2}[A-Z]{4}[0-9]{4}[A-Z]{2}[0-9]{3}")
MALFORMED = "MALFORMED_REQUEST"
Result = tuple[str | None, dict | None]

MESSAGES = {
    None: "Company found.",
    "NO_MATCH": "No company matches this registration number.",
    MALFORMED: "A valid organisation and registration number are required.",
    "SUBMISSION_CONFLICT": "This submission ID was used with a different request.",
    "REGISTRY_THROTTLED": "The registry is receiving too many requests.",
    "REGISTRY_FAILURE": "The registry lookup could not be completed.",
    "REGISTRY_DOWN": "The registry is temporarily unavailable. Try again shortly.",
    "REGISTRY_TIMEOUT": "The registry did not respond in time.",
}


async def read_body(request: Request, org_id: str | None, optional_field: str) -> tuple[str, str]:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if not org_id or not org_id.strip():
        raise ValueError("Missing organisation")
    if media_type != "application/json" and not (
        media_type.startswith("application/") and media_type.endswith("+json")
    ):
        raise ValueError("Expected JSON")
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get("registration_number"), str):
        raise ValueError("Missing registration number")
    optional_value = body.get(optional_field)
    if optional_value is not None and not isinstance(optional_value, str):
        raise ValueError("Expected text")
    number = body["registration_number"].strip().upper()
    if not REGISTRATION.fullmatch(number):
        raise ValueError("Invalid registration number")
    body["registration_number"] = number
    return number, json.dumps(body, sort_keys=True, allow_nan=False, separators=(",", ":"))


def respond(code: str | None, data: dict | None = None, *, replay: bool = False):
    return envelope(code, MESSAGES[code], data, billed=False if replay else None, replayed=replay)


class Submissions:
    """Coordinate requests on one event loop. Only billable results are cached."""

    def __init__(self):
        self.completed: dict[tuple[str, str], tuple[str, Result]] = {}
        self.pending: dict[tuple[str, str], tuple[str, asyncio.Event]] = {}

    async def run(
        self,
        org_id: str,
        submission_id: str | None,
        body: str,
        lookup: Callable[[], Awaitable[Result]],
        charge: Callable[[str | None], None],
    ):
        if submission_id is None:
            code, data = await lookup()
            if code in SUCCESS_CODES:
                charge(code)
            return respond(code, data)

        key = (org_id, submission_id)
        while key in self.pending:
            active_body, done = self.pending[key]
            if active_body != body:
                return respond("SUBMISSION_CONFLICT")
            await done.wait()
        if key in self.completed:
            previous_body, (code, data) = self.completed[key]
            if previous_body != body:
                return respond("SUBMISSION_CONFLICT")
            return respond(code, data, replay=True)

        done = asyncio.Event()
        self.pending[key] = body, done
        try:
            code, data = await lookup()
            if code in SUCCESS_CODES:
                charge(code)
                self.completed[key] = body, (code, data)
            return respond(code, data)
        finally:
            del self.pending[key]
            done.set()
