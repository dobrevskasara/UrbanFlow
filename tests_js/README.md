# JavaScript тестови (по избор)

Го извршуваат **вистинскиот JavaScript од страниците** во симулиран прелистувач (jsdom), со лажен Google Maps.
Не бараат Google клуч ни интернет.

```bash
# 1) еднаш: инсталирај jsdom (потребен е Node.js)
cd tests_js && npm install jsdom && cd ..

# 2) рендерирај ги страниците и пушти ги тестовите
DB_ENGINE=sqlite SECRET_KEY=test python tests_js/render_pages.py
node tests_js/trip_test.js       # избор на рута, алтернативи, пријави на рутата, совет
node tests_js/trip_extras_test.js  # камери на рутата, прогноза, временско правило во советот, отпорност
node tests_js/trip_weather_test.js # лента на времето по долга рута, реченица, најлошо место, сцени, пристапност
DUMP_PREVIEW=weather_preview.html node tests_js/trip_weather_test.js   # (по избор) статичен преглед на сите сцени
node tests_js/parking_test.js    # филтер за плаќање
```

`_rendered/` и `node_modules/` не се чуваат во Git.
