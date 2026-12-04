from django.db import migrations


def backfill(apps, schema_editor):
    """За веќе постоечките пријави: еден почетен запис во историјата (со тековниот статус)."""
    Report = apps.get_model("core", "Report")
    Change = apps.get_model("core", "ReportStatusChange")
    already = set(Change.objects.values_list("report_id", flat=True))
    rows = []
    for r in Report.objects.exclude(pk__in=already).iterator():
        rows.append(Change(report_id=r.pk, old_status="", new_status=r.status, changed_by_id=r.reporter_id))
    Change.objects.bulk_create(rows)
    # auto_now_add го поставува „сега“; вистинското време е кога е создадена пријавата
    for c in Change.objects.filter(report_id__in=[x.report_id for x in rows]).select_related("report"):
        Change.objects.filter(pk=c.pk).update(created_at=c.report.created_at)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_report_photo_history_confirmations"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
