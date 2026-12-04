import json
import logging
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import cameras, geo, roles, security, services, weather
from .forms import ProfileForm, ReportForm, SignUpForm
from .models import Camera, Profile, Report, ReportConfirmation
from .timeago import time_ago

User = get_user_model()
logger = logging.getLogger(__name__)


def home(request):
    incidents = Report.objects.exclude(status="resolved")[:4]
    return render(request, "core/landing.html", {"incidents": incidents})


def trip(request):
    return render(request, "core/trip.html")


def parkings(request):
    return render(request, "core/parking.html")


@login_required
def profile(request):
    prof, _created = Profile.objects.get_or_create(user=request.user)
    user = request.user
    form = ProfileForm(request.POST or None, request.FILES or None, user=user,
                       initial={"full_name": user.get_full_name(), "email": user.email})
    if request.method == "POST" and form.is_valid():
        parts = form.cleaned_data["full_name"].split(None, 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ""
        user.email = form.cleaned_data["email"]
        user.save()
        photo = form.cleaned_data.get("photo")
        if form.cleaned_data.get("remove_photo") and prof.photo:
            prof.photo.delete(save=False)
            prof.photo = ""
        if photo:
            if prof.photo:
                prof.photo.delete(save=False)
            prof.photo = photo
        prof.save()
        messages.success(request, _("Профилот е ажуриран."))
        return redirect("profile")
    return render(request, "core/profile.html", {"form": form, "profile": prof})


def signup(request):
    ip = security.client_ip(request)
    limit = settings.SIGNUPS_PER_HOUR_PER_IP
    if request.method == "POST" and security.count("signup", ip) >= limit:
        messages.error(request, _("Премногу регистрации од оваа адреса. Обиди се повторно подоцна."))
        return render(request, "registration/signup.html", {"form": SignUpForm()})
    form = SignUpForm(request.POST or None)
    if form.is_valid():
        user = form.save()
        security.hit("signup", ip, window=3600)
        login(request, user)
        return redirect("home")
    return render(request, "registration/signup.html", {"form": form})


def _report_json(r):
    n_confirm = getattr(r, "n_confirm", None)
    if n_confirm is None:
        n_confirm = r.confirmations.count()
    return {
        "id": r.id, "title": r.title, "place": r.place, "status": str(r.get_status_display()),
        "status_code": r.status, "lat": r.lat, "lon": r.lon, "ago": time_ago(r.created_at),
        "urgency": urgency_of(r), "confirmations": n_confirm,
        "photo": r.photo.url if r.photo else "",
    }


def _with_confirmations(qs):
    return qs.annotate(n_confirm=Count("confirmations", distinct=True))


def _reports_limit_reached(user):
    if user.is_staff:
        return False
    since = timezone.now() - timedelta(hours=1)
    return Report.objects.filter(reporter=user, created_at__gte=since).count() >= settings.REPORTS_PER_HOUR


DUPLICATE_RADIUS_M = 150
DUPLICATE_DAYS = 7


def _distance_m(lat1, lon1, lat2, lon2):
    return int(geo.haversine_m(lat1, lon1, lat2, lon2))


def _find_similar_report(lat, lon):
    since = timezone.now() - timedelta(days=DUPLICATE_DAYS)
    candidates = Report.objects.exclude(status="resolved").filter(
        created_at__gte=since,
        lat__range=(lat - 0.003, lat + 0.003),
        lon__range=(lon - 0.004, lon + 0.004),
    )
    best, best_d = None, None
    for r in candidates:
        d = _distance_m(lat, lon, r.lat, r.lon)
        if d <= DUPLICATE_RADIUS_M and (best_d is None or d < best_d):
            best, best_d = r, d
    return best, best_d


_URGENT_HIGH = re.compile(
    r"\b(судир|незгод|сообраќајк|поплав|одрон|пожар|блокира|затворен|опасн|итн|срушен|урнат|повреден|жртв|експлозиј)",
    re.IGNORECASE,
)
_URGENT_MEDIUM = re.compile(
    r"\b(дупк|оштет|пукнат|семафор|расипан|не работи|лизга|лед|снег|магла|колона|гужва|истек|падна)",
    re.IGNORECASE,
)


def urgency_of(report):
    text = f"{report.title} {report.description}"
    if _URGENT_HIGH.search(text):
        return "high"
    if _URGENT_MEDIUM.search(text):
        return "medium"
    return ""


def _reports_page(request, form, editing=None, similar=None, similar_dist=None, photo_lost=False, open_form=False):
    status = request.GET.get("status", "")
    qs = _with_confirmations(Report.objects.select_related("reporter")).prefetch_related("history__changed_by")
    user_filter = None
    uid = request.GET.get("user", "")
    if request.user.is_staff and uid.isdigit():
        user_filter = User.objects.filter(pk=uid).first()
        if user_filter:
            qs = qs.filter(reporter=user_filter)
    if status in dict(Report.STATUSES):
        qs = qs.filter(status=status)

    items = list(qs[:60])
    confirmed_ids = set()
    if request.user.is_authenticated and items:
        confirmed_ids = set(ReportConfirmation.objects.filter(user=request.user, report__in=items)
                            .values_list("report_id", flat=True))
    for r in items:
        r.is_mine = request.user.is_authenticated and r.reporter_id == request.user.id
        r.can_delete = request.user.is_authenticated and (r.is_mine or request.user.is_staff)
        r.can_edit = r.is_mine and r.status != "resolved"
        r.can_manage = request.user.is_staff
        r.urgency = urgency_of(r) if request.user.is_staff else ""
        r.confirmed_by_me = r.id in confirmed_ids
        r.can_confirm = (request.user.is_authenticated and not r.is_mine and r.status != "resolved"
                         and not r.confirmed_by_me)

    return render(request, "core/reports.html", {
        "form": form, "items": items, "status": status, "statuses": Report.STATUSES, "user_filter": user_filter,
        "form_open": open_form or editing is not None,
        "editing": editing,
        "dup_confirm": similar is not None, "similar": similar, "similar_dist": similar_dist,
        "can_confirm_similar": bool(similar) and similar.reporter_id != request.user.id,
        "photo_lost": photo_lost,
        "map_data": [_report_json(r) for r in _with_confirmations(Report.objects.exclude(status="resolved"))],
    })


def reports(request):
    similar = similar_dist = None
    photo_lost = False
    editing = None
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect(f"{settings.LOGIN_URL}?next={request.path}")
        form = ReportForm(request.POST, request.FILES)
        if _reports_limit_reached(request.user):
            messages.error(request, _("Можеш да испратиш најмногу %(n)d пријави на час. Обиди се повторно подоцна.") % {"n": settings.REPORTS_PER_HOUR})
        elif form.is_valid():
            found, dist = _find_similar_report(form.cleaned_data["lat"], form.cleaned_data["lon"])
            if found and request.POST.get("confirm_duplicate") != "1":
                similar, similar_dist = found, dist
                photo_lost = bool(request.FILES.get("photo"))
            else:
                report = form.save(commit=False)
                report.reporter = request.user
                report.save()
                messages.success(request, _("Пријавата е испратена."))
                return redirect("reports")
        return _reports_page(request, form, similar=similar, similar_dist=similar_dist,
                             photo_lost=photo_lost, open_form=True)

    edit_id = request.GET.get("edit", "")
    if edit_id.isdigit() and request.user.is_authenticated:
        editing = Report.objects.filter(pk=edit_id, reporter=request.user).exclude(status="resolved").first()
    form = ReportForm(instance=editing) if editing else ReportForm()
    return _reports_page(request, form, editing=editing)


@login_required
def edit_report(request, pk):
    report = get_object_or_404(Report, pk=pk)
    if report.reporter_id != request.user.id:
        messages.error(request, _("Можеш да менуваш само свои пријави."))
        return redirect("reports")
    if report.status == "resolved":
        messages.error(request, _("Решена пријава не може да се менува."))
        return redirect("reports")
    if request.method != "POST":
        return redirect(f"{reverse('reports')}?edit={pk}")

    old_photo, old_lat, old_lon = report.photo.name, report.lat, report.lon
    form = ReportForm(request.POST, request.FILES, instance=report)
    if not form.is_valid():
        fresh = Report.objects.get(pk=pk)
        return _reports_page(request, form, editing=fresh)

    report = form.save(commit=False)
    report.edited_at = timezone.now()
    report.save()
    if old_photo and report.photo.name != old_photo:
        report.photo.storage.delete(old_photo)
    if _distance_m(old_lat, old_lon, report.lat, report.lon) > DUPLICATE_RADIUS_M:
        report.confirmations.all().delete()
        messages.info(request, _("Локацијата е преместена, па претходните потврди се избришани."))
    messages.success(request, _("Пријавата е изменета."))
    return redirect(f"{reverse('reports')}#r{pk}")


@login_required
@require_POST
def delete_report(request, pk):
    report = get_object_or_404(Report, pk=pk)
    if report.reporter_id == request.user.id or request.user.is_staff:
        report.delete()
        messages.success(request, _("Пријавата е избришана."))
    else:
        messages.error(request, _("Можеш да бришеш само свои пријави."))
    return redirect("reports")


@login_required
@require_POST
def set_report_status(request, pk):
    report = get_object_or_404(Report, pk=pk)
    new_status = request.POST.get("status", "")
    if not request.user.is_staff:
        messages.error(request, _("Само модератор или администратор може да го менува статусот."))
    elif new_status not in dict(Report.STATUSES):
        messages.error(request, _("Невалиден статус."))
    elif services.change_status(report, new_status, request.user, request.POST.get("note", "")) is None:
        messages.info(request, _("Пријавата веќе го има тој статус."))
    else:
        messages.success(request, _("Статусот е променет."))
    return redirect(f"{reverse('reports')}#r{pk}")


@login_required
@require_POST
def confirm_report(request, pk):
    report = get_object_or_404(Report, pk=pk)
    result = services.confirm_report(report, request.user)
    if result == services.CONFIRM_OK:
        messages.success(request, _("Благодариме, потврдата е зачувана."))
    elif result == services.CONFIRM_OWN:
        messages.error(request, _("Не можеш да потврдиш своја пријава."))
    elif result == services.CONFIRM_DUPLICATE:
        messages.info(request, _("Веќе си ја потврдил оваа пријава."))
    else:
        messages.error(request, _("Решена пријава не може да се потврдува."))
    return redirect(f"{reverse('reports')}#r{pk}")


@login_required
@require_POST
def remove_report_photo(request, pk):
    report = get_object_or_404(Report, pk=pk)
    if not request.user.is_staff:
        messages.error(request, _("Само модератор или администратор може да ја тргне сликата."))
    elif report.photo:
        report.photo.delete(save=False)
        report.photo = ""
        report.save(update_fields=["photo"])
        messages.success(request, _("Сликата е тргната."))
    return redirect(f"{reverse('reports')}#r{pk}")


@login_required
def users_list(request):
    if not request.user.is_superuser:
        messages.error(request, _("Оваа страна е само за администратор."))
        return redirect("reports")
    q = request.GET.get("q", "").strip()
    sort = request.GET.get("sort", "reports")
    qs = User.objects.annotate(
        n_reports=Count("reports", distinct=True),
        n_active=Count("reports", filter=~Q(reports__status="resolved"), distinct=True),
    )
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q))
    order = {"reports": ("-n_reports", "username"), "name": ("first_name", "last_name", "username"), "joined": ("-date_joined",)}
    qs = qs.order_by(*order.get(sort, order["reports"]))
    people = list(qs)
    for p in people:
        p.role = roles.role_of(p)
    return render(request, "core/users.html", {
        "people": people, "q": q, "sort": sort,
        "total_users": User.objects.count(), "total_reports": Report.objects.count(),
    })


@login_required
@require_POST
def set_role(request, pk):
    if not request.user.is_superuser:
        messages.error(request, _("Само главен администратор може да менува улоги."))
        return redirect("users")
    target = get_object_or_404(User, pk=pk)
    new_role = request.POST.get("role", "")
    if target.pk == request.user.pk:
        messages.error(request, _("Не можеш да ја промениш својата улога."))
    elif new_role not in roles.ROLES:
        messages.error(request, _("Невалидна улога."))
    elif roles.role_of(target) == new_role:
        messages.info(request, _("Корисникот веќе ја има таа улога."))
    else:
        roles.set_role(target, new_role)
        messages.success(request, _("Улогата е променета."))
    return redirect("users")


def api_reports(request):
    return JsonResponse([_report_json(r) for r in _with_confirmations(Report.objects.exclude(status="resolved"))], safe=False)


ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
MK_LAT, MK_LON = (40.8, 42.4), (20.4, 23.1)


def _in_macedonia(lat, lon):
    return MK_LAT[0] <= lat <= MK_LAT[1] and MK_LON[0] <= lon <= MK_LON[1]


def _seconds(value):
    try:
        return int(float(str(value).rstrip("s")))
    except (TypeError, ValueError):
        return 0


def _nearby_reports(points):
    if len(points) < 2:
        return []
    radius = settings.ROUTE_REPORT_RADIUS_M
    pad_lat = radius / geo.METERS_PER_DEGREE * 1.5
    pad_lon = pad_lat * 1.5
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    candidates = _with_confirmations(Report.objects.exclude(status="resolved").filter(
        lat__range=(min(lats) - pad_lat, max(lats) + pad_lat),
        lon__range=(min(lons) - pad_lon, max(lons) + pad_lon),
    ))
    out = []
    for r, dist, along in geo.reports_along_route(points, candidates, radius):
        item = _report_json(r)
        item["dist"] = dist
        item["along"] = along
        out.append(item)
    return out


def _nearby_cameras(points):
    if len(points) < 2:
        return []
    try:
        return _cameras_along(points)
    except DatabaseError:
        logger.exception("Камери: проблем со базата (дали е пуштено `python manage.py migrate`?)")
        return []


def _cameras_along(points):
    radius = settings.ROUTE_CAMERA_RADIUS_M
    pad_lat = radius / geo.METERS_PER_DEGREE * 1.5
    pad_lon = pad_lat * 1.5
    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    candidates = Camera.objects.filter(
        is_active=True,
        lat__range=(min(lats) - pad_lat, max(lats) + pad_lat),
        lon__range=(min(lons) - pad_lon, max(lons) + pad_lon),
    )
    out = []
    for cam, dist, along in geo.objects_along_route(points, candidates, radius):
        item = cameras.camera_json(cam)
        item["dist"] = dist
        item["along"] = along
        out.append(item)
    return out


def _route_payload(route, detail):
    out = {
        "duration": _seconds(route.get("duration")),
        "static_duration": _seconds(route.get("staticDuration")),
        "distance": route.get("distanceMeters", 0),
    }
    if detail:
        encoded = (route.get("polyline") or {}).get("encodedPolyline", "")
        out["polyline"] = encoded
        out["speeds"] = [
            {
                "start": i.get("startPolylinePointIndex", 0),
                "end": i.get("endPolylinePointIndex", 0),
                "speed": i.get("speed", "NORMAL"),
            }
            for i in (route.get("travelAdvisory") or {}).get("speedReadingIntervals", [])
        ]
        points = geo.decode_polyline(encoded) if encoded else []
        out["reports"] = _nearby_reports(points)
        out["cameras"] = _nearby_cameras(points)
    return out


@require_GET
@never_cache
def api_route(request):
    key = settings.GOOGLE_MAPS_SERVER_KEY
    if not key:
        return JsonResponse({"error": "server_key_missing"}, status=503)
    if security.route_rate_limited(request):
        return JsonResponse({"error": "rate_limited"}, status=429)

    try:
        o_lat, o_lon = float(request.GET["from_lat"]), float(request.GET["from_lon"])
        d_lat, d_lon = float(request.GET["to_lat"]), float(request.GET["to_lon"])
        offset = int(request.GET.get("offset", "0"))
    except (KeyError, ValueError):
        return JsonResponse({"error": "bad_request"}, status=400)
    if not (_in_macedonia(o_lat, o_lon) and _in_macedonia(d_lat, d_lon) and 0 <= offset <= 180):
        return JsonResponse({"error": "bad_request"}, status=400)
    detail = request.GET.get("detail") == "1"

    body = {
        "origin": {"location": {"latLng": {"latitude": o_lat, "longitude": o_lon}}},
        "destination": {"location": {"latLng": {"latitude": d_lat, "longitude": d_lon}}},
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_AWARE",
        "languageCode": "mk",
        "regionCode": "MK",
        "units": "METRIC",
    }
    mask = ["routes.duration", "routes.staticDuration", "routes.distanceMeters"]
    if detail:
        body["extraComputations"] = ["TRAFFIC_ON_POLYLINE"]
        body["computeAlternativeRoutes"] = settings.ROUTE_MAX_ALTERNATIVES > 0
        mask += ["routes.polyline.encodedPolyline", "routes.travelAdvisory.speedReadingIntervals"]
    if offset:
        depart = datetime.now(dt_timezone.utc) + timedelta(minutes=offset)
        body["departureTime"] = depart.strftime("%Y-%m-%dT%H:%M:%SZ")

    req = urllib.request.Request(
        ROUTES_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": key,
            "X-Goog-FieldMask": ",".join(mask),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        logger.warning("Routes API вратил HTTP %s", e.code)
        return JsonResponse({"error": "upstream"}, status=502)
    except (urllib.error.URLError, TimeoutError, ValueError):
        logger.warning("Routes API не одговара")
        return JsonResponse({"error": "upstream"}, status=502)

    found = data.get("routes") or []
    if not found:
        return JsonResponse({"error": "no_route"}, status=404)

    out = _route_payload(found[0], detail)
    if detail:
        out["alternatives"] = [_route_payload(r, True) for r in found[1:1 + settings.ROUTE_MAX_ALTERNATIVES]]
    return JsonResponse(out)


@require_GET
@never_cache
def api_weather(request):
    try:
        lat, lon = float(request.GET["lat"]), float(request.GET["lon"])
    except (KeyError, ValueError):
        return JsonResponse({"error": "bad_request"}, status=400)
    if not geo.in_macedonia(lat, lon):
        return JsonResponse({"error": "bad_request"}, status=400)
    if security.weather_rate_limited(request):
        return JsonResponse({"error": "rate_limited"}, status=429)
    try:
        return JsonResponse(weather.forecast(lat, lon))
    except weather.WeatherError:
        return JsonResponse({"error": "upstream"}, status=502)


@require_GET
def api_cameras(request):
    try:
        data = [cameras.camera_json(c) for c in Camera.objects.filter(is_active=True)]
    except DatabaseError:
        logger.exception("Камери: проблем со базата (дали е пуштено `python manage.py migrate`?)")
        data = []
    return JsonResponse(data, safe=False)


@require_GET
def camera_image(request, pk):
    cam = get_object_or_404(Camera, pk=pk, is_active=True)
    if not cam.image_url or not cam.use_proxy:
        raise Http404
    if security.camera_rate_limited(request):
        return HttpResponse(status=429)
    try:
        body, content_type = cameras.fetch_image(cam)
    except cameras.CameraImageError:
        return HttpResponse(status=502)
    response = HttpResponse(body, content_type=content_type)
    response["Cache-Control"] = f"public, max-age={settings.CAMERA_IMAGE_CACHE_SECONDS}"
    return response
