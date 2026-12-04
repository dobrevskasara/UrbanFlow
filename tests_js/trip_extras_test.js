// Камери на рутата + временска прогноза + 5-то правило во советот (вистинскиот JS од страницата, лажен Google Maps).
const { JSDOM } = require("jsdom");
const fs = require("fs");
const html = fs.readFileSync(require("path").join(__dirname, "_rendered", "trip.html"), "utf8");

const calls = { markers: [], fetched: [] };
class Poly { constructor(o){ this.o=o; this.l={}; } setMap(m){ this.o.map=m; } addListener(e,f){ this.l[e]=f; } }
class Marker { constructor(o){ this.o=o; this.l={}; calls.markers.push(this); } set map(m){ this._m=m; this.gone=!m; } get map(){return this._m;} addListener(e,f){ this.l[e]=f; } }
class Bounds { extend(){} }
let info;
class Info { constructor(){ info = this; } addListener(){} setContent(h){ this.html=h; } open(){ this.opened=true; } close(){} }
class Map { constructor(){ this.controls={ [1]: { push(){} } }; } fitBounds(){} panTo(){} setZoom(){} }
const google = { maps: {
  LatLngBounds: Bounds, Polyline: Poly, ControlPosition: { TOP_RIGHT: 1 },
  importLibrary: async n => ({
    maps: { Map, InfoWindow: Info },
    marker: { AdvancedMarkerElement: Marker },
    geocoding: { Geocoder: class { async geocode(o){ return { results:[{ geometry:{ location:{ lat:()=>42.0, lng:()=> o.address==="A"?21.0:21.1 } } }] }; } } },
    places: { Place: { searchNearby: async () => ({ places: [] }) } },
    geometry: { encoding: { decodePath: s => JSON.parse(s).map(([la,lo]) => ({ lat:()=>la, lng:()=>lo })) } },
  })[n],
}};

const STREAM = "https://streaming1.neotel.net.mk/stream/bogorodica.m3u8";
const STREAM2 = "https://streaming1.neotel.net.mk/stream/bogorodica_2.m3u8";
const hlsInstances = [];
let hlsSupported = true, nativeHls = false;
class FakeHls {
  static isSupported() { return hlsSupported; }
  static get Events() { return { ERROR: "hlsError" }; }
  constructor() { this.handlers = {}; this.destroyed = false; hlsInstances.push(this); }
  on(ev, fn) { this.handlers[ev] = fn; }
  loadSource(u) { this.src = u; }
  attachMedia(v) { this.media = v; }
  destroy() { this.destroyed = true; }
}

const cam1 = { id:1, name:"Камера А <b>x</b>", lat:42.0004, lon:21.03, page_url:"https://example.test/cam1", image:"/api/cameras/1/image/", stream: STREAM, feeds: [{ label:"Насока 1: A <b>x</b>", stream: STREAM }, { label:"Насока 2: Б", stream: STREAM2 }], along:2490, dist:45 };
const cam2 = { id:2, name:"Камера Б", lat:42.0003, lon:21.08, page_url:"javascript:alert(1)", image:"", stream:"https://streaming1.neotel.net.mk/stream/other.m3u8", feeds:[{ label:"", stream:"https://streaming1.neotel.net.mk/stream/other.m3u8" }], along:5500, dist:30 };
const cam3 = { id:3, name:"Камера В", lat:42.0002, lon:21.09, page_url:"https://example.test/cam3", image:"", stream:"http://insecure.test/live.m3u8", feeds:[{ label:"", stream:"http://insecure.test/live.m3u8" }], along:6500, dist:20 };
const payload = {
  duration: 600, static_duration: 560, distance: 8300,
  polyline: JSON.stringify([[42.0,21.0],[42.0,21.05],[42.0,21.1]]),
  speeds: [{ start:0, end:2, speed:"NORMAL" }], reports: [], cameras: [cam1, cam2, cam3],
  alternatives: [{ duration: 780, static_duration: 700, distance: 9100,
    polyline: JSON.stringify([[42.0,21.0],[41.982,21.05],[42.0,21.1]]), speeds: [], reports: [], cameras: [] }],
};

// 14:45 во тековниот час; сега врне, а за час (индекс 1) е ведро
const hour = (o) => Object.assign({ time:"14:00", temp:7.4, pop:80, precip:1.2, wind:10, code:63, sky:"rain", is_day:true, kind:"rain", severity:2 }, o);
const weatherOk = { lat:42.0, lon:21.05, minute:45, attribution:{ name:"Open-Meteo.com", url:"https://open-meteo.com/" },
  hours: [hour({}), hour({ time:"15:00", temp:9.0, pop:0, precip:0, code:0, sky:"clear", kind:"", severity:0 }),
          hour({ time:"16:00", temp:9.0, pop:0, precip:0, code:0, sky:"clear", kind:"", severity:0 })] };

let weatherMode = "ok";   // ok | fail | garbage
const timers = { set: [], cleared: [], st: [] };
const dom = new JSDOM(html, { runScripts: "dangerously", pretendToBeVisual: true, url: "http://localhost/trip/",
  beforeParse(w) {
    w.google = google;
    w.setInterval = (fn, ms) => { timers.set.push({ fn, ms }); return timers.set.length; };   // лажен часовник: тестот не чека 30 секунди
    w.clearInterval = id => timers.cleared.push(id);
    // само тајмерите на плеерот (15 сек. и 5 мин.) се лажни и ги „пуштаме“ рачно; останатите се вистински
    const realST = w.setTimeout.bind(w), realCT = w.clearTimeout.bind(w);
    w.setTimeout = (fn, ms, ...a) => {
      if (ms === 15000 || ms === 300000) { const t = { fake: true, fn, ms, cleared: false }; timers.st.push(t); return t; }
      return realST(fn, ms, ...a);
    };
    w.clearTimeout = id => { if (id && id.fake) id.cleared = true; else realCT(id); };
    w.HTMLMediaElement.prototype.play = () => Promise.resolve();
    w.HTMLMediaElement.prototype.pause = () => {};
    w.HTMLMediaElement.prototype.canPlayType = () => (nativeHls ? "maybe" : "");
    w.fetch = async url => {
      url = String(url); calls.fetched.push(url);
      if (url.startsWith("/api/weather/")) {
        if (weatherMode === "fail") return { ok:false, status:502, json: async () => ({ error:"upstream" }) };
        if (weatherMode === "garbage") return { ok:true, status:200, json: async () => ({ duration: 1 }) };
        return { ok:true, status:200, json: async () => JSON.parse(JSON.stringify(weatherOk)) };
      }
      if (url.startsWith("/api/cameras/")) return { ok:true, status:200, json: async () => JSON.parse(JSON.stringify([cam1, cam2, cam3])) };   // сите камери
      // секој одговор е нов објект (како при вистинско барање), за да не се делат пресметани полиња меѓу пребарувањата
      if (url.includes("detail=1")) return { ok:true, status:200, json: async () => JSON.parse(JSON.stringify(payload)) };
      const offset = Number(new URL(url, "http://x").searchParams.get("offset"));
      const dur = { 15: 560, 30: 400, 60: 700 }[offset] || 600;    // за 30 мин е најбрзо (3+ мин побрзо)
      return { ok:true, status:200, json: async () => ({ duration: dur, static_duration: 560, distance: 8300 }) };
    };
  } });
const w = dom.window, d = w.document;
const sleep = ms => new Promise(r => setTimeout(r, ms));
let failed = 0;
const check = (name, cond) => { console.log((cond ? "PASS" : "FAIL") + "  " + name); if (!cond) failed++; };
const $ = id => d.getElementById(id);
const search = async () => { $("from").value = "A"; $("to").value = "B"; $("go").click(); await sleep(500); };
const camPins = () => calls.markers.filter(m => m.o.content && m.o.content.classList && m.o.content.classList.contains("cam-pin"));

(async () => {
  await sleep(50);
  await w.initMap();
  await sleep(30);

  // ---- камери: секогаш на мапата, без копче
  check("нема копче „Прикажи камери“", $("showCams") === null && !/Прикажи ги сите камери/.test(d.body.textContent));
  check("камерите се на мапата веднаш (без клик и без рута): 3 маркери 📷", camPins().length === 3 && camPins().every(p => !p.gone && p.o.content.textContent === "📷"));
  check("се вчитуваат еднаш при отворање на страницата", calls.fetched.filter(u => u.startsWith("/api/cameras/")).length === 1);
  check("без рута нема означени „на рута“", camPins().every(p => !p.o.content.classList.contains("on-route")));
  check("пред клик: нема видео и не се вчитува hls.js", d.querySelector("video") === null && !d.querySelector('script[src*="hls.js"]'));

  await search();

  // ---- камери на рутата
  const items = [...d.querySelectorAll("#routeCameras .rr-item")];
  check("3 камери на рута А во листата", items.length === 3);
  check("по редослед по рутата, со растојание", items[0].textContent.includes("2.5 км од почетокот") && items[0].textContent.includes("45 м од рутата"));
  check("името е текст (нема XSS)", $("routeCameras").querySelector(".rr-title b") === null && items[0].textContent.includes("Камера А <b>x</b>"));
  check("камерите на рутата се означени на мапата (прстен), без втори маркери", camPins().length === 3 && camPins().every(p => p.o.content.classList.contains("on-route")));

  // ---- слика во живо веднаш во листата (без клик)
  const thumbs = [...d.querySelectorAll("#routeCameras .cam-thumb")];
  check("камерата со слика има сличица во листата, онаа без слика нема", thumbs.length === 1 && items[0].querySelector(".cam-thumb") && !items[1].querySelector(".cam-thumb"));
  check("сличицата е слика со свежа адреса", thumbs[0].getAttribute("src").startsWith("/api/cameras/1/image/?t="));
  check("означено е дека е во живо (освежување на 30 сек.)", items[0].textContent.includes("се освежува на секои 30 секунди"));
  check("автоматско освежување на 30 секунди", timers.set.length === 1 && timers.set[0].ms === 30000);
  const firstSrc = thumbs[0].getAttribute("src");
  await sleep(5);
  timers.set[0].fn();
  check("по 30 сек. сликата е освежена (нова адреса)", thumbs[0].getAttribute("src") !== firstSrc && thumbs[0].getAttribute("src").startsWith("/api/cameras/1/image/?t="));
  thumbs[0].dispatchEvent(new w.Event("error"));
  check("ако сликата не се вчита, сличицата се крие (не останува расипана)", thumbs[0].style.display === "none");
  timers.set[0].fn();
  check("следното освежување повторно се обидува", thumbs[0].style.display === "");

  // ---- видео: листата има копче, ништо не тече и не се вчитува пред клик
  const holders = () => [...d.querySelectorAll("#routeCameras .cam-player")];
  const liveTimers = () => timers.st.filter(t => !t.cleared);
  const lastHls = () => hlsInstances[hlsInstances.length - 1];
  check("листа: копче „Гледај во живо“ за двете камери со https стрим", holders().length === 2 && holders()[0].querySelector(".cam-play").textContent.includes("Гледај во живо"));
  check("листа: камера со http стрим нема копче (мешана содржина)", items[2].parentElement.querySelector(".cam-play") === null);
  check("после рутата сè уште: нема видео и не се вчитува hls.js", d.querySelector("video") === null && !d.querySelector('script[src*="hls.js"]'));

  // ---- клик на камера: балонче, а видеото почнува САМО (без втор клик)
  items[0].click();
  const node = info.html;
  check("балончето е DOM јазол (не HTML низа)", node && node.nodeType === 1);
  const vid0 = node.querySelector("video");
  check("видеото почнува само: без звук, автоматски, со контроли", vid0 && vid0.muted && vid0.autoplay && vid0.controls);
  check("порака „Се вчитува видеото“", node.textContent.includes("Се вчитува видеото"));
  const script1 = d.querySelector('script[src*="hls.js"]');
  check("hls.js: фиксна верзија, SRI и anonymous", script1 && /hls\.js@\d+\.\d+\.\d+\//.test(script1.src) && /^sha384-/.test(script1.integrity) && script1.crossOrigin === "anonymous");

  script1.onerror();
  await sleep(10);   // отфрлањето на Promise-от се обработува асинхроно
  check("ако hls.js не се вчита: порака, линк до ЈПДП и копче „пробај пак“", node.textContent.includes("не може да се прикаже овде") && /плеерот не може да се вчита/.test(node.textContent) && !!node.querySelector('.cam-player a[href="https://example.test/cam1"]') && !!node.querySelector(".cam-play"));
  node.querySelector(".cam-play").click();
  const scripts = d.querySelectorAll('script[src*="hls.js"]');
  check("„пробај пак“ вчитува hls.js одново (не останува заглавено)", scripts.length === 2);
  w.Hls = FakeHls;
  scripts[1].onload();
  await sleep(10);
  const inst = lastHls();
  check("hls.js го добива стримот и плеерот", inst && inst.src === STREAM && inst.media === node.querySelector("video"));
  check("тајмери: 15 сек. за старт и 5 мин. максимум", liveTimers().map(t => t.ms).sort((a, b) => a - b).join() === "15000,300000");
  node.querySelector("video").dispatchEvent(new w.Event("playing"));
  check("кога видеото почнува: нема порака, останува само 5-минутниот лимит", !node.textContent.includes("Се вчитува") && liveTimers().map(t => t.ms).join() === "300000");

  // ---- истото балонче: слика, линк, извор
  const img = node.querySelector("img");
  check("слика со свежа адреса (?t=)", img && img.getAttribute("src").startsWith("/api/cameras/1/image/?t="));
  const link = node.querySelector("a");
  check("линк до изворот се отвора безбедно", link && link.target === "_blank" && link.rel === "noopener" && link.href.startsWith("https://example.test/cam1"));
  check("наведен е изворот (ЈПДП)", node.textContent.includes("Јавно претпријатие за државни патишта"));
  img.dispatchEvent(new w.Event("error"));
  check("кога сликата не се вчита: порака наместо расипана слика", !node.querySelector("img") && node.textContent.includes("не е достапна"));

  // ---- друга камера: само еден стрим одеднаш, небезбеден линк се игнорира
  items[1].click();
  await sleep(10);
  const instB = lastHls();
  check("друга камера: претходниот стрим запира (само еден одеднаш)", inst.destroyed && instB !== inst && !instB.destroyed);
  check("и втората камера почнува сама (нејзин стрим)", instB.src === "https://streaming1.neotel.net.mk/stream/other.m3u8" && !!info.html.querySelector("video"));
  check("javascript: линк се игнорира, камерата без слика нема <img>", info.html.querySelector("a") === null && info.html.querySelector("img") === null);
  instB.handlers.hlsError({}, { fatal: true });
  check("порака за неуспех не покажува небезбеден (javascript:) линк, има „пробај пак“", info.html.textContent.includes("не може да се прикаже овде") && info.html.querySelector(".cam-player a") === null && !!info.html.querySelector(".cam-play"));

  // ---- камера со http стрим: нема плеер (мешана содржина)
  items[2].click();
  await sleep(10);
  check("http стрим: ниту плеер ни копче, и нема старт", info.html.querySelector(".cam-player") === null && info.html.querySelector("video") === null && lastHls() === instB);

  // ---- грешки и лимити на видеото (од балончето)
  items[0].click();
  await sleep(10);
  const inst2 = lastHls();
  check("повторно кликање на камерата: почнува пак сама", inst2 !== instB && inst2.src === STREAM && !!info.html.querySelector("video"));
  inst2.handlers.hlsError({}, { fatal: false });
  check("нефатална грешка не го прекинува видеото", !inst2.destroyed && !!info.html.querySelector("video"));
  inst2.handlers.hlsError({}, { fatal: true });
  check("фатална грешка: порака, линк и копче", inst2.destroyed && info.html.textContent.includes("не може да се прикаже овде") && !!info.html.querySelector(".cam-player a") && !!info.html.querySelector(".cam-play") && !info.html.querySelector("video"));
  check("по грешка нема останати тајмери", liveTimers().length === 0);

  info.html.querySelector(".cam-play").click();
  await sleep(10);
  const inst3 = lastHls();
  liveTimers().find(t => t.ms === 15000).fn();
  check("ако не почне за 15 сек. = неуспех", inst3.destroyed && info.html.textContent.includes("не може да се прикаже овде") && /истече времето/.test(info.html.textContent) && liveTimers().length === 0);

  info.html.querySelector(".cam-play").click();
  await sleep(10);
  const inst4 = lastHls();
  inst4.media.dispatchEvent(new w.Event("playing"));
  liveTimers().find(t => t.ms === 300000).fn();
  check("по 5 минути стримот сам запира и се враќа копче", inst4.destroyed && !info.html.querySelector("video") && !!info.html.querySelector(".cam-play"));

  const nBefore = hlsInstances.length;
  nativeHls = true;
  items[0].click();
  check("Safari/iOS: вграден HLS (без hls.js)", info.html.querySelector("video").getAttribute("src") === STREAM && hlsInstances.length === nBefore);
  info.html.querySelector("video").dispatchEvent(new w.Event("error"));
  check("Safari/iOS: грешка на видеото = порака со причина", /прелистувачот не може да го пушти/.test(info.html.textContent) && !info.html.querySelector("video"));
  nativeHls = false;
  hlsSupported = false;
  items[0].click();
  await sleep(10);
  check("прелистувач без поддршка за HLS: порака наместо црн екран, со причина", info.html.textContent.includes("не може да се прикаже овде") && /не поддржува HLS/.test(info.html.textContent));
  hlsSupported = true;

  // ---- кликот на маркерот (не на листата) прави исто
  camPins().find(p => p.o.title === "Камера А <b>x</b>").l.click();
  await sleep(10);
  const viaPin = lastHls();
  check("клик на маркерот на мапата: балонче и видео сами", viaPin && viaPin.src === STREAM && !!info.html.querySelector("video") && info.opened === true);

  // ---- само еден стрим одеднаш: старт од листата го запира балончето
  holders()[1].querySelector(".cam-play").click();
  await sleep(10);
  const a2 = lastHls();
  check("старт од листата го запира видеото во балончето", viaPin.destroyed && !a2.destroyed && !info.html.querySelector("video") && !!holders()[1].querySelector("video"));
  a2.handlers.hlsError({}, { fatal: true });
  check("порака за неуспех во листата не покажува небезбеден (javascript:) линк", holders()[1].textContent.includes("не може да се прикаже овде") && holders()[1].querySelector("a") === null);


  // ---- зошто не се пушта: причина според грешката + самата адреса на стримот (за да се најде погрешно име)
  items[0].click();
  await sleep(10);
  const reasons = [
    [{ fatal: true, type: "networkError", details: "manifestLoadError", response: { code: 404 } }, /стримот не постои под ова име \(HTTP 404\)/, "404"],
    [{ fatal: true, type: "networkError", details: "manifestLoadError", response: { code: 403 } }, /серверот врати грешка \(HTTP 403\)/, "403"],
    [{ fatal: true, type: "networkError", details: "manifestLoadError", response: { code: 0 } }, /\(CORS\)/, "мрежна/CORS (код 0)"],
    [{ fatal: true, type: "networkError", details: "manifestLoadError" }, /\(CORS\)/, "мрежна грешка без одговор"],
    [{ fatal: true, type: "networkError", details: "manifestLoadTimeOut" }, /серверот не одговара \(истече времето\)/, "истече времето"],
    [{ fatal: true, type: "mediaError", details: "manifestParsingError" }, /не е валиден видео-стрим/, "невалиден стрим"],
    [{ fatal: true, details: "weirdThing" }, /непозната грешка \(weirdThing\)\./, "непозната"],
  ];
  for (const [data, rx, label] of reasons) {
    lastHls().handlers.hlsError({}, data);
    const shown = info.html.querySelector(".cam-player");
    check(`причина: ${label}`, rx.test(shown.textContent) && shown.textContent.includes("Причина:"));
    check(`причина (${label}): се покажува адресата на стримот`, !!shown.querySelector(".cam-url") && shown.querySelector(".cam-url").textContent === STREAM);
    info.html.querySelector(".cam-play").click();
    await sleep(10);
  }
  check("нефатална грешка нема причина (видеото продолжува)", (() => { lastHls().handlers.hlsError({}, { fatal: false, type: "networkError", response: { code: 404 } }); return !info.html.querySelector(".cam-url") && !!info.html.querySelector("video"); })());

  // ---- камера со две насоки (како кај ЈПДП): копче за секоја насока
  items[0].click();
  await sleep(10);
  const dirs = () => [...info.html.querySelectorAll(".cam-dir")];
  check("камера со 2 насоки: 2 копчиња, првата е активна", dirs().length === 2 && dirs()[0].getAttribute("aria-pressed") === "true" && dirs()[1].getAttribute("aria-pressed") === "false");
  check("имињата на насоките се текст (нема XSS)", info.html.querySelector(".cam-dirs b") === null && dirs()[0].textContent === "Насока 1: A <b>x</b>");
  const f1 = lastHls();
  check("првата насока почнува сама", f1.src === STREAM && info.html.querySelectorAll("video").length === 1);
  dirs()[1].click();
  await sleep(10);
  const f2 = lastHls();
  check("клик на втората насока: првата запира, втората почнува (еден плеер)", f1.destroyed && f2 !== f1 && f2.src === STREAM2 && info.html.querySelectorAll("video").length === 1);
  check("активно е второто копче", dirs()[1].getAttribute("aria-pressed") === "true" && dirs()[0].getAttribute("aria-pressed") === "false");
  f2.handlers.hlsError({}, { fatal: true });
  info.html.querySelector(".cam-play").click();
  await sleep(10);
  check("„пробај пак“ останува на избраната насока", lastHls().src === STREAM2 && dirs()[1].getAttribute("aria-pressed") === "true");
  dirs()[0].click();
  await sleep(10);
  check("назад на првата насока", lastHls().src === STREAM && dirs()[0].getAttribute("aria-pressed") === "true");
  items[1].click();
  await sleep(10);
  check("камера со една насока: нема копчиња за насока, видеото почнува", info.html.querySelectorAll(".cam-dir").length === 0 && !!info.html.querySelector("video"));

  // ---- временска прогноза
  const box = $("weatherBox");
  check("картичката со времето е прикажана", box.style.display === "block");
  const cells = [...box.querySelectorAll('.wx-col[role="listitem"]')];
  check("кратка рута: 3 точки (почеток, средина, крај)", cells.length === 3 && /Почеток/.test(cells[0].textContent) && /км/.test(cells[1].textContent) && /Крај/.test(cells[2].textContent));
  const aria0 = cells[0].getAttribute("aria-label");
  check("секоја колона има текстуален опис (температура, небо, врнежи)", aria0.includes("7°C") && aria0.includes("Дожд") && aria0.includes("врнежи 80%"));
  check("дожд = предупредувачка боја И знак ⚠ (не само боја)", cells.every(c => c.classList.contains("warn") && c.textContent.includes("⚠")));
  check("наведен е Open-Meteo со линк", !!box.querySelector('a[href="https://open-meteo.com/"]'));
  const wxCalls = calls.fetched.filter(u => u.startsWith("/api/weather/"));
  check("пошироките точки се различни барања (почеток/средина/крај)", wxCalls.length === 3);

  // ---- совет
  const advice = $("advice").textContent;
  check("советот го спомнува дождот", advice.includes("Се очекува дожд на рутата"));
  check("советува да се тргне подоцна (30 мин)", advice.includes("Ако тргнеш за 30 мин, патувањето трае"));
  check("и дека тогаш времето е подобро", advice.includes("Ако тргнеш за 30 мин, временските услови на рутата се подобруваат"));
  check("забелешка: Google + пријави + прогноза", advice.includes("временската прогноза"));

  // ---- рута Б (без камери): листата и маркерите исчезнуваат, прогнозата се обновува
  holders()[0].querySelector(".cam-play").click();   // тече стрим од листата
  await sleep(10);
  const running = lastHls();
  check("стримот тече пред смена на рута", running && !running.destroyed);
  [...d.querySelectorAll(".rchoice")][1].click();
  await sleep(300);
  check("смена на рута го запира стримот", running.destroyed);
  check("за рута Б нема камери во листата", $("routeCameras").innerHTML === "");
  check("освежувањето на сликите е запрено кога рутата без камери", timers.cleared.length >= 1);
  check("камерите остануваат на мапата (секогаш), но веќе не се означени „на рута“", camPins().length === 3 && camPins().every(p => !p.gone && !p.o.content.classList.contains("on-route")));
  check("прогнозата е и за рута Б", $("weatherBox").style.display === "block" && $("weatherBox").querySelectorAll('.wx-col[role="listitem"]').length === 3);

  check("камерите не се вчитуваат одново при ново пребарување/смена на рута", calls.fetched.filter(u => u.startsWith("/api/cameras/")).length === 1);

  // ---- отпорност: прогнозата не смее да го урива советот
  for (const mode of ["fail", "garbage"]) {
    weatherMode = mode;
    await search();
    check(`[${mode}] без прогноза: картичката е скриена`, $("weatherBox").style.display === "none");
    check(`[${mode}] советот сепак се прикажува (без правило за време)`, $("advice").style.display === "block" && !$("advice").textContent.includes("дожд") && $("advice").textContent.includes("Совет според Google сообраќајот и пријавите"));
    check(`[${mode}] камерите на рутата сепак се прикажани`, d.querySelectorAll("#routeCameras .rr-item").length === 3);
  }

  // ---- ново пребарување го запира стримот
  holders()[0].querySelector(".cam-play").click();
  await sleep(10);
  const beforeSearch = lastHls();
  check("стримот тече", beforeSearch && !beforeSearch.destroyed);
  $("from").value = "A"; $("to").value = "B";
  $("go").click();
  check("ново пребарување го запира стримот веднаш (пред да пристигнат резултатите)", beforeSearch.destroyed);
  await sleep(500);

  console.log(failed ? `\n${failed} FAILED` : "\nALL PASSED");
  process.exit(failed ? 1 : 0);
})();
