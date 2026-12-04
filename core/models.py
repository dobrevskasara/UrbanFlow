import os
import uuid

from django.conf import settings
from urllib.parse import urlparse

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models
from django.utils.translation import gettext_lazy as _

from . import geo


def avatar_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower() or ".jpg"
    return f"avatars/user_{instance.user_id}{ext}"


def report_photo_path(instance, filename):
    return f"reports/{uuid.uuid4().hex}.jpg"


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    photo = models.ImageField(upload_to=avatar_path, blank=True)

    def __str__(self):
        return f"Profile({self.user})"


class Report(models.Model):
    STATUSES = [
        ("new", _("Нова")),
        ("confirmed", _("Потврдена")),
        ("in_progress", _("Во обработка")),
        ("resolved", _("Решена")),
    ]

    title = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    place = models.CharField(max_length=200, blank=True)
    lat = models.FloatField()
    lon = models.FloatField()
    photo = models.ImageField(upload_to=report_photo_path, blank=True)
    status = models.CharField(max_length=20, choices=STATUSES, default="new")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="reports")
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("Пријава")
        verbose_name_plural = _("Пријави")

    def __str__(self):
        return self.title

    @property
    def is_active(self):
        return self.status != "resolved"


class ReportStatusChange(models.Model):

    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="history")
    old_status = models.CharField(max_length=20, blank=True, choices=Report.STATUSES)
    new_status = models.CharField(max_length=20, choices=Report.STATUSES)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="status_changes")
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name = _("Промена на статус")
        verbose_name_plural = _("Историја на статуси")

    def __str__(self):
        return f"{self.report_id}: {self.old_status or '—'} → {self.new_status}"


class ReportConfirmation(models.Model):

    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="confirmations")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="report_confirmations")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["report", "user"], name="unique_confirmation_per_user"),
        ]
        verbose_name = _("Потврда")
        verbose_name_plural = _("Потврди")

    def __str__(self):
        return f"{self.user_id} → {self.report_id}"


HTTP_URL = URLValidator(schemes=["http", "https"])


def check_stream_url(url):
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValidationError(_("Видео стримот мора да е на https (сајтот е https, а прелистувачот блокира мешана содржина)."))
    if not parsed.path.lower().endswith(".m3u8"):
        raise ValidationError(_("Видео стримот треба да е HLS адреса што завршува на .m3u8."))


class Camera(models.Model):

    name = models.CharField(_("Име"), max_length=120)
    lat = models.FloatField(_("Географска ширина"))
    lon = models.FloatField(_("Географска должина"))
    page_url = models.URLField(
        _("Страница со камерата"), max_length=500, blank=True, validators=[HTTP_URL],
        help_text=_("Линк до страницата на ЈПДП (или друг извор) каде се гледа камерата."),
    )
    image_url = models.URLField(
        _("Директна слика"), max_length=500, blank=True, validators=[HTTP_URL],
        help_text=_("Само ако изворот дозволува директно користење. Остави празно за да има само линк."),
    )
    stream_url = models.URLField(
        _("Видео стрим (HLS)"), max_length=500, blank=True, validators=[HTTP_URL],
        help_text=_("Адреса што завршува на .m3u8 и е на https. Видеото се пушта само кога корисникот ќе кликне „Гледај во живо“."),
    )
    feeds = models.JSONField(
        _("Насоки (видео стримови)"), default=list, blank=True,
        help_text=_("За камери со повеќе насоки: [{\"label\": \"Насока 1: …\", \"stream\": \"https://….m3u8\"}]. Првата се пушта прва."),
    )
    use_proxy = models.BooleanField(
        _("Прикажи ја сликата преку серверот"), default=False,
        help_text=_("Серверот ја презема сликата и ја кешира неколку секунди. Задолжително ако сликата е на http (сајтот е https)."),
    )
    is_active = models.BooleanField(_("Активна"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = _("Камера")
        verbose_name_plural = _("Камери")

    def __str__(self):
        return self.name

    @property
    def has_image(self):
        return bool(self.image_url)

    @property
    def feed_list(self):
        feeds = [f for f in (self.feeds or []) if isinstance(f, dict) and f.get("stream")]
        if feeds:
            return [{"label": str(f.get("label") or ""), "stream": f["stream"]} for f in feeds]
        return [{"label": "", "stream": self.stream_url}] if self.stream_url else []

    @property
    def has_stream(self):
        return bool(self.feed_list)

    def clean(self):
        super().clean()
        if self.lat is not None and self.lon is not None and not geo.in_macedonia(self.lat, self.lon):
            raise ValidationError(_("Координатите се надвор од Македонија."))
        if not (self.page_url or self.image_url or self.stream_url or self.feeds):
            raise ValidationError(_("Внеси барем линк до страницата, видео стрим или директна слика."))
        if self.stream_url:
            check_stream_url(self.stream_url)
        if self.feeds:
            if not isinstance(self.feeds, list):
                raise ValidationError(_("Насоките мора да бидат листа."))
            for feed in self.feeds:
                if not isinstance(feed, dict) or not isinstance(feed.get("stream"), str) or not isinstance(feed.get("label", ""), str):
                    raise ValidationError(_("Секоја насока мора да има „label“ и „stream“ (текст)."))
                check_stream_url(feed["stream"])
        if self.use_proxy and not self.image_url:
            raise ValidationError(_("За прикажување преку серверот потребна е директна слика."))
