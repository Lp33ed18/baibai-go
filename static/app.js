// 拜拜 Go 主畫面：錄音 → 確認 → 推薦 → 地圖 → 導航（模擬走路或手機定位；走路或搭公車）
"use strict";
const $ = (id) => document.getElementById(id);
const TEST = new URLSearchParams(location.search).has("test");

let presets = [];
let start = null;          // {lat, lon}
let lastIntent = null;
let results = [];
let current = null;        // 目前選定的推薦 {temple, route, result}
let trip = null;           // 搭公車帶路 {id, legs, phase, result, option}
let map, layers;

// 給測試與除錯看的狀態（契約見 docs/acceptance_v2.md）
window.__baibai = {
  playCount: 0, routeId: null, stepIndex: null, phaseLog: [], playLog: [],
  route: () => (current && current.route ? current.route.geometry : null),
  latLngToPoint: (lat, lon) => {
    const r = $("map").getBoundingClientRect(), p = map.latLngToContainerPoint([lat, lon]);
    return { x: p.x + r.left, y: p.y + r.top };
  },
  pointToLatLng: (x, y) => {
    const r = $("map").getBoundingClientRect(), ll = map.containerPointToLatLng([x - r.left, y - r.top]);
    return { lat: ll.lat, lon: ll.lng };
  },
};

// ---------- 小工具 ----------
async function api(path, body) {
  const opt = body instanceof FormData ? { method: "POST", body } :
    body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const r = await fetch(path, opt);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r;
}
async function post(path, body) { return (await api(path, body)).json(); }
function show(id, on = true) { $(id).classList.toggle("hidden", !on); }
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// ---------- 語音輸出 ----------
let audioEl = null;
let lastSaid = "";
// auto=true 是程式自己唸的（「自動唸」關掉就不唸）；按「再聽一次」是 auto=false
async function say(text, auto = true) {
  if (!text) return;
  lastSaid = text;
  if (auto && !$("auto-say").checked) return;
  try {
    const r = await api("/api/tts", { text });
    const url = URL.createObjectURL(await r.blob());
    if (audioEl) audioEl.pause();
    audioEl = new Audio(url);
    audioEl.addEventListener("play", () => {
      window.__baibai.playCount += 1;
      window.__baibai.playLog.push({ t: Date.now(), text });
    });
    await audioEl.play();
  } catch (e) { console.warn("播放失敗", e); }
}
function setInstruction(text) { if (text) $("instruction").textContent = text; }

// ---------- 起點與出發時間 ----------
async function initStart() {
  presets = await post("/api/presets");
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
  if (v.startsWith("p")) { const p = presets[+v.slice(1)]; setStart(p.lat, p.lon); refresh(); }
  else if (v === "gps") {
    $("start-note").textContent = "正在取得位置…";
    navigator.geolocation.getCurrentPosition(
      (pos) => { setStart(pos.coords.latitude, pos.coords.longitude); $("start-note").textContent = "已經用目前位置當起點"; refresh(); },
      () => { $("start-note").textContent = "拿不到位置，請改選預設地點或在地圖上點一下"; },
      { enableHighAccuracy: true, timeout: 15000 });
  } else { $("start-note").textContent = "請在下面的地圖上點一下出發的位置"; }
}
function setStart(lat, lon) {
  start = { lat, lon };
  if (!map) return;
  layers.start.clearLayers();
  L.circleMarker([lat, lon], { radius: 9, color: "#1d1b1a", fillColor: "#f2c14e", fillOpacity: 1, interactive: false }).addTo(layers.start);
  if (!current) map.setView([lat, lon], 15);
}
function departAt() {
  if ($("depart-mode").value !== "custom") return null;
  const d = new Date();
  if ($("depart-day").value === "tomorrow") d.setDate(d.getDate() + 1);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${$("depart-time").value || "08:00"}`;
}
function onDepartChange() {
  const custom = $("depart-mode").value === "custom";
  $("depart-day").disabled = !custom; $("depart-time").disabled = !custom;
  refresh();
}
// 已經有推薦結果時，起點或出發時間一改就重新推薦（不用再說一次）
function refresh() { if (lastIntent && results.length && start) findTemples(true); }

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
  try { handleUnderstanding(await post("/api/intent", { text })); }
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
let recSeq = 0;
async function findTemples(isRefresh = false) {
  if (!start) { showRetry("請先選出發地點"); return; }
  show("confirm", false);
  if (!isRefresh) showProcessing(3);
  const seq = ++recSeq;
  try {
    const body = { start: { ...start }, intent: lastIntent };
    const dep = departAt();
    if (dep) body.depart_at = dep;
    const data = await post("/api/recommend", body);
    if (seq !== recSeq) return;  // 已經有更新的推薦了
    stopProcessing();
    stopEverything();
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
    el.className = "result"; el.setAttribute("data-testid", "result-card");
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
    const tr = r.transit;
    if (tr && tr.options.length) {
      const o = tr.options[0];
      html += `<div class="bus" data-testid="bus-box">🚌 ${esc(o.board_stop)} 搭 <b>${esc(o.route_name)}</b> 到 ${esc(o.alight_stop)}，下一班 ${o.next_departure}；` +
        `走路 ${o.walk_min} 分＋等車 ${o.wait_min} 分＋坐車 ${o.ride_min} 分＝${o.total_min} 分` +
        `（${tr.recommend === "bus" ? "建議搭車" : "走路比較快"}）` +
        (tr.note ? `<div class="bus-note">${esc(tr.note)}</div>` : "") +
        `<div class="more">點這裡看公車時刻表與車子在哪裡 ›</div></div>`;
    }
    html += `<div class="card-actions">` +
      (rt ? `<button class="secondary" data-testid="walk-nav">🚶 走路帶路</button>` : "") +
      (tr && tr.options.length ? `<button class="secondary" data-testid="bus-nav">🚌 搭公車帶路</button>` : "") + `</div>`;
    html += `<div class="src">${esc(t.address)}｜資料來源：${esc(t.source)}</div>`;
    el.innerHTML = html;
    el.addEventListener("click", () => selectResult(i));
    const bb = el.querySelector("[data-testid=bus-box]");
    if (bb) bb.addEventListener("click", (e) => { e.stopPropagation(); openBusDetail(r, tr.options[0]); });
    const bn = el.querySelector("[data-testid=bus-nav]");
    if (bn) bn.addEventListener("click", (e) => { e.stopPropagation(); startTrip(i, tr.options[0]); });
    const wn = el.querySelector("[data-testid=walk-nav]");
    if (wn) wn.addEventListener("click", (e) => { e.stopPropagation(); selectResult(i); });
    box.appendChild(el);
  });
  show("results");
  drawTemples();
  if (results.length) selectResult(0, false);
}

// ---------- 地圖 ----------
function initMap() {
  map = L.map("map", { zoomControl: true }).setView([23.556, 120.42], 13);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
  layers = { start: L.layerGroup().addTo(map), temples: L.layerGroup().addTo(map), route: L.layerGroup().addTo(map), sim: L.layerGroup().addTo(map) };
  map.on("click", (e) => onMapClick(e.latlng.lat, e.latlng.lng));
}
function onMapClick(lat, lon) {
  if (sim && sim.kind === "walk") { simJump(lat, lon); return; }   // 模擬走路中：藍點跳過去
  if (sim) return;
  // 其他時候：點的位置當新起點，有推薦結果就馬上重新推薦
  $("start").value = "map";
  setStart(lat, lon);
  $("start-note").textContent = "已經用地圖上點的位置當起點";
  refresh();
}
function drawTemples() {
  layers.temples.clearLayers();
  results.forEach((r, i) => L.marker([r.temple.lat, r.temple.lon]).addTo(layers.temples).bindTooltip(`${i + 1}. ${r.temple.name}`));
}
function stopEverything() { stopSim(); stopGps(); closeBusDetail(); trip = null; show("trip-phase", false); show("far-confirm", false); }
function selectResult(i, speak = true) {
  stopEverything();
  [...$("cards").children].forEach((c, k) => c.classList.toggle("selected", k === i));
  const r = results[i];
  current = { temple: r.temple, route: r.route, result: r };
  show("arrived", false); show("offroute", false);
  if (!r.route) {
    layers.route.clearLayers(); show("nav", false); show("profile", false); show("here-label", false);
    window.__baibai.routeId = null;
    map.setView([r.temple.lat, r.temple.lon], 12); return;
  }
  setRoute(r.route);
  show("nav");
  window.__baibai.stepIndex = 0;
  const text = r.route.steps[0].instruction;
  $("instruction").textContent = text;
  lastSaid = text;
  if (speak) say(`${r.temple.name}，走路大約 ${Math.floor(r.route.walk_min + 0.5)} 分鐘。${text}`);
}
function setRoute(route, fit = true) {
  current.route = route;
  window.__baibai.routeId = route.route_id;
  layers.route.clearLayers();
  const line = L.polyline(route.geometry, { color: "#b3261e", weight: 6, interactive: false }).addTo(layers.route);
  route.rest_points.forEach((p) => L.circleMarker([p.lat, p.lon], { radius: 6, color: "#2e7d32", fillOpacity: 0.9 }).addTo(layers.route).bindTooltip(`${p.kind}：${p.name}`));
  if (fit) map.fitBounds(line.getBounds(), { padding: [30, 30], maxZoom: 16 });
  profile = route.elevation_profile;
  setProgress(0, route.elevation_profile.length ? route.elevation_profile[0][1] : null, route.length_m);
}

// ---------- 海拔圖與「你在這裡」 ----------
let profile = [];
function setProgress(m, z, remaining) {
  const c = $("profile");
  c.dataset.progressM = String(Math.round(m * 10) / 10);
  drawProfile(profile, m);
  const lbl = $("here-label");
  lbl.textContent = `● 你在這裡：已經走 ${Math.round(m)} 公尺` + (remaining != null ? `，還有 ${Math.round(remaining)} 公尺` : "") +
    (z != null ? `，海拔約 ${Math.round(z)} 公尺` : "");
  show("here-label");
}
function drawProfile(prof, here) {
  const c = $("profile"); show("profile");
  c.width = c.clientWidth * devicePixelRatio; c.height = 120 * devicePixelRatio;
  const g = c.getContext("2d"), W = c.width, H = c.height, pad = 28 * devicePixelRatio;
  g.clearRect(0, 0, W, H);
  if (!prof || prof.length < 2) return;
  const d = prof.map((p) => p[0]), z = prof.map((p) => p[1]);
  const zmin = Math.min(...z) - 2, zmax = Math.max(...z) + 2, dmax = d[d.length - 1] || 1;
  const X = (x) => pad + (x / dmax) * (W - 2 * pad), Y = (y) => H - pad - ((y - zmin) / (zmax - zmin)) * (H - 2 * pad);
  g.fillStyle = "#f2c14e55"; g.strokeStyle = "#8c1d18"; g.lineWidth = 2 * devicePixelRatio;
  g.beginPath(); g.moveTo(pad, H - pad);
  prof.forEach(([x, y]) => g.lineTo(X(x), Y(y)));
  g.lineTo(W - pad, H - pad); g.closePath(); g.fill();
  g.beginPath();
  prof.forEach(([x, y], k) => (k ? g.lineTo(X(x), Y(y)) : g.moveTo(X(x), Y(y))));
  g.stroke();
  g.fillStyle = "#5f5a55"; g.font = `${13 * devicePixelRatio}px sans-serif`;
  g.fillText(`海拔 ${Math.round(zmin + 2)}–${Math.round(zmax - 2)} 公尺`, pad, pad - 8 * devicePixelRatio);
  g.fillText(`${(dmax / 1000).toFixed(1)} 公里`, W - pad - 60 * devicePixelRatio, H - 6 * devicePixelRatio);
  if (here != null) {  // 目前位置：直線＋藍點
    const hx = X(Math.max(0, Math.min(dmax, here)));
    let hz = z[0];
    for (let k = 1; k < prof.length; k++) if (d[k] >= here) { const t = (here - d[k - 1]) / ((d[k] - d[k - 1]) || 1); hz = z[k - 1] + (z[k] - z[k - 1]) * t; break; } else hz = z[k];
    g.strokeStyle = "#1565c0"; g.lineWidth = 2 * devicePixelRatio; g.setLineDash([4 * devicePixelRatio, 3 * devicePixelRatio]);
    g.beginPath(); g.moveTo(hx, pad); g.lineTo(hx, H - pad); g.stroke(); g.setLineDash([]);
    g.fillStyle = "#1565c0"; g.beginPath(); g.arc(hx, Y(hz), 6 * devicePixelRatio, 0, Math.PI * 2); g.fill();
    g.fillText("你在這裡", Math.min(hx + 6 * devicePixelRatio, W - 70 * devicePixelRatio), pad + 12 * devicePixelRatio);
  }
}

// ---------- 模擬走路 ----------
let sim = null;   // {kind: "walk"|"trip", marker, cum, pos, timer, mult, busy, lastStep, paused, token}
let simToken = 0;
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
function alongOf(g, cum, lat, lon) {
  // 點投影到折線上的沿線距離（平面近似）
  const c = Math.cos(lat * Math.PI / 180), K = 111320;
  let best = [Infinity, 0];
  for (let i = 0; i < g.length - 1; i++) {
    const ax = g[i][1] * K * c, ay = g[i][0] * K, bx = g[i + 1][1] * K * c, by = g[i + 1][0] * K;
    const px = lon * K * c, py = lat * K, dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy;
    const t = L2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L2)) : 0;
    const d = Math.hypot(px - ax - t * dx, py - ay - t * dy);
    if (d < best[0]) best = [d, cum[i] + t * (cum[i + 1] - cum[i])];
  }
  return best[1];
}
function simMarker(at) {
  const icon = L.divIcon({ className: "", html: '<div class="sim-dot" data-testid="sim-dot"></div>', iconSize: [34, 34], iconAnchor: [17, 17] });
  return L.marker(at, { icon, draggable: true, zIndexOffset: 1000 }).addTo(layers.sim);
}
function startSim() {
  if (trip) { startTripSim(); return; }
  if (!current || !current.route) return;
  stopSim(); stopGps();
  show("arrived", false); show("offroute", false);
  const g = current.route.geometry;
  const marker = simMarker(g[0]);
  sim = { kind: "walk", marker, cum: cumulative(g), pos: 0, mult: +$("sim-speed").value, busy: false, lastStep: -1, paused: false };
  marker.on("dragstart", () => { if (sim) sim.paused = true; });
  marker.on("dragend", () => { const ll = marker.getLatLng(); simJump(ll.lat, ll.lng); });
  sim.timer = setInterval(() => {
    if (!sim || sim.paused || !current.route) return;
    const speed = current.route.length_m / (current.route.walk_min * 60);  // 公尺/秒（已含長輩速度）
    sim.pos += speed * sim.mult * 0.25;
    const g2 = current.route.geometry, end = sim.cum[sim.cum.length - 1];
    if (sim.pos > end) sim.pos = end;
    const p = pointAt(g2, sim.cum, sim.pos);
    sim.marker.setLatLng(p);
    if (!sim.busy) report(p[0], p[1]);
  }, 250);
  $("sim-walk").textContent = "停止模擬";
}
async function simJump(lat, lon) {
  if (!sim || sim.kind !== "walk") return;
  sim.paused = true;
  sim.marker.setLatLng([lat, lon]);
  for (let k = 0; k < 40 && sim && sim.busy; k++) await sleep(50);   // 等上一個回報結束
  const res = await report(lat, lon);
  if (sim && current.route && !(res && res.off_route)) {
    sim.pos = alongOf(current.route.geometry, sim.cum, lat, lon);   // 在路線上：從這裡繼續走
  }
  if (sim) sim.paused = false;
}
function stopSim() {
  simToken++;
  if (sim) { clearInterval(sim.timer); layers.sim.clearLayers(); sim = null; }
  $("sim-walk").textContent = "模擬走路";
}

// ---------- 走路導航：回報位置 ----------
async function report(lat, lon, source = "sim", allowFar = false) {
  if (!current || !current.route) return null;
  if (sim) sim.busy = true;
  try {
    const res = await post("/api/position", { route_id: current.route.route_id, lat, lon, source, allow_far: allowFar });
    if (res.far) { askFar(lat, lon, res.instruction); return res; }
    handlePosition(res);
    return res;
  } catch (e) { console.warn(e); return null; }
  finally { if (sim) sim.busy = false; }
}
function handlePosition(res) {
  if (res.off_route && res.new_route) {
    show("offroute");
    setInstruction(res.instruction);
    say(res.instruction);
    setRoute(res.new_route, !sim);
    if (sim) { sim.cum = cumulative(res.new_route.geometry); sim.pos = 0; sim.lastStep = -1; }
    window.__baibai.stepIndex = 0;
    setTimeout(() => show("offroute", false), 8000);
    return;
  }
  if (res.progress_m != null) setProgress(res.progress_m, res.elevation_m, res.remaining_m);
  if (res.arrived) {
    setInstruction(res.instruction);
    $("notify").href = res.share_url;
    show("arrived");
    if (sim) { clearInterval(sim.timer); sim.timer = null; $("sim-walk").textContent = "模擬走路"; }
    stopGps();
    say(res.instruction);
    return;
  }
  if (res.instruction) {
    setInstruction(res.instruction);
    const step = res.step_index ?? -1;
    if (res.step_index != null) window.__baibai.stepIndex = res.step_index;
    const quiet = sim && sim.mult >= 100;  // 測試速度不念每一句
    if (step !== (sim ? sim.lastStep : -2) && !quiet) say(res.instruction);
    else lastSaid = res.instruction;
    if (sim) sim.lastStep = step;
  }
}

// ---------- 手機定位帶路（離路線太遠先問） ----------
let gpsWatch = null, farPending = null, gpsAllowFar = false;
function startGps() {
  if (!current || !current.route) return;
  stopSim(); stopGps();
  gpsAllowFar = false; farPending = null;
  $("instruction").textContent = "正在用手機定位帶路…";
  gpsWatch = navigator.geolocation.watchPosition((p) => {
    if (farPending) return;   // 正在問使用者，先不要回報
    if (trip) tripReport(p.coords.latitude, p.coords.longitude, "gps");
    else report(p.coords.latitude, p.coords.longitude, "gps", gpsAllowFar);
  }, () => { $("instruction").textContent = "拿不到手機位置，請確認有開定位"; }, { enableHighAccuracy: true, maximumAge: 3000 });
}
function stopGps() { if (gpsWatch !== null) { navigator.geolocation.clearWatch(gpsWatch); gpsWatch = null; } }
function askFar(lat, lon, text) {
  if (farPending) return;
  farPending = { lat, lon };
  $("far-text").textContent = text || "手機定位離路線很遠，要從現在的位置重新找路嗎？";
  show("far-confirm");
  say(text);
}
async function farYes() {
  const p = farPending;
  show("far-confirm", false);
  gpsAllowFar = true;
  if (p) await report(p.lat, p.lon, "gps", true);
  farPending = null;
}
function farNo() {
  show("far-confirm", false);
  farPending = null;
  stopGps();
  setInstruction("好，維持原本的路線。要用手機定位時再按一次。");
}

// ---------- 公車詳細頁 ----------
let bd = null;   // {map, layers, timer, option}
let bdToken = 0;
async function openBusDetail(r, o) {
  closeBusDetail();
  const token = ++bdToken;
  let d;
  try {   // 先拿到時刻表再打開，打開時內容就是完整的
    const body = { option: o, start: { ...start }, temple_id: r.temple.id };
    const dep = departAt();
    if (dep) body.depart_at = dep;
    d = await post("/api/bus/detail", body);
  } catch (e) { showRetry("查不到公車資料：" + e.message); return; }
  if (token !== bdToken) return;
  show("bus-detail");
  $("bd-title").textContent = `🚌 ${o.route_name}`;
  $("bus-live").textContent = "查詢即時動態中…";
  $("bd-stops").innerHTML = ""; $("bd-timetable").innerHTML = ""; $("bd-summary").textContent = "";
  if (!bd) {
    const m = L.map("bus-detail-map");
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(m);
    bd = { map: m, base: L.layerGroup().addTo(m), buses: L.layerGroup().addTo(m) };
  }
  bd.option = o;
  bd.map.invalidateSize();
  renderBusDetail(d, r, o);
  pollLive();
  bd.timer = setInterval(pollLive, TEST ? 3000 : 30000);
}
function renderBusDetail(d, r, o) {
  const i = d.board_index, j = d.alight_index;
  $("bd-summary").textContent = `走 ${d.walk_to_stop_min ?? o.walk_to_stop_min} 分鐘到「${d.stops[i].name}」上車，` +
    `坐到「${d.stops[j].name}」下車，再走 ${d.walk_from_stop_min ?? o.walk_from_stop_min} 分鐘到${r.temple.name}。下一班 ${d.next_departure}。`;
  const ol = $("bd-stops");
  d.stops.forEach((s, k) => {
    const li = document.createElement("li");
    li.textContent = s.name + (k === i ? "（上車）" : k === j ? "（下車）" : "");
    li.className = k === i ? "board ride" : k === j ? "alight ride" : k > i && k < j ? "ride" : "";
    ol.appendChild(li);
  });
  $("bd-tt-title").textContent = `時刻表（${d.stops[i].name}）`;
  const ul = $("bd-timetable");
  d.timetable.forEach((t) => {
    const li = document.createElement("li");
    li.setAttribute("data-testid", "timetable-row");
    li.textContent = t;
    if (t === d.next_departure) li.className = "next";
    ul.appendChild(li);
  });
  const g = bd.base; g.clearLayers();
  const line = L.polyline(d.stops.map((s) => [s.lat, s.lon]), { color: "#2e7d32", weight: 4, opacity: 0.5 }).addTo(g);
  L.polyline(d.stops.slice(i, j + 1).map((s) => [s.lat, s.lon]), { color: "#2e7d32", weight: 7 }).addTo(g);
  d.stops.forEach((s, k) => L.circleMarker([s.lat, s.lon], { radius: k === i || k === j ? 8 : 4, color: k === i || k === j ? "#b3261e" : "#2e7d32", fillOpacity: 1 }).addTo(g).bindTooltip(s.name));
  if (d.walk_to_stop.length) L.polyline(d.walk_to_stop, { color: "#b3261e", weight: 4, dashArray: "6 6" }).addTo(g);
  if (d.walk_from_stop.length) L.polyline(d.walk_from_stop, { color: "#b3261e", weight: 4, dashArray: "6 6" }).addTo(g);
  L.marker([r.temple.lat, r.temple.lon]).addTo(g).bindTooltip(r.temple.name);
  bd.map.invalidateSize();
  bd.map.fitBounds(L.featureGroup([line, ...(d.walk_to_stop.length ? [L.polyline(d.walk_to_stop)] : [])]).getBounds(), { padding: [20, 20] });
}
async function pollLive() {
  if (!bd || !bd.option) return;
  const o = bd.option;
  try {
    const d = await post("/api/bus/live", { option: o });
    if (!bd || bd.option !== o) return;
    let text = "";
    if (d.next) {
      text = `下一班車 ${d.next.minutes} 分鐘後到「${o.board_stop}」` + (d.next.stops_away != null ? `（還有 ${d.next.stops_away} 站）` : "");
    }
    if (d.message) text += (text ? "。" : "") + d.message;
    if (d.buses.length) text += `　路上有 ${d.buses.length} 台車`;
    const at = d.updated_at ? new Date(d.updated_at).toLocaleTimeString("zh-TW", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
    $("bus-live").textContent = text + (at ? `（${at} 更新${d.stale ? "，暫時查不到最新資料" : ""}）` : "");
    $("bus-live").classList.toggle("stale", !!d.stale);
    bd.buses.clearLayers();
    const icon = L.divIcon({ className: "", html: '<div class="bus-dot"></div>', iconSize: [28, 28], iconAnchor: [14, 14] });
    d.buses.forEach((b) => L.marker([b.lat, b.lon], { icon }).addTo(bd.buses).bindTooltip(`🚌 ${b.plate}`));
  } catch (e) { $("bus-live").textContent = "即時動態查詢失敗：" + e.message; }
}
function closeBusDetail() {
  bdToken++;
  if (bd) { clearInterval(bd.timer); bd.timer = null; bd.option = null; }
  show("bus-detail", false);
}

// ---------- 搭公車帶路 ----------
const PHASE_TEXT = { walk_to_stop: "第 1 段：走到站牌", wait: "第 2 段：在站牌等車", bus: "第 3 段：坐公車",
  walk_to_temple: "第 4 段：下車走到廟", arrived: "到了" };
async function startTrip(i, o) {
  stopEverything();
  [...$("cards").children].forEach((c, k) => c.classList.toggle("selected", k === i));
  const r = results[i];
  current = { temple: r.temple, route: r.route, result: r };
  show("arrived", false); show("offroute", false);
  try {
    const body = { start: { ...start }, temple_id: r.temple.id, option: o, speed_factor: lastIntent.speed_factor || 0.8 };
    const dep = departAt();
    if (dep) body.depart_at = dep;
    const t = await post("/api/trip", body);
    trip = { id: t.trip_id, legs: t.legs, phase: "walk_to_stop", result: r, option: o };
  } catch (e) { setInstruction("沒辦法規劃搭車行程：" + e.message); return; }
  const [w1, wait, bus, w2] = trip.legs;
  current.route = w1.route;
  window.__baibai.routeId = w1.route.route_id;
  drawTrip();
  show("profile", false); show("here-label", false);
  show("nav");
  logPhase("walk_to_stop");
  const text = `搭${bus.route_name}去${r.temple.name}：先走到${wait.stop.name}站牌，坐 ${bus.stops.length - 1} 站到${bus.stops[bus.stops.length - 1].name}，` +
    `再走到廟。車子 ${wait.departure} 開。${w1.route.steps[0].instruction}`;
  setInstruction(text);
  say(text);
}
function drawTrip() {
  layers.route.clearLayers();
  const [w1, wait, bus, w2] = trip.legs;
  const a = L.polyline(w1.route.geometry, { color: "#b3261e", weight: 6, interactive: false }).addTo(layers.route);
  L.polyline(bus.geometry, { color: "#2e7d32", weight: 7, interactive: false }).addTo(layers.route);
  L.polyline(w2.route.geometry, { color: "#b3261e", weight: 6, interactive: false }).addTo(layers.route);
  bus.stops.forEach((s, k) => L.circleMarker([s.lat, s.lon], { radius: k === 0 || k === bus.stops.length - 1 ? 8 : 4, color: "#2e7d32", fillOpacity: 1 })
    .addTo(layers.route).bindTooltip(s.name));
  map.fitBounds(L.featureGroup([a, L.polyline(bus.geometry), L.polyline(w2.route.geometry)]).getBounds(), { padding: [30, 30], maxZoom: 16 });
}
function logPhase(ph) {
  trip.phase = ph;
  window.__baibai.phaseLog.push({ phase: ph, t: Date.now() });
  $("trip-phase").textContent = PHASE_TEXT[ph] || ph;
  show("trip-phase");
}
async function tripReport(lat, lon, source = "sim") {
  if (!trip) return null;
  const id = trip.id;
  if (sim) sim.busy = true;
  try {
    const res = await post("/api/trip/position", { trip_id: id, lat, lon, source });
    if (!trip || trip.id !== id) return null;
    handleTrip(res);
    return res;
  } catch (e) { console.warn(e); return null; }
  finally { if (sim) sim.busy = false; }
}
function handleTrip(res) {
  const changed = res.phase !== trip.phase;
  if (changed) logPhase(res.phase);
  if (res.off_route && res.new_route) {
    show("offroute"); setTimeout(() => show("offroute", false), 8000);
    trip.legs[res.phase === "walk_to_stop" ? 0 : 3].route = res.new_route;
    current.route = res.new_route;
    window.__baibai.routeId = res.new_route.route_id;
    drawTrip();
  }
  if (res.step_index != null) window.__baibai.stepIndex = res.step_index;
  setInstruction(res.instruction);
  if (res.phase === "arrived") {
    $("notify").href = res.share_url;
    show("arrived");
    stopGps();
    if (changed) say(res.instruction);
    return;
  }
  const quiet = sim && sim.mult >= 100;
  const key = `${res.phase}|${res.step_index ?? ""}|${res.stops_left ?? ""}|${res.bell}|${res.off_route}`;
  if (changed || res.off_route) say(res.instruction);                     // 換段落一定唸
  else if (key !== trip.lastKey && !quiet) say(res.instruction);          // 轉彎、少一站、按鈴
  else lastSaid = res.instruction;
  trip.lastKey = key;
}
async function startTripSim() {
  stopSim(); stopGps();
  show("arrived", false);
  const token = simToken;
  const first = trip.legs[0].route.geometry[0];
  sim = { kind: "trip", marker: simMarker(first), mult: +$("sim-speed").value, busy: false, token };
  sim.marker.dragging.disable();
  $("sim-walk").textContent = "停止模擬";
  const alive = () => sim && sim.token === token && trip;
  const idle = async () => { for (let k = 0; k < 100 && sim && sim.busy; k++) await sleep(50); };
  for (let k = 0; k < 4 && alive(); k++) {
    const leg = trip.legs[k];
    if (leg.kind === "wait") {   // 模擬時等車只停一下
      sim.marker.setLatLng([leg.stop.lat, leg.stop.lon]);
      await idle(); await tripReport(leg.stop.lat, leg.stop.lon);
      await sleep(1500);
      continue;
    }
    const g = leg.kind === "bus" ? leg.geometry : leg.route.geometry;
    const cum = cumulative(g), end = cum[cum.length - 1];
    const speed = leg.kind === "bus" ? 8 : leg.route.length_m / (leg.route.walk_min * 60);
    let pos = 0;
    while (pos < end && alive()) {
      pos = Math.min(end, pos + speed * sim.mult * 0.25);
      const p = pointAt(g, cum, pos);
      sim.marker.setLatLng(p);
      if (!sim.busy) tripReport(p[0], p[1]);
      await sleep(250);
    }
    if (!alive()) return;
    await idle();
    const last = g[g.length - 1];
    const res = await tripReport(last[0], last[1]);
    if (res && res.phase === "arrived") break;
  }
  if (sim && sim.token === token) $("sim-walk").textContent = "模擬走路";
}

// ---------- 事件 ----------
$("talk-btn").addEventListener("click", () => {
  if (rec) stopRecording();
  else startRecording().catch((e) => showRetry("沒辦法使用麥克風：" + e.message));
});
$("confirm-yes").addEventListener("click", () => findTemples(false));
$("confirm-retry").addEventListener("click", () => { show("confirm", false); startRecording().catch((e) => showRetry(e.message)); });
$("type-form").addEventListener("submit", (e) => { e.preventDefault(); const t = $("type-input").value.trim(); if (t) sendText(t); });
document.querySelectorAll("#quick button").forEach((b) => b.addEventListener("click", () => sendText(b.dataset.say)));
$("sim-walk").addEventListener("click", () => (sim && (sim.timer || sim.kind === "trip") ? stopSim() : startSim()));
$("sim-speed").addEventListener("change", () => { if (sim) sim.mult = +$("sim-speed").value; });
$("gps-nav").addEventListener("click", startGps);
$("far-yes").addEventListener("click", farYes);
$("far-no").addEventListener("click", farNo);
$("replay").addEventListener("click", () => say(lastSaid || $("instruction").textContent, false));
$("bus-detail-close").addEventListener("click", closeBusDetail);
$("bus-detail").addEventListener("click", (e) => { if (e.target === $("bus-detail")) closeBusDetail(); });
["depart-mode", "depart-day", "depart-time"].forEach((id) => $(id).addEventListener("change", onDepartChange));
if (TEST) $("sim-speed").add(new Option("100 倍（測試）", "100"));

initMap();
initStart();
