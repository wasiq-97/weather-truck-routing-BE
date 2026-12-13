"""Small geometry helpers. All points are (lat, lon) tuples; distances are in miles."""
import math
from bisect import bisect_left

EARTH_RADIUS_MI = 3958.8
METERS_PER_MILE = 1609.344


def haversine_mi(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h))


def thin_path(path, total_miles, max_points=2000):
    """Drop vertices that are closer together than needed, to keep API payloads small."""
    step = max(total_miles / max_points, 0.02)
    kept = [path[0]]
    for point in path[1:-1]:
        if haversine_mi(kept[-1], point) >= step:
            kept.append(point)
    kept.append(path[-1])
    return kept


def cumulative_miles(path, total_miles):
    """Distance from the start at every vertex, rescaled to the real road distance."""
    cumulative = [0.0]
    for a, b in zip(path, path[1:]):
        cumulative.append(cumulative[-1] + haversine_mi(a, b))
    scale = total_miles / cumulative[-1] if cumulative[-1] else 1
    return [d * scale for d in cumulative]


def point_at(path, cumulative, mile):
    """Interpolate the (lat, lon) located `mile` miles along the path."""
    i = bisect_left(cumulative, mile)
    if i <= 0:
        return path[0]
    if i >= len(path):
        return path[-1]
    span = cumulative[i] - cumulative[i - 1]
    t = (mile - cumulative[i - 1]) / span if span else 0
    (lat1, lon1), (lat2, lon2) = path[i - 1], path[i]
    return lat1 + (lat2 - lat1) * t, lon1 + (lon2 - lon1) * t


def sample_miles(total_miles, interval):
    """Mile markers 0, interval, 2*interval ... plus the final destination."""
    marks, mile = [], 0.0
    while mile < total_miles:
        marks.append(mile)
        mile += interval
    marks.append(total_miles)
    return marks


def offset_midpoint(a, b, fraction):
    """A point beside the midpoint of a->b, pushed sideways by `fraction` of the trip length.

    Used to force the router onto a different road when it returns too few alternatives.
    """
    mid_lat, mid_lon = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    k = math.cos(math.radians(mid_lat))
    dx, dy = (b[1] - a[1]) * k, b[0] - a[0]
    return mid_lat + dx * fraction, mid_lon + (-dy * fraction) / k
