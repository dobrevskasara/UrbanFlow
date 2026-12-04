"""Внесува (или ажурира) ги камерите на ЈПДП од core/data/jpdp_cameras.json.

  python manage.py import_cameras              # координати од OpenStreetMap (приближни)
  python manage.py import_cameras --no-geocode # без интернет за координати: камерите се неактивни додека не ги внесеш
  python manage.py import_cameras --dry-run    # само покажува што би направил

Безбедно е да се пушти повеќепати: камерите се наоѓаат по име, а координатите што си ги сменил во админот не се допираат
(освен со --update-coords).
"""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand

from core import geocode
from core.models import Camera

SEED = Path(__file__).resolve().parents[2] / "data" / "jpdp_cameras.json"
PLACEHOLDER = (41.6086, 21.7453)


class Command(BaseCommand):
    help = "Ги внесува камерите на ЈПДП (имиња, насоки, стримови) и бара приближни координати од OpenStreetMap."

    def add_arguments(self, parser):
        parser.add_argument("--no-geocode", action="store_true", help="не бара координати од OpenStreetMap")
        parser.add_argument("--update-coords", action="store_true", help="ги пребришува координатите на веќе внесени камери")
        parser.add_argument("--dry-run", action="store_true", help="не запишува ништо во базата")

    def handle(self, *args, **options):
        seed = json.loads(SEED.read_text(encoding="utf-8"))
        base, page_url = seed["stream_base"], seed["page_url"]
        created = updated = 0
        no_video, no_coords, approx, check_streams, guessed, notes = [], [], [], [], [], []
        first_lookup = True

        for place in seed["places"]:
            name = place["name"]
            feeds = [{"label": f["label"], "stream": f"{base}{f['slug']}.m3u8"} for f in place.get("feeds", [])]
            camera = Camera.objects.filter(name=name).first()
            has_real_coords = bool(camera) and (camera.lat, camera.lon) != PLACEHOLDER
            need_coords = (not has_real_coords) or options["update_coords"]

            coords, where = None, ""
            if need_coords:
                if "lat" in place and "lon" in place:
                    coords, where = (place["lat"], place["lon"]), "од датотеката"
                elif not options["no_geocode"]:
                    if not first_lookup:
                        geocode.pause()
                    first_lookup = False
                    found = geocode.lookup_first(place.get("queries", []))
                    if found:
                        coords, where = (found[0], found[1]), "OpenStreetMap, приближно: " + found[2][:60]

            is_new = camera is None
            if is_new:
                camera = Camera(name=name, lat=PLACEHOLDER[0], lon=PLACEHOLDER[1], is_active=False)
            if coords:
                camera.lat, camera.lon = coords
                camera.is_active = True
            camera.page_url = page_url
            camera.feeds = feeds
            camera.stream_url = ""   # насоките се чуваат во `feeds`

            try:
                camera.full_clean()
            except ValidationError as e:
                self.stderr.write(f"✗ {name}: {e}")
                continue
            created += is_new
            updated += not is_new
            if not options["dry_run"]:
                camera.save()

            line = f"✔ {name}"
            if coords:
                line += f" — {coords[0]:.4f}, {coords[1]:.4f} ({where})"
                if where.startswith("OpenStreetMap"):
                    approx.append(name)
            elif has_real_coords:
                line += " — координатите останале (веќе внесени)"
            else:
                line += " — БЕЗ координати (неактивна)"
                no_coords.append(name)
            line += f" · видео: {len(feeds)} {'насока' if len(feeds) == 1 else 'насоки'}" if feeds else " · само линк (нема познат стрим)"
            self.stdout.write(line)
            if not feeds:
                no_video.append(name)
            elif place.get("guess"):
                guessed.append(name)
            elif not place.get("verified"):
                check_streams.append(name)
            if place.get("note"):
                notes.append(f"{name}: {place['note']}")

        self.stdout.write("")
        self.stdout.write(f"Готово{' (проба, ништо не е запишано)' if options['dry_run'] else ''}: {created} нови, {updated} ажурирани.")
        if no_coords:
            self.stdout.write(f"\nБЕЗ координати ({len(no_coords)}), неактивни: внеси ги во /admin/ (десен клик во Google Maps) и штиклирај „Активна“:\n  " + "\n  ".join(no_coords))
        if approx:
            self.stdout.write(f"\nПриближни координати од OpenStreetMap ({len(approx)}): може да се неколку километри од вистинското место, провери на мапата и поправи во админот.")
        if check_streams:
            self.stdout.write(f"\nСтримови од јавни листи ({len(check_streams)}), НЕ се проверени: кликни на секоја камера и види дали се пушта видеото. Што не се пушта, исправи или избриши во админот.")
        if guessed:
            self.stdout.write(f"\nПОГОДЕНИ имиња на стримови ({len(guessed)}), нема во јавни листи: " + ", ".join(guessed) +
                              "\n  Ако некое не се пушта, балончето пишува причина (HTTP 404 = погрешно име): тогаш точното име е на мапата на ЈПДП.")
        if no_video:
            self.stdout.write(f"\nБез видео, само линк ({len(no_video)}): " + ", ".join(no_video))
        for n in notes:
            self.stdout.write(f"\nЗабелешка: {n}")
