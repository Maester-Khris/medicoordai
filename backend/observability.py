import logging
import hmac
import os
import re
import uuid
from typing import Any

logger = logging.getLogger(__name__)

import sentry_sdk
from fastapi import Header, HTTPException
from prometheus_client import CollectorRegistry
from prometheus_fastapi_instrumentator import Instrumentator
from pythonjsonlogger import jsonlogger
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.httpx import HttpxIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

_registry = CollectorRegistry()


def init_logging() -> None:
    env = os.environ.get("ENVIRONMENT", "staging")
    handler = logging.StreamHandler()
    formatter = jsonlogger.JsonFormatter(
        fmt="%(asctime)s %(levelname)s %(name)s %(message)s",
        rename_fields={"asctime": "timestamp", "levelname": "level"},
        static_fields={"environment": env, "service": "medicoord-api"},
    )
    handler.setFormatter(formatter)
    handler.addFilter(CoordinateScrubFilter())
    root = logging.getLogger()
    root.handlers = []
    root.addHandler(handler)
    root.setLevel(logging.INFO)


# lat and lng travel in query strings (/facilities/nearby, the lookup page) and in JSON bodies and
# tool arguments (origins): a visitor's position must reach neither logs nor error events.
# Anywhere in free text, not only after ? & #; the lookbehind keeps words like latency= or flat= out.
_COORDINATE = re.compile(r"((?<![A-Za-z0-9])(?:user_)?(?:lat|lng)=)[^&#\s\"']*", re.IGNORECASE)
_COORDINATE_JSON = re.compile(r'("(?:lat|lng)"\s*:\s*)-?\d+(?:\.\d+)?', re.IGNORECASE)
_COORDINATE_KEYS = frozenset({"lat", "lng", "origin", "user_lat", "user_lng"})
_REMOVED = "[removed]"


def _scrub_coordinates(value: Any) -> Any:
    if isinstance(value, str):
        value = _COORDINATE.sub(rf"\1{_REMOVED}", value)
        return _COORDINATE_JSON.sub(rf'\1"{_REMOVED}"', value)
    if isinstance(value, dict):
        return {
            key: _REMOVED if key in _COORDINATE_KEYS else _scrub_coordinates(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_scrub_coordinates(item) for item in value]
    return value


# Attributes every LogRecord has; anything else on a record came from `extra=`.
_STANDARD_RECORD_FIELDS = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__
) | {"message", "asctime"}


class CoordinateScrubFilter(logging.Filter):
    """Removes coordinates from a log record's message, arguments and extra fields.

    Attached to the handlers, not to the root logger: a logger's filters do not run for records
    that child loggers pass up to it.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _scrub_coordinates(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_scrub_coordinates(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = _scrub_coordinates(record.args)
        for name in [n for n in vars(record) if n not in _STANDARD_RECORD_FIELDS]:
            record.__dict__[name] = _scrub_coordinates({name: record.__dict__[name]})[name]
        return True


def _before_send(event: Any, hint: dict[str, Any]) -> Any:
    return _scrub_coordinates(event)


def init_sentry() -> None:
    dsn = os.environ.get("SENTRY_DSN_BACKEND")
    if not dsn:
        logger.warning("sentry_disabled", extra={"reason": "SENTRY_DSN_BACKEND not set"})
        return
    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("ENVIRONMENT", "staging"),
        traces_sample_rate=float(
            os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.2")
        ),
        integrations=[StarletteIntegration(), FastApiIntegration()],
        # Outbound calls to Geoapify carry the API key and, for /geocode, the typed address in the query
        # string; this integration would record both in breadcrumbs and spans.
        disabled_integrations=[HttpxIntegration()],
        send_default_pii=False,
        # send_default_pii does not cover these two: both carry what the visitor typed (chat text,
        # lookup address), as the request body and as local variables in stack frames.
        max_request_body_size="never",
        include_local_variables=False,
        before_send=_before_send,
        before_send_transaction=_before_send,
    )


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


def init_metrics(app) -> Instrumentator:  # type: ignore[type-arg]
    instrumentator = Instrumentator(registry=_registry)
    instrumentator.instrument(app)

    # Metrics are pulled, not pushed: Grafana Cloud scrapes GET /metrics (Metrics Endpoint
    # integration, Bearer METRICS_BEARER_TOKEN). The push thread that used to live here never
    # delivered a sample.
    return instrumentator


def verify_metrics_token(authorization: str = Header(default="")) -> None:
    token = os.environ.get("METRICS_BEARER_TOKEN", "").strip()
    if not token:
        # Fail closed: without a configured token the endpoint would be open to anyone.
        raise HTTPException(status_code=503, detail="Metrics token not configured")
    if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(status_code=403, detail="Forbidden")


def init_observability(app) -> None:  # type: ignore[type-arg]
    init_logging()
    init_sentry()
    init_metrics(app)
