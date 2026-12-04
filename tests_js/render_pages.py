# """Ги рендерира страниците „Патување“ и „Паркинзи“ во tests_js/_rendered/ за JavaScript тестовите.
#
# Користење (од коренот на проектот):
#     DB_ENGINE=sqlite SECRET_KEY=test python tests_js/render_pages.py
# """
#
# import os
# import sys
# from pathlib import Path
#
# ROOT = Path(__file__).resolve().parent.parent
# sys.path.insert(0, str(ROOT))
# os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
#
# import django  # noqa: E402
#
# django.setup()
#
# from django.test import Client  # noqa: E402
# from django.test.utils import override_settings, setup_test_environment  # noqa: E402
#
# setup_test_environment()
# out = Path(__file__).resolve().parent / "_rendered"
# out.mkdir(exist_ok=True)
#
# with override_settings(ALLOWED_HOSTS=["*"], SECURE_SSL_REDIRECT=False):
#     for name, url in (("trip", "/trip/"), ("parking", "/parkings/")):
#         html = Client().get(url, headers={"accept-language": "mk"}).content.decode()
#         (out / f"{name}.html").write_text(html, encoding="utf-8")
#         print("рендерирано:", out / f"{name}.html")

"""Ги рендерира страниците во tests_js/_rendered/ за JavaScript тестовите.

Користење (од коренот на проектот, потребна е DB_ENGINE=sqlite или PostgreSQL за тест-база):
    DB_ENGINE=sqlite SECRET_KEY=test python tests_js/render_pages.py
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.test.runner import DiscoverRunner  # noqa: E402
from django.test.utils import override_settings, setup_test_environment  # noqa: E402

setup_test_environment()
out = Path(__file__).resolve().parent / "_rendered"
out.mkdir(exist_ok=True)


def save(name, response):
    (out / f"{name}.html").write_text(response.content.decode(), encoding="utf-8")
    print("рендерирано:", out / f"{name}.html")


runner = DiscoverRunner(verbosity=0, interactive=False)
old_config = runner.setup_databases()
try:
    from django.contrib.auth import get_user_model

    from core.models import Report

    ana = get_user_model().objects.create_user("ana", password="x")
    # пријава направена со клик на мапата: без адреса
    report = Report.objects.create(title="Затворен пат", description="Затворен е.", lat=41.99, lon=21.43, reporter=ana)

    with override_settings(ALLOWED_HOSTS=["*"], SECURE_SSL_REDIRECT=False):
        mk = {"headers": {"accept-language": "mk"}}
        save("trip", Client().get("/trip/", **mk))
        save("parking", Client().get("/parkings/", **mk))
        owner = Client()
        owner.force_login(ana)
        save("reports", owner.get("/reports/", **mk))
        save("reports_edit", owner.get(f"/reports/?edit={report.pk}", **mk))
finally:
    runner.teardown_databases(old_config)