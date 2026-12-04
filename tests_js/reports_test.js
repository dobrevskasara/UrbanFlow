const { JSDOM, VirtualConsole } = require("jsdom");
const fs = require("fs");
const path = require("path");

const load = name => fs.readFileSync(path.join(__dirname, "_rendered", name + ".html"), "utf8");
const sleep = ms => new Promise(r => setTimeout(r, ms));

let failed = 0;
const check = (name, cond) => { console.log((cond ? "PASS" : "FAIL") + "  " + name); if (!cond) failed++; };

// Отвора страница со лажен Google Maps; geocodeCalls ги бележи барањата за адреса по координати
function open(name, opts = {}) {
  const st = { geocodeCalls: [], panTo: [], zoom: [], handlers: {}, infoOpened: 0, navigated: false, markers: [] };

  class Marker { constructor(o) { this.o = o; this.l = {}; st.markers.push(this); } set map(m) { this._m = m; } get map() { return this._m; } addListener(e, f) { this.l[e] = f; } }
  class Info { setContent() {} open() { st.infoOpened++; } close() {} }
  class MapC {
    constructor() { this.controls = {}; }
    fitBounds() {} panTo(p) { st.panTo.push(p); } setZoom(z) { st.zoom.push(z); }
    addListener(e, f) { st.handlers[e] = f; }
  }
  class Geocoder {
    async geocode(req) {
      st.geocodeCalls.push(req);
      if (opts.geocodeFails) throw new Error("fail");
      return { results: [
        { types: ["plus_code"], formatted_address: "8FRR+X9 Скопје" },
        { types: ["street_address"], formatted_address: "Булевар Партизански Одреди 5, Скопје, Македонија" },
      ] };
    }
  }
  const google = { maps: { importLibrary: async n => ({
    maps: { Map: MapC, InfoWindow: Info }, marker: { AdvancedMarkerElement: Marker }, geocoding: { Geocoder },
  })[n] } };

  const vc = new VirtualConsole();
  vc.on("jsdomError", e => { if (/navigation/i.test(e.message)) st.navigated = true; });
  const dom = new JSDOM(load(name), { runScripts: "dangerously", pretendToBeVisual: true, url: opts.url || "http://localhost/reports/", virtualConsole: vc,
    beforeParse(w) {
      w.google = google;
      Object.defineProperty(w, "isSecureContext", { value: true });
      Object.defineProperty(w.navigator, "geolocation", { value: { getCurrentPosition: ok => ok({ coords: { latitude: 41.995, longitude: 21.431 } }) } });
    } });
  return { w: dom.window, d: dom.window.document, st };
}
const click = (w, el) => el.dispatchEvent(new w.MouseEvent("click", { bubbles: true }));
const mapClick = (st, lat, lng) => st.handlers.click({ latLng: { lat: () => lat, lng: () => lng } });

(async () => {
  // ---- 1) обична страница: картичка без адреса + клик на мапата ја пополнува адресата
  {
    const { w, d, st } = open("reports");
    await sleep(30); await w.initMap();
    const card = d.querySelector(".rp-item .rp-loc");
    check("картичка без адреса покажува координати", card && /41[.,]99/.test(card.textContent) && /21[.,]43/.test(card.textContent));
    check("има копче „Прикажи на мапата“", !!d.querySelector(".js-show"));
    check("има линк „Измени“ на сопствената пријава", !!d.querySelector('a[href*="?edit="]'));
    check("формата за ново пријавување (без режим на измена)", d.querySelector("#drawer h2").textContent.includes("Пријави нов") && !d.getElementById("reportForm").getAttribute("action"));
    check("при вчитување нема барање за адреса", st.geocodeCalls.length === 0);

    click(w, d.getElementById("fab"));                 // отвори го панелот
    mapClick(st, 41.5, 21.5); await sleep(30);
    check("клик на мапата ги поставува координатите", d.getElementById("lat").value === "41.500000" && d.getElementById("lon").value === "21.500000");
    check("клик на мапата бара адреса за таа точка", st.geocodeCalls.length === 1 && st.geocodeCalls[0].location.lat === 41.5);
    check("адресата е пополнета (plus code прескокнат, „Македонија“ тргната)", d.getElementById("place").value === "Булевар Партизански Одреди 5, Скопје");

    // корисникот сам ја пишува адресата: не се пребришува
    const place = d.getElementById("place");
    place.value = "Мој текст"; place.dispatchEvent(new w.Event("input", { bubbles: true }));
    check("пишувањето ги брише координатите (стар механизам)", d.getElementById("lat").value === "");
    mapClick(st, 41.6, 21.6); await sleep(30);
    check("рачно напишана адреса не се пребришува при клик на мапата", place.value === "Мој текст" && d.getElementById("lat").value === "41.600000");

    // ако ја избрише адресата, повторно се пополнува
    place.value = ""; place.dispatchEvent(new w.Event("input", { bubbles: true }));
    mapClick(st, 41.7, 21.7); await sleep(30);
    check("празно поле повторно се пополнува автоматски", place.value === "Булевар Партизански Одреди 5, Скопје");

    // „Прикажи на мапата“
    click(w, d.querySelector(".js-show")); await sleep(10);
    check("„Прикажи на мапата“: панира, зумира и го отвора балончето", st.panTo.length >= 1 && Math.abs(st.panTo.at(-1).lat - 41.99) < 1e-6 && st.zoom.at(-1) === 16 && st.infoOpened === 1);
  }

  // ---- 2) „Моја локација“ ја пополнува адресата
  {
    const { w, d, st } = open("reports");
    await sleep(30); await w.initMap();
    click(w, d.getElementById("fab"));
    click(w, d.getElementById("myLoc")); await sleep(60);
    check("„Моја локација“ ги поставува координатите", d.getElementById("lat").value === "41.995000");
    check("„Моја локација“ ја пополнува адресата", d.getElementById("place").value === "Булевар Партизански Одреди 5, Скопје");
  }

  // ---- 3) ако Google не успее да најде адреса: нема грешка, полето останува празно
  {
    const { w, d, st } = open("reports", { geocodeFails: true });
    await sleep(30); await w.initMap();
    click(w, d.getElementById("fab"));
    mapClick(st, 41.5, 21.5); await sleep(30);
    check("при грешка на геокодерот координатите се сепак зачувани, адресата е празна", d.getElementById("lat").value === "41.500000" && d.getElementById("place").value === "");
  }

  // ---- 4) режим на измена
  {
    const { w, d, st } = open("reports_edit", { url: "http://localhost/reports/?edit=1" });   // иста адреса како вистинската страница за измена
    await sleep(30); await w.initMap();
    check("панелот е отворен и наслов „Измени ја пријавата“", !d.getElementById("drawer").hidden && d.querySelector("#drawer h2").textContent.includes("Измени ја пријавата"));
    check("формата праќа на /edit/", /\/reports\/\d+\/edit\/$/.test(d.getElementById("reportForm").getAttribute("action")));
    check("пополнети се насловот и координатите", d.getElementById("id_title").value === "Затворен пат" && Math.abs(parseFloat(d.getElementById("lat").value) - 41.99) < 1e-6 && Math.abs(parseFloat(d.getElementById("lon").value) - 21.43) < 1e-6);
    check("маркерот за локацијата е поставен без ново барање за адреса", st.geocodeCalls.length === 0 && st.markers.some(m => m.o.position && m.o.position.lat === 41.99));
    check("копче „Зачувај ги измените“ и „Откажи“", d.querySelector(".rp-btn").textContent.includes("Зачувај ги измените") && !!d.querySelector(".rp-cancel"));

    mapClick(st, 41.2, 21.2); await sleep(30);
    check("преместување на иглата ја менува адресата", d.getElementById("place").value === "Булевар Партизански Одреди 5, Скопје" && d.getElementById("lat").value === "41.200000");

    click(w, d.getElementById("closeDrawer")); await sleep(10);
    check("затворање во режим на измена враќа на чиста страница", st.navigated === true);
  }

  console.log(failed ? `\n${failed} FAILED` : "\nALL PASSED");
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error("CRASH", e); process.exit(2); });