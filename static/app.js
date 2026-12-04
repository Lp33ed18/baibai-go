// 拜拜 Go 主畫面，分三頁：
//   1 找廟（說話、點分類、打字）→ 2 選廟（附近的廟＋總覽地圖）→ 3 路線（地圖、海拔、導航、公車）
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
let page = "find";
const LIST_LIMIT = 8;      // 選廟頁列出幾間
let mode = "young";        // "young" 年輕人幫忙找、"elder" 長輩說話模式
// 長輩模式的狀態：step = ask（等長輩說要去哪）、suggest（等長輩答應推薦的時間）、confirm（等對／不對）
// asks：這一輪問了幾次「有想去的嗎」（地點最多問兩次）；redo：確認時說了「不對」要重說（只有這時才保留剛剛的內容）
const E = { step: "ask", intent: null, when: null, results: [], idx: 0, misses: 0, suggestion: null, departAt: null,
  asks: 0, redo: false };

// 給測試與除錯看的狀態（契約見 docs/acceptance_v2.md）
window.__baibai = {
  playCount: 0, routeId: null, stepIndex: null, phaseLog: [], playLog: [],
  route: () => (current && current.route ? current.route.geometry : null),
  results: () => results,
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

// ---------- 分頁 ----------
function go(p, push = true) {
  if (p === page) push = false;   // 已經在這一頁（例如路線頁改選走路）：不要多一筆歷史，免得按返回要按兩次
  if (p !== page) hush();   // 換頁就停掉上一頁還在唸的
  if (p !== "list" && picking) setPicking(false);
  if (p !== "route") {
    stopEverything();
    current = null;
    window.__baibai.routeId = null;
    if (map) layers.route.clearLayers();
    show("nav", false); show("profile", false); show("here-label", false);
    [...$("cards").children].forEach((c) => c.classList.remove("selected"));
  }
  page = p;
  document.querySelectorAll("[data-pages]").forEach((el) => el.classList.toggle("off-page", !el.dataset.pages.split(" ").includes(p)));
  if (push) history.pushState({ page: p }, "", "#" + p);
  window.scrollTo(0, 0);
  if (map) { map.invalidateSize(); if (p === "list") fitOverview(); }
}
window.addEventListener("popstate", (e) => {
  let p = (e.state && e.state.page) || (mode === "elder" ? "elder" : "find");
  if (p === "route" && !current) p = mode === "elder" ? "elder" : results.length ? "list" : "find";
  if (p === "list" && !results.length) p = "find";
  go(p, false);
});

// ---------- 語音輸出 ----------
let audioEl = null;
let lastSaid = "";
let sayId = 0;             // 每一句的編號：語音檔晚到、已經有更新的一句時就丟掉
let sayingText = "";
// 立刻停掉正在唸的（換頁、按按鈕、開始錄音時呼叫），還沒回來的語音檔也作廢
function hush() {
  sayId += 1;
  if (audioEl) audioEl.pause();
}
window.__baibai.speaking = () => ({ playing: !!audioEl && !audioEl.paused && !audioEl.ended, text: sayingText });
// auto=true 是程式自己唸的（「自動唸」關掉就不唸）；按「再聽一次」是 auto=false
async function say(text, auto = true) {
  if (!text) return;
  lastSaid = text;
  hush();
  if (auto && !$("auto-say").checked) return;
  const id = sayId;
  try {
    const r = await api("/api/tts", { text });
    const blob = await r.blob();
    if (id !== sayId) return;   // 等語音檔的時候已經換別句了
    audioEl = new Audio(URL.createObjectURL(blob));
    sayingText = text;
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
async function startFromText(q) {
  try {
    const r = await post("/api/place?q=" + encodeURIComponent(q));
    let opt = [...$("start").options].find((o) => o.value === "typed");
    if (!opt) { opt = new Option("", "typed"); $("start").add(opt); }
    opt.text = "📝 " + r.name;
    $("start").value = "typed";
    setStart(r.lat, r.lon);
    $("start-note").textContent = `已經用「${r.name}」當起點`;
    refresh();
  } catch (e) { $("start-note").textContent = e.message; }
}
function onStartChange() {
  const v = $("start").value;
  $("start-note").textContent = "";
  if (v !== "map") setPicking(false);
  if (v === "typed") return;
  if (v.startsWith("p")) { const p = presets[+v.slice(1)]; setStart(p.lat, p.lon); refresh(); }
  else if (v === "gps") {
    $("start-note").textContent = "正在取得位置…";
    navigator.geolocation.getCurrentPosition(
      (pos) => { setStart(pos.coords.latitude, pos.coords.longitude); $("start-note").textContent = "已經用目前位置當起點"; refresh(); },
      () => { $("start-note").textContent = "拿不到位置，請改選預設地點或在地圖上點一下"; },
      { enableHighAccuracy: true, timeout: 15000 });
  } else { $("start-note").textContent = "請在下面的地圖上點一下出發的位置"; setPicking(true); }
}
function setStart(lat, lon) {
  start = { lat, lon };
  if (!map) return;
  layers.start.clearLayers();
  L.circleMarker([lat, lon], { radius: 9, color: "#1d1b1a", fillColor: "#f2c14e", fillOpacity: 1, interactive: false }).addTo(layers.start);
  if (!current) map.setView([lat, lon], 15);
}
const pad2 = (n) => String(n).padStart(2, "0");
function dayString(offset) {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}
function selectedDay() { return dayString({ today: 0, tomorrow: 1, dayafter: 2 }[$("depart-day").value] || 0); }
function departAt() {
  if (mode === "elder") return E.departAt || null;
  if ($("depart-mode").value !== "custom") return null;
  return `${selectedDay()}T${$("depart-time").value || "08:00"}`;
}
function suggestDate() { return mode !== "elder" && $("depart-mode").value === "suggest" ? selectedDay() : null; }
// 推薦模式：時間欄是「大概幾點以後」
function suggestFrom() { return suggestDate() ? ($("depart-time").value || null) : null; }
let timeTouched = false;   // 使用者自己改過時間欄，就不幫他填預設值
function nowHHMM() { const d = new Date(); return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`; }
function onDepartChange(e) {
  const m = $("depart-mode").value;
  $("depart-day").disabled = m === "now"; $("depart-time").disabled = m === "now";
  // 推薦模式換了模式或日子、時間欄沒被改過：今天預設現在，其他天預設 07:00
  if (m === "suggest" && !timeTouched && (!e || e.target !== $("depart-time"))) {
    $("depart-time").value = $("depart-day").value === "today" ? nowHHMM() : "07:00";
  }
  refresh();
}
function useSuggested(leave) {   // 點了推薦的出發時間
  $("depart-mode").value = "custom";
  $("depart-time").value = leave;
  onDepartChange();
}
// 已經有推薦結果時，起點或出發時間一改就重新推薦（不用再說一次）
function refresh() { if (page === "list" && lastIntent && results.length && start) findTemples(true); }

// ---------- 分類按鈕 ----------
async function initCategories() {
  const cats = await post("/api/categories");
  const box = $("categories");
  cats.forEach((c) => {
    const b = document.createElement("button");
    b.setAttribute("data-testid", "category");
    b.dataset.deity = c.id;
    b.innerHTML = `${esc(c.label)}<small>${c.count ? `附近 ${c.count} 間` : "附近沒有，找最近的"}</small>`;
    b.addEventListener("click", () => {
      lastIntent = { deity: c.id, temple_name: null, speed_factor: $("slow").checked ? 0.55 : 0.8,
        max_walk_min: null, want_bus: false };
      hideRetry();
      findTemples(false);
    });
    box.appendChild(b);
  });
}

// ---------- 錄音（Web Audio 錄原始 PCM，送 16-bit WAV） ----------
let rec = null;
let recStarting = false;   // 正在開麥克風（還沒開好時連按兩下，不要開出兩組錄音）
async function startRecording(onDone = sendVoice, btn = "talk-btn") {
  if (recStarting || rec) return;
  hush();   // 先停掉語音，免得喇叭的聲音被錄進去
  hideRetry();
  recStarting = true;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  } finally { recStarting = false; }
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks = [];
  const t0 = performance.now();
  // 自己按開始、自己按結束：講到一半停下來想也不會被切掉；最長 MAX_REC_MS，時間到自動結束並送出
  proc.onaudioprocess = (e) => {
    const x = e.inputBuffer.getChannelData(0);
    chunks.push(new Float32Array(x));
    let s = 0; for (let i = 0; i < x.length; i++) s += x[i] * x[i];
    drawLevel(Math.sqrt(s / x.length));   // 音量只拿來畫音量條
    const elapsed = performance.now() - t0;
    if (rec) rec.seconds = elapsed / 1000;
    const left = Math.max(0, Math.ceil((MAX_REC_MS - elapsed) / 1000));
    $("rec-timer").textContent = `還可以講 ${left} 秒`;
    if (btn === "elder-talk") elderShow(`錄音中…說完再按一下大按鈕（還可以講 ${left} 秒）`);
    if (elapsed > MAX_REC_MS) stopRecording();
  };
  src.connect(proc); proc.connect(ctx.destination);
  rec = { stream, ctx, proc, chunks, onDone, btn, seconds: 0 };
  $(btn).classList.add("recording");
  $(btn).textContent = "錄音中…說完再按一下";
  if (btn === "talk-btn") show("rec-info");
}
const MAX_REC_MS = 20000;
window.__baibai.recording = () => ({ on: !!rec, seconds: rec ? rec.seconds : 0 });
function drawLevel(rms) {
  const bars = $("levels").children, h = Math.min(46, 6 + rms * 900);
  for (let i = 0; i < bars.length; i++) bars[i].style.height = Math.max(6, h * (0.5 + Math.random() * 0.5)) + "px";
}
function stopRecording() {
  if (!rec) return;
  const { stream, ctx, proc, chunks, onDone, btn } = rec;
  rec = null;
  proc.disconnect(); stream.getTracks().forEach((t) => t.stop());
  const sr = ctx.sampleRate; ctx.close();
  resetTalk(btn);
  onDone(encodeWav(chunks, sr));
}
function resetTalk(btn = "talk-btn") {
  $(btn).classList.remove("recording");
  $(btn).textContent = "按一下說話";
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

// 開發者版本（python app.py --dev）：伺服器存下每次的錄音；這裡記住最後一筆的 id，使用者按了對／不對再告訴伺服器
let DEV = false, lastDevId = null;
function voiceForm(blob, m, step) {
  const fd = new FormData();
  fd.append("audio", blob, "rec.wav"); fd.append("mode", m); fd.append("step", step || "");
  return fd;
}
function devKeep(res) {
  lastDevId = res.dev_id || null;
  window.__baibai.lastDevId = lastDevId;
  return res;
}
function devLabel(label) {
  if (!DEV || !lastDevId) return;
  const id = lastDevId;
  lastDevId = null;   // 一筆錄音只記第一次按的
  post("/api/dev/label", { id, label }).catch(() => { /* 只是開發者紀錄，失敗不影響使用 */ });
}
async function sendVoice(blob) {
  showProcessing(0);
  const fd = voiceForm(blob, "young", "ask");
  try { handleUnderstanding(devKeep(await (await api("/api/voice", fd)).json())); }
  catch (e) { stopProcessing(); showRetry("連線有問題：" + e.message); }
}
async function sendText(text) {
  showProcessing(2);
  devKeep({});   // 打字的不是錄音：之後按對／不對不要記到上一筆錄音
  try { handleUnderstanding(await post("/api/intent", { text })); }
  catch (e) { stopProcessing(); showRetry("連線有問題：" + e.message); }
}
function handleUnderstanding(res) {
  stopProcessing();
  // 有聽到字但沒說要去哪（「我要去拜拜」這類）：老實說聽到什麼，問一次有沒有想去的
  const vague = res.need_what && res.text && (res.status === "ok" || res.status === "not_understood");
  if (res.status !== "ok" && !vague) { showRetry(res.message); say(res.message); return; }
  lastIntent = res.intent;
  if (vague) {
    const q = `我聽到您說「${res.text}」。請問有想去拜哪一種神明或哪一間廟嗎？`;
    $("confirm-text").textContent = q;
    $("confirm-yes").textContent = "沒有，推薦附近的";
    $("confirm-retry").textContent = "我要再說一次";
    say(q + "有的話請按「我要再說一次」；沒有的話按「沒有，推薦附近的」。");
  } else {
    $("confirm-text").textContent = res.text || "";
    $("confirm-yes").textContent = "對，幫我找";
    $("confirm-retry").textContent = "重說一次";
  }
  $("confirm-intent").innerHTML = "";
  (res.chips || []).forEach((c) => { const s = document.createElement("span"); s.textContent = c; $("confirm-intent").appendChild(s); });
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
    const body = { start: { ...start }, intent: lastIntent, limit: LIST_LIMIT };
    const dep = departAt(), sd = suggestDate(), sf = suggestFrom();
    if (dep) body.depart_at = dep;
    if (sd) body.suggest_date = sd;
    if (sf) body.suggest_from = sf;
    const data = await post("/api/recommend", body);
    if (seq !== recSeq) return;  // 已經有更新的推薦了
    stopProcessing();
    results = data.results;
    renderResults(data);
    go("list", !isRefresh || page !== "list");
    say(data.speech);
  } catch (e) { stopProcessing(); showRetry("找廟的時候出錯了：" + e.message); }
}
const MATCH = { primary: "主祀", secondary: "配祀", nearest_primary: "最近的主祀" };
function renderResults(data) {
  $("speech").textContent = data.speech;
  $("basis-line").textContent = data.basis ? `以下用「${data.basis.label}」出發來算` : "";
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
      html += `<div class="bus" data-testid="bus-box">🚌 ${esc(o.board_stop)} 搭 <b>${esc(o.route_name)}</b> 到 ${esc(o.alight_stop)}：` +
        `<b>${busWhen(o)}</b>（${ADVICE_TEXT[tr.advice] || ADVICE_TEXT.walk}）<br>` +
        `走路 ${o.walk_min} 分＋等車 ${o.wait_min} 分＋坐車 ${o.ride_min} 分＝${o.total_min} 分` +
        (tr.note && !familyOf(r) ? `<div class="bus-note">${esc(tr.note)}</div>` : "") +
        `<div class="more">點這裡看公車時刻表與車子在哪裡 ›</div></div>`;
    }
    if (familyOf(r)) {   // 走路太遠、沒有公車（或等不到）：請家人載，給 Google 地圖查（只帶廟的座標）
      html += `<div class="family-box" data-testid="family-box"><div class="far-text">${esc(tr.note)}</div>` +
        `<a class="gmaps" data-testid="card-gmaps" href="${gmapsHref(t)}" target="_blank" rel="noopener noreferrer">🗺️ 用 Google 地圖查怎麼去</a></div>`;
    }
    if (r.suggest) {
      const sg = r.suggest;
      const busBtn = (x, tid) => `<button data-testid="${tid}" data-leave="${x.leave}" data-departure="${x.departure}">` +
        `${x.leave} 出門 → 搭 ${x.departure} ${esc(x.route_name)}</button>`;
      html += `<div class="suggest"><b>推薦出發時間（${sg.from} 以後）：</b>`;
      if (sg.kind === "bus") {
        html += sg.times.map((x) => busBtn(x, "suggest-time")).join("");
        if (sg.all && sg.all.length) {
          html += `<button class="link" data-testid="suggest-more">看這天全部班次（${sg.all.length} 班）›</button>` +
            `<div class="suggest-all hidden">${sg.all.map((x) => busBtn(x, "suggest-all-item")).join("")}</div>`;
        }
      } else {
        const x = sg.times[0];
        html += `<button data-testid="suggest-time" data-leave="${x.leave}">走路不用等車，隨時可以出發；` +
          `照 ${x.leave} 出發，大約 ${x.arrive} 到</button>`;
      }
      if (sg.note) html += `<div class="bus-note">${esc(sg.note)}</div>`;
      html += `</div>`;
    }
    if (rt && tr && tr.options.length) el.dataset.hasBus = "1";   // 點進去可以選走路或搭公車
    html += `<div class="src">${esc(t.address)}｜資料來源：${esc(t.source)}</div>`;
    el.innerHTML = html;
    el.addEventListener("click", () => selectResult(i));
    const bb = el.querySelector("[data-testid=bus-box]");
    if (bb) bb.addEventListener("click", (e) => { e.stopPropagation(); openBusDetail(r, tr.options[0]); });
    el.querySelectorAll("[data-testid=suggest-time], [data-testid=suggest-all-item]").forEach((b) =>
      b.addEventListener("click", (e) => { e.stopPropagation(); useSuggested(b.dataset.leave); }));
    const more = el.querySelector("[data-testid=suggest-more]");
    const gm = el.querySelector("[data-testid=card-gmaps]");
    if (gm) gm.addEventListener("click", (e) => e.stopPropagation());   // 開 Google 地圖，不要順便點進卡片
    if (more) more.addEventListener("click", (e) => {
      e.stopPropagation();
      el.querySelector(".suggest-all").classList.toggle("hidden");
    });
    box.appendChild(el);
  });
  show("results");
  drawTemples();
}

// ---------- 地圖 ----------
function initMap() {
  map = L.map("map", { zoomControl: true }).setView([23.556, 120.42], 13);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
  layers = { start: L.layerGroup().addTo(map), temples: L.layerGroup().addTo(map), route: L.layerGroup().addTo(map), sim: L.layerGroup().addTo(map) };
  map.on("click", (e) => onMapClick(e.latlng.lat, e.latlng.lng));
}
// 「📍 改出發地點」：開著的時候點地圖才會改起點（免得滑地圖時不小心改到）
let picking = false;
function setPicking(on) {
  picking = on;
  $("start-pick").setAttribute("aria-pressed", on ? "true" : "false");
  $("start-pick").classList.toggle("on", on);
  show("start-pick-hint", on);
}
function onMapClick(lat, lon) {
  if (sim && sim.kind === "walk") { simJump(lat, lon); return; }   // 模擬走路中：藍點跳過去
  if (sim || page !== "list" || !picking) return;
  // 選廟頁、按了改出發地點：點的位置當新起點，馬上重新推薦
  setPicking(false);
  $("start").value = "map";
  setStart(lat, lon);
  $("start-note").textContent = "已經用地圖上點的位置當起點";
  refresh();
}
function drawTemples() {
  layers.temples.clearLayers();
  results.forEach((r, i) => {
    const icon = L.divIcon({ className: "", html: `<div class="temple-num">${i + 1}</div>`, iconSize: [30, 30], iconAnchor: [15, 15] });
    L.marker([r.temple.lat, r.temple.lon], { icon }).addTo(layers.temples).bindTooltip(`${i + 1}. ${r.temple.name}`)
      .on("click", () => selectResult(i));
  });
}
function fitOverview() {
  const pts = results.filter((r) => r.route).map((r) => [r.temple.lat, r.temple.lon]);
  if (start) pts.push([start.lat, start.lon]);
  // 不用動畫：動畫還沒播完就點卡片，下一次縮放會被 Leaflet 丟掉
  if (pts.length >= 2) map.fitBounds(pts, { padding: [40, 40], maxZoom: 16, animate: false });
  else if (pts.length === 1) map.setView(pts[0], 15, { animate: false });
}
function stopEverything() { stopSim(); stopGps(); closeBusDetail(); trip = null; show("trip-phase", false); show("far-confirm", false); }
function selectResult(i, speak = true) {
  stopEverything();
  const r = results[i];
  go("route");
  $("route-title").textContent = `${i + 1}. ${r.temple.name}`;
  current = { temple: r.temple, route: r.route, result: r };
  show("arrived", false); show("offroute", false);
  const family = familyOf(r);
  show("far-box", !r.route || family);
  if (r.route || family) $("gmaps-link").href = gmapsHref(r.temple);
  if (family) {   // 有走路路線但太遠、沒有公車：上面寫請家人載＋Google 地圖，下面的走路路線照樣可以用
    $("far-text").textContent = `${r.transit.note}想走路的話，下面有路線。`;
    $("far-addr").textContent = `地址：${r.temple.address}`;
  }
  if (!r.route) {   // 服務範圍外：沒有走路路線，寫地址、距離、建議請家人載，給 Google 地圖查大眾運輸（只帶廟的座標）
    layers.route.clearLayers(); show("nav", false); show("profile", false); show("here-label", false);
    window.__baibai.routeId = null;
    $("far-text").textContent = `${r.temple.name}在服務範圍外，直線距離約 ${r.straight_km} 公里，走路太遠了，建議請家人載您去。` +
      "要搭車的話，按下面的按鈕用 Google 地圖查（會告訴您怎麼轉車）。";
    $("far-addr").textContent = `地址：${r.temple.address}`;
    $("gmaps-link").href = gmapsHref(r.temple);
    L.marker([r.temple.lat, r.temple.lon]).addTo(layers.route);
    map.setView([r.temple.lat, r.temple.lon], 12);
    if (speak) say(`${r.temple.name}太遠了，建議請家人載您去，或是用 Google 地圖查怎麼搭車。`);
    return;
  }
  setRoute(r.route);
  show("nav");
  window.__baibai.stepIndex = 0;
  const text = r.route.steps[0].instruction;
  $("instruction").textContent = text;
  lastSaid = text;
  const walk = Math.floor(r.route.walk_min + 0.5);
  const o = setupChoose(i);
  if (!speak) return;
  if (o) {   // 有公車：先問要走路還是搭公車（直接按模擬走路／手機定位也可以，就當作走路）
    const tr = r.transit;
    const adv = tr.advice === "bus" ? `建議搭公車：${busWhen(o)}。` : tr.advice === "family" ? (tr.note || "太遠了，建議請家人載。")
      : "建議走路。";
    say(`${r.temple.name}，要走路去還是搭公車去？走路大約 ${walk} 分鐘；搭公車的話，${busWhen(o)}。${adv}請按下面的按鈕選一個。`);
  } else if (family) say(`${r.temple.name}，${r.transit.note}`);
  else say(`${r.temple.name}，走路大約 ${walk} 分鐘。${text}`);
}
// 走路超過 20 分鐘、附近沒有公車或公車等不到：後端建議請家人載（transit.advice === "family"）
function familyOf(r) {
  return !!(r.route && r.transit && r.transit.advice === "family" && r.transit.note);
}
// Google 地圖大眾運輸路線：只帶廟的座標，不帶使用者的位置（Google 會用手機自己的定位）
function gmapsHref(t) {
  return "https://www.google.com/maps/dir/?api=1&travelmode=transit&destination=" + encodeURIComponent(`${t.lat},${t.lon}`);
}
// 公車要等的話告訴長輩幾點出門（在家等），再說大約幾點到
function busWhen(o) {
  return (o.wait_min > 10 ? `${o.leave_at} 出門，` : "") + `搭 ${o.next_departure} 那班，大約 ${o.arrive_at} 到`;
}
const ADVICE_TEXT = { bus: "建議搭車", walk: "走路比較快", family: "太遠了，建議請家人載" };
// 路線頁的「🚶 走路去」「🚌 搭公車去」：回傳公車方案（沒有就是 null）
let chooseIdx = null;
function setupChoose(i) {
  chooseIdx = i;
  const r = results[i], tr = r.transit, o = r.route && tr && tr.options.length ? tr.options[0] : null;
  const busRec = !!o && tr.advice === "bus";
  if (r.route) $("choose-walk").textContent = `🚶 走路去（約 ${Math.floor(r.route.walk_min + 0.5)} 分）` + (busRec || !o ? "" : "・建議");
  if (o) $("choose-bus").textContent = `🚌 搭公車去（${o.wait_min > 10 ? o.leave_at + " 出門，" : ""}約 ${o.arrive_at} 到）` + (busRec ? "・建議" : "");
  show("choose-bus", !!o);
  show("choose", !!o);   // 只有走路可以去就不用選（也免得頁面變長、地圖被捲出畫面）
  $("choose-walk").removeAttribute("data-recommended");
  $("choose-bus").removeAttribute("data-recommended");
  $(busRec ? "choose-bus" : "choose-walk").dataset.recommended = "1";
  markPicked(null);
  return o;
}
function markPicked(which) {
  $("choose-walk").classList.toggle("picked", which === "walk");
  $("choose-bus").classList.toggle("picked", which === "bus");
}
function chooseBus() {
  const r = results[chooseIdx];
  if (!r || !r.transit || !r.transit.options.length) return;
  markPicked("bus");
  startTrip(chooseIdx, r.transit.options[0]).then(() => markPicked("bus"))
    .catch((e) => setInstruction("沒辦法規劃搭車行程：" + e.message));
}
function chooseWalk() {
  const i = chooseIdx, r = results[i];
  if (!r || !r.route) return;
  selectResult(i, false);
  markPicked("walk");
  say(`好，走路去${r.temple.name}，大約 ${Math.floor(r.route.walk_min + 0.5)} 分鐘。${r.route.steps[0].instruction}`);
}
function setRoute(route, fit = true) {
  current.route = route;
  window.__baibai.routeId = route.route_id;
  layers.route.clearLayers();
  const line = L.polyline(route.geometry, { color: "#b3261e", weight: 6, interactive: false }).addTo(layers.route);
  route.rest_points.forEach((p) => L.circleMarker([p.lat, p.lon], { radius: 6, color: "#2e7d32", fillOpacity: 0.9 }).addTo(layers.route).bindTooltip(`${p.kind}：${p.name}`));
  if (fit) map.fitBounds(line.getBounds(), { padding: [30, 30], maxZoom: 16, animate: false });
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
  markPicked("walk");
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
  if (!trip) markPicked("walk");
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
    m.on("zoomend", drawBuses);
  }
  bd.option = o;
  bd.lastBuses = [];
  bd.buses.clearLayers();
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
    bd.lastBuses = d.buses;
    drawBuses();
  } catch (e) { $("bus-live").textContent = "即時動態查詢失敗：" + e.message; }
}
// 公車圖示：跟著地圖縮放變大變小（縮放 12 級約 18px，17 級約 52px）
function drawBuses() {
  if (!bd) return;
  bd.buses.clearLayers();
  const z = bd.map.getZoom();
  const size = Math.round(Math.max(16, Math.min(56, 18 + (z - 12) * 7)));
  (bd.lastBuses || []).forEach((b) => {
    const html = `<div class="bus-icon" style="font-size:${size}px">🚌</div>` +
      (size >= 28 ? `<div class="bus-plate">${esc(b.plate)}</div>` : "");
    const icon = L.divIcon({ className: "bus-marker", html, iconSize: [size * 1.4, size * 1.4], iconAnchor: [size * 0.7, size * 0.7] });
    L.marker([b.lat, b.lon], { icon, zIndexOffset: 500 }).addTo(bd.buses).bindTooltip(`🚌 ${b.plate}`);
  });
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
  const r = results[i];
  go("route");
  $("route-title").textContent = `🚌 ${o.route_name} → ${r.temple.name}`;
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
  map.fitBounds(L.featureGroup([a, L.polyline(bus.geometry), L.polyline(w2.route.geometry)]).getBounds(), { padding: [30, 30], maxZoom: 16, animate: false });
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

// ---------- 長輩說話模式 ----------
const WEEK = "日一二三四五六";
function todayLabel() {
  const d = new Date();
  return `現在（${d.getMonth() + 1}月${d.getDate()}號星期${WEEK[d.getDay()]}）`;
}
function cancelRecording() {   // 錄音丟掉、不送出
  if (!rec) return;
  const { stream, ctx, proc, btn } = rec;
  rec = null;
  proc.disconnect(); stream.getTracks().forEach((t) => t.stop()); ctx.close();
  resetTalk(btn);
}
function setMode(m, push = true) {
  cancelRecording();   // 錄到一半換模式：這段錄音丟掉，不要送到另一個模式去處理
  mode = m;
  try { localStorage.setItem("baibai-mode", m); } catch (e) { /* 無痕模式 */ }
  document.body.classList.toggle("elder-mode", m === "elder");
  $("mode-elder").classList.toggle("on", m === "elder");
  $("mode-young").classList.toggle("on", m === "young");
  go(m === "elder" ? "elder" : "find", push);
  if (m === "elder") elderReset();
}
function elderReset() {
  Object.assign(E, { step: "ask", intent: null, when: null, results: [], idx: 0, misses: 0, suggestion: null, departAt: null,
    asks: 0, redo: false });
  elderButtons(null); show("elder-go-box", false); show("elder-help", false);
  $("to-young").classList.remove("flash");
  elderShow("請按大按鈕，說要去拜哪裡、什麼時候出發。\n例如：「我想去拜媽祖，明天早上七點出發」");
  elderLocate();
}
function elderShow(text) { $("elder-say").innerText = text; }
// 確認（"confirm"）、推薦時間（"suggest"）時只留大大的按鈕，紅色說話按鈕藏起來；null＝回到說話按鈕
function elderButtons(kind) {
  if (kind) cancelRecording();   // 等結果時又按了大按鈕：按鈕要藏起來了，這段錄音丟掉（不然沒按鈕可以停）
  show("elder-answer", !!kind);
  show("elder-talk", !kind);
  const many = kind === "confirm" && E.results.length > 1;
  show("elder-prev", many && E.idx > 0);
  show("elder-switch", many && E.idx < E.results.length - 1);
  $("elder-yes").textContent = kind === "suggest" ? "好，就這個時間" : "✅ 對";
  $("elder-no").textContent = kind === "suggest" ? "我要說別的時間" : "❌ 不對";
}
function elderSay(text) { elderShow(text); say(text); }
function elderLocate() {   // 長輩模式的起點：現在的位置；拿不到就先用第一個預設地點
  const fallback = () => {
    if (!presets.length) return;
    if (!start) setStart(presets[0].lat, presets[0].lon);
    $("elder-where").textContent = `拿不到手機位置，先從「${presets[0].name}」出發（可以改用年輕人模式選起點）`;
  };
  if (!navigator.geolocation) { fallback(); return; }
  $("elder-where").textContent = "正在找您現在的位置…";
  navigator.geolocation.getCurrentPosition((pos) => {
    setStart(pos.coords.latitude, pos.coords.longitude);
    $("elder-where").textContent = "📍 從您現在的位置出發";
  }, fallback, { enableHighAccuracy: true, timeout: 8000 });
  setTimeout(() => { if (!start) fallback(); }, 8500);
}
async function elderVoice(blob) {
  elderShow("聽到了，正在想…");
  const fd = voiceForm(blob, "elder", E.step);
  try { elderHandle(devKeep(await (await api("/api/voice", fd)).json())); }
  catch (e) { elderShow("連線有問題：" + e.message); }
}
async function elderText(text) {
  devKeep({});
  try { elderHandle(await post("/api/intent", { text })); }
  catch (e) { elderShow("連線有問題：" + e.message); }
}
function hasWhat(it) {
  return it && (it.deity || it.temple_name);
}
function mergeIntent(old, nw) {   // 「不對，是土地公」：只改有說到的那一項
  const out = { ...(old || {}) };
  if (nw.temple_name) { out.temple_name = nw.temple_name; out.deity = nw.deity || null; }
  else if (nw.deity) { out.deity = nw.deity; out.temple_name = null; }
  if (nw.speed_factor && nw.speed_factor < 0.8) out.speed_factor = nw.speed_factor;
  if (nw.max_walk_min) out.max_walk_min = nw.max_walk_min;
  if (nw.want_bus) out.want_bus = true;
  if (nw.when) out.when = nw.when;
  return out;
}
function elderMiss() {
  E.misses += 1;
  if (E.misses >= 2) {
    elderSay("好像一直聽不清楚，可以請家人幫忙，或是自己打字。");
    show("elder-help");
    $("to-young").classList.add("flash");
  } else {
    elderSay("我聽不太懂，請再按一次大按鈕，說要去拜哪裡，例如「我想去拜媽祖」。");
  }
}
function elderHandle(res) {
  const a = res.answer, it = res.intent || {};
  const ok = res.status === "ok";
  if (E.step === "confirm") {
    if (a === "yes") return elderAccept();
    if (a === "next") return elderNext();
    if (a === "no" && (ok || it.when)) { E.intent = mergeIntent(E.intent, it); return elderPlan(); }
    if (a === "no") {
      E.step = "ask"; E.redo = true; elderButtons(null);
      return elderSay("好，請再按一次大按鈕，說您要去哪裡、什麼時候出發。");
    }
    if (ok || it.when) { E.intent = mergeIntent(E.intent, it); return elderPlan(); }
    return elderMiss();
  }
  if (E.step === "suggest") {
    if (a === "yes" && E.suggestion) {
      E.intent.when = { ...E.intent.when, need_time: false, time: E.suggestion,
        depart_at: `${E.intent.when.date}T${E.suggestion}` };
      E.intent.when.label = E.intent.when.label + clockText(E.suggestion);
      return elderPlan();
    }
    if (it.when && !it.when.need_time) {   // 直接說了幾點
      const day = E.intent.when, time = it.when.time;   // 日期用先前說的那天，時間用剛說的
      E.intent = mergeIntent(E.intent, it);
      E.intent.when = { ...day, need_time: false, time, depart_at: `${day.date}T${time}`, label: day.label + clockText(time) };
      return elderPlan();
    }
    if (ok && hasWhat(it)) { E.intent = mergeIntent(E.intent, it); return elderPlan(); }
    if (a === "no") { elderButtons(null); return elderSay("好，那請按大按鈕，直接說幾點出發，例如「早上九點」。"); }
    return elderMiss();
  }
  // ask：剛開始、說了「不對」之後重說、或問了「有想去的嗎」之後的回答
  // 地點（神明或廟名）和時間分開記，哪個先講都可以：缺地點就問（最多兩次），沒講時間就當作現在出發
  if (res.status === "no_speech") return elderMiss();
  if (E.asks > 0) {   // 正在等地點
    if (hasWhat(it)) { E.asks = 0; E.intent = mergeIntent(E.intent, it); return elderPlan(); }
    if (it.when && !res.any_place && E.asks < 2) {   // 又只講時間：記住新的時間，再問一次
      E.intent = mergeIntent(E.intent, it);
      return elderAskWhere(`好，${it.when.label}出發。`);
    }
    // 說「沒有」「都可以」、問兩次了、或講了別的：推薦附近的廟
    E.asks = 0;
    E.intent = mergeIntent(E.intent, { ...it, deity: null, temple_name: null });
    return elderPlan();
  }
  if (E.redo) {    // 說了「不對」重說：保留剛剛的內容，只改這次有說到的
    if (!ok && !it.when && !hasWhat(it)) return elderMiss();
    E.redo = false;
    E.intent = mergeIntent(E.intent, it);
    return elderPlan();
  }
  // 新的一次：不沿用上一次的條件
  E.intent = { ...it };
  if (!hasWhat(it)) {   // 沒說要去哪：只講時間就記住時間再問；都沒講就老實說聽到什麼，問一次
    if (res.any_place) return elderPlan();   // 一開始就說「都可以」「隨便」：直接推薦附近的
    if (it.when) return elderAskWhere(`好，${it.when.label}出發。`);
    return elderAskWhere(`我聽到您說「${res.text || ""}」。`, "沒有的話，按大按鈕說「沒有」，我幫您推薦附近的廟。");
  }
  return elderPlan();
}
function elderAskWhere(head, tail = "沒有的話說「沒有」，我推薦附近的。") {
  E.asks += 1; E.misses = 0;
  elderButtons(null);
  return elderSay(head + "請問有想去拜哪一種神明或哪一間廟嗎？" + tail);
}
function clockText(hhmm) {
  const [h, m] = hhmm.split(":").map(Number);
  const p = h < 5 ? "凌晨" : h < 11 ? "早上" : h < 13 ? "中午" : h < 18 ? "下午" : "晚上";
  return `${p}${h <= 12 ? h : h - 12}點` + (m === 30 ? "半" : m ? `${m}分` : "");
}
function whatText(it) {
  const parts = [it.temple_name ? `去${it.temple_name}` : it.deity ? `去拜${it.deity}` : "找附近的廟"];
  if (it.speed_factor && it.speed_factor < 0.8) parts.push("腳不好、走慢一點");
  if (it.want_bus) parts.push("坐公車");
  return parts.join("、");
}
async function elderPlan() {
  E.misses = 0;   // 聽懂了：「聽不清楚」重新算（要連續兩次才提醒請家人幫忙）
  elderButtons(null); show("elder-go-box", false);
  if (!start) elderLocate();
  if (!start && presets.length) setStart(presets[0].lat, presets[0].lon);
  const it = E.intent, w = it.when;
  elderShow("幫您找找看…");
  try {
    if (w && w.need_time) {   // 只講哪天：推薦出發時間
      const data = await post("/api/recommend", { start: { ...start }, intent: it, limit: 3, suggest_date: w.date });
      E.results = data.results;
      const r = data.results.find((x) => x.suggest);
      if (!r) { E.step = "ask"; return elderSay("附近找不到可以走路去的廟，請換一種說法。"); }
      const sg = r.suggest, first = sg.times[0];
      E.suggestion = first.leave;
      E.step = "suggest";
      let text;
      if (sg.kind === "bus") {
        const list = sg.times.slice(0, 2).map((x) => x.departure).join(" 和 ");
        text = `${w.label}，往${r.temple.name}的公車有 ${list}。建議您${clockText(first.leave)}出門，搭 ${first.departure} 那班。`;
      } else {
        text = `${w.label}，建議${clockText(first.leave)}出發，走路大約 ${first.walk_min} 分鐘到${r.temple.name}。`;
      }
      if (w.holiday_note) text += w.holiday_note;
      text += "要這個時間的話，按「好，就這個時間」；想要別的時間，按「我要說別的時間」。";
      elderButtons("suggest");
      return elderSay(text);
    }
    E.departAt = w && w.depart_at ? w.depart_at : null;
    const body = { start: { ...start }, intent: it, limit: 3 };
    if (E.departAt) body.depart_at = E.departAt;
    const data = await post("/api/recommend", body);
    E.results = data.results; E.idx = 0;
    if (!E.results.length) { E.step = "ask"; return elderSay("抱歉，附近找不到合適的廟，請換一種說法。"); }
    elderConfirm();
  } catch (e) { E.step = "ask"; elderShow("找廟的時候出錯了：" + e.message); }
}
function busOf(r) {
  const tr = r.transit;
  if (!tr || !tr.options.length) return null;
  return tr.advice === "bus" || (E.intent.want_bus && tr.note == null) ? tr.options[0] : null;
}
function elderConfirm() {
  const r = E.results[E.idx], it = E.intent, w = it.when;
  const when = w && !w.now ? w.label : todayLabel();
  let how;
  const o = busOf(r);
  if (o) how = `搭公車：${busWhen(o)}（在${o.board_stop}搭${o.route_name}）`;
  else if (r.route) how = `走路大約 ${Math.floor(r.route.walk_min + 0.5)} 分鐘`;
  else how = r.advice;
  let text = `我聽到的是：${whatText(it)}，${when}出發。推薦您去${r.temple.name}，${how}。`;
  if (w && w.holiday_note) text += w.holiday_note;
  else if (r.transit && r.transit.note) text += r.transit.note;
  const last = E.results.length > 1 && E.idx === E.results.length - 1;
  text += last ? "這是最後一間了。對的話按「對」，不對按「不對」，想回去看剛剛那間按「上一間」。"
    : "對的話按「對」，不對按「不對」，想看別間按「換一間」。";
  E.step = "confirm";
  elderButtons("confirm");
  elderSay(text);
}
function elderNext() {
  if (E.idx + 1 >= E.results.length) {   // 最後一間：不要重來，剛剛找到的都留著
    if (E.results.length > 1) return elderSay("這是最後一間了。可以按「上一間」回去看，或按「不對」重新說。");
    E.step = "ask"; elderButtons(null);
    return elderSay("附近沒有別間了。想換別的神明或廟，請按大按鈕直接說。");
  }
  E.idx += 1;
  elderConfirm();
}
function elderPrev() {
  if (E.idx <= 0) return;
  E.idx -= 1;
  elderConfirm();
}
function elderAccept() {
  const r = E.results[E.idx];
  elderButtons(null);
  if ((!r.route || familyOf(r)) && !busOf(r)) {   // 太遠、沒公車：帶到那間廟的頁面（請家人載、Google 地圖按鈕），不直接帶路
    E.step = "done";
    results = E.results; lastIntent = E.intent;
    return selectResult(E.idx);
  }
  const later = E.departAt && new Date(E.departAt) - new Date() > 15 * 60 * 1000;
  if (later) {
    E.step = "ready";
    show("elder-go-box");
    return elderSay(`好，${E.intent.when.label}出發去${r.temple.name}。到時候按「開始帶路」就好。`);
  }
  E.step = "done";   // 開始帶路了；之後再說話就是新的一次
  elderStartNav();
}
function elderStartNav() {
  const r = E.results[E.idx];
  results = E.results; lastIntent = E.intent;
  const o = busOf(r);
  // 長輩已經說「對」了，不再問走路或搭車：照確認的方式直接帶路
  if (o) { setupChoose(E.idx); markPicked("bus"); startTrip(E.idx, o); }
  else { selectResult(E.idx, false); chooseWalk(); }
}
async function toYoung() {   // 聽不清楚：改用年輕人模式，已經聽懂的條件帶過去
  const it = E.intent, w = it && it.when;
  setMode("young");
  if (w && w.date) {
    const off = Math.round((new Date(w.date + "T00:00") - new Date(dayString(0) + "T00:00")) / 86400000);
    const day = ["today", "tomorrow", "dayafter"][off];
    if (day) {
      $("depart-day").value = day;
      $("depart-mode").value = w.time ? "custom" : "suggest";
      if (w.time) $("depart-time").value = w.time;
      onDepartChange();
    }
  }
  if (hasWhat(it)) { lastIntent = it; findTemples(false); }
}

// ---------- 事件 ----------
$("talk-btn").addEventListener("click", () => {
  if (rec) stopRecording();
  else startRecording().catch((e) => showRetry("沒辦法使用麥克風：" + e.message));
});
$("confirm-yes").addEventListener("click", () => { devLabel("yes"); findTemples(false); });
$("confirm-retry").addEventListener("click", () => { devLabel("no"); show("confirm", false); startRecording().catch((e) => showRetry(e.message)); });
$("start-here").addEventListener("click", () => { $("start").value = "gps"; onStartChange(); });
$("start-text-form").addEventListener("submit", (e) => { e.preventDefault(); const q = $("start-text").value.trim(); if (q) startFromText(q); });
$("type-form").addEventListener("submit", (e) => { e.preventDefault(); const t = $("type-input").value.trim(); if (t) sendText(t); });
$("back-find").addEventListener("click", () => { hush(); history.back(); });
$("mode-elder").addEventListener("click", () => setMode("elder"));
$("mode-young").addEventListener("click", () => setMode("young"));
$("to-young").addEventListener("click", () => { hush(); toYoung(); });
$("elder-talk").addEventListener("click", () => {
  if (rec) stopRecording();
  else {
    elderShow("請說…說完再按一下大按鈕");
    startRecording(elderVoice, "elder-talk").catch((e) => elderShow("沒辦法使用麥克風：" + e.message));
  }
});
$("elder-yes").addEventListener("click", () => hush() || devLabel("yes") || elderHandle({ status: "not_understood", answer: "yes", intent: {} }));
// 推薦時間時按「我要說別的時間」不代表聽錯，不記「不對」
$("elder-no").addEventListener("click", () => hush() || (E.step === "confirm" && devLabel("no")) || elderHandle({ status: "not_understood", answer: "no", intent: {} }));
$("elder-prev").addEventListener("click", () => { hush(); if (E.step === "confirm") elderPrev(); });
$("elder-switch").addEventListener("click", () => hush() || devLabel("next") || elderHandle({ status: "not_understood", answer: "next", intent: {} }));
$("elder-go").addEventListener("click", () => { hush(); show("elder-go-box", false); elderStartNav(); });
$("elder-next").addEventListener("click", () => { hush(); history.back(); setTimeout(elderNext, 50); });
$("elder-type-form").addEventListener("submit", (e) => { e.preventDefault(); const t = $("elder-type").value.trim(); if (t) elderText(t); });
$("back-list").addEventListener("click", () => { hush(); history.back(); });
$("sim-walk").addEventListener("click", () => (sim && (sim.timer || sim.kind === "trip") ? stopSim() : startSim()));
$("sim-speed").addEventListener("change", () => { if (sim) sim.mult = +$("sim-speed").value; });
$("gps-nav").addEventListener("click", startGps);
$("far-yes").addEventListener("click", farYes);
$("far-no").addEventListener("click", farNo);
$("replay").addEventListener("click", () => say(lastSaid || $("instruction").textContent, false));
$("bus-detail-close").addEventListener("click", closeBusDetail);
$("bus-detail").addEventListener("click", (e) => { if (e.target === $("bus-detail")) closeBusDetail(); });
["depart-mode", "depart-day", "depart-time"].forEach((id) => $(id).addEventListener("change", onDepartChange));
$("depart-time").addEventListener("input", () => { timeTouched = true; });
$("start-pick").addEventListener("click", () => setPicking(!picking));
$("choose-walk").addEventListener("click", chooseWalk);
$("choose-bus").addEventListener("click", chooseBus);
if (TEST) $("sim-speed").add(new Option("100 倍（測試）", "100"));
if (TEST) window.__baibai.elderHear = (text) => elderText(text);   // 測試用：當作長輩說了這句

window.__baibai.elder = E;
initMap();
initStart().then(() => {
  const q = new URLSearchParams(location.search).get("mode");
  let m = q === "elder" || q === "young" ? q : null;
  try { m = m || localStorage.getItem("baibai-mode"); } catch (e) { /* 無痕模式 */ }
  m = m === "elder" ? "elder" : "young";
  history.replaceState({ page: m === "elder" ? "elder" : "find" }, "", location.pathname + location.search + "#" + (m === "elder" ? "elder" : "find"));
  setMode(m, false);
});
document.querySelectorAll("[data-pages]").forEach((el) => el.classList.toggle("off-page", !el.dataset.pages.split(" ").includes("find")));
initCategories();
api("/api/health").then((r) => r.json()).then((h) => { DEV = !!h.dev; show("dev-banner", DEV); }).catch(() => {});
