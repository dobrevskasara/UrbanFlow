// Прогноза: лента по долга рута (7 точки), реченица, најлошо место, жива позадина (10 сценарија), отпорност.
const { JSDOM } = require("jsdom");
const fs = require("fs");
const html = fs.readFileSync(require("path").join(__dirname, "_rendered", "trip.html"), "utf8");

const calls = { markers: [], pan: [], zoom: [], fetched: [], showModal: 0 };
class Poly { constructor(o){ this.o=o; } setMap(m){ this.o.map=m; } addListener(){} }
class Marker { constructor(o){ this.o=o; this.l={}; calls.markers.push(this); } set map(m){ this._m=m; this.gone=!m; } get map(){return this._m;} addListener(e,f){ this.l[e]=f; } }
class Bounds { extend(){} }
let info;
class Info { constructor(){ info = this; } addListener(){} setContent(h){ this.html=h; } open(o){ this.opened=o; } close(){} }
class GMap { constructor(){ this.controls={ [1]: { push(){} } }; } fitBounds(){} panTo(p){ calls.pan.push(p); } setZoom(z){ calls.zoom.push(z); } }
const google = { maps: {
  LatLngBounds: Bounds, Polyline: Poly, ControlPosition: { TOP_RIGHT: 1 },
  importLibrary: async n => ({
    maps: { Map: GMap, InfoWindow: Info },
    marker: { AdvancedMarkerElement: Marker },
    geocoding: { Geocoder: class { async geocode(o){ return { results:[{ geometry:{ location:{ lat:()=>41.6, lng:()=> o.address==="A"?20.8:22.6 } } }] }; } } },
    places: { Place: { searchNearby: async () => ({ places: [] }) } },
    geometry: { encoding: { decodePath: s => JSON.parse(s).map(([la,lo]) => ({ lat:()=>la, lng:()=>lo })) } },
  })[n],
}};

// долга рута: 13 темиња на секои 0.15° по ширина 41.6 (≈150 км)
const verts = Array.from({ length: 13 }, (_, i) => [41.6, +(20.8 + i * 0.15).toFixed(2)]);
const payload = { duration: 6000, static_duration: 5600, distance: 150000, polyline: JSON.stringify(verts),
  speeds: [], reports: [], cameras: [], alternatives: [] };

const H = (o) => Object.assign({ time:"14:00", temp:12, pop:0, precip:0, wind:8, code:0, sky:"clear", is_day:true, kind:"", severity:0 }, o);
const RAIN = H({ temp:6, pop:80, precip:1.4, code:63, sky:"rain", kind:"rain", severity:2 });
const FOG = H({ temp:5, pop:10, code:45, sky:"fog", kind:"fog", severity:3 });
const uniform = h => () => h;
const scenarios = {
  route:  lon => (lon >= 21.3 && lon < 22.2 ? RAIN : H({})),                 // дожд на сред рутата
  mixed:  lon => (lon < 21.3 ? FOG : lon < 21.95 ? RAIN : H({})),            // магла, па дожд, па ведро
  "clear-day": uniform(H({})),
  "clear-night": uniform(H({ is_day:false })),
  "partly-day": uniform(H({ code:2, sky:"partly" })),
  cloudy: uniform(H({ code:3, sky:"cloudy", temp:9 })),
  "storm-night": uniform(H({ code:95, sky:"storm", kind:"storm", severity:6, is_day:false, temp:15, pop:90 })),
  snow: uniform(H({ code:73, sky:"snow", kind:"snow", severity:4, temp:-2, pop:70 })),
  fog: uniform(FOG),
  wind: uniform(H({ code:3, sky:"cloudy", kind:"wind", severity:1, wind:65 })),
  ice: uniform(H({ code:66, sky:"rain", kind:"ice", severity:5, temp:-1, pop:60 })),
  nulls: uniform(H({ temp:null, pop:null })),
  partial: lon => (lon < 21.3 ? H({ temp:null }) : lon < 22.0 ? H({ temp:6 }) : H({ temp:12 })),   // некои точки без температура
};
let scenario = "route";
const dump = {};   // за статичен преглед (DUMP_PREVIEW=датотека)

const dom = new JSDOM(html, { runScripts: "dangerously", pretendToBeVisual: true, url: "http://localhost/trip/",
  beforeParse(w) {
    w.google = google;
    w.HTMLMediaElement.prototype.play = () => Promise.resolve();
    // jsdom нема showModal/close: ги симулираме како прелистувач (close праќа настан „close“)
    w.HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); calls.showModal++; };
    w.HTMLDialogElement.prototype.close = function () { if (this.hasAttribute("open")) { this.removeAttribute("open"); this.dispatchEvent(new w.Event("close")); } };
    w.HTMLMediaElement.prototype.pause = () => {};
    w.fetch = async url => {
      url = String(url); calls.fetched.push(url);
      if (url.startsWith("/api/weather/")) {
        if (scenario === "fail") return { ok:false, status:502, json: async () => ({ error:"upstream" }) };
        const lon = Number(new URL(url, "http://x").searchParams.get("lon"));
        const h = scenarios[scenario](lon);
        return { ok:true, status:200, json: async () => ({ lat:41.6, lon, minute:10, hours: Array.from({ length: 8 }, () => ({ ...h })), attribution:{ name:"Open-Meteo.com", url:"https://open-meteo.com/" } }) };
      }
      if (url.includes("detail=1")) return { ok:true, status:200, json: async () => JSON.parse(JSON.stringify(payload)) };
      return { ok:true, status:200, json: async () => ({ duration: 6000, static_duration: 5600, distance: 150000 }) };
    };
  } });
const w = dom.window, d = w.document;
const sleep = ms => new Promise(r => setTimeout(r, ms));
let failed = 0;
const check = (name, cond) => { console.log((cond ? "PASS" : "FAIL") + "  " + name); if (!cond) failed++; };
const $ = id => d.getElementById(id);
const search = async () => { $("from").value = "A"; $("to").value = "B"; $("go").click(); await sleep(350); };
const box = () => $("weatherBox");
const btn0 = () => $("weatherBtn");
const cols = () => [...box().querySelectorAll('.wx-col[role="listitem"]')];
const pins = () => calls.markers.filter(m => m.o.content && m.o.content.className === "wx-pin");
const closeAll = () => { const x = $("weatherDialog"); if (x.hasAttribute("open")) { x.removeAttribute("open"); x.dispatchEvent(new w.Event("close")); } };
const sentence = () => (box().querySelector(".wx-sentence") || {}).textContent || "";
const fx = sel => box().querySelectorAll(".wx-fx " + sel).length;

(async () => {
  await sleep(50);
  const msg0 = $("msg").textContent;
  await w.initMap();
  await sleep(30);
  check("камери: невалиден одговор од /api/cameras/ = тивко (пораката на страницата не се менува)", calls.fetched.some(u => u.startsWith("/api/cameras/")) && $("msg").textContent === msg0);

  // ---- чисти функции
  check("број точки по должина на рута", [0, 8300, 50000, 100000, 150000, 400000].map(w.weatherPointCount).join() === "3,3,3,5,7,7");
  const S = (...kinds) => kinds.map((k, i) => ({ km: i * 10, etaMin: i, h: { kind: k, severity: { "": 0, wind: 1, rain: 2, fog: 3, snow: 4 }[k], temp: 10 } }));
  const a = w.weatherSummary(S("rain", "rain", "", ""));
  check("резиме: соседни исти услови се спојуваат", a.segs.length === 1 && a.segs[0].from === 0 && a.segs[0].to === 1);
  check("резиме: по најлошиот дел е мирно = „потоа се смирува“", a.clearsAfter === true);
  check("резиме: ако најлошото е на крајот, нема „потоа“", w.weatherSummary(S("", "rain", "rain")).clearsAfter === false);
  check("резиме: ако потоа има друг услов, не е „смирено“", w.weatherSummary(S("fog", "", "rain")).clearsAfter === false);
  check("резиме: најтежок услов е најлош (магла > дожд)", w.weatherSummary(S("rain", "fog", "rain")).worst.kind === "fog");
  check("резиме: при иста тежина првиот", (() => { const r = w.weatherSummary(S("rain", "", "rain")); return r.worst.from === 0; })());
  check("резиме: без опасност нема најлошо", w.weatherSummary(S("", "", "")).worst === null);

  // ---- долга рута со дожд на средината
  scenario = "route";
  await search();
  check("долга рута: 7 точки", cols().length === 7);
  check("првата е „Почеток“, последната „Крај“, средните со километри", /Почеток/.test(cols()[0].textContent) && /Крај/.test(cols()[6].textContent) && cols()[1].textContent.includes("25 км") && cols()[5].textContent.includes("125 км"));
  check("секоја точка е посебно барање (7 различни мрежи)", calls.fetched.filter(u => u.startsWith("/api/weather/")).length === 7);
  check("реченица: најлош дел со километри и време, па „потоа се смирува“", /^Дожд од 50 до 100 км, околу \d\d:\d\d\. Потоа времето се смирува\.$/.test(sentence()));
  check("само средните 3 точки се предупредувачки (боја + ⚠)", cols().map(c => c.classList.contains("warn") && c.textContent.includes("⚠")).join() === "false,false,true,true,true,false,false");
  check("голема температура и икона од почетокот", box().querySelector(".wx-bigtemp").textContent === "12°C" && box().querySelector(".wx-bigico").textContent.includes("☀"));
  check("ленти на врнежи: 80% = висока, 0% = нема", (() => { const b = [...box().querySelectorAll(".wx-bar > span")]; return b.length === 7 && b[0].style.height === "0px" && b[3].style.height === "27px"; })());
  check("проценти под лентите", [...box().querySelectorAll(".wx-pop")].map(p => p.textContent).join() === "0%,0%,80%,80%,80%,0%,0%");
  const dots = [...box().querySelectorAll(".wx-dot")];
  const pts = box().querySelector("polyline").getAttribute("points").split(" ");
  check("крива на температура: 7 точки на линијата и 7 маркери", dots.length === 7 && pts.length === 7 && !pts.join().includes("NaN"));
  check("поладно = пониско на кривата", parseFloat(dots[3].style.top) > parseFloat(dots[0].style.top));
  dump.route = { btn: btn0().outerHTML, box: box().outerHTML };
  check("сцена: дожд преку ден со капки", /wx-rain/.test(box().className) && /wx-day/.test(box().className) && fx(".drop") === 24);
  check("позадината е декоративна (aria-hidden)", box().querySelector(".wx-fx").getAttribute("aria-hidden") === "true");
  check("пристапност: листа од колони со опис, копче за затворање со име", !!box().querySelector('.wx-row[role="list"]') && /Дожд/.test(cols()[3].getAttribute("aria-label")) && /6°C/.test(cols()[3].getAttribute("aria-label")) && box().querySelector(".wx-close").getAttribute("aria-label") === "Затвори" && box().querySelector(".wx-close").type === "button");
  const chip = box().querySelector(".wx-worst");
  check("копче „најлошо место“", chip && chip.tagName === "BUTTON" && chip.type === "button" && chip.textContent.includes("Најлошо: Дожд, околу 50 км"));
  check("3 пина на мапата на местата со дожд", pins().length === 3 && pins().every(p => !p.gone));
  chip.click();
  const pan = calls.pan[calls.pan.length - 1];
  check("клик: мапата се центрира на најлошото место", pan && pan.lat === 41.6 && pan.lng > 21.3 && pan.lng < 21.6 && calls.zoom[calls.zoom.length - 1] === 11);
  check("клик: балонче со детали", typeof info.html === "string" && info.html.includes("Дожд") && info.html.includes("50 км") && info.html.includes("6°C") && info.html.includes("врнежи 80%") && info.opened);
  const firstPins = pins();
  pins()[0].l.click();
  check("клик на пин: балонче", info.html.includes("Дожд"));

  // ---- попап (dialog)
  const dlg = $("weatherDialog"), btn = $("weatherBtn");
  const chipsText = () => [...dlg.querySelectorAll(".wx-chip")].map(c => c.textContent.trim());
  check("копче во панелот: наслов, температура, реченица и боја на сцената", btn.style.display === "flex" && btn.textContent.includes("Времето на рутата · 12°C") && /Дожд од 50 до 100 км/.test(btn.querySelector("small").textContent) && /wx-rain/.test(btn.className) && btn.classList.contains("wx-open"));
  check("копчето најавува попап и има текстуален опис", btn.getAttribute("aria-haspopup") === "dialog" && btn.getAttribute("aria-controls") === "weatherDialog" && /прогнозата/.test(btn.getAttribute("aria-label")) && /Дожд/.test(btn.getAttribute("aria-label")));
  check("картичката не е во панелот, туку во прозорец", dlg.contains(box()) && !$("result").contains(box()));
  check("попапот е затворен додека не се кликне", !dlg.hasAttribute("open") && !d.documentElement.classList.contains("wx-lock") && calls.showModal === 0);
  btn.click();
  check("клик: се отвора МОДАЛЕН прозорец (showModal)", dlg.hasAttribute("open") && calls.showModal === 1);
  check("позадината не се скролира додека е отворен", d.documentElement.classList.contains("wx-lock"));
  check("фокусот оди на копчето ✕", d.activeElement && d.activeElement.classList.contains("wx-close"));
  check("прозорецот е именуван преку својот наслов", dlg.getAttribute("aria-labelledby") === "wxDlgTitle" && $("wxDlgTitle").textContent === "Времето на рутата");
  check("чипови: температура, врнежи, ветер, без „по мрак“ преку ден", chipsText().join("|") === "🌡 6° – 12°|💧 Врнежи до 80%|💨 Ветар до 8 км/ч");
  box().querySelector(".wx-sentence").click();
  check("клик во содржината не го затвора прозорецот", dlg.hasAttribute("open"));
  dlg.click();
  check("клик на заматената позадина го затвора", !dlg.hasAttribute("open") && !d.documentElement.classList.contains("wx-lock"));
  check("по затворање фокусот се враќа на копчето", d.activeElement === btn);
  btn.click();
  box().querySelector(".wx-close").click();
  check("копчето ✕ го затвора", !dlg.hasAttribute("open") && d.activeElement === btn);
  btn.click();
  dlg.removeAttribute("open"); dlg.dispatchEvent(new w.Event("close"));   // Esc: прелистувачот го затвора и праќа „close“
  check("Esc: се чисти заклучувањето и фокусот се враќа", !d.documentElement.classList.contains("wx-lock") && d.activeElement === btn);
  btn.click();
  const panBefore = calls.pan.length;
  box().querySelector(".wx-worst").click();
  check("„Најлошо место“ во прозорецот го затвора и ја центрира мапата", !dlg.hasAttribute("open") && calls.pan.length === panBefore + 1);
  btn.click();
  $("go").click();
  check("ново пребарување додека е отворен: прозорецот се затвора, копчето се крие", !dlg.hasAttribute("open") && btn.style.display === "none" && !d.documentElement.classList.contains("wx-lock"));
  await sleep(350);
  check("по пребарувањето копчето се појавува повторно", btn.style.display === "flex" && !dlg.hasAttribute("open"));
  btn.click();
  check("повторно отворање ја има свежата содржина", dlg.hasAttribute("open") && cols().length === 7);
  closeAll();

  // ---- мешани услови: магла, па дожд, па ведро
  scenario = "mixed";
  await search();
  check("нов приказ ги тргнува старите пинови", firstPins.every(p => p.gone));
  dump.mixed = { btn: btn0().outerHTML, box: box().outerHTML };
  check("најлошо е магла (потешка од дожд), без „потоа“ бидејќи има уште дожд", /^Магла од 0 до 25 км/.test(sentence()) && !sentence().includes("Потоа"));
  check("сцена: магла", /wx-fog/.test(box().className) && fx(".fogbank") === 3);

  // ---- сите сцени
  const table = [
    ["clear-day",   /wx-clear/, /wx-day/,   () => fx(".sun") === 1 && fx(".star") === 0],
    ["clear-night", /wx-clear/, /wx-night/, () => fx(".star") === 16 && fx(".sun") === 0],
    ["partly-day",  /wx-partly/, /wx-day/,  () => fx(".sun") === 1 && fx(".cloud") === 2],
    ["cloudy",      /wx-cloudy/, /wx-day/,  () => fx(".cloud") === 4 && fx(".sun") === 0],
    ["storm-night", /wx-storm/, /wx-night/, () => fx(".drop") === 30 && fx(".flash") === 1],
    ["snow",        /wx-snow/, /wx-day/,    () => fx(".flake") === 20 && fx(".drop") === 0],
    ["wind",        /wx-wind/, /wx-day/,    () => fx(".streak") === 7],
    ["ice",         /wx-ice/, /wx-day/,     () => fx(".drop.ice") === 22],
  ];
  for (const [name, cls, dn, effects] of table) {
    scenario = name;
    await search();
    dump[name] = { btn: btn0().outerHTML, box: box().outerHTML };
    check(`сцена „${name}“: клас и честички`, cls.test(box().className) && dn.test(box().className) && effects());
  }

  scenario = "clear-night";
  await search();
  check("ноќ: чип „Дел од патот по мрак“", [...dlg.querySelectorAll(".wx-chip")].some(c => c.textContent.includes("Дел од патот по мрак")) && /wx-night/.test(btn.className));
  scenario = "clear-day";
  await search();
  check("ведро: само температура и ветер (нема врнежи, нема „по мрак“)", [...dlg.querySelectorAll(".wx-chip")].map(c => c.textContent.trim()).join("|") === "🌡 12°|💨 Ветар до 8 км/ч");
  check("ведро: без опасност = без копче и без пинови, температура околу 12°", box().querySelector(".wx-worst") === null && pins().every(p => p.gone) && sentence() === "Без опасни услови на рутата. Температура околу 12°.");
  scenario = "storm-night";
  await search();
  check("грмотевици на целата рута: од 0 до 150 км, без „потоа“", /^Грмотевици од 0 до 150 км/.test(sentence()) && !sentence().includes("Потоа"));

  // ---- недостасуваат податоци
  scenario = "nulls";
  await search();
  check("без температура/врнежи: цртежот е читлив (–), без NaN", box().querySelector(".wx-bigtemp").textContent === "–" && sentence() === "Без опасни услови на рутата." && [...box().querySelectorAll(".wx-pop")].every(p => p.textContent === "–") && !box().innerHTML.includes("NaN") && !box().innerHTML.includes("undefined"));

  scenario = "partial";
  await search();
  const pd = [...box().querySelectorAll(".wx-dot")];
  const pt = box().querySelector("polyline").getAttribute("points");
  check("делумно без температура: точката без податок е на средина (50%), другите по температура", parseFloat(pd[0].style.top) === 50 && parseFloat(pd[3].style.top) > parseFloat(pd[6].style.top) && !pt.includes("NaN"));
  check("делумно без температура: колоната покажува „–“, останатите бројки", cols()[0].querySelector(".wx-temp").textContent === "–" && /°/.test(cols()[3].querySelector(".wx-temp").textContent) && box().querySelector(".wx-bigtemp").textContent === "–");
  check("делумно без температура: опсегот ги зема само познатите (6° до 12°)", /Температура од 6° до 12°/.test(sentence()));

  // ---- грешка на прогнозата
  scenario = "storm-night";
  await search();
  const before = pins().filter(p => !p.gone).length;
  scenario = "fail";
  await search();
  check("прогнозата падна: копчето, картичката и пиновите се тргнати", before > 0 && box().style.display === "none" && btn.style.display === "none" && pins().every(p => p.gone));
  check("при пад советот и страницата работат", $("advice").style.display === "block");

  // ---- CSS: „намали анимации“
  check("намалени анимации: честичките се криеме", /prefers-reduced-motion: reduce\)\s*\{[^}]*\.wx-fx i \{ animation: none !important;/.test(html.replace(/\r/g, "")));
  const flashLine = html.split("\n").find(l => l.includes("@keyframes wxflash")) || "";
  const flashes = [...flashLine.matchAll(/(\d+)% \{ opacity: ([.\d]+); \}/g)].filter(m => Number(m[2]) > 0).length;
  const cycle = Number((html.match(/wxflash (\d+)s infinite/) || [])[1]);
  check("громот: најмногу 3 блеска во секунда (безбедно за фоточувствителни)", flashes > 0 && cycle > 0 && flashes / cycle <= 3);

  const sunAlpha = Number((html.match(/\.wx-fx \.sun \{[^}]*radial-gradient\(circle, rgba\(\d+, \d+, \d+, ([.\d]+)\)/) || [])[1]);
  check("сјајот на сонцето е слаб (текстот врз него останува читлив)", sunAlpha > 0 && sunAlpha <= 0.45);

  if (process.env.DUMP_PREVIEW) {
    const css = [...html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map(m => m[1]).join("\n");
    const titles = { route: "Дожд на средина од рутата", mixed: "Магла, па дожд", "clear-day": "Ведро (ден)", "clear-night": "Ведро (ноќ)", "partly-day": "Делумно облачно",
      cloudy: "Облачно", "storm-night": "Грмотевици (ноќ)", snow: "Снег", wind: "Силен ветер", ice: "Поледица" };
    const cards = Object.keys(titles).map((k, i) => '<section><h3>' + titles[k] + '</h3>' + dump[k].btn.replace("weatherDialog", "dlg" + i) +
      '<dialog class="wx-dialog" id="dlg' + i + '" aria-labelledby="wxDlgTitle' + i + '">' + dump[k].box.replace("wxDlgTitle", "wxDlgTitle" + i) + '</dialog></section>').join("\n");
    const script = '<script>document.querySelectorAll("section").forEach(s=>{const b=s.querySelector(".wx-open"),d=s.querySelector("dialog");' +
      'b.addEventListener("click",()=>{d.showModal();document.documentElement.classList.add("wx-lock");d.querySelector(".wx-close").focus();});' +
      'd.addEventListener("close",()=>{document.documentElement.classList.remove("wx-lock");b.focus();});' +
      'd.addEventListener("click",e=>{if(e.target===d)d.close();});d.querySelector(".wx-close").addEventListener("click",()=>d.close());});</script>';
    fs.writeFileSync(process.env.DUMP_PREVIEW, '<!doctype html><html lang="mk"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">' +
      '<title>Преглед: временска прогноза по рутата</title><style>' + css + '</style><style>body{font:14px system-ui,sans-serif;background:#eef3f5;margin:0;padding:20px}' +
      'h1{font-size:18px}p.n{max-width:760px;color:#41545c}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:18px;align-items:start}' +
      'section h3{margin:0 0 4px;font-size:13px;color:#41545c}</style><h1>Временска прогноза по рутата: сцени</h1>' +
      '<p class="n">Кликни на копчето под секоја сцена за да се отвори попапот. Преглед направен од вистинскиот код на страницата (примерни податоци); во апликацијата податоците се живи од Open-Meteo, за избраната рута. Затвори со ✕, Esc или клик надвор. Анимациите се исклучуваат ако во системот е вклучено „намали анимации“.</p>' +
      '<div class="grid">' + cards + '</div>' + script + '</html>');
  }

  const css = html.replace(/\r/g, "");
  check("попап: анимацијата се исклучува при „намали анимации“", /prefers-reduced-motion: reduce\)\s*\{[^}]*\.wx-dialog\[open\][^}]*animation: none/.test(css));
  check("попап: на мобилен е лист од долу", /max-width: 576px\)\s*\{[^}]*\.wx-dialog \{[^}]*margin: auto 0 0/.test(css) && /animation-name: wxsheet/.test(css));
  check("попап: заматена позадина (::backdrop)", /\.wx-dialog::backdrop \{[^}]*backdrop-filter: blur/.test(css));

  console.log(failed ? `\n${failed} FAILED` : "\nALL PASSED");
  process.exit(failed ? 1 : 0);
})();
