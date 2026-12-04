import hashlib
import logging
import urllib.error
import urllib.request

from django.conf import settings
from django.core.cache import cache
from django.urls import reverse

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
USER_AGENT = "UrbanFlow/1.0 (student project)"
FAIL_MEMORY_SECONDS = 20



class CameraImageError(Exception):
    """Сликата од камерата не може да се добие (недостапна, преголема или не е слика)."""

def image_for(camera):
    if not camera.image_url:
        return ""
    if camera.use_proxy:
        return reverse("camera_image", args=[camera.pk])
    return camera.image_url

def camera_json(camera):
    feeds = camera.feed_list or []

    return {
        "id": camera.id,
        "name": camera.name,
        "lat": camera.lat,
        "lon": camera.lon,
        "page_url": camera.page_url,
        "image": image_for(camera),
        "stream": feeds[0]["stream"] if feeds else "",
        "feeds": feeds,
    }


def _key(prefix, camera):
    digest = hashlib.sha1(camera.image_url.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}:{camera.pk}:{digest}"


def fetch_image(camera):
    key = _key("camera-img", camera)
    cached = cache.get(key)
    if cached:
        return cached
    fail_key = _key("camera-img-fail", camera)
    if cache.get(fail_key):
        raise CameraImageError("неодамна неуспешно")

    max_bytes = settings.CAMERA_IMAGE_MAX_BYTES
    req = urllib.request.Request(camera.image_url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            body = resp.read(max_bytes + 1)
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.warning("Камера %s: сликата не е достапна", camera.pk)
        cache.set(fail_key, 1, FAIL_MEMORY_SECONDS)
        raise CameraImageError("недостапна") from e

    if ctype not in ALLOWED_IMAGE_TYPES or not body or len(body) > max_bytes:
        logger.warning("Камера %s: одговорот не е прифатлива слика", camera.pk)
        cache.set(fail_key, 1, FAIL_MEMORY_SECONDS)
        raise CameraImageError("не е слика")

    cache.set(key, (body, ctype), settings.CAMERA_IMAGE_CACHE_SECONDS)
    return body, ctype
