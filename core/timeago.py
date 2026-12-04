from django.utils import timezone
from django.utils.translation import get_language


def _units(n, en_one, en_many, mk_one, mk_many, en):
    if en:
        return f"{n} {en_one if n == 1 else en_many}"
    return f"{n} {mk_one if n == 1 else mk_many}"


def time_ago(value):

    if not value:
        return ""
    en = (get_language() or "mk").startswith("en")
    secs = max(int((timezone.now() - value).total_seconds()), 0)
    if secs >= 30 * 86400:
        date = timezone.localtime(value).strftime("%d.%m.%Y")
        return f"on {date}" if en else f"на {date}"
    days, rest = divmod(secs, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        pairs = [(days, "day", "days", "ден", "дена"), (hours, "hour", "hours", "час", "часа")]
    elif hours:
        pairs = [(hours, "hour", "hours", "час", "часа"), (minutes, "minute", "minutes", "минута", "минути")]
    else:
        pairs = [(minutes, "minute", "minutes", "минута", "минути")]
    parts = [_units(n, a, b, c, d, en) for n, a, b, c, d in pairs if n]
    if not parts:
        return "less than a minute ago" if en else "пред помалку од минута"
    text = (" and " if en else " и ").join(parts)
    return f"{text} ago" if en else f"пред {text}"