"""Приближни координати од OpenStreetMap (Nominatim).

Податоци © OpenStreetMap contributors (лиценца ODbL). Политика на Nominatim: валиден User-Agent и најмногу 1 барање во секунда.
Се користи само при еднократен увоз на камери (`import_cameras`), не при работа на сајтот.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import geo

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "UrbanFlow/1.0 (student project)"
MIN_INTERVAL = 1.1   # секунди меѓу барањата


def pause():
    time.sleep(MIN_INTERVAL)


def lookup(query):
    """(lat, lon, име) за првиот резултат во Македонија, или None."""
    params = urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "mk"})
    req = urllib.request.Request(f"{NOMINATIM_URL}?{params}", headers={"User-Agent": USER_AGENT, "Accept-Language": "mk,en"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.load(resp)
        first = data[0]
        lat, lon = float(first["lat"]), float(first["lon"])
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    if not geo.in_macedonia(lat, lon):
        return None
    return lat, lon, str(first.get("display_name", ""))


def lookup_first(queries):
    """Ги пробува барањата по ред (со пауза меѓу нив) и го враќа првиот резултат."""
    for i, query in enumerate(queries):
        if i:
            pause()
        found = lookup(query)
        if found:
            return found
    return None
