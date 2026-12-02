// 拜拜 Go 主畫面：錄音 → 確認 → 推薦 → 地圖 → 導航（模擬走路或手機定位）
"use strict";
window.__baibai = { playCount: 0 };
const $ = (id) => document.getElementById(id);
const TEST = new URLSearchParams(location.search).has("test");

let presets = [];
let start = null;          // {lat, lon}
let lastIntent = null;
let results = [];
let current = null;        // 目前選定的推薦 {temple, route}
let map, layers;

// ---------- 小工具 ----------
async function api(path, body) {
  const opt = body instanceof FormData ? { method: "POST", body } :
    body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const r = await fetch(path, opt);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r;
}
function show(id, on = true) { $(id).classList.toggle("hidden", !on); }

let audioEl = null;
async function say(text) {
  if (!text) return;
  try {
    const r = await api("/api/tts", { text });
    const url = URL.createObjectURL(await r.blob());
    if (audioEl) audioEl.pause();
    audioEl = new Audio(url);
    audioEl.addEventListener("play", () => { window.__baibai.playCount += 1; });
    await audioEl.play();
  } catch (e) { console.warn("播放失敗", e); }
}

// ---------- 起點 ----------
async function initStart() {
  presets = await (await api("/api/presets")).json();
  const sel = $("start");
  presets.forEach((p, i) => sel.add(new Option(p.name, "p" + i)));
  sel.add(new Option("用手機定位（GPS）", "gps"));
  sel.add(new Option("在地圖上點一下", "map"));
  sel.addEventListener("change", onStartChange);
  onStartChange();
}
function onStartChange() {
  const v = $("start").value;
  $("start-note").textContent = "";
  if (v.startsWith("p")) { const p = presets[+v.slice(1)]; setStart(p.lat, p.lon); }
  else if (v === "gps") {
    $("start-note").textContent = "正在取得位置…";
    navigator.geolocation.getCurrentPosition(
      (pos) => { setStart(pos.coords.latitude, pos.coords.longitude); $("start-note").textContent = "已經用目前位置當起點"; },
      () => { $("start-note").textContent = "拿不到位置，請改選預設地點或在地圖上點一下"; },
      { enableHighAccuracy: true, timeout: 15000 });
  } else { $("start-note").textContent = "請在下面的地圖上點一下出發的位置"; }
}
function setStart(lat, lon) {
  start = { lat, lon };
  if (!map) return;
  layers.start.clearLayers();
  L.circleMarker([lat, lon], { radius: 9, color: "#1d1b1a", fillColor: "#f2c14e", fillOpacity: 1 }).addTo(layers.start).bindTooltip("出發");
  if (!current) map.setView([lat, lon], 15);
}

// ---------- 錄音（Web Audio 錄原始 PCM，送 16-bit WAV） ----------
let rec = null;
async function startRecording() {
  hideRetry();
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks = [];
  const t0 = performance.now();
  let started = false, silentMs = 0, floor = 0.003;
  proc.onaudioprocess = (e) => {
    const x = e.inputBuffer.getChannelData(0);
    chunks.push(new Float32Array(x));
    let s = 0; for (let i = 0; i < x.length; i++) s += x[i] * x[i];
    const rms = Math.sqrt(s / x.length);
    const ms = (x.length / ctx.sampleRate) * 1000;
    drawLevel(rms);
    if (!started) floor = Math.min(0.02, floor * 0.95 + rms * 0.05);
    const loud = rms > Math.max(0.015, floor * 3);
    if (loud) { started = true; silentMs = 0; } else if (started) silentMs += ms;
    const elapsed = performance.now() - t0;
    $("rec-timer").textContent = Math.floor(elapsed / 1000) + " 秒";
    if ((started && silentMs > 1000) || elapsed > 10000 || (!started && elapsed > 6000)) stopRecording();
  };
  src.connect(proc); proc.connect(ctx.destination);
  rec = { stream, ctx, proc, chunks };
  $("talk-btn").classList.add("recording");
  $("talk-btn").textContent = "說完了";
  show("rec-info");
}
function drawLevel(rms) {
  const bars = $("levels").children, h = Math.min(46, 6 + rms * 900);
  for (let i = 0; i < bars.length; i++) bars[i].style.height = Math.max(6, h * (0.5 + Math.random() * 0.5)) + "px";
}
function stopRecording() {
  if (!rec) return;
  const { stream, ctx, proc, chunks } = rec;
  rec = null;
  proc.disconnect(); stream.getTracks().forEach((t) => t.stop());
  const sr = ctx.sampleRate; ctx.close();
  resetTalk();
  sendVoice(encodeWav(chunks, sr));
}
function resetTalk() {
  $("talk-btn").classList.remove("recording");
  $("talk-btn").textContent = "按一下說話";
  show("rec-info", false);
}
function encodeWav(chunks, sr) {
  const n = chunks.reduce((a, c) => a + c.length, 0);
  const buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, sr, true); v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, n * 2, true);
  let o = 44;
  for (const c of chunks) for (let i = 0; i < c.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, c[i])) * 32767, true);
  return new Blob([buf], { type: "audio/wav" });
}

// ---------- 處理中 → 確認 ----------
let procTimer = null;
function showProcessing(stage) {
  show("processing"); show("confirm", false);
  const items = [...$("proc-steps").children];
  let k = stage;
  const paint = () => items.forEach((li, i) => { li.className = i < k ? "done" : i === k ? "now" : ""; });
  paint(); clearInterval(procTimer);
  procTimer = setInterval(() => { if (k < 2) { k++; paint(); } }, 700);
}
function stopProcessing() { clearInterval(procTimer); show("processing", false); }

async function sendVoice(blob) {
  showProcessing(0);
  const fd = new FormData(); fd.append("audio", blob, "rec.wav");
  try { handleUnderstanding(await (await api("/api/voice", fd)).json()); }
  catch (e) { stopProcessing(); showRetry("連線有問題：" + e.message); }
}
async function sendText(text) {
  showProcessing(2);
  try { handleUnderstanding(await (await api("/api/intent", { text })).json()); }
  catch (e) { stopProcessing(); showRetry("連線有問題：" + e.message); }
}
function handleUnderstanding(res) {
  stopProcessing();
  if (res.status !== "ok") { showRetry(res.message); say(res.message); return; }
  lastIntent = res.intent;
  $("confirm-text").textContent = res.text || "";
  $("confirm-intent").innerHTML = "";
  res.chips.forEach((c) => { const s = document.createElement("span"); s.textContent = c; $("confirm-intent").appendChild(s); });
  show("confirm");
}
function showRetry(msg) { $("retry").textContent = msg + " 請再按一次大按鈕。"; show("retry"); }
function hideRetry() { show("retry", false); }

// ---------- 推薦 ----------
async function findTemples() {
  if (!start) { showRetry("請先選出發地點"); return; }
  show("confirm", false);
  showProcessing(3);
  try {
    const data = await (await api("/api/recommend", { start, intent: lastIntent })).json();
    stopProcessing();
    results = data.results;
    renderResults(data);
    say(data.speech);
  } catch (e) { stopProcessing(); showRetry("找廟的時候出錯了：" + e.message); }
}
const MATCH = { primary: "主祀", secondary: "配祀", nearest_primary: "最近的主祀" };
function renderResults(data) {
  $("speech").textContent = data.speech;
  const box = $("cards"); box.innerHTML = "";
  results.forEach((r, i) => {
    const el = document.createElement("div");
    el.className = "result"; el.dataset.testid = "result-card"; el.setAttribute("data-testid", "result-card");
    const t = r.temple, rt = r.route;
    let html = `<h2>${i + 1}. ${esc(t.name)}<span class="tag">${MATCH[r.match]}：${esc(t.deity)}</span></h2>`;
    if (rt) {
      html += `<div class="meta"><span>走路 <b>${Math.floor(rt.walk_min + 0.5)}</b> 分鐘</span><span>${(rt.length_m / 1000).toFixed(1)} 公里</span>` +
        `<span>上坡 ${Math.round(rt.climb_m)} 公尺、下坡 ${Math.round(rt.descent_m)} 公尺</span><span>休息點 ${rt.rest_points.length} 個</span></div>`;
      rt.warnings.forEach((w) => { html += `<div class="warn">⚠ ${esc(w)}</div>`; });
    } else {
      html += `<div class="meta"><span>直線距離 <b>${r.straight_km}</b> 公里</span></div><div class="warn">${esc(r.advice)}</div>`;
    }
    if (r.match === "secondary") t.secondary_deities.forEach((d) => { html += `<div class="src">配祀${esc(d.name)}，來源：${esc(d.source)}</div>`; });
    if (r.transit && r.transit.options.length) {
      const o = r.transit.options[0];
      html += `<div class="bus">🚌 ${esc(o.board_stop)} 搭 <b>${esc(o.route_name)}</b> 到 ${esc(o.alight_stop)}，下一班 ${o.next_departure}；` +
        `走路 ${o.walk_min} 分＋等車 ${o.wait_min} 分＋坐車 ${o.ride_min} 分＝${o.total_min} 分` +
        `（${r.transit.recommend === "bus" ? "建議搭車" : "走路比較快"}）</div>`;
    }
    html += `<div class="src">${esc(t.address)}｜資料來源：${esc(t.source)}</div>`;
    el.innerHTML = html;
    el.addEventListener("click", () => selectResult(i));
    box.appendChild(el);
  });
  show("results");
  drawTemples();
  if (results.length) selectResult(0, false);
}
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// ---------- 地圖 ----------
function initMap() {
  map = L.map("map", { zoomControl: true }).setView([23.556, 120.42], 13);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
  layers = { start: L.layerGroup().addTo(map), temples: L.layerGroup().addTo(map), route: L.layerGroup().addTo(map), sim: L.layerGroup().addTo(map) };
  map.on("click", (e) => { if ($("start").value === "map") { setStart(e.latlng.lat, e.latlng.lng); $("start-note").textContent = "已設定出發點"; } });
}
function drawTemples() {
  layers.temples.clearLayers();
  results.forEach((r, i) => L.marker([r.temple.lat, r.temple.lon]).addTo(layers.temples).bindTooltip(`${i + 1}. ${r.temple.name}`));
}
function selectResult(i, speak = true) {
  stopSim();
  [...$("cards").children].forEach((c, k) => c.classList.toggle("selected", k === i));
  const r = results[i];
  current = { temple: r.temple, route: r.route };
  show("arrived", false); show("offroute", false);
  if (!r.route) { layers.route.clearLayers(); show("nav", false); show("profile", false); map.setView([r.temple.lat, r.temple.lon], 12); return; }
  setRoute(r.route);
  show("nav");
  $("instruction").textContent = r.route.steps[0].instruction;
  if (speak) say(`${r.temple.name}，走路大約 ${Math.floor(r.route.walk_min + 0.5)} 分鐘。${r.route.steps[0].instruction}`);
}
function setRoute(route) {
  current.route = route;
  layers.route.clearLayers();
  const line = L.polyline(route.geometry, { color: "#b3261e", weight: 6 }).addTo(layers.route);
  route.rest_points.forEach((p) => L.circleMarker([p.lat, p.lon], { radius: 6, color: "#2e7d32", fillOpacity: 0.9 }).addTo(layers.route).bindTooltip(`${p.kind}：${p.name}`));
  map.fitBounds(line.getBounds(), { padding: [30, 30], maxZoom: 16 });
  drawProfile(route.elevation_profile);
}
function drawProfile(prof) {
  const c = $("profile"); show("profile");
  c.width = c.clientWidth * devicePixelRatio; c.height = 120 * devicePixelRatio;
  const g = c.getContext("2d"), W = c.width, H = c.height, pad = 28 * devicePixelRatio;
  g.clearRect(0, 0, W, H);
  if (prof.length < 2) return;
  const d = prof.map((p) => p[0]), z = prof.map((p) => p[1]);
  const zmin = Math.min(...z) - 2, zmax = Math.max(...z) + 2, dmax = d[d.length - 1] || 1;
  g.fillStyle = "#f2c14e55"; g.strokeStyle = "#8c1d18"; g.lineWidth = 2 * devicePixelRatio;
  g.beginPath(); g.moveTo(pad, H - pad);
  prof.forEach(([x, y]) => g.lineTo(pad + (x / dmax) * (W - 2 * pad), H - pad - ((y - zmin) / (zmax - zmin)) * (H - 2 * pad)));
  g.lineTo(W - pad, H - pad); g.closePath(); g.fill();
  g.beginPath();
  prof.forEach(([x, y], k) => { const px = pad + (x / dmax) * (W - 2 * pad), py = H - pad - ((y - zmin) / (zmax - zmin)) * (H - 2 * pad); k ? g.lineTo(px, py) : g.moveTo(px, py); });
  g.stroke();
  g.fillStyle = "#5f5a55"; g.font = `${13 * devicePixelRatio}px sans-serif`;
  g.fillText(`海拔 ${Math.round(zmin + 2)}–${Math.round(zmax - 2)} 公尺`, pad, pad - 8 * devicePixelRatio);
  g.fillText(`${(dmax / 1000).toFixed(1)} 公里`, W - pad - 60 * devicePixelRatio, H - 6 * devicePixelRatio);
}

// ---------- 導航：模擬走路（可拖曳）與手機定位 ----------
let sim = null;   // {marker, cum, pos, timer, mult, busy, lastStep}
function cumulative(g) {
  const out = [0];
  for (let i = 1; i < g.length; i++) out.push(out[i - 1] + map.distance(g[i - 1], g[i]));
  return out;
}
function pointAt(g, cum, s) {
  if (s <= 0) return g[0];
  for (let i = 1; i < g.length; i++) if (cum[i] >= s) {
    const t = (s - cum[i - 1]) / ((cum[i] - cum[i - 1]) || 1);
    return [g[i - 1][0] + (g[i][0] - g[i - 1][0]) * t, g[i - 1][1] + (g[i][1] - g[i - 1][1]) * t];
  }
  return g[g.length - 1];
}
function startSim() {
  if (!current || !current.route) return;
  stopSim();
  show("arrived", false); show("offroute", false);
  const g = current.route.geometry;
  const icon = L.divIcon({ className: "", html: '<div class="sim-dot" data-testid="sim-dot"></div>', iconSize: [34, 34], iconAnchor: [17, 17] });
  const marker = L.marker(g[0], { icon, draggable: true, zIndexOffset: 1000 }).addTo(layers.sim);
  sim = { marker, cum: cumulative(g), pos: 0, mult: +$("sim-speed").value, busy: false, lastStep: -1, paused: false };
  marker.on("dragstart", () => { if (sim) sim.paused = true; });
  marker.on("dragend", async () => {
    if (!sim) return;
    const ll = marker.getLatLng();
    await report(ll.lat, ll.lng, true);
    if (sim) sim.paused = false;
  });
  const speed = current.route.length_m / (current.route.walk_min * 60);  // 公尺/秒（已含長輩速度）
  sim.timer = setInterval(() => {
    if (!sim || sim.paused) return;
    sim.pos += speed * sim.mult * 0.25;
    const g2 = current.route.geometry, end = sim.cum[sim.cum.length - 1];
    if (sim.pos > end) sim.pos = end;
    const p = pointAt(g2, sim.cum, sim.pos);
    sim.marker.setLatLng(p);
    if (!sim.busy) report(p[0], p[1], false);
  }, 250);
  $("sim-walk").textContent = "停止模擬";
}
function stopSim() {
  if (sim) { clearInterval(sim.timer); layers.sim.clearLayers(); sim = null; }
  $("sim-walk").textContent = "模擬走路";
}
async function report(lat, lon, force) {
  if (!current || !current.route) return;
  if (sim) sim.busy = true;
  try {
    const res = await (await api("/api/position", { route_id: current.route.route_id, lat, lon })).json();
    handlePosition(res);
  } catch (e) { console.warn(e); }
  finally { if (sim) sim.busy = false; }
}
function handlePosition(res) {
  if (res.off_route && res.new_route) {
    show("offroute");
    $("instruction").textContent = res.instruction;
    say(res.instruction);
    setRoute(res.new_route);
    if (sim) { sim.cum = cumulative(res.new_route.geometry); sim.pos = 0; sim.lastStep = -1; }
    setTimeout(() => show("offroute", false), 8000);
    return;
  }
  if (res.arrived) {
    $("instruction").textContent = res.instruction;
    $("notify").href = res.share_url;
    show("arrived");
    if (sim) { clearInterval(sim.timer); sim.timer = null; $("sim-walk").textContent = "模擬走路"; }
    stopGps();
    say(res.instruction);
    return;
  }
  if (res.instruction) {
    $("instruction").textContent = res.instruction;
    const step = res.step_index ?? -1;
    const quiet = sim && sim.mult >= 100;  // 測試速度不念每一句
    if (step !== (sim ? sim.lastStep : -2) && !quiet) say(res.instruction);
    if (sim) sim.lastStep = step;
  }
}
let gpsWatch = null;
function startGps() {
  if (!current || !current.route) return;
  stopSim();
  $("instruction").textContent = "正在用手機定位帶路…";
  gpsWatch = navigator.geolocation.watchPosition((p) => report(p.coords.latitude, p.coords.longitude, false),
    () => { $("instruction").textContent = "拿不到手機位置，請確認有開定位"; }, { enableHighAccuracy: true, maximumAge: 3000 });
}
function stopGps() { if (gpsWatch !== null) { navigator.geolocation.clearWatch(gpsWatch); gpsWatch = null; } }

// ---------- 事件 ----------
$("talk-btn").addEventListener("click", () => {
  if (rec) stopRecording();
  else startRecording().catch((e) => showRetry("沒辦法使用麥克風：" + e.message));
});
$("confirm-yes").addEventListener("click", findTemples);
$("confirm-retry").addEventListener("click", () => { show("confirm", false); startRecording().catch((e) => showRetry(e.message)); });
$("type-form").addEventListener("submit", (e) => { e.preventDefault(); const t = $("type-input").value.trim(); if (t) sendText(t); });
document.querySelectorAll("#quick button").forEach((b) => b.addEventListener("click", () => sendText(b.dataset.say)));
$("sim-walk").addEventListener("click", () => (sim && sim.timer ? stopSim() : startSim()));
$("sim-speed").addEventListener("change", () => { if (sim) sim.mult = +$("sim-speed").value; });
$("gps-nav").addEventListener("click", startGps);
if (TEST) $("sim-speed").add(new Option("100 倍（測試）", "100"));

initMap();
initStart();
