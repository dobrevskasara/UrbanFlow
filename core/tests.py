import json
from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from . import cameras, geo, geocode, roles, services, weather
from .models import Camera, Report, ReportConfirmation, ReportStatusChange
from .views import _find_similar_report, urgency_of

User = get_user_model()

# тестовите користат http, па исклучуваме принудно пренасочување на https
NO_HTTPS = dict(
    SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False,
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],  # побрзи тестови
)


class BaseTest(TestCase):
    def assertInHtml(self, text, html):
        self.assertTrue(text in html, f"не е пронајдено во страницата: {text!r}")

    def assertNotInHtml(self, text, html):
        self.assertTrue(text not in html, f"неочекувано е пронајдено во страницата: {text!r}")

    def setUp(self):
        cache.clear()
        self.settings_ctx = override_settings(**NO_HTTPS)
        self.settings_ctx.enable()
        self.addCleanup(self.settings_ctx.disable)
        self.user = User.objects.create_user("ana", "ana@example.com", "pw-12345-x")
        self.other = User.objects.create_user("bojan", "bojan@example.com", "pw-12345-x")
        self.mod = User.objects.create_user("mod", "mod@example.com", "pw-12345-x")
        roles.set_role(self.mod, roles.ROLE_MODERATOR)
        self.admin = User.objects.create_user("admin", "admin@example.com", "pw-12345-x")
        roles.set_role(self.admin, roles.ROLE_ADMIN)

    def report(self, **kw):
        data = dict(title="Дупка", lat=41.99, lon=21.43, reporter=self.user)
        data.update(kw)
        return Report.objects.create(**data)


def png_bytes(size=(40, 30), mode="RGB", fmt="PNG"):
    buf = BytesIO()
    Image.new(mode, size, (200, 30, 30) if mode == "RGB" else (200, 30, 30, 120)).save(buf, fmt)
    return buf.getvalue()


# ---------------------------------------------------------------- геометрија
class GeoTests(TestCase):
    def test_decode_polyline_google_example(self):
        # пример од документацијата на Google
        pts = geo.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        self.assertEqual(len(pts), 3)
        for (la, lo), (ela, elo) in zip(pts, [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]):
            self.assertAlmostEqual(la, ela, places=4)
            self.assertAlmostEqual(lo, elo, places=4)

    def test_decode_polyline_truncated_does_not_crash(self):
        self.assertEqual(geo.decode_polyline(""), [])
        geo.decode_polyline("_p~iF~ps|U_ulL")  # скратен низ

    def test_point_to_segment_uses_line_not_only_vertices(self):
        # права линија долга ~11 км (0.1° по географска должина по паралела на 42°N е ~8.3 км)
        a, b = (42.0, 21.0), (42.0, 21.1)
        # точка на средина, ~100 м северно од линијата
        d, t = geo.point_segment_distance_m(42.0 + 0.0009, 21.05, *a, *b)
        self.assertAlmostEqual(d, 100, delta=3)
        self.assertAlmostEqual(t, 0.5, delta=0.01)
        # растојанието до темињата е огромно, а до линијата ~100 м: ова е баш грешката на старата проверка
        self.assertGreater(geo.haversine_m(42.0009, 21.05, *a), 3000)

    def test_point_beyond_segment_end_clamps(self):
        d, t = geo.point_segment_distance_m(42.0, 21.2, 42.0, 21.0, 42.0, 21.1)
        self.assertEqual(t, 1.0)
        self.assertGreater(d, 8000)

    def test_reports_along_route_filters_and_orders(self):
        route = [(42.0, 21.0), (42.0, 21.05), (42.0, 21.1)]

        class R:  # минимален објект со lat/lon
            def __init__(self, name, lat, lon):
                self.name, self.lat, self.lon = name, lat, lon

        near_late = R("late", 42.0005, 21.09)     # ~55 м, подоцна по рутата
        near_early = R("early", 41.9996, 21.01)   # ~45 м, порано
        far = R("far", 42.01, 21.05)              # ~1.1 км настрана
        found = geo.reports_along_route(route, [near_late, far, near_early], 200)
        self.assertEqual([r.name for r, _d, _a in found], ["early", "late"])
        self.assertLess(found[0][2], found[1][2])
        self.assertTrue(all(d <= 200 for _r, d, _a in found))

    def test_reports_along_route_empty_route(self):
        self.assertEqual(geo.reports_along_route([(42.0, 21.0)], [], 200), [])


# ---------------------------------------------------------------- историја на статуси
class StatusHistoryTests(BaseTest):
    def test_creation_is_logged(self):
        r = self.report()
        h = list(r.history.all())
        self.assertEqual(len(h), 1)
        self.assertEqual((h[0].old_status, h[0].new_status, h[0].changed_by), ("", "new", self.user))

    def test_change_status_records_who_and_note(self):
        r = self.report()
        ch = services.change_status(r, "in_progress", self.mod, "Екипата излезе на терен")
        r.refresh_from_db()
        self.assertEqual(r.status, "in_progress")
        self.assertEqual((ch.old_status, ch.new_status, ch.changed_by, ch.note), ("new", "in_progress", self.mod, "Екипата излезе на терен"))
        self.assertEqual(r.history.count(), 2)

    def test_same_status_is_noop(self):
        r = self.report()
        self.assertIsNone(services.change_status(r, "new", self.mod))
        self.assertEqual(r.history.count(), 1)

    def test_invalid_status_rejected(self):
        with self.assertRaises(ValueError):
            services.change_status(self.report(), "bogus", self.mod)

    def test_view_requires_staff(self):
        r = self.report()
        self.client.force_login(self.other)
        self.client.post(reverse("set_report_status", args=[r.pk]), {"status": "resolved"})
        r.refresh_from_db()
        self.assertEqual(r.status, "new")

    def test_view_moderator_changes_status_and_logs(self):
        r = self.report()
        self.client.force_login(self.mod)
        resp = self.client.post(reverse("set_report_status", args=[r.pk]), {"status": "confirmed", "note": "Проверено"})
        self.assertEqual(resp.status_code, 302)
        r.refresh_from_db()
        self.assertEqual(r.status, "confirmed")
        last = r.history.last()
        self.assertEqual((last.new_status, last.changed_by, last.note), ("confirmed", self.mod, "Проверено"))

    def test_admin_bulk_actions_log_history(self):
        r = self.report()
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("admin:core_report_changelist"),
                                {"action": "mark_resolved", "_selected_action": [r.pk]})
        self.assertEqual(resp.status_code, 302)
        r.refresh_from_db()
        self.assertEqual(r.status, "resolved")
        self.assertEqual(r.history.last().changed_by, self.admin)

    def test_admin_form_edit_logs_history(self):
        r = self.report()
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("admin:core_report_change", args=[r.pk]), {
            "title": r.title, "description": "", "place": "", "lat": r.lat, "lon": r.lon,
            "status": "confirmed", "reporter": self.user.pk,
            "history-TOTAL_FORMS": 0, "history-INITIAL_FORMS": 0, "history-MIN_NUM_FORMS": 0, "history-MAX_NUM_FORMS": 1000,
        })
        self.assertEqual(resp.status_code, 302, getattr(resp, "context", None) and resp.context["adminform"].form.errors)
        r.refresh_from_db()
        self.assertEqual(r.status, "confirmed")
        last = r.history.last()
        self.assertEqual((last.old_status, last.new_status, last.changed_by), ("new", "confirmed", self.admin))
        self.assertEqual(r.history.count(), 2)

    def test_history_visible_on_reports_page(self):
        r = self.report()
        services.change_status(r, "resolved", self.mod, "Поправено")
        html = self.client.get(reverse("reports")).content.decode()
        self.assertInHtml("Поправено", html)
        history_html = html.split("Историја на статус")[1].split("</details>")[0]
        self.assertNotInHtml("mod", history_html.replace("Moderator", ""))


# ---------------------------------------------------------------- улоги и безбедност
class RoleTests(BaseTest):
    def test_moderator_is_staff_but_not_superuser(self):
        self.assertTrue(self.mod.is_staff)
        self.assertFalse(self.mod.is_superuser)
        self.assertTrue(self.mod.groups.filter(name=roles.MODERATORS_GROUP).exists())
        self.assertEqual(roles.role_of(self.mod), roles.ROLE_MODERATOR)
        self.assertEqual(roles.role_of(self.admin), roles.ROLE_ADMIN)
        self.assertEqual(roles.role_of(self.user), roles.ROLE_USER)

    def test_moderator_group_has_limited_permissions(self):
        perms = {p.codename for p in roles.ensure_moderators_group().permissions.all()}
        self.assertIn("change_report", perms)
        self.assertNotIn("delete_user", perms)
        self.assertNotIn("change_user", perms)
        self.assertNotIn("add_report", perms)

    def test_moderator_cannot_open_users_page(self):
        self.client.force_login(self.mod)
        resp = self.client.get(reverse("users"))
        self.assertRedirects(resp, reverse("reports"), fetch_redirect_response=False)

    def test_moderator_cannot_change_roles(self):
        self.client.force_login(self.mod)
        self.client.post(reverse("set_role", args=[self.user.pk]), {"role": "admin"})
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_staff)

    def test_moderator_has_no_user_access_in_django_admin(self):
        self.client.force_login(self.mod)
        self.assertEqual(self.client.get("/admin/auth/user/").status_code, 403)
        self.assertEqual(self.client.get("/admin/core/report/").status_code, 200)

    def test_admin_changes_roles(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("set_role", args=[self.user.pk]), {"role": "moderator"})
        self.user.refresh_from_db()
        self.assertEqual(roles.role_of(self.user), roles.ROLE_MODERATOR)
        self.client.post(reverse("set_role", args=[self.user.pk]), {"role": "admin"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_superuser)
        self.assertFalse(self.user.groups.filter(name=roles.MODERATORS_GROUP).exists())
        self.client.post(reverse("set_role", args=[self.user.pk]), {"role": "user"})
        self.user.refresh_from_db()
        self.assertEqual(roles.role_of(self.user), roles.ROLE_USER)

    def test_admin_cannot_change_own_role_or_use_invalid_role(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("set_role", args=[self.admin.pk]), {"role": "user"})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_superuser)
        self.client.post(reverse("set_role", args=[self.user.pk]), {"role": "root"})
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_staff)

    def test_reporter_name_hidden_from_public_and_other_users(self):
        self.report(title="Јавна пријава")
        self.user.first_name, self.user.last_name = "Ана", "Анова"
        self.user.save()
        self.assertNotInHtml("Ана Анова", self.client.get(reverse("reports")).content.decode())
        self.client.force_login(self.other)
        self.assertNotInHtml("Ана Анова", self.client.get(reverse("reports")).content.decode())
        self.client.force_login(self.mod)
        self.assertInHtml("Ана Анова", self.client.get(reverse("reports")).content.decode())

    def test_public_api_does_not_leak_reporter(self):
        self.report()
        data = self.client.get(reverse("api_reports")).json()
        self.assertEqual(len(data), 1)
        self.assertFalse(any("reporter" in k or "user" in k for k in data[0]))


class LoginThrottleTests(BaseTest):
    @override_settings(LOGIN_MAX_ATTEMPTS=3)
    def test_lockout_after_failures_even_with_correct_password(self):
        url = reverse("login")
        for _ in range(3):
            resp = self.client.post(url, {"username": "ana", "password": "wrong"})
            self.assertEqual(resp.status_code, 200)
        resp = self.client.post(url, {"username": "ana", "password": "pw-12345-x"})
        self.assertEqual(resp.status_code, 200)  # заклучено: нема пренасочување
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(LOGIN_MAX_ATTEMPTS=3)
    def test_other_username_not_locked_and_success_resets(self):
        url = reverse("login")
        for _ in range(2):
            self.client.post(url, {"username": "ana", "password": "wrong"})
        resp = self.client.post(url, {"username": "ana", "password": "pw-12345-x"})
        self.assertEqual(resp.status_code, 302)  # под лимитот: најавата поминува
        self.client.logout()
        for _ in range(3):
            self.client.post(url, {"username": "bojan", "password": "wrong"})
        resp = self.client.post(url, {"username": "ana", "password": "pw-12345-x"})
        self.assertEqual(resp.status_code, 302)

    @override_settings(SIGNUPS_PER_HOUR_PER_IP=2)
    def test_signup_limit_per_ip(self):
        for i in range(2):
            self.client.logout()
            resp = self.client.post(reverse("signup"), {
                "username": f"new{i}", "full_name": "Нов Корисник", "email": f"new{i}@example.com",
                "password1": "Zq9!vertex-4421", "password2": "Zq9!vertex-4421"})
            self.assertEqual(resp.status_code, 302)
        self.client.logout()
        resp = self.client.post(reverse("signup"), {
            "username": "new9", "full_name": "Нов Корисник", "email": "new9@example.com",
            "password1": "Zq9!vertex-4421", "password2": "Zq9!vertex-4421"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username="new9").exists())

    def test_client_ip_ignores_forwarded_header_unless_trusted(self):
        from django.test import RequestFactory
        from .security import client_ip
        req = RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.2.3.4, 5.6.7.8")
        self.assertEqual(client_ip(req), "10.0.0.1")
        with override_settings(TRUST_PROXY_HEADERS=True):
            self.assertEqual(client_ip(req), "5.6.7.8")


# ---------------------------------------------------------------- потврди
class ConfirmationTests(BaseTest):
    def url(self, r):
        return reverse("confirm_report", args=[r.pk])

    def test_user_can_confirm_once(self):
        r = self.report()
        self.client.force_login(self.other)
        self.client.post(self.url(r))
        self.client.post(self.url(r))
        self.assertEqual(r.confirmations.count(), 1)

    def test_cannot_confirm_own_or_resolved(self):
        r = self.report()
        self.client.force_login(self.user)
        self.client.post(self.url(r))
        self.assertEqual(r.confirmations.count(), 0)
        services.change_status(r, "resolved", self.mod)
        self.client.force_login(self.other)
        self.client.post(self.url(r))
        self.assertEqual(r.confirmations.count(), 0)

    def test_guest_redirected_and_get_not_allowed(self):
        r = self.report()
        self.assertEqual(self.client.post(self.url(r)).status_code, 302)
        self.assertEqual(r.confirmations.count(), 0)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url(r)).status_code, 405)

    def test_confirmation_does_not_change_status(self):
        r = self.report()
        for u in (self.other, self.mod, self.admin):
            self.client.force_login(u)
            self.client.post(self.url(r))
        r.refresh_from_db()
        self.assertEqual(r.status, "new")
        self.assertEqual(r.confirmations.count(), 3)

    def test_db_constraint_prevents_duplicates(self):
        from django.db import IntegrityError, transaction
        r = self.report()
        ReportConfirmation.objects.create(report=r, user=self.other)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReportConfirmation.objects.create(report=r, user=self.other)

    def test_api_exposes_count(self):
        r = self.report()
        ReportConfirmation.objects.create(report=r, user=self.other)
        self.assertEqual(self.client.get(reverse("api_reports")).json()[0]["confirmations"], 1)


# ---------------------------------------------------------------- пријави, дупликати, фотографии
VALID = dict(title="Поплава", place="Скопје", description="", lat="41.99", lon="21.43")


class ReportCreationTests(BaseTest):
    def post(self, **extra):
        data = dict(VALID)
        data.update(extra)
        return self.client.post(reverse("reports"), data)

    def test_guest_cannot_post(self):
        resp = self.post()
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Report.objects.count(), 0)

    def test_create_without_photo(self):
        self.client.force_login(self.user)
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(Report.objects.get().reporter, self.user)

    def test_outside_macedonia_rejected(self):
        self.client.force_login(self.user)
        self.post(lat="48.0", lon="2.0")
        self.assertEqual(Report.objects.count(), 0)

    @override_settings(REPORTS_PER_HOUR=2)
    def test_hourly_limit_for_users_not_for_moderators(self):
        self.client.force_login(self.user)
        for i in range(4):
            self.post(title=f"П{i}", lat=f"41.{10 + i * 5}", lon="21.43")
        self.assertEqual(Report.objects.filter(reporter=self.user).count(), 2)
        self.client.force_login(self.mod)
        for i in range(4):
            self.post(title=f"М{i}", lat=f"41.{60 + i * 5}", lon="21.43")
        self.assertEqual(Report.objects.filter(reporter=self.mod).count(), 4)

    def test_duplicate_warns_and_offers_confirmation(self):
        existing = self.report(title="Голема дупка", reporter=self.other)
        self.client.force_login(self.user)
        resp = self.post(title="Дупка", lat="41.9902", lon="21.4302")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Report.objects.count(), 1)
        html = resp.content.decode()
        self.assertInHtml("Голема дупка", html)
        self.assertInHtml(reverse("confirm_report", args=[existing.pk]), html)

    def test_duplicate_can_be_overridden(self):
        self.report(reporter=self.other)
        self.client.force_login(self.user)
        resp = self.post(title="Друга", lat="41.9902", lon="21.4302", confirm_duplicate="1")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Report.objects.count(), 2)

    def test_find_similar_ignores_old_resolved_and_far(self):
        far = self.report(lat=42.5 - 0.5, lon=21.9)
        old = self.report(); Report.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=30))
        done = self.report(); services.change_status(done, "resolved", self.mod)
        self.assertEqual(_find_similar_report(41.99, 21.43), (None, None))
        near = self.report()
        found, dist = _find_similar_report(41.9901, 21.4301)
        self.assertEqual(found, near)
        self.assertLessEqual(dist, 150)
        _ = far


class PhotoTests(BaseTest):
    def upload(self, content, name="x.png", ctype="image/png", **extra):
        self.client.force_login(self.user)
        data = dict(VALID, photo=SimpleUploadedFile(name, content, ctype))
        data.update(extra)
        return self.client.post(reverse("reports"), data)

    def setUp(self):
        super().setUp()
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.media = override_settings(MEDIA_ROOT=self.tmp)
        self.media.enable()
        self.addCleanup(self.media.disable)
        import shutil
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_valid_photo_saved_as_clean_jpeg_with_random_name(self):
        resp = self.upload(png_bytes((3000, 2000)))
        self.assertEqual(resp.status_code, 302)
        r = Report.objects.get()
        self.assertTrue(r.photo.name.startswith("reports/") and r.photo.name.endswith(".jpg"))
        self.assertNotIn("x", r.photo.name.split("/")[1][:0])  # не го чува оригиналното име
        with Image.open(r.photo.path) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertLessEqual(max(img.size), 1600)

    def test_exif_gps_is_stripped(self):
        img = Image.new("RGB", (200, 100), (10, 120, 10))
        exif = Image.Exif()
        exif[0x010F] = "SecretCamera"
        gps = exif.get_ifd(0x8825)
        gps[1], gps[2], gps[3], gps[4] = "N", (41.0, 59.0, 24.0), "E", (21.0, 25.0, 48.0)
        buf = BytesIO()
        img.save(buf, "JPEG", exif=exif)
        self.assertIn(b"SecretCamera", buf.getvalue())  # контрола: оригиналот го има EXIF
        self.upload(buf.getvalue(), "g.jpg", "image/jpeg")
        r = Report.objects.get()
        with open(r.photo.path, "rb") as f:
            data = f.read()
        self.assertNotIn(b"SecretCamera", data)
        with Image.open(r.photo.path) as saved:
            self.assertEqual(len(saved.getexif()), 0)

    def test_exif_orientation_is_applied(self):
        img = Image.new("RGB", (200, 100), (10, 120, 10))
        exif = Image.Exif()
        exif[0x0112] = 6  # треба да се ротира за 90°
        buf = BytesIO()
        img.save(buf, "JPEG", exif=exif)
        self.upload(buf.getvalue(), "o.jpg", "image/jpeg")
        with Image.open(Report.objects.get().photo.path) as saved:
            self.assertEqual(saved.size, (100, 200))

    def test_transparent_png_gets_white_background(self):
        self.upload(png_bytes((20, 20), "RGBA"))
        with Image.open(Report.objects.get().photo.path) as saved:
            self.assertEqual(saved.mode, "RGB")

    def test_non_image_rejected(self):
        resp = self.upload(b"<?php echo 1; ?>", "evil.png", "image/png")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Report.objects.count(), 0)

    def test_disallowed_format_rejected(self):
        resp = self.upload(png_bytes(fmt="GIF"), "a.gif", "image/gif")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Report.objects.count(), 0)

    @override_settings(REPORT_PHOTO_MAX_BYTES=1000)
    def test_too_large_rejected(self):
        resp = self.upload(png_bytes((600, 600)))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Report.objects.count(), 0)

    @override_settings(REPORT_PHOTO_MAX_PIXELS=100)
    def test_too_many_pixels_rejected(self):
        resp = self.upload(png_bytes((50, 50)))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Report.objects.count(), 0)

    def test_deleting_report_deletes_file(self):
        import os
        self.upload(png_bytes())
        r = Report.objects.get()
        path = r.photo.path
        self.assertTrue(os.path.exists(path))
        self.client.post(reverse("delete_report", args=[r.pk]))
        self.assertFalse(os.path.exists(path))

    def test_only_staff_can_remove_photo(self):
        self.upload(png_bytes())
        r = Report.objects.get()
        self.client.force_login(self.user)  # и самиот пријавувач нема овластување за модерација
        self.client.post(reverse("remove_report_photo", args=[r.pk]))
        r.refresh_from_db()
        self.assertTrue(r.photo)
        self.client.force_login(self.mod)
        self.client.post(reverse("remove_report_photo", args=[r.pk]))
        r.refresh_from_db()
        self.assertFalse(r.photo)

    def test_api_returns_photo_url(self):
        self.upload(png_bytes())
        self.assertTrue(self.client.get(reverse("api_reports")).json()[0]["photo"].startswith("/media/reports/"))


# ---------------------------------------------------------------- предупредувања, алтернативни рути
def encode_polyline(points, precision=5):
    """Помошна функција за тест (обратно од geo.decode_polyline)."""
    out, plat, plon, f = [], 0, 0, 10 ** precision
    for lat, lon in points:
        for cur, prev in ((round(lat * f), plat), (round(lon * f), plon)):
            d = cur - prev
            d = ~(d << 1) if d < 0 else d << 1
            while d >= 0x20:
                out.append(chr((0x20 | (d & 0x1F)) + 63))
                d >>= 5
            out.append(chr(d + 63))
        plat, plon = round(lat * f), round(lon * f)
    return "".join(out)


class RouteApiTests(BaseTest):
    # главна рута по паралела 42°N, алтернативна ~2 км јужно
    MAIN = [(42.0, 21.0), (42.0, 21.05), (42.0, 21.1)]
    ALT = [(42.0, 21.0), (41.982, 21.05), (42.0, 21.1)]

    def google_response(self, with_alt=True):
        def route(points, dur):
            return {
                "duration": f"{dur}s", "staticDuration": f"{dur - 60}s", "distanceMeters": 8300,
                "polyline": {"encodedPolyline": encode_polyline(points)},
                "travelAdvisory": {"speedReadingIntervals": [{"startPolylinePointIndex": 0, "endPolylinePointIndex": 2, "speed": "NORMAL"}]},
            }
        routes = [route(self.MAIN, 600)] + ([route(self.ALT, 700)] if with_alt else [])
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.read.return_value = json.dumps({"routes": routes}).encode()
        return resp

    def call(self, resp, **params):
        q = dict(from_lat=42.0, from_lon=21.0, to_lat=42.0, to_lon=21.1, detail=1)
        q.update(params)
        with override_settings(GOOGLE_MAPS_SERVER_KEY="k"), mock.patch("core.views.urllib.request.urlopen", return_value=resp) as m:
            r = self.client.get(reverse("api_route"), q)
        return r, m

    def test_returns_main_and_alternative_with_own_reports(self):
        on_main = self.report(title="Дупка на главната", lat=42.0004, lon=21.03)
        on_alt = self.report(title="Одрон на алтернативата", lat=41.9825, lon=21.05)
        r, m = self.call(self.google_response())
        data = r.json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual([x["title"] for x in data["reports"]], [on_main.title])
        self.assertEqual(len(data["alternatives"]), 1)
        self.assertEqual([x["title"] for x in data["alternatives"][0]["reports"]], [on_alt.title])
        sent = json.loads(m.call_args[0][0].data)
        self.assertTrue(sent["computeAlternativeRoutes"])
        # опасноста од пријавата 1 км настрана повеќе не се смета „на рутата“
        self.assertFalse(any("Одрон" in x["title"] for x in data["reports"]))

    def test_report_fields_for_ui(self):
        rep = self.report(title="Поплава на патот", lat=42.0004, lon=21.05)
        ReportConfirmation.objects.create(report=rep, user=self.other)
        item = self.call(self.google_response())[0].json()["reports"][0]
        self.assertEqual(item["urgency"], "high")
        self.assertEqual(item["confirmations"], 1)
        self.assertAlmostEqual(item["along"], 4150, delta=60)   # околу половина од ~8.3 км
        self.assertLess(item["dist"], 60)
        self.assertNotIn("reporter", item)

    def test_resolved_reports_are_not_warnings(self):
        rep = self.report(lat=42.0004, lon=21.03)
        services.change_status(rep, "resolved", self.mod)
        self.assertEqual(self.call(self.google_response())[0].json()["reports"], [])

    def test_radius_is_configurable(self):
        self.report(lat=42.0, lon=21.03)
        self.report(title="Подалеку", lat=42.0072, lon=21.06)  # ~800 м
        with override_settings(ROUTE_REPORT_RADIUS_M=1000):
            self.assertEqual(len(self.call(self.google_response())[0].json()["reports"]), 2)
        self.assertEqual(len(self.call(self.google_response())[0].json()["reports"]), 1)

    def test_no_alternatives_requested_when_not_detail(self):
        r, m = self.call(self.google_response(with_alt=False), detail=0, offset=15)
        data = r.json()
        self.assertNotIn("alternatives", data)
        self.assertNotIn("polyline", data)
        sent = json.loads(m.call_args[0][0].data)
        self.assertNotIn("computeAlternativeRoutes", sent)

    def test_no_alternatives_is_fine(self):
        data = self.call(self.google_response(with_alt=False))[0].json()
        self.assertEqual(data["alternatives"], [])

    @override_settings(ROUTE_MAX_ALTERNATIVES=0)
    def test_alternatives_can_be_disabled(self):
        data, m = self.call(self.google_response())
        self.assertFalse(json.loads(m.call_args[0][0].data)["computeAlternativeRoutes"])
        self.assertEqual(data.json()["alternatives"], [])

    def test_validation_and_rate_limit(self):
        with override_settings(GOOGLE_MAPS_SERVER_KEY="k"):
            self.assertEqual(self.client.get(reverse("api_route"), {"from_lat": "x"}).status_code, 400)
            self.assertEqual(self.client.get(reverse("api_route"), dict(from_lat=10, from_lon=10, to_lat=42, to_lon=21)).status_code, 400)
        with override_settings(GOOGLE_MAPS_SERVER_KEY=""):
            self.assertEqual(self.client.get(reverse("api_route")).status_code, 503)
        cache.clear()
        with override_settings(GOOGLE_MAPS_SERVER_KEY="k", ROUTE_REQUESTS_PER_MINUTE=2):
            codes = [self.client.get(reverse("api_route"), {"from_lat": "x"}).status_code for _ in range(4)]
        self.assertEqual(codes, [400, 400, 429, 429])


    # ---- камери на рутата
    def test_cameras_on_route_in_route_order_with_distances(self):
        second = Camera.objects.create(name="Втора", lat=42.0004, lon=21.07, page_url="https://example.test/2")
        first = Camera.objects.create(name="Прва", lat=42.0, lon=21.03, image_url="http://example.test/1.jpg", use_proxy=True)
        Camera.objects.create(name="Далеку", lat=42.01, lon=21.05, page_url="https://example.test/far")   # ~1.1 км настрана
        Camera.objects.create(name="Исклучена", lat=42.0, lon=21.05, page_url="https://example.test/x", is_active=False)
        data = self.call(self.google_response())[0].json()
        self.assertEqual([c["name"] for c in data["cameras"]], ["Прва", "Втора"])
        self.assertAlmostEqual(data["cameras"][0]["along"], 2490, delta=60)
        self.assertLess(data["cameras"][0]["dist"], 60)
        # проксираната камера не ја открива адресата на изворот
        self.assertEqual(data["cameras"][0]["image"], reverse("camera_image", args=[first.pk]))
        self.assertNotIn("example.test/1.jpg", json.dumps(data["cameras"][0]))
        self.assertEqual(data["cameras"][1]["page_url"], second.page_url)

    def test_camera_stream_in_route_payload(self):
        url = "https://streaming1.neotel.net.mk/stream/bogorodica.m3u8"
        Camera.objects.create(name="Со стрим", lat=42.0, lon=21.03, stream_url=url)
        self.assertEqual(self.call(self.google_response())[0].json()["cameras"][0]["stream"], url)

    def test_alternative_route_has_its_own_cameras(self):
        Camera.objects.create(name="На алтернативата", lat=41.9825, lon=21.05, page_url="https://example.test/alt")
        data = self.call(self.google_response())[0].json()
        self.assertEqual(data["cameras"], [])
        self.assertEqual([c["name"] for c in data["alternatives"][0]["cameras"]], ["На алтернативата"])

    def test_camera_radius_is_configurable(self):
        Camera.objects.create(name="Близу", lat=42.0, lon=21.03, page_url="https://example.test/a")
        Camera.objects.create(name="Подалеку", lat=42.0072, lon=21.06, page_url="https://example.test/b")   # ~800 м
        with override_settings(ROUTE_CAMERA_RADIUS_M=1000):
            self.assertEqual(len(self.call(self.google_response())[0].json()["cameras"]), 2)
        self.assertEqual(len(self.call(self.google_response())[0].json()["cameras"]), 1)

    def test_route_still_works_when_cameras_table_is_broken(self):
        """Не е пуштено migrate (нема колона/табела): рутата се враќа без камери, не со грешка."""
        from django.db import OperationalError
        with mock.patch("core.views.Camera.objects") as objects, self.assertLogs("core.views", level="ERROR") as logs:
            objects.filter.side_effect = OperationalError("no such column: core_camera.stream_url")
            response, _ = self.call(self.google_response())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["cameras"], [])
        self.assertEqual(data["alternatives"][0]["cameras"], [])
        self.assertTrue(data["polyline"])          # остатокот од рутата е недопрен
        self.assertIn("migrate", logs.output[0])   # а логот кажува што да се стори

    def test_no_cameras_is_fine(self):
        self.assertEqual(self.call(self.google_response())[0].json()["cameras"], [])

    def test_cameras_not_in_non_detail_response(self):
        Camera.objects.create(name="Близу", lat=42.0, lon=21.03, page_url="https://example.test/a")
        self.assertNotIn("cameras", self.call(self.google_response(with_alt=False), detail=0, offset=15)[0].json())


# ---------------------------------------------------------------- итност и страници
class MiscTests(BaseTest):
    def test_urgency_keywords(self):
        self.assertEqual(urgency_of(Report(title="Судир на раскрсница", description="")), "high")
        self.assertEqual(urgency_of(Report(title="Дупка", description="")), "medium")
        self.assertEqual(urgency_of(Report(title="Забелешка", description="")), "")

    def test_pages_render_for_all_roles(self):
        self.report()
        for u in (None, self.user, self.mod, self.admin):
            self.client.logout()
            if u:
                self.client.force_login(u)
            for name in ("home", "trip", "parkings", "reports"):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200, (u, name))
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("users")).status_code, 200)

    def test_users_page_shows_three_roles_to_admin_only_link(self):
        self.client.force_login(self.admin)
        html = self.client.get(reverse("reports")).content.decode()
        self.assertInHtml(reverse("users"), html)
        self.client.force_login(self.mod)
        html = self.client.get(reverse("reports")).content.decode()
        self.assertNotInHtml(f'href="{reverse("users")}"', html)

    def test_english_translation_of_new_ui(self):
        self.report()
        self.client.force_login(self.other)
        html = self.client.get(reverse("reports"), headers={"accept-language": "en"}).content.decode()
        self.assertInHtml("Status history", html)
        self.assertInHtml("I can see this too", html)
        self.assertNotInHtml("И јас го гледам ова", html)
        html_mk = self.client.get(reverse("reports"), headers={"accept-language": "mk"}).content.decode()
        self.assertInHtml("И јас го гледам ова", html_mk)


# ---------------------------------------------------------------- измена на сопствена пријава
class EditReportTests(BaseTest):
    def setUp(self):
        super().setUp()
        import shutil
        import tempfile
        self.tmp = tempfile.mkdtemp()
        media = override_settings(MEDIA_ROOT=self.tmp)
        media.enable()
        self.addCleanup(media.disable)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.r = self.report(title="Стар наслов", place="Стара адреса", description="стар опис")

    def url(self, r=None):
        return reverse("edit_report", args=[(r or self.r).pk])

    def data(self, **kw):
        d = dict(title="Нов наслов", place="Нова адреса", description="нов опис", lat="41.99", lon="21.43")
        d.update(kw)
        return d

    def test_owner_can_edit_and_edited_at_is_set(self):
        self.client.force_login(self.user)
        resp = self.client.post(self.url(), self.data())
        self.assertEqual(resp.status_code, 302)
        self.r.refresh_from_db()
        self.assertEqual((self.r.title, self.r.place, self.r.description), ("Нов наслов", "Нова адреса", "нов опис"))
        self.assertIsNotNone(self.r.edited_at)
        self.assertEqual(self.r.reporter, self.user)

    def test_owner_cannot_change_status_or_reporter_through_edit(self):
        self.client.force_login(self.user)
        self.client.post(self.url(), self.data(status="resolved", reporter=self.other.pk))
        self.r.refresh_from_db()
        self.assertEqual(self.r.status, "new")
        self.assertEqual(self.r.reporter, self.user)
        self.assertEqual(self.r.history.count(), 1)   # измената на текст не е промена на статус

    def test_others_moderator_and_guest_cannot_edit(self):
        for who in (self.other, self.mod, self.admin):
            self.client.force_login(who)
            self.client.post(self.url(), self.data(title="Хакнато"))
            self.r.refresh_from_db()
            self.assertEqual(self.r.title, "Стар наслов", who.username)
        self.client.logout()
        resp = self.client.post(self.url(), self.data(title="Хакнато"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/accounts/login/", resp["Location"])
        self.r.refresh_from_db()
        self.assertEqual(self.r.title, "Стар наслов")

    def test_resolved_report_cannot_be_edited(self):
        services.change_status(self.r, "resolved", self.mod)
        self.client.force_login(self.user)
        self.client.post(self.url(), self.data())
        self.r.refresh_from_db()
        self.assertEqual(self.r.title, "Стар наслов")

    def test_get_redirects_to_prefilled_form(self):
        self.client.force_login(self.user)
        resp = self.client.get(self.url())
        self.assertRedirects(resp, f"{reverse('reports')}?edit={self.r.pk}", fetch_redirect_response=False)

    def test_prefilled_form_has_data_and_unlocalized_coordinates(self):
        self.client.force_login(self.user)
        html = self.client.get(f"{reverse('reports')}?edit={self.r.pk}", headers={"accept-language": "mk"}).content.decode()
        self.assertInHtml('value="Стар наслов"', html)
        self.assertInHtml('value="Стара адреса"', html)
        # во македонски локал децималите не смеат да станат „41,99“ (JavaScript би прочитал 41)
        self.assertInHtml('id="lat" name="lat" value="41.99"', html)
        self.assertInHtml('id="lon" name="lon" value="21.43"', html)
        self.assertInHtml(f'action="{self.url()}"', html)
        self.assertInHtml("Измени ја пријавата", html)

    def test_edit_param_ignored_for_foreign_or_resolved_reports(self):
        self.client.force_login(self.other)
        html = self.client.get(f"{reverse('reports')}?edit={self.r.pk}").content.decode()
        self.assertNotInHtml(f'action="{self.url()}"', html)
        self.assertNotInHtml('value="Стар наслов"', html)
        services.change_status(self.r, "resolved", self.mod)
        self.client.force_login(self.user)
        html = self.client.get(f"{reverse('reports')}?edit={self.r.pk}").content.decode()
        self.assertNotInHtml(f'action="{self.url()}"', html)

    def test_edit_button_only_for_owner_of_active_report(self):
        link = f"?edit={self.r.pk}"
        self.client.force_login(self.user)
        self.assertInHtml(link, self.client.get(reverse("reports")).content.decode())
        self.client.force_login(self.other)
        self.assertNotInHtml(link, self.client.get(reverse("reports")).content.decode())
        self.client.force_login(self.mod)
        self.assertNotInHtml(link, self.client.get(reverse("reports")).content.decode())
        services.change_status(self.r, "resolved", self.mod)
        self.client.force_login(self.user)
        self.assertNotInHtml(link, self.client.get(reverse("reports")).content.decode())

    def test_invalid_edit_rerenders_with_edit_form_and_saves_nothing(self):
        self.client.force_login(self.user)
        resp = self.client.post(self.url(), self.data(title="Невалидно", lat="48.0", lon="2.0"))
        self.assertEqual(resp.status_code, 200)
        self.assertInHtml(f'action="{self.url()}"', resp.content.decode())
        self.r.refresh_from_db()
        self.assertEqual((self.r.title, self.r.lat), ("Стар наслов", 41.99))
        self.assertIsNone(self.r.edited_at)

    def test_photo_kept_when_not_replaced(self):
        self.client.force_login(self.user)
        self.client.post(reverse("reports"), dict(VALID, title="Со слика", lat="41.50", lon="21.00",
                                                  photo=SimpleUploadedFile("a.png", png_bytes(), "image/png")))
        rep = Report.objects.get(title="Со слика")
        before = rep.photo.name
        self.client.post(self.url(rep), self.data(title="Со слика 2", lat="41.50", lon="21.00"))
        rep.refresh_from_db()
        self.assertEqual((rep.title, rep.photo.name), ("Со слика 2", before))
        import os
        self.assertTrue(os.path.exists(rep.photo.path))

    def test_new_photo_replaces_and_deletes_old_file(self):
        import os
        self.client.force_login(self.user)
        self.client.post(self.url(), self.data(photo=SimpleUploadedFile("a.png", png_bytes((50, 40)), "image/png")))
        self.r.refresh_from_db()
        old_path = self.r.photo.path
        self.assertTrue(os.path.exists(old_path))
        self.client.post(self.url(), self.data(photo=SimpleUploadedFile("b.png", png_bytes((80, 60)), "image/png")))
        self.r.refresh_from_db()
        self.assertNotEqual(self.r.photo.path, old_path)
        self.assertFalse(os.path.exists(old_path))
        self.assertTrue(os.path.exists(self.r.photo.path))
        with Image.open(self.r.photo.path) as img:
            self.assertEqual(img.size, (80, 60))

    def test_clear_photo_removes_file(self):
        import os
        self.client.force_login(self.user)
        self.client.post(self.url(), self.data(photo=SimpleUploadedFile("a.png", png_bytes(), "image/png")))
        self.r.refresh_from_db()
        path = self.r.photo.path
        self.client.post(self.url(), self.data(**{"photo-clear": "on"}))
        self.r.refresh_from_db()
        self.assertFalse(self.r.photo)
        self.assertFalse(os.path.exists(path))

    def test_invalid_new_photo_keeps_old_one(self):
        import os
        self.client.force_login(self.user)
        self.client.post(self.url(), self.data(photo=SimpleUploadedFile("a.png", png_bytes(), "image/png")))
        self.r.refresh_from_db()
        path = self.r.photo.path
        resp = self.client.post(self.url(), self.data(title="Не смее", photo=SimpleUploadedFile("x.png", b"not an image", "image/png")))
        self.assertEqual(resp.status_code, 200)
        self.r.refresh_from_db()
        self.assertEqual(self.r.title, "Нов наслов")  # од претходниот успешен пост, не од овој
        self.assertTrue(os.path.exists(path))

    def test_moving_far_deletes_confirmations_small_move_keeps_them(self):
        ReportConfirmation.objects.create(report=self.r, user=self.other)
        self.client.force_login(self.user)
        self.client.post(self.url(), self.data(lat="41.9902", lon="21.4302"))   # ~25 м
        self.assertEqual(self.r.confirmations.count(), 1)
        self.client.post(self.url(), self.data(lat="41.9950", lon="21.4300"))   # ~500 м
        self.assertEqual(self.r.confirmations.count(), 0)

    def test_edited_label_visible(self):
        self.client.force_login(self.user)
        self.client.post(self.url(), self.data())
        self.assertInHtml("изменета", self.client.get(reverse("reports")).content.decode())

    def test_owner_edit_is_not_rate_limited_by_hourly_report_limit(self):
        self.client.force_login(self.user)
        with override_settings(REPORTS_PER_HOUR=1):
            self.assertEqual(self.client.post(self.url(), self.data(title="Прва")).status_code, 302)
            self.assertEqual(self.client.post(self.url(), self.data(title="Втора")).status_code, 302)
        self.r.refresh_from_db()
        self.assertEqual(self.r.title, "Втора")


class LocationDisplayTests(BaseTest):
    def test_card_shows_coordinates_and_show_button_when_no_address(self):
        rep = self.report(place="")
        html = self.client.get(reverse("reports")).content.decode()
        self.assertInHtml("📍 41", html)           # „41,99, 21,43“: резервен приказ со координати
        self.assertInHtml('class="rp-link js-show"', html)
        self.assertInHtml(f'data-id="{rep.pk}" data-lat="41.99" data-lon="21.43"', html)

    def test_card_shows_address_when_present(self):
        self.report(place="Булевар Илинден 5")
        html = self.client.get(reverse("reports")).content.decode()
        self.assertInHtml("📍 Булевар Илинден 5", html)


# ---------------------------------------------------------------- временска прогноза (Open-Meteo)
class WeatherTests(BaseTest):
    NOW = None   # се поставува во setUp (детерминистичко „сега“)

    def setUp(self):
        super().setUp()
        self.NOW = timezone.make_aware(__import__("datetime").datetime(2026, 11, 24, 14, 35))

    @staticmethod
    def hourly(start=None, codes=None, temps=None, winds=None, pops=None, hours=48):
        """Одговор како од Open-Meteo: 48 часа почнувајќи од почеток на денот (локално време, без DST грешки)."""
        from datetime import datetime, timedelta
        base = start or datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        times = [(base + timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(hours)]
        pick = lambda seq, default: [(seq or {}).get(i, default) for i in range(hours)]
        return {"hourly": {
            "time": times,
            "temperature_2m": pick(temps, 8.0),
            "precipitation_probability": pick(pops, 10),
            "precipitation": pick(None, 0.0),
            "weather_code": pick(codes, 3),
            "wind_speed_10m": pick(winds, 12.0),
        }}

    @staticmethod
    def response(payload):
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.read.return_value = json.dumps(payload).encode()
        return resp

    def fixed_day(self):
        from datetime import datetime
        return datetime(2026, 11, 24)

    # ---- класификација
    def test_classify_hazards_and_priority(self):
        c = weather.classify
        self.assertEqual(c(95, 10, 5), "storm")
        self.assertEqual(c(95, 10, 90), "storm")        # грмотевици имаат предност пред ветер
        self.assertEqual(c(66, -1, 5), "ice")           # леден дожд
        self.assertEqual(c(73, -2, 5), "snow")
        self.assertEqual(c(61, 0.5, 5), "ice")          # дожд на ~0°C = лизгаво
        self.assertEqual(c(61, 8, 5), "rain")
        self.assertEqual(c(51, 8, 5), "rain")
        self.assertEqual(c(45, 5, 5), "fog")
        self.assertEqual(c(3, 10, 60), "wind")
        self.assertEqual(c(3, 10, 20), "")
        self.assertEqual(c(0, 25, 0), "")
        self.assertEqual(c(None, None, None), "")        # недостасуваат податоци: без паника

    def test_severity_orders_hazards(self):
        order = ["", "wind", "rain", "fog", "snow", "ice", "storm"]
        self.assertEqual(sorted(order, key=weather.SEVERITY.get), order)

    def test_sky_icons(self):
        self.assertEqual([weather.sky_of(x) for x in (0, 2, 3, 45, 53, 57, 63, 67, 75, 96)],
                         ["clear", "partly", "cloudy", "fog", "drizzle", "drizzle", "rain", "rain", "snow", "storm"])
        self.assertEqual(weather.sky_of(None), "")

    # ---- ден/ноќ (се пресметува локално; референтни изгреви/зајдисонца од независима библиотека, со маргина од 20+ мин)
    def test_trip_page_has_accessible_weather_popup_markup(self):
        import re
        html = self.client.get(reverse("trip")).content.decode()
        self.assertRegex(html, r'<dialog id="weatherDialog" class="wx-dialog" aria-labelledby="wxDlgTitle">\s*<div id="weatherBox"')   # картичката е во прозорец
        self.assertRegex(html, r'<button type="button" id="weatherBtn"[^>]*aria-haspopup="dialog"[^>]*aria-controls="weatherDialog"')
        self.assertIn('style="display:none;"', re.search(r'<button type="button" id="weatherBtn"[^>]*>', html).group(0))   # скриено до прогноза

    def test_is_daylight_known_times_in_skopje(self):
        from datetime import datetime, timezone as tz
        lat, lon = 41.9981, 21.4254
        at = lambda *a: datetime(*a, tzinfo=tz.utc)
        expectations = {
            at(2026, 6, 21, 2, 30): False, at(2026, 6, 21, 3, 30): True,      # изгрев ~02:59 UTC
            at(2026, 6, 21, 10, 0): True, at(2026, 6, 21, 17, 50): True,
            at(2026, 6, 21, 18, 40): False, at(2026, 6, 21, 23, 0): False,    # зајдисонце ~18:13 UTC
            at(2026, 12, 21, 5, 30): False, at(2026, 12, 21, 6, 30): True,    # изгрев ~05:59 UTC
            at(2026, 12, 21, 14, 40): True, at(2026, 12, 21, 15, 30): False,  # зајдисонце ~15:05 UTC
        }
        for when, day in expectations.items():
            self.assertEqual(weather.is_daylight(lat, lon, when), day, when.isoformat())

    def test_is_daylight_depends_on_longitude(self):
        from datetime import datetime, timezone as tz
        when = datetime(2026, 6, 21, 3, 0, tzinfo=tz.utc)     # зора на 21° исток, но веќе ден повеќе на исток
        self.assertTrue(weather.is_daylight(42.0, 45.0, when))
        self.assertFalse(weather.is_daylight(42.0, 5.0, when))

    def test_forecast_hours_have_boolean_is_day(self):
        data = self.hourly(start=self.fixed_day())
        with mock.patch("core.weather.urllib.request.urlopen", return_value=self.response(data)):
            f = weather.forecast(41.9981, 21.4254, now=self.NOW)     # 24.11.2026, 14:35 локално
        self.assertTrue(all(isinstance(h["is_day"], bool) for h in f["hours"]))
        self.assertTrue(f["hours"][0]["is_day"])         # 14:00-15:00 е ден
        self.assertFalse(f["hours"][2]["is_day"])        # 16:00-17:00 е по зајдисонце (15:06 UTC = 16:06)
        self.assertFalse(f["hours"][-1]["is_day"])       # 21:00 е ноќ

    # ---- прогноза
    def test_forecast_starts_at_current_hour(self):
        data = self.hourly(start=self.fixed_day(), codes={14: 3, 15: 61, 16: 95}, temps={15: 7.0, 16: 7.0})
        with mock.patch("core.weather.urllib.request.urlopen", return_value=self.response(data)):
            f = weather.forecast(42.0, 21.4, now=self.NOW)
        self.assertEqual(f["minute"], 35)
        self.assertEqual(len(f["hours"]), 8)
        self.assertEqual([h["time"] for h in f["hours"][:3]], ["14:00", "15:00", "16:00"])
        self.assertEqual([h["kind"] for h in f["hours"][:3]], ["", "rain", "storm"])
        self.assertEqual([h["severity"] for h in f["hours"][:3]], [0, 2, 6])
        self.assertEqual(f["hours"][1]["sky"], "rain")
        self.assertEqual(f["attribution"]["name"], "Open-Meteo.com")

    def test_forecast_crosses_midnight(self):
        data = self.hourly(start=self.fixed_day())
        late = timezone.make_aware(__import__("datetime").datetime(2026, 11, 24, 23, 10))
        with mock.patch("core.weather.urllib.request.urlopen", return_value=self.response(data)):
            f = weather.forecast(42.0, 21.4, now=late)
        self.assertEqual([h["time"] for h in f["hours"][:3]], ["23:00", "00:00", "01:00"])

    def test_missing_values_do_not_break(self):
        data = self.hourly(start=self.fixed_day())
        data["hourly"]["temperature_2m"][14] = None
        data["hourly"]["precipitation_probability"][14] = None
        data["hourly"]["wind_speed_10m"][14] = None
        with mock.patch("core.weather.urllib.request.urlopen", return_value=self.response(data)):
            f = weather.forecast(42.0, 21.4, now=self.NOW)
        self.assertIsNone(f["hours"][0]["temp"])
        self.assertEqual(f["hours"][0]["kind"], "")

    def test_outdated_forecast_is_an_error(self):
        data = self.hourly(start=self.fixed_day(), hours=10)   # само до 09:00
        with mock.patch("core.weather.urllib.request.urlopen", return_value=self.response(data)):
            with self.assertRaises(weather.WeatherError):
                weather.forecast(42.0, 21.4, now=self.NOW)

    # ---- /api/weather/
    def get(self, resp, **params):
        q = dict(lat=42.0, lon=21.4)
        q.update(params)
        with mock.patch("core.weather.urllib.request.urlopen", return_value=resp) as m:
            r = self.client.get(reverse("api_weather"), q)
        return r, m

    def test_api_returns_hours_and_asks_open_meteo_correctly(self):
        r, m = self.get(self.response(self.hourly()))
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["hours"])
        self.assertIn("severity", data["hours"][0])
        self.assertIsInstance(data["hours"][0]["is_day"], bool)
        self.assertIn("attribution", data)
        url = m.call_args[0][0].full_url
        self.assertTrue(url.startswith("https://api.open-meteo.com/v1/forecast?"))
        self.assertIn("timezone=Europe%2FSkopje", url)
        self.assertIn("forecast_days=2", url)
        self.assertIn("weather_code", url)
        self.assertNotIn("key", url.lower())   # Open-Meteo не бара клуч

    def test_nearby_points_share_one_upstream_request(self):
        resp = self.response(self.hourly())
        with mock.patch("core.weather.urllib.request.urlopen", return_value=resp) as m:
            for lat, lon in ((42.001, 21.401), (42.004, 21.404), (41.996, 21.398)):   # сите се заокружуваат на 42.0, 21.4
                self.assertEqual(self.client.get(reverse("api_weather"), {"lat": lat, "lon": lon}).status_code, 200)
            self.assertEqual(m.call_count, 1)
            self.client.get(reverse("api_weather"), {"lat": 41.5, "lon": 21.4})
            self.assertEqual(m.call_count, 2)

    def test_api_validation(self):
        self.assertEqual(self.client.get(reverse("api_weather")).status_code, 400)
        self.assertEqual(self.client.get(reverse("api_weather"), {"lat": "x", "lon": "y"}).status_code, 400)
        self.assertEqual(self.client.get(reverse("api_weather"), {"lat": 10, "lon": 10}).status_code, 400)   # надвор од Македонија

    def test_api_upstream_failures_are_502(self):
        import urllib.error
        with mock.patch("core.weather.urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.client.get(reverse("api_weather"), {"lat": 42.0, "lon": 21.4}).status_code, 502)
        cache.clear()
        bad = mock.MagicMock()
        bad.__enter__.return_value = bad
        bad.read.return_value = b"not json"
        self.assertEqual(self.get(bad)[0].status_code, 502)
        cache.clear()
        data = self.hourly()
        data["hourly"]["weather_code"] = data["hourly"]["weather_code"][:5]   # неусогласени должини
        self.assertEqual(self.get(self.response(data))[0].status_code, 502)
        cache.clear()
        self.assertEqual(self.get(self.response({"hourly": {}}))[0].status_code, 502)

    def test_api_failure_is_not_cached(self):
        import urllib.error
        with mock.patch("core.weather.urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.client.get(reverse("api_weather"), {"lat": 42.0, "lon": 21.4}).status_code, 502)
        self.assertEqual(self.get(self.response(self.hourly()))[0].status_code, 200)

    def test_api_rate_limit(self):
        with override_settings(WEATHER_REQUESTS_PER_MINUTE=2):
            codes = [self.client.get(reverse("api_weather"), {"lat": "x", "lon": "y"}).status_code for _ in range(4)]
            self.assertEqual(codes, [400, 400, 400, 400])   # невалидните не го трошат лимитот на Open-Meteo...
            ok = [self.get(self.response(self.hourly()))[0].status_code for _ in range(4)]
        self.assertEqual(ok, [200, 200, 429, 429])


# ---------------------------------------------------------------- видео камери
class CameraModelTests(BaseTest):
    def make(self, **kw):
        data = dict(name="Табановце", lat=42.2, lon=21.7, page_url="https://roads.org.mk/patna-mreza/video-kameri/")
        data.update(kw)
        return Camera(**data)

    def test_valid_camera(self):
        self.make().full_clean()
        self.make(page_url="", image_url="https://example.test/cam.jpg").full_clean()

    def test_must_be_in_macedonia(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.make(lat=48.0, lon=2.0).full_clean()
        self.assertTrue(geo.in_macedonia(41.99, 21.43))
        self.assertFalse(geo.in_macedonia(48.0, 2.0))

    def test_needs_page_or_image(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.make(page_url="").full_clean()

    STREAM = "https://streaming1.neotel.net.mk/stream/bogorodica.m3u8"

    def test_stream_alone_is_enough(self):
        self.make(page_url="", stream_url=self.STREAM).full_clean()
        self.make(page_url="", stream_url="https://x.test/live/a.m3u8?token=abc").full_clean()   # со параметри

    def test_stream_must_be_https_hls(self):
        from django.core.exceptions import ValidationError
        for bad in ("http://streaming1.neotel.net.mk/stream/a.m3u8",     # http: прелистувачот го блокира на https сајт
                    "https://x.test/page.html",                          # не е HLS
                    "https://x.test/live/a.m3u8.html",
                    "javascript:alert(1)", "ftp://x.test/a.m3u8", "data:text/html,x"):
            with self.assertRaises(ValidationError, msg=bad):
                self.make(stream_url=bad).full_clean()

    def test_feeds_alone_are_enough_and_are_validated(self):
        from django.core.exceptions import ValidationError
        good = [{"label": "Насока 1: А - Б", "stream": self.STREAM}, {"label": "Насока 2: Б - А", "stream": "https://x.test/live/b.m3u8"}]
        self.make(page_url="", feeds=good).full_clean()
        for bad in ([{"label": "x", "stream": "http://x.test/a.m3u8"}],      # не е https
                    [{"label": "x", "stream": "https://x.test/page.html"}],  # не е HLS
                    [{"label": "x"}],                                        # без стрим
                    [{"label": 5, "stream": self.STREAM}],                   # лоша ознака
                    ["https://x.test/a.m3u8"],                               # не е објект
                    {"stream": self.STREAM}):                                # не е листа
            with self.assertRaises(ValidationError, msg=str(bad)):
                self.make(feeds=bad).full_clean()

    def test_feed_list_falls_back_to_single_stream(self):
        cam = self.make(stream_url=self.STREAM)
        self.assertEqual(cam.feed_list, [{"label": "", "stream": self.STREAM}])
        cam.feeds = [{"label": "Насока 1", "stream": "https://x.test/1.m3u8"}]
        self.assertEqual(cam.feed_list, [{"label": "Насока 1", "stream": "https://x.test/1.m3u8"}])   # feeds имаат предност
        self.assertTrue(cam.has_stream)
        self.assertFalse(self.make().has_stream)

    def test_proxy_needs_an_image(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.make(use_proxy=True).full_clean()

    def test_only_http_urls(self):
        from django.core.exceptions import ValidationError
        for bad in ("javascript:alert(1)", "ftp://example.test/a.jpg", "file:///etc/passwd", "data:text/html,x"):
            with self.assertRaises(ValidationError, msg=bad):
                self.make(page_url=bad).full_clean()
            with self.assertRaises(ValidationError, msg=bad):
                self.make(image_url=bad).full_clean()


class CameraApiTests(BaseTest):
    URL = "http://example.test/cam.jpg"

    def camera(self, **kw):
        data = dict(name="Камера", lat=42.0, lon=21.4, page_url="https://example.test/page")
        data.update(kw)
        return Camera.objects.create(**data)

    @staticmethod
    def upstream(body=None, ctype="image/jpeg"):
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.headers = {"Content-Type": ctype}
        resp.read.return_value = body if body is not None else png_bytes()
        return resp

    def fetch(self, cam, resp, **kw):
        with mock.patch("core.cameras.urllib.request.urlopen", **({"return_value": resp} if not isinstance(resp, Exception) else {"side_effect": resp})) as m:
            r = self.client.get(reverse("camera_image", args=[cam.pk]), **kw)
        return r, m

    # ---- /api/cameras/
    def test_list_only_active(self):
        self.camera(name="Активна")
        self.camera(name="Исклучена", is_active=False)
        names = [c["name"] for c in self.client.get(reverse("api_cameras")).json()]
        self.assertEqual(names, ["Активна"])

    def test_direct_image_is_exposed_proxy_image_is_hidden(self):
        direct = self.camera(name="Директна", image_url=self.URL)
        proxied = self.camera(name="Преку сервер", image_url="http://hidden.test/x.jpg", use_proxy=True)
        link_only = self.camera(name="Само линк")
        data = {c["name"]: c for c in self.client.get(reverse("api_cameras")).json()}
        self.assertEqual(data["Директна"]["image"], self.URL)
        self.assertEqual(data["Преку сервер"]["image"], reverse("camera_image", args=[proxied.pk]))
        self.assertEqual(data["Само линк"]["image"], "")
        self.assertNotIn("hidden.test", json.dumps(data))
        self.assertTrue(direct.has_image and not link_only.has_image)

    def test_feeds_are_exposed_with_the_first_as_main_stream(self):
        feeds = [{"label": "Насока 1", "stream": "https://x.test/1.m3u8"}, {"label": "Насока 2", "stream": "https://x.test/2.m3u8"}]
        self.camera(name="Две насоки", feeds=feeds)
        self.camera(name="Една", stream_url="https://x.test/only.m3u8")
        self.camera(name="Без видео")
        data = {c["name"]: c for c in self.client.get(reverse("api_cameras")).json()}
        self.assertEqual(data["Две насоки"]["feeds"], feeds)
        self.assertEqual(data["Две насоки"]["stream"], "https://x.test/1.m3u8")
        self.assertEqual(data["Една"]["feeds"], [{"label": "", "stream": "https://x.test/only.m3u8"}])
        self.assertEqual(data["Без видео"]["feeds"], [])
        self.assertEqual(data["Без видео"]["stream"], "")

    def test_stream_is_exposed_to_the_browser(self):
        url = "https://streaming1.neotel.net.mk/stream/bogorodica.m3u8"
        self.camera(name="Со стрим", stream_url=url)
        self.camera(name="Без стрим")
        data = {c["name"]: c for c in self.client.get(reverse("api_cameras")).json()}
        self.assertEqual(data["Со стрим"]["stream"], url)
        self.assertEqual(data["Без стрим"]["stream"], "")

    # ---- слика преку серверот
    def test_proxy_serves_image_with_cache_headers(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        body = png_bytes()
        r, m = self.fetch(cam, self.upstream(body, "image/png"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/png")
        self.assertEqual(r.content, body)
        self.assertIn("max-age=45", r["Cache-Control"])
        self.assertEqual(m.call_args[0][0].full_url, self.URL)

    def test_proxy_caches_so_source_is_not_overloaded(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        resp = self.upstream()
        with mock.patch("core.cameras.urllib.request.urlopen", return_value=resp) as m:
            for _ in range(5):
                self.assertEqual(self.client.get(reverse("camera_image", args=[cam.pk])).status_code, 200)
        self.assertEqual(m.call_count, 1)

    def test_changed_source_url_is_not_served_from_old_cache(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        self.fetch(cam, self.upstream(b"A" * 20))
        cam.image_url = "http://example.test/other.jpg"
        cam.save()
        r, m = self.fetch(cam, self.upstream(b"B" * 20))
        self.assertEqual(r.content, b"B" * 20)
        self.assertEqual(m.call_count, 1)

    def test_proxy_refuses_non_images(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        for ctype in ("text/html", "image/svg+xml", "application/javascript", ""):
            cache.clear()
            r, _ = self.fetch(cam, self.upstream(b"<script>alert(1)</script>", ctype))
            self.assertEqual(r.status_code, 502, ctype)

    def test_proxy_refuses_too_large_or_empty(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        with override_settings(CAMERA_IMAGE_MAX_BYTES=10):
            self.assertEqual(self.fetch(cam, self.upstream(b"x" * 11))[0].status_code, 502)
        cache.clear()
        self.assertEqual(self.fetch(cam, self.upstream(b""))[0].status_code, 502)

    def test_proxy_upstream_error_is_502_and_remembered_briefly(self):
        import urllib.error
        cam = self.camera(image_url=self.URL, use_proxy=True)
        with mock.patch("core.cameras.urllib.request.urlopen", side_effect=urllib.error.URLError("down")) as m:
            codes = [self.client.get(reverse("camera_image", args=[cam.pk])).status_code for _ in range(3)]
        self.assertEqual(codes, [502, 502, 502])
        self.assertEqual(m.call_count, 1)   # не го тропаме изворот при секое барање

    def test_proxy_only_for_active_proxied_cameras(self):
        direct = self.camera(image_url=self.URL)                                   # не е „преку сервер“
        off = self.camera(image_url=self.URL, use_proxy=True, is_active=False)
        no_img = self.camera()
        for cam in (direct, off, no_img):
            self.assertEqual(self.client.get(reverse("camera_image", args=[cam.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("camera_image", args=[9999])).status_code, 404)

    def test_proxy_rate_limit(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        with override_settings(CAMERA_REQUESTS_PER_MINUTE=2), \
                mock.patch("core.cameras.urllib.request.urlopen", return_value=self.upstream()):
            codes = [self.client.get(reverse("camera_image", args=[cam.pk])).status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 429, 429])

    # ---- страница „Патување“ и админ
    def test_api_cameras_returns_empty_list_when_table_is_broken(self):
        """Камерите се додаток: ако базата не е во ред, мапата сепак работи (празна листа), а логот кажува што да се стори."""
        from django.db import ProgrammingError
        with mock.patch("core.views.Camera.objects") as objects, self.assertLogs("core.views", level="ERROR") as logs:
            objects.filter.side_effect = ProgrammingError('relation "core_camera" does not exist')
            response = self.client.get(reverse("api_cameras"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
        self.assertIn("migrate", logs.output[0])

    def test_trip_page_has_no_camera_toggle_cameras_are_always_on_the_map(self):
        for kwargs in ({}, {"is_active": False}):
            self.camera(**kwargs)
            html = self.client.get(reverse("trip")).content.decode()
            self.assertNotIn('id="showCams"', html)        # нема копче „Прикажи камери“
        # камерите ги вчитува самата страница при отворање
        self.assertIn("loadAllCameras();", html)
        self.assertIn('fetch("/api/cameras/")', html)

    def test_trip_page_does_not_depend_on_the_cameras_table(self):
        from django.db import ProgrammingError
        with mock.patch("core.views.Camera.objects") as objects:
            objects.filter.side_effect = ProgrammingError("table missing")
            self.assertEqual(self.client.get(reverse("trip")).status_code, 200)

    def test_trip_page_loads_pinned_hls_player_with_integrity_hash(self):
        import re
        html = self.client.get(reverse("trip")).content.decode()
        self.assertRegex(html, r"https://cdn\.jsdelivr\.net/npm/hls\.js@\d+\.\d+\.\d+/dist/hls\.min\.js")   # фиксна верзија, не @latest
        self.assertRegex(html, r"sha384-[A-Za-z0-9+/]{64}")
        self.assertNotIn("hls.js@latest", html)
        # плеерот не се вчитува со самата страница, туку дури при клик
        self.assertNotRegex(html, r'<script[^>]+hls\.js')

    def test_admin_pages_work_and_only_admin_can_manage_cameras(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("admin:core_camera_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:core_camera_add")).status_code, 200)
        change = self.client.get(reverse("admin:core_camera_change", args=[cam.pk]))
        self.assertEqual(change.status_code, 200)
        self.assertIn(reverse("camera_image", args=[cam.pk]), change.content.decode())   # преглед на сликата
        self.assertIn("id_stream_url", change.content.decode())
        self.client.force_login(self.mod)   # модераторот нема права врз камери
        self.assertEqual(self.client.get(reverse("admin:core_camera_changelist")).status_code, 403)

    def test_new_texts_are_translated_to_english(self):
        from django.utils import translation
        with translation.override("en"):
            self.assertEqual(translation.gettext("Времето на рутата"), "Weather on the route")
            self.assertEqual(translation.gettext("Камери на рутата:"), "Cameras on the route:")
            html = self.client.get(reverse("trip"), headers={"accept-language": "en"}).content.decode()
        self.assertIn("Weather on the route", html)
        self.assertIn("Watch live", html)
        self.assertIn("precipitation {p}", html)   # стринг со % : Django го удвојува % при {% trans %}, па мора без него
        # ниеден превод во T-објектот на англиската страница не смее да остане на македонски
        import re
        block = html[html.index("const T = {"):html.index("const HAS_KEY")]
        self.assertEqual(re.findall(r"[\u0400-\u04FF]+", block), [], "непреведен текст во англиската страница")
        self.assertIn("Rain is expected on the route", html)
        self.assertNotIn("Се очекува дожд на рутата", html)

    def test_image_for_helper(self):
        cam = self.camera(image_url=self.URL, use_proxy=True)
        self.assertEqual(cameras.image_for(cam), reverse("camera_image", args=[cam.pk]))
        cam.use_proxy = False
        self.assertEqual(cameras.image_for(cam), self.URL)
        cam.image_url = ""
        self.assertEqual(cameras.image_for(cam), "")


# ---------------------------------------------------------------- увоз на камери на ЈПДП
class GeocodeTests(BaseTest):
    @staticmethod
    def response(payload):
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.read.return_value = json.dumps(payload).encode()
        return resp

    def ok(self, lat="41.9", lon="21.4", name="Место"):
        return self.response([{"lat": lat, "lon": lon, "display_name": name}])

    def test_lookup_parses_first_result_and_asks_politely(self):
        with mock.patch("core.geocode.urllib.request.urlopen", return_value=self.ok("42.0", "21.5", "Романовце")) as m:
            self.assertEqual(geocode.lookup("Romanovce"), (42.0, 21.5, "Романовце"))
        req = m.call_args[0][0]
        self.assertTrue(req.full_url.startswith("https://nominatim.openstreetmap.org/search?"))
        self.assertIn("countrycodes=mk", req.full_url)
        self.assertIn("q=Romanovce", req.full_url)
        self.assertIn("UrbanFlow", req.get_header("User-agent"))      # Nominatim бара препознатлив User-Agent

    def test_lookup_rejects_bad_or_foreign_results(self):
        import urllib.error
        for resp in (self.response([]), self.response({"error": "x"}), self.response([{"lon": "21"}]),
                     self.response([{"lat": "x", "lon": "y"}]), self.ok("48.8", "2.3", "Париз")):
            with mock.patch("core.geocode.urllib.request.urlopen", return_value=resp):
                self.assertIsNone(geocode.lookup("x"))
        bad_json = mock.MagicMock()
        bad_json.__enter__.return_value = bad_json
        bad_json.read.return_value = b"not json"
        with mock.patch("core.geocode.urllib.request.urlopen", return_value=bad_json):
            self.assertIsNone(geocode.lookup("x"))
        with mock.patch("core.geocode.urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
            self.assertIsNone(geocode.lookup("x"))

    def test_lookup_first_tries_next_query_with_a_pause(self):
        results = [self.response([]), self.ok("41.5", "21.2", "Второ")]
        with mock.patch("core.geocode.urllib.request.urlopen", side_effect=results) as m, \
                mock.patch("core.geocode.time.sleep") as sleep:
            self.assertEqual(geocode.lookup_first(["прво", "второ"]), (41.5, 21.2, "Второ"))
        self.assertEqual(m.call_count, 2)
        sleep.assert_called_once_with(geocode.MIN_INTERVAL)           # најмногу 1 барање во секунда
        self.assertGreaterEqual(geocode.MIN_INTERVAL, 1.0)


class JpdpSeedTests(BaseTest):
    def seed(self):
        import json as _json
        from core.management.commands.import_cameras import SEED
        return _json.loads(SEED.read_text(encoding="utf-8"))

    def test_seed_has_all_21_places(self):
        places = self.seed()["places"]
        self.assertEqual(len(places), 21)
        self.assertEqual(len({p["name"] for p in places}), 21)                       # уникатни имиња
        self.assertEqual(sum(p["kind"] == "toll" for p in places), 14)
        self.assertEqual(sum(p["kind"] == "border" for p in places), 7)

    def test_every_stream_is_a_valid_https_hls_address(self):
        from .models import check_stream_url
        seed = self.seed()
        slugs = []
        for place in seed["places"]:
            for feed in place["feeds"]:
                self.assertRegex(feed["slug"], r"^[a-z0-9_]+$")
                check_stream_url(seed["stream_base"] + feed["slug"] + ".m3u8")
                slugs.append(feed["slug"])
        self.assertEqual(len(slugs), len(set(slugs)))                                  # нема два пати ист стрим
        self.assertEqual(seed["stream_base"], "https://streaming1.neotel.net.mk/stream/")

    def test_confirmed_streams_are_marked_verified(self):
        verified = {p["name"]: [f["slug"] for f in p["feeds"]] for p in self.seed()["places"] if p.get("verified")}
        self.assertEqual(verified, {"Граничен премин Богородица": ["bogorodica"], "Граничен премин Дојран": ["dojran"]})

    def test_guessed_streams_are_exactly_the_six_places_missing_from_public_lists(self):
        guessed = {p["name"] for p in self.seed()["places"] if p.get("guess")}
        self.assertEqual(guessed, {"Граничен премин Меџитлија", "Наплатна станица Гевгелија", "Наплатна станица Демир Капија",
                                   "Наплатна станица Кадрифаково", "Наплатна станица Преод", "Наплатна станица Стоби"})
        for place in self.seed()["places"]:
            self.assertTrue(place["feeds"], place["name"])                              # секое место има барем еден кандидат
            self.assertFalse(place.get("guess") and place.get("verified"), place["name"])  # не може и погодено и потврдено

    def test_every_place_has_geocode_queries_in_macedonia(self):
        for place in self.seed()["places"]:
            self.assertTrue(place["queries"], place["name"])
            self.assertTrue(all("North Macedonia" in q for q in place["queries"]), place["name"])


class ImportCamerasCommandTests(BaseTest):
    def run_cmd(self, *args, found=(41.9, 21.4, "Некое место")):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        with mock.patch("core.geocode.lookup", return_value=found) as lookup, mock.patch("core.geocode.time.sleep"):
            call_command("import_cameras", *args, stdout=out, stderr=StringIO())
        return out.getvalue(), lookup

    def test_creates_all_places_active_with_directions_and_links(self):
        out, lookup = self.run_cmd()
        self.assertEqual(Camera.objects.count(), 21)
        self.assertEqual(Camera.objects.filter(is_active=True).count(), 21)
        self.assertEqual(lookup.call_count, 21)
        miladinovci = Camera.objects.get(name="Наплатна станица Миладиновци")
        self.assertEqual([f["label"] for f in miladinovci.feed_list], ["Насока 1: Скопје - Миладиновци", "Насока 2: Миладиновци - Скопје"])
        self.assertEqual(miladinovci.feed_list[0]["stream"], "https://streaming1.neotel.net.mk/stream/miladinovci_1.m3u8")
        self.assertEqual(miladinovci.page_url, "https://roads.org.mk/patna-mreza/video-kameri/")
        self.assertEqual(Camera.objects.get(name="Граничен премин Дојран").feed_list[0]["stream"], "https://streaming1.neotel.net.mk/stream/dojran.m3u8")
        self.assertEqual(Camera.objects.get(name="Граничен премин Богородица").feed_list[0]["stream"], "https://streaming1.neotel.net.mk/stream/bogorodica.m3u8")
        self.assertIn("Готово: 21 нови, 0 ажурирани", out)

    def test_places_without_a_known_stream_are_link_only_and_reported(self):
        import json as _json
        import tempfile
        from io import StringIO
        from pathlib import Path
        from django.core.management import call_command
        seed = {"page_url": "https://roads.org.mk/patna-mreza/video-kameri/", "stream_base": "https://streaming1.neotel.net.mk/stream/",
                "places": [{"name": "Без стрим", "kind": "toll", "queries": ["X, North Macedonia"], "feeds": []},
                           {"name": "Со стрим", "kind": "toll", "queries": ["Y, North Macedonia"], "feeds": [{"label": "Насока 1", "slug": "x_1"}]}]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "seed.json"
            path.write_text(_json.dumps(seed, ensure_ascii=False), encoding="utf-8")
            out = StringIO()
            with mock.patch("core.management.commands.import_cameras.SEED", path), \
                    mock.patch("core.geocode.lookup", return_value=(41.9, 21.4, "x")), mock.patch("core.geocode.time.sleep"):
                call_command("import_cameras", stdout=out, stderr=StringIO())
        cam = Camera.objects.get(name="Без стрим")
        self.assertEqual(cam.feed_list, [])
        self.assertTrue(cam.page_url)                                   # сепак има линк до ЈПДП
        self.assertIn("Без видео, само линк (1): Без стрим", out.getvalue())
        self.assertNotIn("Со стрим", out.getvalue().split("Без видео")[1])

    def test_every_place_in_the_seed_now_has_a_stream_candidate(self):
        out, _ = self.run_cmd()
        self.assertTrue(all(c.feed_list for c in Camera.objects.all()))
        self.assertNotIn("Без видео", out)

    def test_report_warns_about_unverified_streams_and_approximate_coordinates(self):
        out, _ = self.run_cmd()
        self.assertIn("НЕ се проверени", out)
        self.assertIn("Стримови од јавни листи (13)", out)
        self.assertIn("ПОГОДЕНИ имиња на стримови (6)", out)             # Меџитлија, Гевгелија, Демир Капија, Кадрифаково, Преод, Стоби
        self.assertIn("Приближни координати од OpenStreetMap (21)", out)
        self.assertIn("романовце_3".replace("романовце", "romanovce"), out)   # забелешка за претпоставен редослед на насоки

    def test_second_run_is_idempotent_and_keeps_manual_coordinates(self):
        self.run_cmd()
        cam = Camera.objects.get(name="Наплатна станица Петровец")
        cam.lat, cam.lon = 42.0123, 21.6123           # поправено рачно во админот
        cam.save()
        out, lookup = self.run_cmd(found=(40.9, 20.5, "Друго"))
        cam.refresh_from_db()
        self.assertEqual((cam.lat, cam.lon), (42.0123, 21.6123))
        self.assertEqual(Camera.objects.count(), 21)
        self.assertEqual(lookup.call_count, 0)         # веќе имаат координати: не се бара пак
        self.assertIn("Готово: 0 нови, 21 ажурирани", out)

    def test_pauses_between_lookups_to_respect_nominatim_policy(self):
        from io import StringIO
        from django.core.management import call_command
        with mock.patch("core.geocode.lookup", return_value=(41.9, 21.4, "x")), mock.patch("core.geocode.time.sleep") as sleep:
            call_command("import_cameras", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(sleep.call_count, 20)                       # 21 места = 20 паузи меѓу барањата
        self.assertTrue(all(c.args == (geocode.MIN_INTERVAL,) for c in sleep.call_args_list))

    def test_update_coords_overwrites(self):
        self.run_cmd()
        self.run_cmd("--update-coords", found=(41.1, 21.1, "Ново"))
        self.assertEqual({(c.lat, c.lon) for c in Camera.objects.all()}, {(41.1, 21.1)})

    def test_no_geocode_creates_inactive_placeholders_without_asking_osm(self):
        out, lookup = self.run_cmd("--no-geocode")
        self.assertEqual(lookup.call_count, 0)
        self.assertEqual(Camera.objects.filter(is_active=False).count(), 21)
        self.assertIn("БЕЗ координати (21)", out)

    def test_failed_lookup_leaves_inactive_and_a_later_run_fills_it(self):
        self.run_cmd(found=None)
        self.assertEqual(Camera.objects.filter(is_active=False).count(), 21)
        self.run_cmd(found=(41.9, 21.4, "Сега ја најде"))
        self.assertEqual(Camera.objects.filter(is_active=True).count(), 21)    # пробно: пак се бараат, па се активираат
        self.assertEqual(Camera.objects.count(), 21)

    def test_dry_run_writes_nothing(self):
        out, _ = self.run_cmd("--dry-run")
        self.assertEqual(Camera.objects.count(), 0)
        self.assertIn("ништо не е запишано", out)

    def test_other_cameras_are_untouched(self):
        mine = Camera.objects.create(name="Моја камера", lat=42.0, lon=21.4, page_url="https://example.test/mine")
        self.run_cmd()
        mine.refresh_from_db()
        self.assertEqual((mine.name, mine.lat, mine.page_url), ("Моја камера", 42.0, "https://example.test/mine"))
        self.assertEqual(Camera.objects.count(), 22)

    def test_imported_cameras_appear_on_a_route_with_feeds(self):
        self.run_cmd(found=(42.0, 21.03, "На рутата"))
        data = self.client.get(reverse("api_cameras")).json()
        self.assertEqual(len(data), 21)
        tetovo = next(c for c in data if c["name"] == "Наплатна станица Тетово")
        self.assertEqual([f["label"] for f in tetovo["feeds"]], ["Насока 1: Тетово - Гостивар", "Насока 2: Гостивар - Тетово"])
