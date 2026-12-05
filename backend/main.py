import asyncio
import logging
import os
from collections.abc import Mapping
import demo_db
from config import demo_mode, shared_tools_enabled, stubbed_providers
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from starlette.concurrency import run_in_threadpool
from services import facility_bytes, facility_load, memory_profile, wait_cache
from services.facilities import get_all_facilities, apply_wait_filter, annotate_wait_details, ensure_loaded
from services.wait_cache import current_wait, max_age_seconds
from services.proximity import find_facilities_within
from db import supabase_rpc
from models import MemoryProfileResponse, NearbyFacilityResult, NearbyRequest
from middleware.auth import AuthMiddleware, get_current_user, is_internal_request, require_internal
from middleware.security_headers import SecurityHeadersMiddleware
from cache import get_cached_facilities, set_cached_facilities
from graph.factory import close_graph_provider, get_graph_provider
from observability import init_observability, verify_metrics_token, RequestIDMiddleware, _registry
from routers.chat import router as chat_router
from routers.notifications import router as notifications_router
from routers.demo import router as demo_router
from routers.routes import router as routes_router
from routers.geocode import router as geocode_router
from routers.map_plan import router as map_plan_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    stubbed = stubbed_providers()
    if stubbed:
        logger.warning("providers_stubbed", extra={"providers": stubbed})
    if demo_mode():
        try:
            demo_db.open_pool()
        except Exception as exc:
            logger.warning("demo_db_pool_open_failed", extra={"error_type": type(exc).__name__})
    try:
        data = get_all_facilities()
        set_cached_facilities(data)
        logger.info("cache_warm", extra={"facility_count": len(data)})
    except Exception as exc:
        logger.warning("cache_warm_failed", extra={"error_type": type(exc).__name__})
    try:
        await run_in_threadpool(wait_cache.refresh_once)
    except Exception as exc:
        logger.warning("wait_cache_warm_failed", extra={"error_type": type(exc).__name__})
    memory_profile.start()  # after the warm-up, so the baseline already holds the caches
    background_tasks = [
        asyncio.create_task(wait_cache.run_forever()),
        asyncio.create_task(facility_load.run_forever()),
    ]
    yield
    for task in background_tasks:
        task.cancel()
    close_graph_provider()
    demo_db.close_pool()


def docs_enabled(env: Mapping[str, str] = os.environ) -> bool:
    """The interactive docs and the OpenAPI document list every route; they are for local use and scanners."""
    return env.get("ENABLE_DOCS", "").strip().lower() in ("1", "true")


_docs = docs_enabled()
app = FastAPI(
    title="MediCoord AI API", version="0.1.0", lifespan=lifespan,
    docs_url="/docs" if _docs else None, redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization", "X-Request-ID", "If-None-Match", "X-Guest-Id", "X-Internal"],
    expose_headers=["ETag", "X-Wait-As-Of"],
)
app.add_middleware(AuthMiddleware)
app.add_middleware(RequestIDMiddleware)
app.add_middleware(SecurityHeadersMiddleware)  # outermost: also covers CORS preflights and errors

init_observability(app)
app.include_router(chat_router)
app.include_router(notifications_router)
app.include_router(demo_router)
app.include_router(routes_router)
app.include_router(geocode_router)
app.include_router(map_plan_router)


@app.get("/metrics")
async def metrics(_: None = Depends(verify_metrics_token)) -> Response:
    return Response(
        content=generate_latest(_registry),
        media_type=CONTENT_TYPE_LATEST,
    )


@app.get("/internal/memory-profile", response_model=MemoryProfileResponse)
def memory_profile_report(request: Request) -> dict:
    """Staging only: 404 unless MEMORY_PROFILE is set, 403 without the internal token."""
    if not memory_profile.enabled():
        raise HTTPException(404, "Not found")
    require_internal(request)
    return memory_profile.growth()


@app.get("/")
def root() -> dict:
    return {
        "service": "MediCoord AI API",
        "version": "0.1.0",
        "status": "running",
    }


@app.get("/health")
def health(request: Request) -> dict:
    # Every check runs for every caller (the neo4j ping is also the Aura keep-alive); only the detail is
    # restricted: provider, mode and semantic state are reconnaissance for anyone else.
    detail = health_detail()
    if is_internal_request(request):
        return detail
    return {"status": detail["status"]}


def health_detail() -> dict:
    result = {
        "status": "ok",
        "llmProvider": os.environ.get("LLM_PROVIDER", "groq"),
    }
    result["demoMode"] = demo_mode()
    if demo_mode():
        try:
            demo_db.fetch_one("select 1 as ok")
            result["demoDb"] = "ok"
        except Exception as exc:
            result["demoDb"] = "unreachable"
            logger.warning("demo_db_health_failed", extra={"error_type": type(exc).__name__})
    # Doubles as a keep-alive ping for AuraDB's free-tier 72h auto-pause
    # window (graph/snomed_neo4j/provider.py) — meant to be polled by an
    # external cronjob, not just a status check.
    provider_name = os.environ.get("GRAPH_RAG_PROVIDER", "off").lower()
    if provider_name in ("neo4j", "neo4j_semantic"):
        provider = None
        try:
            provider = get_graph_provider()
            provider.ping()
            result["neo4j"] = "ok"
        except Exception as exc:
            result["neo4j"] = "unreachable"
            logger.warning("neo4j_health_ping_failed", extra={"error_type": type(exc).__name__})
        if provider_name == "neo4j_semantic" and provider is not None:
            # A health poll is also what notices an index built after startup (the build runs
            # detached from the API), so the reload check rides on it; it is rate limited inside.
            try:
                provider.maybe_reload()
                result["semantic"] = provider.semantic_status()
            except Exception as exc:
                result["semantic"] = {"state": "error"}
                logger.warning("semantic_health_failed", extra={"error_type": type(exc).__name__})
    if stubbed_providers():
        result["stubbed"] = True
    return result


@app.get("/me")
async def me(current_user: object = Depends(get_current_user)) -> dict:
    return {"user_id": current_user.id, "email": current_user.email}  # type: ignore[attr-defined]


@app.get("/facilities")
async def facilities(
    request: Request,
    category: str | None = None,
    severity: str | None = None,
    max_wait_minutes: int | None = None,
) -> Response:
    cached_data, facilities_etag = get_cached_facilities()

    # `cache.py` has no TTL/invalidation. `cached_data is None` alone isn't enough:
    # if the lifespan warm-up ran before the database had rows (or before they were
    # marked is_operational), it caches `[]` — not None — and every request since
    # would serve that empty snapshot forever. Treat an empty cache as not-yet-warm
    # too, so it self-heals on the next request once real data exists.
    if not cached_data:
        raw = get_all_facilities(category=None, severity=None)
        facilities_etag = set_cached_facilities(raw)
        cached_data = raw

    wait = current_wait()
    # Everything the body depends on. The ETag comes from this key, so a conditional request
    # is answered without building, encoding or hashing the list.
    key = (facilities_etag, wait.version, category, severity, max_wait_minutes)
    etag = facility_bytes.etag_for(key)
    headers = {"ETag": etag, "Cache-Control": f"max-age={max_age_seconds(wait)}"}
    if wait.last_run is not None:
        headers["X-Wait-As-Of"] = wait.last_run.isoformat()

    if facility_bytes.etag_matches(request.headers.get("If-None-Match", ""), etag):
        return Response(status_code=304, headers=headers)

    body = facility_bytes.get(key)
    if body is None:
        data: list[dict] = cached_data
        if category:
            data = [r for r in data if r["category"] == category]
        if severity:
            data = [r for r in data if severity in r.get("accepted_severity", [])]
        wait_minutes = {fid: info.get("wait_minutes") for fid, info in wait.wait_map.items()}
        data = apply_wait_filter(data, "id", max_wait_minutes, wait_minutes)
        data = annotate_wait_details(data, "id", wait.wait_map)
        body = facility_bytes.encode(data)
        facility_bytes.put(key, body)

    return Response(content=body, media_type="application/json", headers=headers)


@app.get("/facilities/nearby")  # Deprecated: puts the point in the URL. Kept until no client uses it.
async def facilities_nearby(
    lat:      float,
    lng:      float,
    radius_m: int = 5000,
    category: str | None = None,
    max_wait_minutes: int | None = None,
) -> list[NearbyFacilityResult]:
    if demo_mode() or shared_tools_enabled():
        # The demo database has no PostGIS: filter the in-memory facility list instead.
        # With the shared tools flag on, every mode uses this one path, and a cold or empty
        # cache is reloaded first so it heals instead of answering 503 forever.
        if shared_tools_enabled() and not await run_in_threadpool(ensure_loaded):
            raise HTTPException(status_code=503, detail="Facilities unavailable")
        found = find_facilities_within(lat, lng, radius_m, category)
        if found is None:
            raise HTTPException(status_code=503, detail="Facilities unavailable")
        data = found
    else:
        try:
            data = await run_in_threadpool(
                supabase_rpc,
                "nearby_facilities",
                {
                    "user_lat":       lat,
                    "user_lng":       lng,
                    "radius_m":       min(radius_m, 50000),
                    "facility_types": [category] if category else None,
                    "result_limit":   50,
                },
            ) or []
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"proximity search failed: {exc}") from exc

    wait_minutes = {fid: info.get("wait_minutes") for fid, info in current_wait().wait_map.items()}
    return apply_wait_filter(data, "facility_id", max_wait_minutes, wait_minutes)


@app.post("/facilities/nearby")
async def facilities_nearby_post(body: NearbyRequest) -> list[NearbyFacilityResult]:
    return await facilities_nearby(body.lat, body.lng, body.radius_m, body.category, body.max_wait_minutes)
