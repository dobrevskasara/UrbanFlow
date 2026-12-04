from django.db import transaction

from .models import Report, ReportConfirmation, ReportStatusChange


@transaction.atomic
def change_status(report, new_status, user=None, note=""):
    if new_status not in dict(Report.STATUSES):
        raise ValueError(f"Невалиден статус: {new_status}")
    current = Report.objects.select_for_update().get(pk=report.pk)
    if current.status == new_status:
        report.status = current.status
        return None
    old = current.status
    report.status = new_status
    report.save(update_fields=["status"])
    return ReportStatusChange.objects.create(
        report=report, old_status=old, new_status=new_status,
        changed_by=user if getattr(user, "pk", None) else None,
        note=(note or "").strip()[:200],
    )


CONFIRM_OK = "ok"
CONFIRM_OWN = "own"
CONFIRM_DUPLICATE = "duplicate"
CONFIRM_CLOSED = "closed"


def confirm_report(report, user):
    if report.reporter_id == user.pk:
        return CONFIRM_OWN
    if report.status == "resolved":
        return CONFIRM_CLOSED
    _obj, created = ReportConfirmation.objects.get_or_create(report=report, user=user)
    return CONFIRM_OK if created else CONFIRM_DUPLICATE
