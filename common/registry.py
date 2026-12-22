"""Translate provider responses into the shared outcome and entity fields."""

from datetime import datetime

import httpx

from common.validation import Result

FAILURE = "REGISTRY_FAILURE"
TIMEOUT = "REGISTRY_TIMEOUT"


def interpret(response: httpx.Response) -> Result:
    if response.status_code == 429:
        return "REGISTRY_THROTTLED", None
    if response.status_code != 200:
        return FAILURE, None

    try:
        body = response.json()
        if not isinstance(body, dict):
            return FAILURE, None
        if body.get("state") == "FAILED":
            if body.get("code") == "E117":
                return "MALFORMED_REQUEST", None
            if body.get("code") == "E388":
                return "REGISTRY_THROTTLED", None
            return FAILURE, None
        if body.get("state") != "DONE":
            return FAILURE, None
        entity = body["entity"]
        if entity is None:
            return "NO_MATCH", None
        if not isinstance(entity, dict):
            return FAILURE, None
        if "EntityName" in entity:
            name, raw_date, status = (entity[key] for key in ("EntityName", "IncorpDate", "EntityStatus"))
            date_format = "%d/%m/%Y"
        else:
            name, raw_date, status = (entity[key] for key in ("entity_name", "incorp_date", "entity_status"))
            date_format = "%Y-%m-%d"
        if not all(isinstance(value, str) and value.strip() for value in (name, raw_date, status)):
            return FAILURE, None
        name.encode("utf-8")
        status.encode("utf-8")
        return None, {
            "entity_name": name,
            "incorporated_on": datetime.strptime(raw_date, date_format).date().isoformat(),
            "entity_status": status,
        }
    except (KeyError, ValueError, RecursionError):
        return FAILURE, None


async def fetch(http: httpx.AsyncClient, provider_url: str, number: str, call_id: str) -> httpx.Response:
    return await http.post(
        f"{provider_url}/api/v3/entity/fetch",
        json={"brn": number},
        headers={"X-Call-Id": call_id},
    )
