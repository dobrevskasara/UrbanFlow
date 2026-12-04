const { JSDOM, VirtualConsole } = require("jsdom");
const html = require("fs").readFileSync(require("path").join(__dirname, "_rendered", "parking.html"), "utf8");
class Poly { constructor(o){ this.o=o; } setMap(){} addListener(){} }
class Marker { constructor(o){ this.o=o; this.l={}; Marker.all.push(this); } set map(m){ this.gone=!m; } addListener(e,f){ this.l[e]=f; } }
Marker.all = [];
class Circle { constructor(o){ this.o=o; } setMap(){} getBounds(){ return {}; } }
class Info { setContent(){} open(){} close(){} }
const mk = (name, lat, lon, po) => ({ displayName: name, location: { lat: () => lat, lng: () => lon }, parkingOptions: po });
const places = [
  mk("Бесплатен 1", 41.0001, 21.0, { hasFreeParkingLot: true }),
  mk("Платен 1", 41.0002, 21.0, { hasPaidParkingLot: true }),
  mk("Платен 2", 41.0003, 21.0, { hasPaidStreetParking: true }),
  mk("Непознат 1", 41.0004, 21.0, undefined),
  mk("Непознат 2", 41.0005, 21.0, {}),
];
const google = { maps: { Circle, LatLngBounds: class { extend(){} }, ControlPosition: {}, importLibrary: async n => ({
  maps: { Map: class { constructor(){ this.controls={}; } fitBounds(){} panTo(){} setZoom(){} }, InfoWindow: Info },
  marker: { AdvancedMarkerElement: Marker },
  geocoding: { Geocoder: class { async geocode(){ return { results:[{ geometry:{ location:{ lat:()=>41.0, lng:()=>21.0 } } }] }; } } },
  places: { Place: { searchNearby: async () => ({ places }) } },
})[n] } };
const vc = new VirtualConsole(); vc.on("jsdomError", e => console.log("JSDOM ERROR:", e.message.slice(0,200)));
const dom = new JSDOM(html, { runScripts: "dangerously", pretendToBeVisual: true, url: "http://localhost/parkings/", virtualConsole: vc, beforeParse(w){ w.google = google; } });
const w = dom.window, d = w.document, sleep = ms => new Promise(r => setTimeout(r, ms));
let failed = 0; const check = (n, c) => { console.log((c ? "PASS" : "FAIL") + "  " + n); if (!c) failed++; };
const rows = () => [...d.querySelectorAll("#parkingList .prow")].map(r => r.textContent);
const liveMarkers = () => Marker.all.filter(m => !m.gone && m.o.title && /Бесплатен|Платен|Непознат/.test(m.o.title)).length;
(async () => {
  await sleep(50); await w.initMap();
  d.getElementById("q").value = "Охрид"; d.getElementById("go").click(); await sleep(300);
  check("без филтер: 5 паркинзи", rows().length === 5 && d.getElementById("feeCount").textContent.includes("5 од 5"));
  const f = d.getElementById("feeFilter");
  f.value = "free"; f.dispatchEvent(new w.Event("change")); await sleep(30);
  check("само бесплатни: 1 ред, 1 маркер", rows().length === 1 && rows()[0].includes("Бесплатен 1") && liveMarkers() === 1);
  f.value = "paid"; f.dispatchEvent(new w.Event("change")); await sleep(30);
  check("само платени: 2 реда, 2 маркера", rows().length === 2 && liveMarkers() === 2 && d.getElementById("feeCount").textContent.includes("2 од 5"));
  f.value = "unknown"; f.dispatchEvent(new w.Event("change")); await sleep(30);
  check("без податок: 2 реда (не се мешаат со платени)", rows().length === 2 && rows().every(r => r.includes("Непознат")));
  f.value = "all"; f.dispatchEvent(new w.Event("change")); await sleep(30);
  check("назад на сите: 5 редови и 5 маркери (без дупли)", rows().length === 5 && liveMarkers() === 5);
  d.getElementById("go").click(); await sleep(300);
  check("ново барање го враќа филтерот на „сите“", d.getElementById("feeFilter").value === "all" && rows().length === 5);
  console.log(failed ? `\n${failed} FAILED` : "\nALL PASSED"); process.exit(failed ? 1 : 0);
})().catch(e => { console.error("CRASH", e); process.exit(2); });
