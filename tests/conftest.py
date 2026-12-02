"""驗收測試的共用設定：測試語音、啟動主程式、小工具。

介面契約見 docs/acceptance.md。
"""
import json
import math
import os
import socket
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
GENERATED = FIXTURES / "generated"
LOG_DIR = ROOT / "build" / "verify-logs"

SENTENCES = json.loads((FIXTURES / "sentences.json").read_text(encoding="utf-8"))
STARTUP_TIMEOUT = float(os.environ.get("BAIBAI_STARTUP_TIMEOUT", "900"))
MAX_VOICE_S = float(os.environ.get("BAIBAI_MAX_VOICE_S", "30"))
MAX_REPLY_S = float(os.environ.get("BAIBAI_MAX_REPLY_S", "5"))

DEITY_KEYWORDS = {
    "媽祖": ["天上聖母", "媽祖", "天后"],
    "月老": ["月下老人", "月老"],
    "文昌": ["文昌"],
    "土地公": ["福德", "土地公", "財神"],
}


# ---------- 音檔小工具 ----------

def read_wav(path_or_bytes):
    """回傳 (float32 單聲道陣列, 取樣率)。"""
    import io
    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else str(path_or_bytes)
    with wave.open(src) as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    assert sw == 2, f"WAV 必須是 16-bit，實際 {sw * 8}-bit"
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def write_wav(path, x, sr, channels=1):
    x = np.clip(x, -1, 1)
    data = (x * 32767).astype(np.int16)
    if channels > 1:
        data = np.repeat(data[:, None], channels, axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


# ---------- 地理小工具 ----------

def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def densify(geometry, step_m=10.0):
    """把路線座標每隔約 step_m 公尺補點，模擬一路走過去。"""
    pts = [tuple(geometry[0])]
    for (a_lat, a_lon), (b_lat, b_lon) in zip(geometry, geometry[1:]):
        d = haversine_m(a_lat, a_lon, b_lat, b_lon)
        n = max(1, int(d // step_m))
        for i in range(1, n + 1):
            t = i / n
            pts.append((a_lat + (b_lat - a_lat) * t, a_lon + (b_lon - a_lon) * t))
    return pts


# ---------- 測試語音 ----------

@pytest.fixture(scope="session")
def clips():
    """{id: Path}，含 s1…s8、neg（聽不懂的句子）、silence（無聲）、s2_48k（48 kHz 雙聲道）。"""
    GENERATED.mkdir(parents=True, exist_ok=True)
    need = [GENERATED / f"clip_{s['id']}.wav" for s in SENTENCES] + [GENERATED / "clip_neg.wav"]
    sources = [FIXTURES / "sentences.json", FIXTURES / "extra_clips.json", FIXTURES / "make_clips.ps1"]
    newest_src = max(p.stat().st_mtime for p in sources)
    stale = not all(p.exists() for p in need) or min(p.stat().st_mtime for p in need) < newest_src
    if stale:
        for p in GENERATED.glob("*.wav"):
            p.unlink()
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(FIXTURES / "make_clips.ps1"), "-OutDir", str(GENERATED)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert r.returncode == 0, f"產生測試語音失敗：{r.stderr.strip()}"
    out = {s["id"]: GENERATED / f"clip_{s['id']}.wav" for s in SENTENCES}
    out["neg"] = GENERATED / "clip_neg.wav"

    silence = GENERATED / "silence.wav"
    if not silence.exists():
        write_wav(silence, np.zeros(16000 * 2, dtype=np.float32), 16000)
    out["silence"] = silence

    hi = GENERATED / "clip_s2_48k_stereo.wav"
    if not hi.exists():
        from scipy.signal import resample_poly
        x, sr = read_wav(out["s2"])
        write_wav(hi, resample_poly(x, 3, 1).astype(np.float32), 48000, channels=2)
    out["s2_48k"] = hi
    return out


def sentence(sid):
    return next(s for s in SENTENCES if s["id"] == sid)


# ---------- 啟動主程式 ----------

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class AppServer:
    def __init__(self, name, extra_env=None):
        self.name = name
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.extra_env = extra_env or {}
        self.proc = None
        self.log_path = LOG_DIR / f"server-{name}.log"
        self.startup_s = None

    def start(self):
        app = ROOT / "app.py"
        if not app.exists():
            pytest.fail("主程式還沒寫：找不到 app.py", pytrace=False)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", **self.extra_env)
        self._log = open(self.log_path, "w", encoding="utf-8")
        t0 = time.time()
        self.proc = subprocess.Popen(
            [sys.executable, str(app), "--port", str(self.port), "--no-browser"],
            cwd=ROOT, env=env, stdout=self._log, stderr=subprocess.STDOUT)
        while time.time() - t0 < STARTUP_TIMEOUT:
            if self.proc.poll() is not None:
                pytest.fail(f"主程式啟動後就結束了（exit {self.proc.returncode}），看 {self.log_path}", pytrace=False)
            try:
                if requests.get(self.base + "/api/health", timeout=2).json().get("ok") is True:
                    self.startup_s = time.time() - t0
                    return self
            except (requests.RequestException, ValueError):
                pass
            time.sleep(1)
        self.stop()
        pytest.fail(f"主程式 {STARTUP_TIMEOUT:.0f} 秒內沒有回應 /api/health，看 {self.log_path}", pytrace=False)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if getattr(self, "_log", None):
            self._log.close()

    # API 小工具
    def get(self, path, **kw):
        kw.setdefault("timeout", 120)
        return requests.get(self.base + path, **kw)

    def post(self, path, **kw):
        kw.setdefault("timeout", 300)
        return requests.post(self.base + path, **kw)

    def voice(self, wav_path):
        with open(wav_path, "rb") as f:
            return self.post("/api/voice", files={"audio": ("rec.wav", f, "audio/wav")})


@pytest.fixture(scope="session")
def app():
    s = AppServer("main").start()
    yield s
    s.stop()


@pytest.fixture
def app_factory():
    """需要另外開一個主程式（例如停用 TDX、測快取）時用。"""
    started = []

    def make(name, extra_env=None):
        s = AppServer(name, extra_env).start()
        started.append(s)
        return s
    yield make
    for s in started:
        s.stop()


@pytest.fixture(scope="session")
def presets(app):
    r = app.get("/api/presets")
    assert r.status_code == 200
    data = r.json()
    names = [p["name"] for p in data]
    for want in ["民雄火車站", "中正大學", "新港"]:
        assert any(want in n for n in names), f"預設起點缺少「{want}」，目前只有 {names}"
    return data


def base_intent(**kw):
    intent = {"deity": None, "temple_name": None, "speed_factor": 0.8, "max_walk_min": None, "want_bus": False}
    intent.update(kw)
    return intent


def recommend(app, preset, **intent_kw):
    r = app.post("/api/recommend", json={"start": {"lat": preset["lat"], "lon": preset["lon"]},
                                         "intent": base_intent(**intent_kw)})
    assert r.status_code == 200, f"/api/recommend 回 {r.status_code}：{r.text[:300]}"
    return r.json()


def first_walk_route(app, presets):
    """找一條有步行路線的推薦，給導航測試用。"""
    for p in presets:
        for deity in ["媽祖", "土地公", None]:
            data = recommend(app, p, deity=deity)
            for res in data["results"]:
                if res.get("route"):
                    return p, res
    pytest.fail("所有預設起點都找不到有步行路線的推薦", pytrace=False)


def read_env_file():
    """只讀專案根目錄的 .env，回傳有值的鍵名集合（不回傳值）。"""
    path = ROOT / ".env"
    keys = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                if v.strip():
                    keys.add(k.strip())
    return keys
