"""網頁伺服器：API 與靜態網頁。介面契約見 docs/acceptance.md。"""
import base64
import json
import logging
import os
import secrets
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import audio, intent, metrics, nav, recommend, routing, stt, temples, terrain, tdx, trip, tts, when
from .live import Live
from .config import DATA, PRESETS, STATIC
from .transit import TZ, Transit, parse_depart

log = logging.getLogger("baibaigo")
app = FastAPI(title="拜拜 Go")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# 開發者版本（python app.py --dev）：每次 /api/voice 的錄音存到 data/dev_recordings/，之後用 tools/review_dev.py 整理。
# 上架版（一般 python app.py）不存任何錄音。
DEV = os.environ.get("BAIBAI_DEV") == "1"
DEV_DIR = Path(os.environ.get("BAIBAI_DEV_DIR") or (DATA / "dev_recordings"))
DEV_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-z]{4}$")
DEV_LABELS = ("yes", "no", "next")

state = {"ready": False, "error": None, "net": None, "transit": None, "step": "啟動中"}
live = Live()


def init():
    """第一次執行會下載地形、路網、語音模型，可能要十幾分鐘。"""
    try:
        state["step"] = "載入地形資料"
        ter = terrain.Terrain()
        state["step"] = "載入步行路網"
        state["net"] = routing.Network(ter)
        state["step"] = "載入語音辨識模型"
        stt.load()
        state["step"] = "準備語音合成"
        tts.synth("您好")
        state["transit"] = Transit()
        state["ready"] = True
        state["step"] = "完成"
        log.info("拜拜 Go 準備好了（公車資料：%s）", state["transit"].source)
    except Exception as e:  # 讓 /api/health 顯示錯誤，而不是整個程式掛掉
        log.exception("初始化失敗")
        state["error"] = f"{type(e).__name__}: {e}"


def start_init():
    threading.Thread(target=init, daemon=True).start()


def need_ready():
    if not state["ready"]:
        raise HTTPException(503, f"還在準備中：{state['step']}" + (f"（錯誤：{state['error']}）" if state["error"] else ""))
    return state["net"]


# ---------- 頁面 ----------

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


FAVICON = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
           "<text y='.9em' font-size='90'>🏮</text></svg>")


@app.get("/favicon.ico")
def favicon():
    return Response(FAVICON.encode("utf-8"), media_type="image/svg+xml")


@app.get("/compare")
def compare_page():
    return FileResponse(STATIC / "compare.html")


# ---------- API ----------

@app.get("/api/health")
def health():
    return {"ok": state["ready"], "step": state["step"], "error": state["error"],
            "cache": {"road_network": routing.cached(), "dtm": terrain.cached()},
            "transit_source": state["transit"].source if state["transit"] else None,
            "tdx_calls": tdx.calls[0] + live.calls, "dev": DEV}


@app.get("/api/categories")
def categories():
    return temples.categories()


@app.get("/api/place")
def place(q: str):
    """起點打字：預設地點或當地廟名 → 座標。"""
    q = q.strip()
    for p in PRESETS:
        if q and (q in p["name"] or p["name"] in q):
            return {"name": p["name"], "lat": p["lat"], "lon": p["lon"]}
    t, name = temples.find_in_text(q)
    if t is None:
        t = temples.resolve_name(q, PRESETS[0]["lat"], PRESETS[0]["lon"])
    if t is None:
        raise HTTPException(404, f"找不到「{q}」，可以打預設地點或廟名")
    return {"name": temples.public(t)["name"], "lat": t["lat"], "lon": t["lon"]}


@app.get("/api/presets")
def presets():
    return PRESETS


def _voice_result(text):
    text = stt.fix_text(text)
    res = intent.parse(text)
    res["text"] = text
    res["chips"] = intent.chips(res["intent"])
    return res


def _dev_save(data, mode, step, res):
    """開發者版本：存收到的錄音原檔和這次的辨識結果，回傳 id。"""
    DEV_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(TZ)
    rid = now.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    (DEV_DIR / f"{rid}.wav").write_bytes(data)
    meta = {"id": rid, "time": now.isoformat(timespec="seconds"), "mode": mode[:10] or None, "step": step[:10] or None,
            "text": res.get("text", ""), "status": res.get("status"), "intent": res.get("intent"),
            "answer": res.get("answer"), "label": None}
    (DEV_DIR / f"{rid}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return rid


@app.post("/api/voice")
async def voice(audio_file: UploadFile = File(..., alias="audio"), mode: str = Form(""), step: str = Form("")):
    need_ready()
    data = await audio_file.read()
    res = await _voice(data)
    if DEV:
        res["dev_id"] = _dev_save(data, mode, step, res)
    return res


async def _voice(data):
    t0 = time.time()
    try:
        x, sr = audio.read_wav_bytes(data)
    except Exception:
        raise HTTPException(400, "錄音格式不對，需要 16-bit WAV")
    y, info = audio.preprocess(x, sr)
    t1 = time.time()
    if y is None:
        return {"status": "no_speech", "text": "", "intent": intent.parse("")["intent"], "chips": [],
                "message": "沒有聽到聲音，請再按一次，靠近手機說話。", "timing_ms": {"preprocess": int((t1 - t0) * 1000)}}
    text = stt.transcribe(y)
    res = _voice_result(text)
    res["timing_ms"] = {"preprocess": int((t1 - t0) * 1000), "stt": int((time.time() - t1) * 1000)}
    return res


class LabelIn(BaseModel):
    id: str
    label: str


@app.post("/api/dev/label")
def dev_label(body: LabelIn):
    """開發者版本：記下這筆錄音之後使用者按了對（yes）、不對（no）還是換一間（next）。"""
    if not DEV:
        raise HTTPException(404, "只有開發者版本（python app.py --dev）才有")
    if body.label not in DEV_LABELS:
        raise HTTPException(400, "label 要是 yes、no 或 next")
    if not DEV_ID.fullmatch(body.id):
        raise HTTPException(400, "錄音 id 格式不對")
    path = DEV_DIR / f"{body.id}.json"
    if not path.exists():
        raise HTTPException(404, "找不到這筆錄音")
    meta = json.loads(path.read_text(encoding="utf-8"))
    meta["label"] = body.label
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True}


class TextIn(BaseModel):
    text: str


@app.post("/api/intent")
def parse_text(body: TextIn):
    return _voice_result(body.text)


class Point(BaseModel):
    lat: float
    lon: float


class RecommendIn(BaseModel):
    start: Point
    intent: dict
    depart_at: str | None = None
    limit: int = 3   # 預設前 3 名；選廟頁送 8，列出附近全部
    suggest_date: str | None = None   # "YYYY-MM-DD"：幫我推薦那天的出發時間
    suggest_from: str | None = None   # "HH:MM"：大概幾點以後出發；沒給時今天＝現在、其他天＝07:00


def _depart(s):
    try:
        return parse_depart(s)
    except ValueError:
        raise HTTPException(400, "depart_at 格式要是 YYYY-MM-DDTHH:MM")


def _suggest_from(date, frm):
    """推薦模式的起算時間：今天不早於現在；沒給時今天＝現在、其他天＝07:00。"""
    now = datetime.now(TZ)
    if frm is not None:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", frm):
            raise HTTPException(400, "suggest_from 格式要是 HH:MM")
    if date == now.date().isoformat():
        return max(frm or "00:00", now.strftime("%H:%M"))
    return frm or "07:00"


@app.post("/api/recommend")
def do_recommend(body: RecommendIn):
    net = need_ready()
    if body.suggest_date:
        try:
            parse_depart(body.suggest_date + "T07:00")
        except ValueError:
            raise HTTPException(400, "suggest_date 格式要是 YYYY-MM-DD")
        body.suggest_from = _suggest_from(body.suggest_date, body.suggest_from)
        if not body.depart_at:   # 公車框也用同一個時間算，跟推薦的班次一致
            body.depart_at = f"{body.suggest_date}T{body.suggest_from}"
    depart = _depart(body.depart_at)
    data = recommend.recommend(net, body.intent, body.start.lat, body.start.lon, state["transit"], depart,
                               max(1, min(body.limit, 12)), body.suggest_date, body.suggest_from)
    now = datetime.now(TZ)
    if body.depart_at:
        data["basis"] = {"depart_at": depart.strftime("%Y-%m-%dT%H:%M"), "now": False,
                         "label": when.label(now, depart.date(), depart)}
    else:
        data["basis"] = {"depart_at": now.strftime("%Y-%m-%dT%H:%M"), "now": True,
                         "label": when.label(now, now.date(), now_flag=True)}
    return data


@app.post("/api/tts")
def do_tts(body: TextIn):
    need_ready()
    return Response(tts.synth(body.text), media_type="audio/wav")


class PositionIn(BaseModel):
    route_id: str
    lat: float
    lon: float
    source: str = "sim"
    allow_far: bool = False


@app.post("/api/position")
def position(body: PositionIn):
    net = need_ready()
    out = nav.position(net, body.route_id, body.lat, body.lon, body.source, body.allow_far)
    if out is None:
        raise HTTPException(404, "找不到這條路線，請重新推薦")
    return out


class TransitIn(BaseModel):
    start: Point
    temple_id: str
    depart_at: str | None = None


@app.post("/api/transit")
def transit(body: TransitIn):
    net = need_ready()
    t = temples.by_id(body.temple_id)
    if t is None:
        raise HTTPException(404, "找不到這間廟")
    if t["local"]:
        walk = net.route_to(body.start.lat, body.start.lon, t, 0.8)["walk_min"]
    else:
        walk = temples.haversine_km(body.start.lat, body.start.lon, t["lat"], t["lon"]) / (5.0 * 0.8) * 60
    return state["transit"].plan((body.start.lat, body.start.lon), temples.public(t), walk, _depart(body.depart_at))


def _temple(temple_id):
    t = temples.by_id(temple_id)
    if t is None:
        raise HTTPException(404, "找不到這間廟")
    return t


def _route_of(option):
    r = state["transit"].find_route(option)
    if r is None:
        raise HTTPException(404, "時刻表裡找不到這條公車路線")
    return r


class BusDetailIn(BaseModel):
    option: dict
    start: Point
    temple_id: str
    depart_at: str | None = None


@app.post("/api/bus/detail")
def bus_detail(body: BusDetailIn):
    net = need_ready()
    o, t = body.option, _temple(body.temple_id)
    route = _route_of(o)
    i, j = o["board_index"], o["alight_index"]
    depart = _depart(body.depart_at)
    day = depart.weekday() if not o.get("departure_day") else (depart.weekday() + o["departure_day"]) % 7
    board, alight = route["stops"][i], route["stops"][j]
    to_stop = net.route_to(body.start.lat, body.start.lon,
                           {"name": f"{board['name']}站牌", "lat": board["lat"], "lon": board["lon"]}, 0.8)
    from_stop = net.route_to(alight["lat"], alight["lon"], t, 0.8)
    return {"route_name": route["name"], "area": route.get("area"), "direction": route.get("direction"),
            "stops": route["stops"], "board_index": i, "alight_index": j,
            "timetable": state["transit"].timetable(route, i, day), "next_departure": o.get("next_departure"),
            "walk_to_stop": to_stop["geometry"], "walk_from_stop": from_stop["geometry"],
            "walk_to_stop_min": to_stop["walk_min"], "walk_from_stop_min": from_stop["walk_min"]}


class LiveIn(BaseModel):
    option: dict


@app.post("/api/bus/live")
def bus_live(body: LiveIn):
    need_ready()
    return live.status(body.option, state["transit"].find_route(body.option))


class TripIn(BaseModel):
    start: Point
    temple_id: str
    option: dict
    speed_factor: float = 0.8
    depart_at: str | None = None


@app.post("/api/trip")
def make_trip(body: TripIn):
    net = need_ready()
    t = _temple(body.temple_id)
    _route_of(body.option)
    return trip.create(net, state["transit"], (body.start.lat, body.start.lon), temples.public(t), body.option,
                       body.speed_factor, _depart(body.depart_at))


class TripPositionIn(BaseModel):
    trip_id: str
    lat: float
    lon: float
    source: str = "sim"


@app.post("/api/trip/position")
def trip_position(body: TripPositionIn):
    net = need_ready()
    out = trip.position(net, body.trip_id, body.lat, body.lon, body.source)
    if out is None:
        raise HTTPException(404, "找不到這趟行程，請重新規劃")
    return out


def _side(x, reference, title):
    text = stt.transcribe(x)
    return {"text": text, "cer": round(metrics.cer(reference, text), 4),
            "wav_b64": base64.b64encode(audio.wav_bytes(x, audio.SR)).decode(),
            "waveform": audio.waveform_points(x),
            "spectrogram_png_b64": base64.b64encode(audio.spectrogram_png(x, audio.SR, title)).decode()}


@app.post("/api/compare/input")
async def compare_input(audio_file: UploadFile = File(..., alias="audio"), snr: float = Form(5.0),
                        reference: str = Form("")):
    need_ready()
    x, sr = audio.read_wav_bytes(await audio_file.read())
    clean = audio.resample(x, sr)
    noisy = audio.mix_snr(clean, audio.pink_noise(len(clean), seed=int(snr) + 1), snr)
    processed, _ = audio.preprocess(noisy, audio.SR)
    if processed is None:
        processed = noisy
    return {"snr_db": snr, "reference": reference,
            "noisy": _side(noisy, reference, f"Noisy ({snr:g} dB SNR)"),
            "processed": _side(processed, reference, "Pre-processed")}


@app.post("/api/compare/output")
def compare_output(body: TextIn):
    need_ready()
    x, sr = tts.synth_raw(body.text)
    before = audio.postprocess(x, sr, eq=False)
    after = audio.postprocess(x, sr, eq=True)
    return {"before_wav_b64": base64.b64encode(audio.wav_bytes(before, sr)).decode(),
            "after_wav_b64": base64.b64encode(audio.wav_bytes(after, sr)).decode()}


@app.exception_handler(Exception)
def on_error(_, exc):
    log.exception("API 錯誤")
    return JSONResponse({"detail": f"程式出錯了：{exc}"}, status_code=500)
