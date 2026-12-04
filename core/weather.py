import json
import logging
import math
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY_FIELDS = (
    "temperature_2m", "precipitation_probability", "precipitation", "weather_code", "wind_speed_10m",
)
ATTRIBUTION = {"name": "Open-Meteo.com", "url": "https://open-meteo.com/"}
USER_AGENT = "UrbanFlow/1.0 (student project)"

STORM_CODES = {95, 96, 99}
FREEZING_CODES = {56, 57, 66, 67}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
DRIZZLE_CODES = {51, 53, 55}
RAIN_CODES = {61, 63, 65, 80, 81, 82}
WET_CODES = DRIZZLE_CODES | RAIN_CODES
FOG_CODES = {45, 48}

WIND_STRONG_KMH = 50
ICE_MAX_TEMP_C = 1


SEVERITY = {"": 0, "wind": 1, "rain": 2, "fog": 3, "snow": 4, "ice": 5, "storm": 6}


class WeatherError(Exception):
    """Прогнозата не може да се добие."""


def classify(code, temp, wind):
    if code in STORM_CODES:
        return "storm"
    if code in FREEZING_CODES:
        return "ice"
    if code in SNOW_CODES:
        return "snow"
    if code in WET_CODES and temp is not None and temp <= ICE_MAX_TEMP_C:
        return "ice"
    if code in FOG_CODES:
        return "fog"
    if code in WET_CODES:
        return "rain"
    if wind is not None and wind >= WIND_STRONG_KMH:
        return "wind"
    return ""


def sky_of(code):
    if code is None:
        return ""
    if code == 0:
        return "clear"
    if code in (1, 2):
        return "partly"
    if code in FOG_CODES:
        return "fog"
    if code in DRIZZLE_CODES or code in (56, 57):
        return "drizzle"
    if code in RAIN_CODES or code in (66, 67):
        return "rain"
    if code in SNOW_CODES:
        return "snow"
    if code in STORM_CODES:
        return "storm"
    return "cloudy"


def is_daylight(lat, lon, when):
    t = when.astimezone(dt_timezone.utc)
    g = 2 * math.pi / 365 * (t.timetuple().tm_yday - 1 + (t.hour - 12) / 24)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                       - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    solar_minutes = t.hour * 60 + t.minute + t.second / 60 + eqtime + 4 * lon
    hour_angle = math.radians(solar_minutes / 4 - 180)
    phi = math.radians(lat)
    cos_zenith = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(hour_angle)
    elevation = 90 - math.degrees(math.acos(max(-1.0, min(1.0, cos_zenith))))
    return elevation > -0.833


def _raw(lat, lon):
    key = f"weather:{lat}:{lon}"
    data = cache.get(key)
    if data is not None:
        return data

    query = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon,
        "hourly": ",".join(HOURLY_FIELDS),
        "timezone": settings.TIME_ZONE,
        "forecast_days": 2,
    })
    req = urllib.request.Request(f"{WEATHER_URL}?{query}", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            hourly = json.load(resp)["hourly"]
        data = {name: list(hourly[name]) for name in ("time",) + HOURLY_FIELDS}
        if len({len(v) for v in data.values()}) != 1:
            raise ValueError("неусогласени должини")
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
        logger.warning("Open-Meteo не одговара")
        raise WeatherError("недостапна") from e

    cache.set(key, data, settings.WEATHER_CACHE_SECONDS)
    return data


def forecast(lat, lon, now=None):
    lat, lon = round(float(lat), 2), round(float(lon), 2)
    raw = _raw(lat, lon)
    local = timezone.localtime(now)
    try:
        start = raw["time"].index(local.strftime("%Y-%m-%dT%H:00"))
    except ValueError as e:
        raise WeatherError("застарена прогноза") from e

    hours = []
    for i in range(start, min(start + settings.WEATHER_HOURS_AHEAD, len(raw["time"]))):
        code, temp, wind = raw["weather_code"][i], raw["temperature_2m"][i], raw["wind_speed_10m"][i]
        kind = classify(code, temp, wind)
        middle = timezone.make_aware(datetime.strptime(raw["time"][i], "%Y-%m-%dT%H:%M")) + timedelta(minutes=30)
        hours.append({
            "time": raw["time"][i][11:16],
            "temp": temp,
            "pop": raw["precipitation_probability"][i],
            "precip": raw["precipitation"][i],
            "wind": wind,
            "code": code,
            "sky": sky_of(code),
            "is_day": is_daylight(lat, lon, middle),
            "kind": kind,
            "severity": SEVERITY[kind],
        })
    return {"lat": lat, "lon": lon, "minute": local.minute, "hours": hours, "attribution": ATTRIBUTION}
