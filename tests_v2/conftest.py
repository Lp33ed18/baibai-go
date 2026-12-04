"""第 2 版驗收測試的共用設定。

沿用第 1 版 tests/conftest.py 的啟動主程式、測試語音等工具（用 importlib 載入，第 1 版的檔案不改）。
介面契約見 docs/acceptance_v2.md。
"""
import importlib.util
import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("baibai_v1_conftest", ROOT / "tests" / "conftest.py")
v1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v1)

# 第 1 版的 fixture（pytest 會從這個 conftest 的名稱空間收集）
app = v1.app
app_factory = v1.app_factory
presets = v1.presets
clips = v1.clips

# 第 1 版的小工具
AppServer = v1.AppServer
haversine_m = v1.haversine_m
densify = v1.densify
base_intent = v1.base_intent
read_env_file = v1.read_env_file
read_wav = v1.read_wav
SENTENCES = v1.SENTENCES
GENERATED = v1.GENERATED
MAX_REPLY_S = v1.MAX_REPLY_S
MAX_VOICE_S = v1.MAX_VOICE_S

DATA = ROOT / "data"
CACHE = ROOT / "cache"
TEMPLES = json.loads((DATA / "temples.json").read_text(encoding="utf-8"))
SERVICE_TOWNS = ("民雄鄉", "新港鄉")


def local_temples():
    """服務範圍內（嘉義縣民雄鄉、新港鄉）有座標的廟（和主程式一樣跳過沒有座標的）。"""
    return [t for t in TEMPLES if t.get("county") == "嘉義縣" and t.get("lat") is not None and t.get("lon") is not None
            and any(w in (t.get("address") or "") for w in SERVICE_TOWNS)]


def temple_named(part):
    hits = [t for t in local_temples() if part in t["name"]]
    assert hits, f"在地廟裡找不到名稱含「{part}」的廟"
    return hits[0]


def preset_named(presets, part):
    hits = [p for p in presets if part in p["name"]]
    assert hits, f"預設起點裡找不到「{part}」"
    return hits[0]


# ---------- API 小工具 ----------

def post_json(server, path, body, ok=True):
    r = server.post(path, json=body)
    if ok:
        assert r.status_code == 200, f"{path} 回 {r.status_code}：{r.text[:300]}"
    return r


def recommend(server, start, depart_at=None, **intent_kw):
    body = {"start": {"lat": start[0], "lon": start[1]}, "intent": base_intent(**intent_kw)}
    if depart_at:
        body["depart_at"] = depart_at
    return post_json(server, "/api/recommend", body).json()


def recommend_named(server, start, temple):
    """指定廟名推薦（temple 是 data/temples.json 的一筆），用 id 找出該廟的結果（伺服器回傳的名稱是縮短過的）。"""
    data = recommend(server, start, temple_name=temple["name"])
    for res in data["results"]:
        if str(res["temple"]["id"]) == str(temple["id"]):
            return res
    pytest.fail(f"指定「{temple['name']}」，推薦結果裡卻沒有它：{[r['temple']['name'] for r in data['results']]}", pytrace=False)


def position(server, route_id, lat, lon, **extra):
    body = {"route_id": route_id, "lat": lat, "lon": lon, **extra}
    return post_json(server, "/api/position", body).json()


# ---------- 幾何小工具 ----------

def xy(lat, lon, lat0):
    return lon * 111320.0 * math.cos(math.radians(lat0)), lat * 110574.0


def point_seg_m(p, a, b):
    """點 p 到線段 ab 的距離（公尺，平面近似；座標為 (lat, lon)）。"""
    lat0 = p[0]
    px, py = xy(p[0], p[1], lat0)
    ax, ay = xy(a[0], a[1], lat0)
    bx, by = xy(b[0], b[1], lat0)
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def dist_to_line_m(p, line):
    return min(point_seg_m(p, a, b) for a, b in zip(line, line[1:])) if len(line) > 1 else haversine_m(*p, *line[0])


def line_length_m(line):
    return sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(line, line[1:]))


def cumulative_m(line):
    out = [0.0]
    for a, b in zip(line, line[1:]):
        out.append(out[-1] + haversine_m(a[0], a[1], b[0], b[1]))
    return out


def interp_profile(profile, d):
    """海拔剖面 [[距離, 海拔], …] 在距離 d 的海拔（線性內插）。"""
    if d <= profile[0][0]:
        return profile[0][1]
    for (d0, z0), (d1, z1) in zip(profile, profile[1:]):
        if d <= d1:
            return z0 + (z1 - z0) * ((d - d0) / ((d1 - d0) or 1))
    return profile[-1][1]


def off_point(line, offset_m=160, need_m=140):
    """從線的中段往垂直方向偏移，並確認離整條線最近也有 need_m 公尺。"""
    n = len(line)
    for i in sorted(range(1, n), key=lambda j: abs(j - n // 2)):
        (a_lat, a_lon), (b_lat, b_lon) = line[i - 1], line[i]
        c = math.cos(math.radians(a_lat))
        dy, dx = (b_lat - a_lat) * 110574, (b_lon - a_lon) * 111320 * c
        norm = math.hypot(dx, dy)
        if norm < 1:
            continue
        for sign in (1, -1):
            lat = b_lat + sign * (dx / norm) * offset_m / 110574
            lon = b_lon - sign * (dy / norm) * offset_m / (111320 * c)
            if dist_to_line_m((lat, lon), line) >= need_m:
                return lat, lon
    pytest.fail("找不到離路線 140 公尺以上的偏離點（路線太短或太彎）", pytrace=False)


# ---------- 時間小工具（一律用台灣時間） ----------

TZ = ZoneInfo("Asia/Taipei")


def local_now():
    return datetime.now(TZ).replace(tzinfo=None)


def depart_str(day_offset, hhmm):
    d = (local_now() + timedelta(days=day_offset)).date()
    return f"{d.isoformat()}T{hhmm}"


def weekday_of(day_offset):
    return (local_now() + timedelta(days=day_offset)).weekday()


def next_date_with_weekday(wd):
    """從明天起算，下一個星期 wd（0=星期一）的日期字串。"""
    d = local_now().date() + timedelta(days=1)
    while d.weekday() != wd:
        d += timedelta(days=1)
    return d.isoformat()


def to_min(hhmm):
    h, m = map(int, hhmm[:5].split(":"))
    return h * 60 + m


# ---------- 公車方案 ----------

def find_bus_option(server, presets, depart_at=None, want=1):
    """在預設起點 × 推薦結果裡找有公車方案的組合，回傳 [(起點, 推薦結果, 方案)]。"""
    found = []
    for p in presets:
        for deity in ["媽祖", "土地公", None]:
            data = recommend(server, (p["lat"], p["lon"]), depart_at=depart_at, deity=deity, want_bus=True)
            for res in data["results"]:
                tr = res.get("transit") or {}
                for o in tr.get("options") or []:
                    found.append((p, res, o))
                    if len(found) >= want:
                        return found
    if not found:
        pytest.fail("所有預設起點都查不到公車方案", pytrace=False)
    return found


# ---------- 瀏覽器 ----------

try:
    import playwright.sync_api as pw
except ImportError:  # 測試時會明確失敗
    pw = None


def need_playwright():
    if pw is None:
        pytest.fail("沒有安裝 playwright：pip install -r requirements-dev.txt，再執行 python -m playwright install chromium",
                    pytrace=False)


@pytest.fixture(scope="session")
def offline():
    """停用 TDX、只用離線時刻表的主程式（結果固定，給需要核對時刻表的測試用）。"""
    s = AppServer("offline-v2", {"BAIBAI_DISABLE_TDX": "1"}).start()
    yield s
    s.stop()


def launch(p, wav_path=None):
    args = ["--autoplay-policy=no-user-gesture-required"]
    if wav_path:
        args += ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                 f"--use-file-for-fake-audio-capture={wav_path}%noloop"]
    return p.chromium.launch(args=args)


def new_page(browser, **ctx):
    """台灣時區、夠高的視窗（地圖才看得到）。"""
    context = browser.new_context(viewport={"width": 1280, "height": 1000}, timezone_id="Asia/Taipei", **ctx)
    return context.new_page()


def map_box(page):
    """把地圖捲進畫面、等縮放動畫結束，回傳地圖在畫面上的位置。"""
    page.get_by_test_id("map").scroll_into_view_if_needed()
    page.wait_for_timeout(1200)
    return page.get_by_test_id("map").bounding_box()


def free_map_point(page, fx, fy):
    """在地圖上 (fx, fy) 比例位置附近，找一個點下去會落在地圖本身（不是廟標記、路線、按鈕）的位置。"""
    m = map_box(page)
    pt = page.evaluate("""([m, fx, fy]) => {
        for (let r = 0; r < 200; r += 12) {
            for (const [dx, dy] of [[0,0],[r,0],[-r,0],[0,r],[0,-r],[r,r],[-r,-r],[r,-r],[-r,r]]) {
                const x = m.x + m.width * fx + dx, y = m.y + m.height * fy + dy;
                if (x < m.x + 50 || x > m.x + m.width - 50 || y < m.y + 50 || y > m.y + m.height - 30) continue;
                if (y < 0 || y > window.innerHeight) continue;
                const el = document.elementFromPoint(x, y);
                if (!el || !el.closest('[data-testid=map]')) continue;
                if (el.closest('.leaflet-marker-icon, .leaflet-control, .leaflet-interactive, .leaflet-tooltip')) continue;
                return {x, y};
            }
        }
        return null;
    }""", [m, fx, fy])
    assert pt, "地圖上找不到可以點的空白位置"
    return pt["x"], pt["y"]


def type_to_results(page, base, text="附近有拜媽祖的廟嗎", preset_index=0, query=""):
    """打字輸入 → 確認 → 推薦卡片出現。"""
    page.goto(base + "/?test=1" + query)
    page.get_by_test_id("start-preset").select_option(index=preset_index)
    page.get_by_test_id("type-input").fill(text)
    page.get_by_test_id("type-submit").click()
    page.get_by_test_id("confirm-yes").wait_for(state="visible", timeout=30000)
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)


def play_count(page):
    return page.evaluate("() => (window.__baibai && window.__baibai.playCount) || 0")


def route_id(page):
    return page.evaluate("() => window.__baibai && window.__baibai.routeId")


def finish_recording(page, testid, wait_ms=4000):
    """錄音改成要自己按一下結束（第 12 區）：等 wait_ms 毫秒，還在錄就再按一下。"""
    page.wait_for_timeout(wait_ms)
    if page.evaluate("() => !!(window.__baibai.recording && window.__baibai.recording().on)"):
        page.get_by_test_id(testid).click()
