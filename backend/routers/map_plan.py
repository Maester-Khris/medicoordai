"""POST /map/plan: one guarded model call that returns a validated-shape map plan, behind MAP_NAV_MODE."""
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import config
from cache import get_cached_facilities
from llm.base import BaseLLMClient
from middleware.auth import is_internal_request
from models import MapNavRequest, MapNavResponse
from services.llm_agent import get_llm_client
from services.map_plan import plan_map_request
from services.rate_limit import busy_response, check_rate_limit, client_ip

router = APIRouter(tags=["map_plan"])


def get_map_plan_llm() -> BaseLLMClient:
    return get_llm_client()


def _guest_id(request: Request) -> str | None:
    try:
        return str(UUID(request.headers.get("X-Guest-Id", "")))
    except ValueError:
        return None


@router.post("/map/plan", response_model=MapNavResponse)
async def post_map_plan(body: MapNavRequest, request: Request) -> MapNavResponse | JSONResponse:
    mode = config.map_nav_mode()
    if mode == "off":
        return JSONResponse(status_code=404, content={"code": "disabled"})

    retry_after = await run_in_threadpool(
        check_rate_limit, _guest_id(request), client_ip(request), bucket="map_plan"
    )
    if retry_after is not None:
        return busy_response(retry_after)

    cached, _ = get_cached_facilities()
    response = await plan_map_request(
        body.query,
        body.anchor,
        cached or [],
        get_map_plan_llm(),
        has_user_coords=body.has_user_coords,
    )

    # shadow: the planner ran (outcome logged by it); only callers with the internal token see the answer.
    if mode == "shadow" and not is_internal_request(request):
        return JSONResponse(status_code=404, content={"code": "disabled"})
    return response
