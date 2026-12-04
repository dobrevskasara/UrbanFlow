from django.contrib import admin
from django.utils.html import format_html

from . import services
from .models import Camera, Profile, Report, ReportConfirmation, ReportStatusChange


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "photo")


class ReportStatusChangeInline(admin.TabularInline):
    """Историја на статуси: само за читање (се пишува исклучиво преку services.change_status)."""
    model = ReportStatusChange
    extra = 0
    can_delete = False
    fields = ("created_at", "old_status", "new_status", "changed_by", "note")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("title", "status", "place", "reporter", "n_confirmations", "has_photo", "created_at")
    list_editable = ("status",)
    list_filter = ("status", "created_at")
    search_fields = ("title", "description", "place", "reporter__username", "reporter__email")
    readonly_fields = ("created_at", "photo_preview")
    fields = ("title", "description", "place", "lat", "lon", "status", "reporter", "photo", "photo_preview", "created_at")
    inlines = [ReportStatusChangeInline]
    actions = ["mark_confirmed", "mark_in_progress", "mark_resolved"]

    @admin.display(description="Потврди")
    def n_confirmations(self, obj):
        return obj.confirmations.count()

    @admin.display(description="Слика", boolean=True)
    def has_photo(self, obj):
        return bool(obj.photo)

    @admin.display(description="Преглед на сликата")
    def photo_preview(self, obj):
        if obj.pk and obj.photo:
            return format_html('<img src="{}" style="max-width:320px;border-radius:8px">', obj.photo.url)
        return "—"

    def save_model(self, request, obj, form, change):
        """Промена на статус од формата или од list_editable исто така влегува во историјата."""
        old = new_status = None
        if change and "status" in form.changed_data:
            old = Report.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
            if old is not None:
                new_status = form.cleaned_data["status"]
                obj.status = old
        super().save_model(request, obj, form, change)
        if new_status is not None and new_status != old:
            services.change_status(obj, new_status, request.user, "")

    def _bulk_status(self, request, queryset, status):
        for report in queryset:
            services.change_status(report, status, request.user, "")

    @admin.action(description="Означи како Потврдена")
    def mark_confirmed(self, request, queryset):
        self._bulk_status(request, queryset, "confirmed")

    @admin.action(description="Означи како Во обработка")
    def mark_in_progress(self, request, queryset):
        self._bulk_status(request, queryset, "in_progress")

    @admin.action(description="Означи како Решена")
    def mark_resolved(self, request, queryset):
        self._bulk_status(request, queryset, "resolved")


@admin.register(ReportConfirmation)
class ReportConfirmationAdmin(admin.ModelAdmin):
    list_display = ("report", "user", "created_at")
    readonly_fields = ("report", "user", "created_at")

    def has_add_permission(self, request):
        return False


@admin.register(Camera)
class CameraAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "lat", "lon", "has_page", "has_stream", "has_image", "use_proxy")
    list_editable = ("is_active", "use_proxy")
    list_filter = ("is_active", "use_proxy")
    search_fields = ("name", "page_url")
    fields = ("name", "lat", "lon", "page_url", "stream_url", "feeds", "image_url", "use_proxy", "is_active", "image_preview")
    readonly_fields = ("image_preview",)

    @admin.display(description="Страница", boolean=True)
    def has_page(self, obj):
        return bool(obj.page_url)

    @admin.display(description="Видео", boolean=True)
    def has_stream(self, obj):
        return obj.has_stream

    @admin.display(description="Слика", boolean=True)
    def has_image(self, obj):
        return obj.has_image

    @admin.display(description="Преглед")
    def image_preview(self, obj):
        from .cameras import image_for
        src = image_for(obj) if obj.pk else ""
        if src:
            return format_html('<img src="{}" style="max-width:320px;border-radius:8px">', src)
        return "—"
