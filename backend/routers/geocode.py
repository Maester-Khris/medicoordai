"""POST /geocode: public address lookup; records outcome counts only so query text never hits storage or logs."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import config
from models import GeocodeRequest, GeocodeResult
from services import geocode as geocode_service, lookup_events
from services.rate_limit import busy_response, check_rate_limit, client_ip

router = APIRouter(tags=["geocode"])

_FAILURE_MAP: dict[geocode_service.GeocodeFailureCode, tuple[int, lookup_events.Outcome | None]] = {
    "not_found": (404, "not_found"),
    "daily_cap": (429, "daily_cap"),
    "unavailable": (503, None),
}


@router.post("/geocode", response_model=GeocodeResult)
async def post_geocode(body: GeocodeRequest, request: Request) -> GeocodeResult | JSONResponse:
    if not config.lookup_enabled():
        return JSONResponse(status_code=404, content={"code": "disabled"})

    ip = client_ip(request)
    retry_after = await run_in_threadpool(
        check_rate_limit,
        None,
        ip,
        bucket="lookup",
    )
    if retry_after is not None:
        # Not recorded: a flood past the limit must not turn into a flood of database writes.
        return busy_response(retry_after)

    try:
        result, from_cache = await geocode_service.geocode(body.text)
    except ValueError:
        return JSONResponse(status_code=422, content={"code": "invalid"})
    except geocode_service.GeocodeFailure as exc:
        status, failure_outcome = _FAILURE_MAP.get(exc.code, (503, None))
        if failure_outcome is not None:
            await run_in_threadpool(lookup_events.record, ip, failure_outcome)
        return JSONResponse(status_code=status, content={"code": exc.code})

    outcome: lookup_events.Outcome = "cache_hit" if from_cache else "resolved"
    await run_in_threadpool(lookup_events.record, ip, outcome)
    return result
