import hashlib

from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _


def client_ip(request):
    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.META.get("REMOTE_ADDR", "")


def _key(prefix, *parts):
    raw = "|".join(str(p).lower() for p in parts)
    return f"{prefix}:{hashlib.sha256(raw.encode()).hexdigest()[:32]}"


def count(prefix, *ident):
    return cache.get(_key(prefix, *ident), 0)


def hit(prefix, *ident, window):
    key = _key(prefix, *ident)
    cache.add(key, 0, window)
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        return 1


def reset(prefix, *ident):
    cache.delete(_key(prefix, *ident))


def route_rate_limited(request):
    limit = getattr(settings, "ROUTE_REQUESTS_PER_MINUTE", 40)
    return hit("route-rate", client_ip(request), window=60) > limit


class _LockedLoginForm(AuthenticationForm):

    def clean(self):
        raise ValidationError(
            _("Премногу неуспешни обиди за најава. Обиди се повторно по неколку минути."), code="locked",
        )


class ThrottledLoginView(LoginView):

    def _ident(self):
        username = (self.request.POST.get("username") or "").strip()
        return client_ip(self.request), username

    def _locked(self):
        return count("login-fail", *self._ident()) >= settings.LOGIN_MAX_ATTEMPTS

    def post(self, request, *args, **kwargs):
        self.request = request
        if self._locked():
            form = _LockedLoginForm(request, data=request.POST)
            self._was_locked = True
            return self.form_invalid(form)
        self._was_locked = False
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        if not getattr(self, "_was_locked", False):
            hit("login-fail", *self._ident(), window=settings.LOGIN_LOCKOUT_SECONDS)
        return super().form_invalid(form)

    def form_valid(self, form):
        reset("login-fail", *self._ident())
        return super().form_valid(form)


def weather_rate_limited(request):
    limit = getattr(settings, "WEATHER_REQUESTS_PER_MINUTE", 60)
    return hit("weather-rate", client_ip(request), window=60) > limit


def camera_rate_limited(request):
    limit = getattr(settings, "CAMERA_REQUESTS_PER_MINUTE", 120)
    return hit("camera-rate", client_ip(request), window=60) > limit
