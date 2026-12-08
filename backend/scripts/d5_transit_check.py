"""Probe, not product code: checks whether Geoapify mode=transit returns real transit routes in Ontario.

Kept from Sprint 26 task D5 (results 2026-12-06 in the D5 spec, section 3). Each --go run makes up
to 14 live Routing calls on the Geoapify free-plan credit: announce it before running. Use it to
re-check the transit step types if bus routes start coming back as "no route".
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from typing import Any

import httpx

MAX_CALLS = 14
GEOAPIFY_ROUTING_URL = "https://api.geoapify.com/v1/routing"

Coord = tuple[float, float]

PLAN: list[dict[str, Any]] = [
    {
        "label": "Union to Toronto General",
        "mode": "transit",
        "kind": "downtown",
        "origin": (43.6453, -79.3806),
        "dest": (43.6592, -79.3875),
    },
    {
        "label": "Union to Sunnybrook",
        "mode": "transit",
        "kind": "downtown",
        "origin": (43.6453, -79.3806),
        "dest": (43.7220, -79.3760),
    },
    {
        "label": "Yonge and Eglinton to Sunnybrook",
        "mode": "transit",
        "kind": "downtown",
        "origin": (43.7065, -79.3985),
        "dest": (43.7220, -79.3760),
    },
    {
        "label": "Scarborough Town Centre to Scarborough General",
        "mode": "transit",
        "kind": "suburban",
        "origin": (43.7764, -79.2574),
        "dest": (43.7733, -79.2576),
    },
    {
        "label": "Markham to Scarborough General",
        "mode": "transit",
        "kind": "suburban",
        "origin": (43.8800, -79.2600),
        "dest": (43.7733, -79.2576),
    },
    {
        "label": "Markham to Toronto General",
        "mode": "transit",
        "kind": "suburban",
        "origin": (43.8800, -79.2600),
        "dest": (43.6592, -79.3875),
    },
    {
        "label": "Orangeville to Toronto General",
        "mode": "transit",
        "kind": "far",
        "origin": (43.9200, -80.0970),
        "dest": (43.6592, -79.3875),
    },
    {
        "label": "Algonquin to Toronto General",
        "mode": "transit",
        "kind": "far",
        "origin": (45.5500, -78.3500),
        "dest": (43.6592, -79.3875),
    },
    {
        "label": "Union to Toronto General (walk control)",
        "mode": "walk",
        "kind": "control",
        "origin": (43.6453, -79.3806),
        "dest": (43.6592, -79.3875),
    },
    {
        "label": "Union to Toronto General (drive control)",
        "mode": "drive",
        "kind": "control",
        "origin": (43.6453, -79.3806),
        "dest": (43.6592, -79.3875),
    },
]


def build_params(origin: Coord, dest: Coord, mode: str, key: str) -> dict[str, str]:
    """Build Geoapify Routing API query parameters for a single origin-destination pair."""
    params: dict[str, str] = {
        "waypoints": f"{origin[0]},{origin[1]}|{dest[0]},{dest[1]}",
        "mode": mode,
        "apiKey": key,
    }
    if mode == "transit":
        # Only transit needs instruction_details to expose Transit* vs Walk step types.
        params["details"] = "instruction_details"
    return params


def _haversine_m(p1: Coord, p2: Coord) -> float:
    """Return great-circle distance in metres between two (lat, lng) points."""
    earth_radius_m = 6_371_000.0
    lat1, lon1 = math.radians(p1[0]), math.radians(p1[1])
    lat2, lon2 = math.radians(p2[0]), math.radians(p2[1])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return earth_radius_m * 2.0 * math.asin(min(1.0, math.sqrt(a)))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _extract_endpoints(geometry: Any) -> tuple[Coord, Coord] | None:
    """Extract (start_lat_lng, end_lat_lng) from a GeoJSON LineString or MultiLineString."""
    if not isinstance(geometry, dict):
        return None
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if not isinstance(coords, list) or not coords:
        return None

    if gtype == "LineString":
        first_pt, last_pt = coords[0], coords[-1]
    elif gtype == "MultiLineString":
        non_empty = [line for line in coords if isinstance(line, list) and line]
        if not non_empty:
            return None
        first_pt, last_pt = non_empty[0][0], non_empty[-1][-1]
    else:
        return None

    if (
        not isinstance(first_pt, list)
        or not isinstance(last_pt, list)
        or len(first_pt) < 2
        or len(last_pt) < 2
        or not (_is_number(first_pt[0]) and _is_number(first_pt[1]))
        or not (_is_number(last_pt[0]) and _is_number(last_pt[1]))
    ):
        return None

    # GeoJSON coordinates are [lng, lat]; convert to (lat, lng).
    return (float(first_pt[1]), float(first_pt[0])), (float(last_pt[1]), float(last_pt[0]))


def _extract_step_types(properties: dict[str, Any]) -> list[str]:
    """Collect sorted distinct step type strings across all route legs."""
    step_types: set[str] = set()
    legs = properties.get("legs")
    if not isinstance(legs, list):
        return []
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        steps = leg.get("steps")
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict):
                continue
            instr = step.get("instruction")
            if isinstance(instr, dict) and "type" in instr:
                stype = instr.get("type")
            else:
                stype = step.get("type")
            if isinstance(stype, str) and stype:
                step_types.add(stype)
    return sorted(step_types)


def _base_classification(status: int | None, outcome: str, error_message: str = "") -> dict[str, Any]:
    return {
        "outcome": outcome,
        "status": status,
        "has_transit_step": False,
        "step_types": [],
        "minutes": None,
        "distance_km": None,
        "origin_shift_m": None,
        "dest_shift_m": None,
        "error_message": error_message,
    }


def classify_route(status: int, body: Any, origin: Coord, dest: Coord) -> dict[str, Any]:
    """Classify a Geoapify routing response without performing any network calls."""
    if status == 400:
        msg = body.get("message", "") if isinstance(body, dict) else ""
        return _base_classification(status, "no_route", msg if isinstance(msg, str) else "")

    if status != 200:
        msg = body.get("message", "") if isinstance(body, dict) else ""
        return _base_classification(status, "http_error", msg if isinstance(msg, str) else "")

    if not isinstance(body, dict):
        return _base_classification(status, "unusable")

    features = body.get("features")
    if not isinstance(features, list) or not features or not isinstance(features[0], dict):
        return _base_classification(status, "unusable")

    feature = features[0]
    props = feature.get("properties")
    endpoints = _extract_endpoints(feature.get("geometry"))
    if not isinstance(props, dict) or endpoints is None:
        return _base_classification(status, "unusable")

    time_s = props.get("time")
    dist_m = props.get("distance")
    if not (_is_number(time_s) and _is_number(dist_m)):
        return _base_classification(status, "unusable")

    step_types = _extract_step_types(props)
    has_transit_step = any(stype.startswith("Transit") for stype in step_types)
    outcome = "transit" if has_transit_step else "walking_only"
    route_start, route_end = endpoints

    return {
        "outcome": outcome,
        "status": status,
        "has_transit_step": has_transit_step,
        "step_types": step_types,
        "minutes": round(float(time_s) / 60.0),
        "distance_km": round(float(dist_m) / 1000.0, 1),
        "origin_shift_m": round(_haversine_m(origin, route_start), 1),
        "dest_shift_m": round(_haversine_m(dest, route_end), 1),
        "error_message": "",
    }


def _run_single_call(
    client: httpx.Client,
    item: dict[str, Any],
    params: dict[str, str],
    key: str,
) -> tuple[dict[str, Any], float]:
    """Execute one GET request, time it, and return (classification, elapsed_seconds)."""
    t0 = time.monotonic()
    try:
        resp = client.get(GEOAPIFY_ROUTING_URL, params=params)
        elapsed = round(time.monotonic() - t0, 2)
        try:
            body: Any = resp.json()
        except ValueError:
            body = None
        result = classify_route(resp.status_code, body, item["origin"], item["dest"])
        # Scrub key if an upstream error message ever echoes request parameters.
        if result["error_message"] and key:
            result["error_message"] = result["error_message"].replace(key, "[REDACTED]")
        return result, elapsed
    except httpx.HTTPError as exc:
        elapsed = round(time.monotonic() - t0, 2)
        # Never format str(exc) because httpx errors embed the URL containing apiKey.
        row = _base_classification(None, "network_error", type(exc).__name__)
        return row, elapsed


def _format_cell(value: Any) -> str:
    return "-" if value is None else str(value)


def _print_markdown_table(rows: list[dict[str, Any]]) -> None:
    headers = [
        "label",
        "mode",
        "kind",
        "outcome",
        "minutes",
        "distance_km",
        "origin_shift_m",
        "dest_shift_m",
        "step types",
        "seconds",
    ]
    print("| " + " | ".join(headers) + " |")
    print("| " + " | ".join("---" for _ in headers) + " |")
    for row in rows:
        cells = [
            row["label"],
            row["mode"],
            row["kind"],
            row["outcome"],
            _format_cell(row["minutes"]),
            _format_cell(row["distance_km"]),
            _format_cell(row["origin_shift_m"]),
            _format_cell(row["dest_shift_m"]),
            ", ".join(row["step_types"]) if row["step_types"] else "-",
            f"{row['seconds']:.2f}",
        ]
        print("| " + " | ".join(cells) + " |")


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for dry-run inspection or live Geoapify transit probing."""
    parser = argparse.ArgumentParser(description="Probe Geoapify transit routing around Ontario.")
    parser.add_argument("--dry-run", action="store_true", help="Print the call plan without network access.")
    parser.add_argument("--go", action="store_true", help="Execute live Routing API calls.")
    parser.add_argument("--out", default="d5_results.json", help="Output JSON path (default: d5_results.json).")
    args = parser.parse_args(argv)

    if args.dry_run:
        for item in PLAN:
            print(f"{item['label']} | {item['mode']} | {item['kind']}")
        return 0

    if not args.go:
        print("Refusing live API calls: pass --go to execute or --dry-run to preview.", file=sys.stderr)
        return 2

    key = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not key:
        print("GEOAPIFY_API_KEY environment variable is required with --go.", file=sys.stderr)
        return 2

    rows: list[dict[str, Any]] = []
    calls_made = 0

    with httpx.Client(timeout=15) as client:
        for item in PLAN:
            if calls_made >= MAX_CALLS:
                break
            if calls_made > 0:
                # Pace requests at ~3 req/s to stay safely under Geoapify's 5 req/s free-plan limit.
                time.sleep(0.3)

            params = build_params(item["origin"], item["dest"], item["mode"], key)
            classification, elapsed = _run_single_call(client, item, params, key)
            calls_made += 1
            retried = False

            if (
                item["mode"] == "transit"
                and classification["status"] == 400
                and "details" in classification["error_message"].lower()
                and calls_made < MAX_CALLS
            ):
                # Pace retry under the same 5 req/s rate limit.
                time.sleep(0.3)
                retry_params = {k: v for k, v in params.items() if k != "details"}
                classification, elapsed = _run_single_call(client, item, retry_params, key)
                calls_made += 1
                retried = True

            row: dict[str, Any] = {
                **classification,
                "label": item["label"],
                "mode": item["mode"],
                "kind": item["kind"],
                "seconds": elapsed,
            }
            if retried:
                row["retried_without_details"] = True
            rows.append(row)

    _print_markdown_table(rows)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
