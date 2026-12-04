from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Report, ReportStatusChange
from .roles import ensure_moderators_group


@receiver(post_save, sender=Report)
def log_report_created(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        ReportStatusChange.objects.create(
            report=instance, old_status="", new_status=instance.status, changed_by=instance.reporter,
        )


@receiver(post_delete, sender=Report)
def delete_report_photo(sender, instance, **kwargs):
    if instance.photo:
        instance.photo.delete(save=False)


def create_groups(sender, **kwargs):
    ensure_moderators_group()
