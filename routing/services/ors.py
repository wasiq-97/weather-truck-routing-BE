"""OpenRouteService client: location autocomplete and truck (HGV) routes with alternatives."""
import hashlib

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import PlannerError
from .geo import METERS_PER_MILE, offset_midpoint, thin_path

# api.openrouteservice.org was shut down (HTTP 410); HeiGIT hosts the same APIs.
ORS_URL = "https://api.heigit.org/openrouteservice"
GEOCODE_URL = "https://api.heigit.org/pelias/v1"
TIMEOUT = 30
TARGET_ROUTES = 3
# Sideways pushes (fraction of trip length) used when the router returns < 3 alternatives.
VIA_OFFSETS = (0.12, -0.12, 0.25, -0.25)
# Only specific places: no countries or regions, which cannot be snapped to a road.
SUGGEST_LAYERS = "venue,address,street,neighbourhood,borough,localadmin,locality,county"
SUGGESTION_COUNT = 6
SUGGESTION_CACHE_SECONDS = 3600


def _api_key():
    if not settings.ORS_API_KEY:
        raise PlannerError("ORS_API_KEY is not configured on the server.", 500)
    return settings.ORS_API_KEY


def _call(method, path, *, base=ORS_URL, **kwargs):
    try:
        response = requests.request(method, base + path, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as exc:
        raise PlannerError("Could not reach OpenRouteService (network error).", 502) from None
    if response.status_code in (401, 403):
        raise PlannerError("OpenRouteService rejected the API key.", 502)
    if response.status_code == 429:
        raise PlannerError("OpenRouteService rate limit reached. Try again shortly.", 429)
    if not response.ok:
        raise PlannerError(f"OpenRouteService: {_error_detail(response)}", 502)
    return response.json()


def _error_detail(response):
    """Pull the human-readable reason out of an ORS error body."""
    try:
        error = response.json().get("error")
        message = error.get("message") if isinstance(error, dict) else error
    except ValueError:
        message = None
    return (message or f"request failed (HTTP {response.status_code})")[:250]


def autocomplete(text):
    """Location suggestions [{label, lat, lon}] for what the user has typed so far."""
    cache_key = "geo:" + hashlib.md5(text.strip().lower().encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    data = _call("GET", "/autocomplete", base=GEOCODE_URL, params={
        "api_key": _api_key(), "text": text, "size": SUGGESTION_COUNT, "layers": SUGGEST_LAYERS,
    })
    results, seen = [], set()
    for feature in data.get("features", []):
        label = feature["properties"]["label"]
        if label in seen:
            continue
        seen.add(label)
        lon, lat = feature["geometry"]["coordinates"][:2]
        results.append({"label": label, "lat": lat, "lon": lon})
    cache.set(cache_key, results, SUGGESTION_CACHE_SECONDS)
    return results


def _directions(coordinates, **extra):
    body = {"coordinates": coordinates, "instructions": False, **extra}
    data = _call("POST", "/v2/directions/driving-hgv/geojson", json=body, headers={"Authorization": _api_key()})
    routes = []
    for feature in data["features"]:
        summary = feature["properties"]["summary"]
        miles = summary["distance"] / METERS_PER_MILE
        path = [(c[1], c[0]) for c in feature["geometry"]["coordinates"]]
        routes.append({
            "path": thin_path(path, miles),
            "distance_mi": miles,
            "duration_h": summary["duration"] / 3600,
        })
    return routes


def _is_duplicate(route, others):
    return any(
        abs(route["distance_mi"] - o["distance_mi"]) < 0.005 * o["distance_mi"]
        and abs(route["duration_h"] - o["duration_h"]) < 0.005 * o["duration_h"]
        for o in others
    )


def get_routes(origin, destination):
    """Up to three distinct truck routes, fastest first."""
    start = [origin["lon"], origin["lat"]]
    end = [destination["lon"], destination["lat"]]
    routes, first_error = [], None

    # 1) Ask the router for alternatives directly (the public API limits this to shorter trips).
    try:
        routes = _directions(
            [start, end],
            alternative_routes={"target_count": TARGET_ROUTES, "share_factor": 0.6, "weight_factor": 1.6},
        )
    except PlannerError as exc:
        first_error = exc

    # 2) Fall back to routing via a waypoint beside the midpoint to force different roads.
    for fraction in VIA_OFFSETS:
        if len(routes) >= TARGET_ROUTES:
            break
        via = offset_midpoint((origin["lat"], origin["lon"]), (destination["lat"], destination["lon"]), fraction)
        try:
            candidates = _directions([start, [via[1], via[0]], end], radiuses=[-1, -1, -1])
        except PlannerError as exc:
            first_error = first_error or exc
            continue
        routes += [r for r in candidates if not _is_duplicate(r, routes)]

    if not routes:
        raise first_error or PlannerError("No route found between those locations.", 404)
    return sorted(routes, key=lambda r: r["duration_h"])[:TARGET_ROUTES]
