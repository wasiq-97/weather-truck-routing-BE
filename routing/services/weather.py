"""Open-Meteo client. Fetches hourly wind, rain and snow for many points in a few requests."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone

import requests
from django.core.cache import cache

from .errors import PlannerError
from .risk import Conditions

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_FIELDS = "wind_speed_10m,rain,showers,snowfall"
BATCH_SIZE = 50
CACHE_SECONDS = 600
TIMEOUT = 30


@dataclass
class Forecast:
    start: datetime  # UTC time of the first hourly value
    wind: list
    rain: list
    snow: list

    def at(self, when):
        """Conditions for the hour nearest to `when`. Missing data is treated as calm weather."""
        index = round((when - self.start).total_seconds() / 3600)
        if not 0 <= index < len(self.wind):
            return Conditions(0, 0, 0)
        return Conditions(self.wind[index] or 0, self.rain[index] or 0, self.snow[index] or 0)


def forecast_key(lat, lon):
    """Round to ~1 km so nearby checkpoints share one forecast."""
    return round(lat, 2), round(lon, 2)


def _parse(location):
    hourly = location["hourly"]
    start = datetime.fromisoformat(hourly["time"][0]).replace(tzinfo=timezone.utc)
    rain = [(r or 0) + (s or 0) for r, s in zip(hourly["rain"], hourly["showers"])]
    return Forecast(start, hourly["wind_speed_10m"], rain, hourly["snowfall"])


def _request_batch(batch, start_date, end_date):
    params = {
        "latitude": ",".join(str(lat) for lat, _ in batch),
        "longitude": ",".join(str(lon) for _, lon in batch),
        "hourly": HOURLY_FIELDS,
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",  # also switches snowfall to inches
        "timezone": "UTC",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
    }
    try:
        response = requests.get(FORECAST_URL, params=params, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise PlannerError("Could not reach the weather service (network error).", 502) from None
    if not response.ok:
        raise PlannerError("The weather service rejected the request (rate limit or date range).", 502)
    data = response.json()
    return data if isinstance(data, list) else [data]


def _cache_key(key, start_date, end_date):
    return f"wx:{key[0]}:{key[1]}:{start_date}:{end_date}"


def fetch_forecasts(points, start_date, end_date):
    """Return {forecast_key: Forecast} for every (lat, lon) in `points`."""
    keys = sorted({forecast_key(*p) for p in points})
    forecasts, missing = {}, []
    for key in keys:
        cached = cache.get(_cache_key(key, start_date, end_date))
        if cached:
            forecasts[key] = cached
        else:
            missing.append(key)

    batches = [missing[i:i + BATCH_SIZE] for i in range(0, len(missing), BATCH_SIZE)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda b: _request_batch(b, start_date, end_date), batches))

    for batch, locations in zip(batches, responses):
        for key, location in zip(batch, locations):
            forecasts[key] = _parse(location)
            cache.set(_cache_key(key, start_date, end_date), forecasts[key], CACHE_SECONDS)
    return forecasts
