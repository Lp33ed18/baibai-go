// 處理前後比較頁
"use strict";
const $ = (id) => document.getElementById(id);
let recorded = null;

function b64wav(b64) { return "data:audio/wav;base64," + b64; }

function drawWave(canvas, pts) {
  canvas.width = canvas.clientWidth * devicePixelRatio; canvas.height = 90 * devicePixelRatio;
  const g = canvas.getContext("2d"), W = canvas.width, H = canvas.height, mid = H / 2;
  g.clearRect(0, 0, W, H); g.fillStyle = "#b3261e";
  const n = pts.length || 1;
  pts.forEach((v, i) => { const h = Math.min(1, v) * mid; g.fillRect((i / n) * W, mid - h, Math.max(1, W / n), h * 2); });
}

$("run").addEventListener("click", async () => {
  const file = $("file").files[0] || recorded;
  if (!file) { $("status").textContent = "請先選一個 WAV 檔或錄一段"; return; }
  $("status").textContent = "處理中，要辨識兩次，大約 10 秒…";
  const fd = new FormData();
  fd.append("audio", file, "input.wav"); fd.append("snr", $("snr").value); fd.append("reference", $("ref").value);
  try {
    const r = await fetch("/api/compare/input", { method: "POST", body: fd });
    if (!r.ok) throw new Error((await r.json()).detail);
    const d = await r.json();
    for (const side of ["noisy", "processed"]) {
      const x = d[side];
      drawWave($("wave-" + side), x.waveform);
      $("spec-" + side).src = "data:image/png;base64," + x.spectrogram_png_b64;
      $("audio-" + side).src = b64wav(x.wav_b64);
      $("text-" + side).textContent = x.text || "（沒有辨識出文字）";
      $("cer-" + side).textContent = (x.cer * 100).toFixed(1) + "%";
    }
    $("result").classList.remove("hidden");
    $("status").textContent = `完成：${d.snr_db} dB`;
  } catch (e) { $("status").textContent = "出錯了：" + e.message; }
});

$("eq-run").addEventListener("click", async () => {
  const r = await fetch("/api/compare/output", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: $("eq-text").value }) });
  const d = await r.json();
  $("eq-before").src = b64wav(d.before_wav_b64);
  $("eq-after").src = b64wav(d.after_wav_b64);
});

// 簡單錄音：錄 4 秒，存成 WAV
$("rec").addEventListener("click", async () => {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  const ctx = new AudioContext(), src = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks = [];
  proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(proc); proc.connect(ctx.destination);
  $("rec-state").textContent = "錄音中（4 秒）…";
  setTimeout(() => {
    proc.disconnect(); stream.getTracks().forEach((t) => t.stop());
    const n = chunks.reduce((a, c) => a + c.length, 0), sr = ctx.sampleRate; ctx.close();
    const buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
    const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true);
    v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, sr, true); v.setUint32(28, sr * 2, true);
    v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, n * 2, true);
    let o = 44; for (const c of chunks) for (let i = 0; i < c.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, c[i])) * 32767, true);
    recorded = new Blob([buf], { type: "audio/wav" });
    $("rec-state").textContent = "錄好了，按「開始比較」";
  }, 4000);
});
