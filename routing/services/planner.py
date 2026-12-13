"""Orchestrates a trip plan: routes -> checkpoints -> weather -> risk -> recommendation."""
from datetime import datetime, timedelta, timezone

from .errors import PlannerError
from .geo import cumulative_miles, point_at, sample_miles
from .ors import get_routes
from .risk import HIGH, LEVELS, NO_TRAVEL, SEVERE, classify
from .weather import fetch_forecasts, forecast_key

HEAT_INTERVAL_MI = 25   # spacing of heatmap sample points along each route
HEAT_HOURS = 48         # heatmap slider range (hours after departure)
MAX_FORECAST_DAYS = 14  # Open-Meteo forecasts reach ~16 days ahead
CRITERIA = ["No Travel miles", "Severe miles", "High miles", "average risk", "travel time"]


def plan_trip(origin, destination, departure, load_weight_lb, interval_miles):
    departure = departure.astimezone(timezone.utc)
    if departure > datetime.now(timezone.utc) + timedelta(days=MAX_FORECAST_DAYS):
        raise PlannerError(f"Departure must be within the next {MAX_FORECAST_DAYS} days (forecast range).")

    start, end = dict(origin), dict(destination)
    routes = get_routes(start, end)

    for route in routes:
        route["cumulative"] = cumulative_miles(route["path"], route["distance_mi"])
        route["checkpoint_points"] = _locate(route, interval_miles)
        route["heat_points"] = _locate(route, HEAT_INTERVAL_MI)

    all_points = [
        (lat, lon)
        for route in routes
        for _, lat, lon in route["checkpoint_points"] + route["heat_points"]
    ]
    longest_trip = max(route["duration_h"] for route in routes)
    forecasts = fetch_forecasts(all_points, *_forecast_window(departure, longest_trip))

    results = [
        _route_result(index, route, departure, load_weight_lb, forecasts)
        for index, route in enumerate(routes)
    ]
    best = _recommend(results)

    return {
        "origin": start,
        "destination": end,
        "departure": departure.isoformat(),
        "load_weight_lb": load_weight_lb,
        "interval_miles": interval_miles,
        "recommended_route_id": best["id"],
        "routes": results,
        "heatmap": _heatmap(routes, departure, load_weight_lb, forecasts),
    }


def _locate(route, interval):
    """[(mile, lat, lon)] at every `interval` miles along the route, ending at the destination."""
    return [
        (mile, *point_at(route["path"], route["cumulative"], mile))
        for mile in sample_miles(route["distance_mi"], interval)
    ]


def _forecast_window(departure, trip_hours):
    end = departure + timedelta(hours=max(HEAT_HOURS, trip_hours))
    last_available = datetime.now(timezone.utc).date() + timedelta(days=15)
    return departure.date(), min(end.date(), last_available)


def _route_result(index, route, departure, load_lb, forecasts):
    total_mi, total_h = route["distance_mi"], route["duration_h"]
    checkpoints = []
    for mile, lat, lon in route["checkpoint_points"]:
        # ETA assumes a constant average speed over the whole route.
        eta = departure + timedelta(hours=total_h * mile / total_mi)
        conditions = forecasts[forecast_key(lat, lon)].at(eta)
        level, driver = classify(conditions, load_lb)
        checkpoints.append({
            "mile": round(mile, 1),
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "eta": eta.isoformat(),
            "wind_mph": round(conditions.wind_mph, 1),
            "rain_in_hr": round(conditions.rain_in_hr, 2),
            "snow_in_hr": round(conditions.snow_in_hr, 2),
            "level": level,
            "driver": driver,
        })

    miles_by_level = _miles_by_level(checkpoints, total_mi)
    return {
        "id": f"route-{index + 1}",
        "name": f"Route {chr(65 + index)}",
        "distance_mi": round(total_mi, 1),
        "duration_h": round(total_h, 2),
        "arrival": (departure + timedelta(hours=total_h)).isoformat(),
        "geometry": [[round(lat, 5), round(lon, 5)] for lat, lon in route["path"]],
        "checkpoints": checkpoints,
        "summary": {
            "miles_by_level": [round(m, 1) for m in miles_by_level],
            "avg_risk": round(sum(level * m for level, m in enumerate(miles_by_level)) / total_mi, 2),
            "worst_level": max(c["level"] for c in checkpoints),
        },
        "recommended": False,
        "reason": "",
    }


def _miles_by_level(checkpoints, total_mi):
    """Give each checkpoint the stretch of road halfway to its neighbours and total it per level."""
    miles = [0.0] * len(LEVELS)
    marks = [c["mile"] for c in checkpoints]
    for i, checkpoint in enumerate(checkpoints):
        lower = 0 if i == 0 else (marks[i - 1] + marks[i]) / 2
        upper = total_mi if i == len(marks) - 1 else (marks[i] + marks[i + 1]) / 2
        miles[checkpoint["level"]] += max(upper - lower, 0)
    return miles


def _rank_values(route):
    """Lower is better, compared left to right (see CRITERIA)."""
    miles = route["summary"]["miles_by_level"]
    return (miles[NO_TRAVEL], miles[SEVERE], miles[HIGH], route["summary"]["avg_risk"], route["duration_h"])


def _recommend(results):
    """Rank routes by: fewest No Travel, Severe, High miles -> lowest average risk -> fastest."""
    ranked = sorted(results, key=_rank_values)
    best = ranked[0]
    best["recommended"] = True
    best["reason"] = _reason(best, ranked[1] if len(ranked) > 1 else None)
    return best


def _reason(best, runner_up):
    if runner_up is None:
        return "Only route available."
    for name, a, b in zip(CRITERIA, _rank_values(best), _rank_values(runner_up)):
        if a != b:
            unit = "h" if name == "travel time" else ("" if name == "average risk" else " mi")
            return f"Lower {name} than {runner_up['name']} ({a:g}{unit} vs {b:g}{unit})."
    return "Equivalent to the other routes."


def _heatmap(routes, departure, load_lb, forecasts):
    """Risk level at every sample point for each of the next 48 hours (index = hours after departure)."""
    points = {}
    for route in routes:
        for _, lat, lon in route["heat_points"]:
            key = forecast_key(lat, lon)
            if key in points:
                continue
            forecast = forecasts[key]
            levels = [
                classify(forecast.at(departure + timedelta(hours=h)), load_lb)[0]
                for h in range(HEAT_HOURS + 1)
            ]
            points[key] = {"lat": key[0], "lon": key[1], "levels": levels}
    return {"hours": HEAT_HOURS, "points": list(points.values())}
