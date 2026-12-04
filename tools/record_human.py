"""真人錄音小工具：一句一句錄，存成 data/human/clip_<id>.wav，給 `python verify.py --human` 用。

用法：
  python tools/record_human.py              電腦瀏覽器會自動打開 http://127.0.0.1:8010
  python tools/record_human.py --no-browser
  用手機錄：另開視窗跑 `ngrok http 8010`，手機打開它給的 https 網址（手機要 https 才能用麥克風）

- 句子清單：tools/human_sentences.json（h 開頭是國語、t 開頭是台語）。
- 錄音不做任何處理（關掉瀏覽器的回音消除、降噪、自動增益），原始 16-bit WAV。
- data/human/ 已列在 .gitignore，錄音不會進 git。
- data/human/sentences.json 會自動更新成「已經錄好的句子」，格式和 tests/fixtures/sentences.json 相同。
"""
import argparse
import io
import json
import threading
import wave
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "tools" / "human_sentences.json"
OUT = ROOT / "data" / "human"
MAX_BYTES = 8 * 1024 * 1024
lock = threading.Lock()


def sentences():
    return json.loads(MASTER.read_text(encoding="utf-8"))


def clip_path(sid):
    return OUT / f"clip_{sid}.wav"


def write_index():
    done = [s for s in sentences() if clip_path(s["id"]).exists()]
    index = OUT / "sentences.json"
    if index.exists():   # tools/review_dev.py 從開發者錄音加進來的要保留
        try:
            done += [s for s in json.loads(index.read_text(encoding="utf-8"))
                     if s.get("source") == "dev" and clip_path(s["id"]).exists()]
        except ValueError:
            pass
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sentences.json").write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(done)


def wav_info(data):
    with wave.open(io.BytesIO(data)) as w:
        return w.getframerate(), w.getnchannels(), w.getnframes() / w.getframerate()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _sid(self):
        sid = (parse_qs(urlparse(self.path).query).get("id") or [""])[0]
        return sid if sid in {s["id"] for s in sentences()} else None

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/api/list":
            items = []
            for s in sentences():
                p = clip_path(s["id"])
                info = None
                if p.exists():
                    sr, ch, sec = wav_info(p.read_bytes())
                    info = {"sr": sr, "channels": ch, "seconds": round(sec, 1)}
                items.append({**s, "recorded": info})
            return self._send(200, items)
        if path == "/api/clip":
            sid = self._sid()
            if not sid or not clip_path(sid).exists():
                return self._send(404, {"error": "沒有這段錄音"})
            return self._send(200, clip_path(sid).read_bytes(), "audio/wav")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/api/save":
            return self._send(404, {"error": "not found"})
        sid = self._sid()
        n = int(self.headers.get("Content-Length") or 0)
        if not sid:
            return self._send(400, {"error": "句子編號不對"})
        if not 44 < n <= MAX_BYTES:
            return self._send(400, {"error": "錄音大小不對"})
        data = self.rfile.read(n)
        try:
            sr, ch, sec = wav_info(data)
        except Exception:
            return self._send(400, {"error": "不是 WAV 檔"})
        if sec < 0.3:
            return self._send(400, {"error": "錄音太短"})
        with lock:
            OUT.mkdir(parents=True, exist_ok=True)
            clip_path(sid).write_bytes(data)
            count = write_index()
        print(f"存好 clip_{sid}.wav（{sec:.1f} 秒，{sr} Hz）  已錄 {count} 句", flush=True)
        self._send(200, {"ok": True, "seconds": round(sec, 1), "sr": sr, "count": count})


PAGE = r"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>拜拜 Go 真人錄音</title>
<style>
 body{font-family:"Noto Sans TC","Microsoft JhengHei",sans-serif;background:#faf6ef;color:#1d1b1a;margin:0;padding:16px;max-width:760px;margin:auto}
 h1{font-size:22px;margin:4px 0 12px}
 .card{background:#fff;border:1px solid #e6dccd;border-radius:16px;padding:20px;margin-bottom:16px}
 .meta{color:#6b645d;font-size:15px}
 .say{font-size:34px;font-weight:700;line-height:1.4;margin:10px 0}
 .hint{font-size:18px;color:#6b645d}
 .lang{display:inline-block;padding:2px 10px;border-radius:99px;background:#f2e6d0;font-size:15px}
 .lang.nan{background:#d8ecdc}
 button{font-size:20px;padding:14px 20px;border-radius:14px;border:0;margin:6px 6px 0 0;cursor:pointer;background:#eee4d6}
 button.main{background:#b3261e;color:#fff;font-size:24px;min-width:220px}
 button.main.rec{background:#1d1b1a}
 button:disabled{opacity:.4;cursor:default}
 #levels{display:flex;gap:4px;height:46px;align-items:flex-end;margin:12px 0}
 #levels div{width:10px;background:#b3261e;height:6px;border-radius:3px}
 #status{font-size:18px;min-height:28px;margin-top:10px}
 ol{padding-left:24px} li{padding:6px 0;cursor:pointer;font-size:17px} li.cur{font-weight:700}
 li .ok{color:#2e7d32} audio{width:100%;margin-top:10px}
</style></head><body>
<h1>拜拜 Go 真人錄音 <span class="meta" id="progress"></span></h1>
<div class="card">
 <div class="meta"><span id="sid"></span>　<span class="lang" id="lang"></span></div>
 <div class="say" id="say"></div>
 <div class="hint" id="hint"></div>
 <div id="levels"></div>
 <button class="main" id="rec">按一下開始錄音</button>
 <button id="save" disabled>存檔，下一句</button>
 <button id="prev">上一句</button>
 <button id="next">跳過</button>
 <audio id="player" controls></audio>
 <div id="status"></div>
</div>
<div class="card"><b>全部句子</b>（點一下可以跳過去重錄）<ol id="list"></ol></div>
<script>
const $ = (id) => document.getElementById(id);
let items = [], cur = 0, rec = null, blob = null;
for (let i = 0; i < 16; i++) $("levels").appendChild(document.createElement("div"));

async function load(keep) {
  items = await (await fetch("/api/list")).json();
  if (!keep) { const k = items.findIndex((s) => !s.recorded); cur = k < 0 ? 0 : k; }
  render();
}
function render() {
  const s = items[cur], done = items.filter((x) => x.recorded).length;
  $("progress").textContent = `已錄 ${done} / ${items.length}`;
  $("sid").textContent = `第 ${cur + 1} 句（${s.id}）`;
  const nan = s.lang === "nan";
  $("lang").textContent = nan ? "請用台語唸" : "請用國語唸";
  $("lang").className = "lang" + (nan ? " nan" : "");
  $("say").textContent = s.say || s.text;
  $("hint").textContent = nan ? `${s.hint}（意思：${s.text}）` : "";
  blob = null; $("save").disabled = true;
  if (s.recorded) { $("player").src = `/api/clip?id=${s.id}&t=${Date.now()}`; $("status").textContent = `這句已經錄過（${s.recorded.seconds} 秒），要重錄就再按錄音。`; }
  else { $("player").removeAttribute("src"); $("player").load(); $("status").textContent = "按「開始錄音」，唸完再按一次停止。"; }
  $("list").innerHTML = "";
  items.forEach((x, i) => {
    const li = document.createElement("li");
    li.className = i === cur ? "cur" : "";
    li.innerHTML = `${x.recorded ? '<span class="ok">✓</span> ' : ""}${x.lang === "nan" ? "［台］" : ""}${x.say || x.text}`;
    li.onclick = () => { if (!rec) { cur = i; render(); } };
    $("list").appendChild(li);
  });
}
async function start() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1), chunks = [];
  const t0 = performance.now();
  proc.onaudioprocess = (e) => {
    const x = e.inputBuffer.getChannelData(0); chunks.push(new Float32Array(x));
    let s = 0; for (let i = 0; i < x.length; i++) s += x[i] * x[i];
    const h = Math.min(46, 6 + Math.sqrt(s / x.length) * 900);
    for (const b of $("levels").children) b.style.height = Math.max(6, h * (0.5 + Math.random() * 0.5)) + "px";
    const sec = (performance.now() - t0) / 1000;
    $("status").textContent = `錄音中… ${sec.toFixed(0)} 秒（唸完按「停止」）`;
    if (sec > 15) stop();
  };
  src.connect(proc); proc.connect(ctx.destination);
  rec = { stream, ctx, proc, chunks };
  $("rec").textContent = "停止"; $("rec").classList.add("rec");
  $("save").disabled = true;
}
function stop() {
  if (!rec) return;
  const { stream, ctx, proc, chunks } = rec; rec = null;
  proc.disconnect(); stream.getTracks().forEach((t) => t.stop());
  const sr = ctx.sampleRate; ctx.close();
  blob = encodeWav(chunks, sr);
  $("player").src = URL.createObjectURL(blob);
  $("rec").textContent = "重錄"; $("rec").classList.remove("rec");
  $("save").disabled = false;
  $("status").textContent = "先按播放聽聽看，沒問題就按「存檔，下一句」。";
}
function encodeWav(chunks, sr) {
  const n = chunks.reduce((a, c) => a + c.length, 0), buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, sr, true); v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, n * 2, true);
  let o = 44;
  for (const c of chunks) for (let i = 0; i < c.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, c[i])) * 32767, true);
  return new Blob([buf], { type: "audio/wav" });
}
$("rec").onclick = () => { if (rec) stop(); else start().catch((e) => { $("status").textContent = "沒辦法使用麥克風：" + e.message; }); };
$("save").onclick = async () => {
  if (!blob) return;
  $("save").disabled = true;
  const r = await fetch(`/api/save?id=${items[cur].id}`, { method: "POST", body: blob, headers: { "ngrok-skip-browser-warning": "1" } });
  const d = await r.json();
  if (!r.ok) { $("status").textContent = "存檔失敗：" + d.error; $("save").disabled = false; return; }
  await load(true);
  const k = items.findIndex((s, i) => i > cur && !s.recorded);
  const k2 = items.findIndex((s) => !s.recorded);
  if (k >= 0) cur = k; else if (k2 >= 0) cur = k2;
  render();
  $("status").textContent = k2 < 0 ? `全部錄完了！共 ${items.length} 句，可以關掉這個頁面。` : `上一句存好了（${d.seconds} 秒）。`;
};
$("prev").onclick = () => { if (!rec && cur > 0) { cur--; render(); } };
$("next").onclick = () => { if (!rec && cur < items.length - 1) { cur++; render(); } };
load(false);
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description="拜拜 Go 真人錄音")
    ap.add_argument("--port", type=int, default=8010)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--out", help="錄音存放資料夾（預設 data/human/，測試用）")
    args = ap.parse_args()
    global OUT
    if args.out:
        OUT = Path(args.out).resolve()
    write_index()
    url = f"http://127.0.0.1:{args.port}"
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"錄音頁面：{url}（按 Ctrl+C 結束）\n錄音存在：{OUT}", flush=True)
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
