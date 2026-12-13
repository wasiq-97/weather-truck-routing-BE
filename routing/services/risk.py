"""Weather risk rules from the assessment (thresholds + load rules)."""
from typing import NamedTuple

LEVELS = ["Low", "Moderate", "High", "Severe", "No Travel"]
LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = range(5)

# Each step is (boundary, inclusive). A reading moves up one level for every boundary it reaches.
WIND_STEPS = [(25, True), (35, True), (45, True), (55, True)]          # mph
RAIN_STEPS = [(0.10, True), (0.25, False), (0.50, False), (1.00, False)]  # in/hr
SNOW_STEPS = [(0.5, True), (1.0, False), (2.0, False), (3.0, False)]      # in/hr


class Conditions(NamedTuple):
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float


def _level(value, steps):
    return sum(1 for bound, inclusive in steps if (value >= bound if inclusive else value > bound))


def classify(conditions, load_lb):
    """Return (level, driver) where driver is the factor that set the level (None when Low)."""
    scores = {
        "wind": _level(conditions.wind_mph, WIND_STEPS),
        "rain": _level(conditions.rain_in_hr, RAIN_STEPS),
        "snow": _level(conditions.snow_in_hr, SNOW_STEPS),
    }

    # Load rules make wind more dangerous for heavy trucks.
    wind = conditions.wind_mph
    if 45 <= wind < 55 and load_lb > 30_000:
        scores["wind"] = NO_TRAVEL
    elif 35 <= wind < 45 and load_lb > 40_000:
        scores["wind"] = max(scores["wind"], SEVERE)

    driver = max(scores, key=scores.get)
    level = scores[driver]
    return level, (driver if level > LOW else None)
