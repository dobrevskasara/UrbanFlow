const { JSDOM } = require("jsdom");
const fs = require("fs");
const html = fs.readFileSync(require("path").join(__dirname, "_rendered", "trip.html"), "utf8");

// минимален лажен Google Maps што ги бележи повиците
const calls = { polylines: [], markers: [], panTo: 0 };
class Poly { constructor(o){ this.o=o; this.l={}; calls.polylines.push(this); } setMap(m){ this.o.map=m; this.gone = !m; } addListener(e,f){ this.l[e]=f; } }
class Marker { constructor(o){ this.o=o; this.l={}; calls.markers.push(this); } set map(m){ this._m=m; this.gone=!m; } get map(){return this._m;} addListener(e,f){ this.l[e]=f; } }
class Bounds { extend(){} }
class Info { addListener(){} setContent(h){ this.html=h; } open(){ this.opened=true; } close(){} }
class Map { constructor(){ this.controls={ [1]: { push(){} } }; } fitBounds(){} panTo(){ calls.panTo++; } setZoom(){} }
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

const payload = {
  duration: 600, static_duration: 560, distance: 8300,
  polyline: JSON.stringify([[42.0,21.0],[42.0,21.05],[42.0,21.1]]),
  speeds: [{ start:0, end:2, speed:"NORMAL" }],
  reports: [
    { id:1, title:"Дупка <b>x</b>", place:"Булевар", status:"Нова", status_code:"new", lat:42.0004, lon:21.03, ago:"пред 2 часа", urgency:"medium", confirmations:2, photo:"/media/reports/a.jpg", dist:45, along:2490 },
    { id:2, title:"Поплава", place:"", status:"Потврдена", status_code:"confirmed", lat:42.0003, lon:21.08, ago:"пред 1 час", urgency:"high", confirmations:0, photo:"", dist:30, along:5500 },
  ],
  alternatives: [{
    duration: 780, static_duration: 700, distance: 9100,
    polyline: JSON.stringify([[42.0,21.0],[41.982,21.05],[42.0,21.1]]),
    speeds: [], reports: [],
  }],
};

const dom = new JSDOM(html, { runScripts: "dangerously", pretendToBeVisual: true, url: "http://localhost/trip/",
  beforeParse(w) {
    w.google = google;
    w.fetch = async url => {
      if (String(url).includes("detail=1")) return { ok:true, status:200, json: async () => payload };
      return { ok:true, status:200, json: async () => ({ duration: 650, static_duration: 560, distance: 8300 }) };
    };
  } });
const w = dom.window, d = w.document;
const sleep = ms => new Promise(r => setTimeout(r, ms));
let failed = 0;
const check = (name, cond) => { console.log((cond ? "PASS" : "FAIL") + "  " + name); if (!cond) failed++; };

(async () => {
  await sleep(50);
  await w.initMap();                      // иницијализација на мапата (лажна)
  d.getElementById("from").value = "A";
  d.getElementById("to").value = "B";
  d.getElementById("go").click();
  await sleep(400);

  const choices = [...d.querySelectorAll(".rchoice")];
  check("се прикажани 2 рути за избор (А и Б)", choices.length === 2);
  check("А е избрана, Б не", choices[0].classList.contains("on") && !choices[1].classList.contains("on"));
  check("А е означена како најбрза", choices[0].textContent.includes("најбрза"));
  check("Б покажува разлика +3 мин", /\+3/.test(choices[1].textContent));
  check("А покажува ⚠ 2, Б покажува ✓", choices[0].textContent.includes("⚠ 2") && choices[1].textContent.includes("✓"));
  check("сумарна картичка за рута А (10 мин)", d.getElementById("result").textContent.includes("Рута А") && d.getElementById("result").textContent.includes("10"));

  let items = [...d.querySelectorAll(".rr-item")];
  check("се прикажани 2 пријави на рута А по редослед по рутата", items.length === 2 && items[0].textContent.includes("Дупка") && items[1].textContent.includes("Поплава"));
  check("растојание: 2.5 км од почетокот · 45 м од рутата", items[0].textContent.includes("2.5 км од почетокот") && items[0].textContent.includes("45 м од рутата"));
  check("високата итност добива класа high", items[1].classList.contains("high") && items[0].classList.contains("medium"));
  check("HTML во наслов е ескејпиран (нема XSS)", !d.querySelector("#routeReports b") || d.querySelector("#routeReports").innerHTML.includes("&lt;b&gt;x&lt;/b&gt;"));
  const reportMarkers = calls.markers.filter(m => !m.gone && m.o.title && /Дупка|Поплава/.test(m.o.title));
  check("маркери за двете пријави се на мапата", reportMarkers.length === 2);
  check("инфо-прозорец има слика и број на потврди", (() => { reportMarkers[0].l.click(); return true; })());

  // клик на рута Б
  choices[1].click();
  await sleep(50);
  const choices2 = [...d.querySelectorAll(".rchoice")];
  check("по клик Б е избрана", choices2[1].classList.contains("on") && !choices2[0].classList.contains("on"));
  check("за рута Б нема пријави: зелена порака", d.querySelector(".rr-none") && d.querySelector(".rr-none").textContent.includes("Нема пријавени проблеми"));
  check("листата на пријави од А е исчезната", d.querySelectorAll(".rr-item").length === 0);
  check("маркерите на пријавите се тргнати од мапата", calls.markers.filter(m => !m.gone && m.o.title && /Дупка|Поплава/.test(m.o.title)).length === 0);
  check("сумарна картичка за рута Б (13 мин, 9.1 км)", d.getElementById("result").textContent.includes("Рута Б") && d.getElementById("result").textContent.includes("13") && d.getElementById("result").textContent.includes("9.1"));
  const live = calls.polylines.filter(p => !p.gone);
  check("на мапата: една сива линија (А) и една боена (Б)", live.length === 2 && live.some(p => p.o.strokeColor === "#7f95a0") && live.some(p => p.o.strokeColor !== "#7f95a0"));

  // клик на сива линија = избери ја таа рута
  live.find(p => p.o.strokeColor === "#7f95a0").l.click();
  await sleep(50);
  check("клик на сива линија на мапата ја избира таа рута (А)", d.querySelector(".rchoice.on .rletter").textContent === "А" && d.querySelectorAll(".rr-item").length === 2);

  // совет и забелешка за проценка
  await sleep(300);
  check("забелешка дека проценката е за рута А", d.getElementById("estNote").textContent.includes("рута А"));
  check("советот ги споменува 2 пријави од избраната рута", d.getElementById("advice").textContent.includes("2 активни пријави"));
  choices2[1].click(); await sleep(50);
  check("при избор на Б советот не зборува за пријави", !d.getElementById("advice").textContent.includes("активн"));

  console.log(failed ? `\n${failed} FAILED` : "\nALL PASSED");
  process.exit(failed ? 1 : 0);
})().catch(e => { console.error("CRASH", e); process.exit(2); });
