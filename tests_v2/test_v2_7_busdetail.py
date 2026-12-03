"""7 公車詳細頁與即時動態。

7-2、7-4、7-5 用固定的假即時資料（BAIBAI_TDX_FIXTURE），7-3 真的打 TDX。
"""
import json
import threading
import time
from datetime import datetime

import pytest

from conftest import (DATA, ROOT, AppServer, depart_str, find_bus_option, haversine_m, launch, need_playwright,
                      new_page, post_json, pw, to_min, type_to_results, weekday_of)

LIVE_KEYS = {"updated_at", "stale", "buses", "next", "message"}


# ---------- 假即時資料 ----------

def pick_routes(n=2, min_stops=6):
    data = json.loads((DATA / "transit_offline.json").read_text(encoding="utf-8"))
    routes = [r for r in data["routes"] if len(r["stops"]) >= min_stops and r.get("subroute_uid")]
    assert len(routes) >= n, "離線時刻表裡夠長的路線不夠（或缺 subroute_uid）"
    seen, out = set(), []
    for r in routes:  # 不同的 route_uid，避免兩條共用同一份快取
        if r["route_uid"] not in seen:
            seen.add(r["route_uid"])
            out.append(r)
        if len(out) == n:
            return out
    pytest.fail("找不到兩條不同的路線", pytrace=False)


def option_for(route, board=4, alight=5):
    st = route["stops"]
    return {"option_id": f"test-{route['subroute_uid']}", "route_name": route["name"], "area": route["area"],
            "route_uid": route["route_uid"], "subroute_uid": route["subroute_uid"], "direction": route["direction"],
            "board_index": board, "alight_index": alight, "board_stop": st[board]["name"], "alight_stop": st[alight]["name"],
            "next_departure": "08:00", "walk_min": 5, "wait_min": 5, "ride_min": 5, "total_min": 15,
            "walk_to_stop_min": 3, "walk_from_stop_min": 2}


def fixture_records(route, plate, at_index, board, eta_s):
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    st = route["stops"]
    common = {"PlateNumb": plate, "RouteUID": route["route_uid"], "SubRouteUID": route["subroute_uid"],
              "Direction": route["direction"], "RouteName": {"Zh_tw": route["name"]}}
    pos = dict(common, BusPosition={"PositionLat": st[at_index]["lat"], "PositionLon": st[at_index]["lon"]},
               GPSTime=now, DutyStatus=0, BusStatus=0)
    eta = dict(common, StopUID=st[board]["uid"], StopName={"Zh_tw": st[board]["name"]}, EstimateTime=eta_s,
               StopStatus=0, SrcUpdateTime=now)
    return pos, eta


def write_fixture(fake):
    """寫入假即時資料（時間戳用現在，伺服器啟動之後再寫一次，資料才不會是舊的）。"""
    a, b = fake["routes"]
    pa, ea = fixture_records(a, "TEST-001", 1, 4, 480)   # 在上車站前 3 站、480 秒後到
    pb, eb = fixture_records(b, "TEST-002", 2, 4, 300)
    fake["path"].write_text(json.dumps({"RealTimeByFrequency": [pa, pb], "EstimatedTimeOfArrival": [ea, eb]},
                                       ensure_ascii=False), encoding="utf-8")


@pytest.fixture(scope="module")
def fake():
    a, b = pick_routes()
    path = ROOT / "build" / "verify_v2" / "tdx_fixture.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    f = {"path": path, "routes": (a, b), "a": option_for(a), "b": option_for(b)}
    write_fixture(f)
    return f


@pytest.fixture(scope="module")
def fixture_app(fake):
    s = AppServer("fixture-v2", {"BAIBAI_DISABLE_TDX": "1", "BAIBAI_TDX_FIXTURE": str(fake["path"])}).start()
    write_fixture(fake)
    yield s
    s.stop()


def live(server, option):
    t0 = time.time()
    r = post_json(server, "/api/bus/live", {"option": option})
    data = r.json()
    assert LIVE_KEYS <= set(data), f"/api/bus/live 少了 {sorted(LIVE_KEYS - set(data))}"
    return data, time.time() - t0


def tdx_calls(server):
    h = server.get("/api/health").json()
    assert "tdx_calls" in h, "/api/health 少了 tdx_calls"
    return h["tdx_calls"]


# ---------- 測試 ----------

def test_bus_detail(offline, presets):
    depart = depart_str(1, "09:00")
    p, res, o = find_bus_option(offline, presets, depart_at=depart)[0]
    body = {"option": o, "start": {"lat": p["lat"], "lon": p["lon"]}, "temple_id": res["temple"]["id"], "depart_at": depart}
    d = post_json(offline, "/api/bus/detail", body).json()
    for k in ("route_name", "stops", "board_index", "alight_index", "timetable", "next_departure", "walk_to_stop", "walk_from_stop"):
        assert k in d, f"/api/bus/detail 少了 {k}"
    i, j = d["board_index"], d["alight_index"]
    assert 0 <= i < j < len(d["stops"]), "上下車站的位置不對"
    assert d["stops"][i]["name"] == o["board_stop"] and d["stops"][j]["name"] == o["alight_stop"], "上下車站名稱和推薦不同"
    tt = d["timetable"]
    assert tt and tt == sorted(tt, key=to_min) and len(tt) == len(set(tt)), "時刻表要由早到晚、不重複"
    # 和離線時刻表核對：明天那個星期、上車站有寫的時刻都要列出
    data = json.loads((DATA / "transit_offline.json").read_text(encoding="utf-8"))
    route = next((r for r in data["routes"] if r.get("subroute_uid") == o["subroute_uid"]
                  and r.get("direction") == o["direction"]), None)
    assert route, "離線時刻表裡找不到這條路線"
    wd = weekday_of(1)
    listed = {t["times"][i] for t in route["trips"] if t["days"][wd] == "1" and t["times"][i]}
    assert listed and listed <= set(tt), f"時刻表少了 {sorted(listed - set(tt), key=to_min)[:5]}"
    assert d["next_departure"] == o["next_departure"] and d["next_departure"] in tt, \
        f"詳細頁的下一班 {d['next_departure']} 和推薦的 {o['next_departure']} 不同，或不在時刻表裡"
    ws, wf = d["walk_to_stop"], d["walk_from_stop"]
    assert haversine_m(ws[0][0], ws[0][1], p["lat"], p["lon"]) <= 30, "走到站牌的路線不是從起點出發"
    assert haversine_m(ws[-1][0], ws[-1][1], d["stops"][i]["lat"], d["stops"][i]["lon"]) <= 30, "走到站牌的路線沒有接到上車站"
    t = res["temple"]
    assert haversine_m(wf[0][0], wf[0][1], d["stops"][j]["lat"], d["stops"][j]["lon"]) <= 30, "下車後的步行路線不是從下車站出發"
    assert haversine_m(wf[-1][0], wf[-1][1], t["lat"], t["lon"]) <= 30, "下車後的步行路線沒有走到廟"


def test_live_calculation_with_fixture(fixture_app, fake):
    data, _ = live(fixture_app, fake["a"])
    assert data["stale"] is False
    assert any(b["plate"] == "TEST-001" for b in data["buses"]), "假資料裡的車沒有出現在 buses"
    n = data["next"]
    assert n and n["plate"] == "TEST-001", f"下一班車應該是 TEST-001，實際 {n}"
    assert n["stops_away"] == 3, f"車在上車站前 3 站，算出來是 {n['stops_away']} 站"
    assert n["minutes"] == 8, f"到站預估 480 秒，應該是 8 分鐘，算出來是 {n['minutes']}"


def test_live_real_tdx(app, presets):
    _, _, o = find_bus_option(app, presets)[0]
    data, _ = live(app, o)
    assert isinstance(data["stale"], bool) and isinstance(data["buses"], list)
    for b in data["buses"]:
        assert {"plate", "lat", "lon"} <= set(b), f"buses 欄位不對：{b}"
    if data["next"] is not None:
        assert {"plate", "stops_away", "minutes"} <= set(data["next"])
    if not data["buses"]:
        assert data["message"], "沒有車在路上時要有說明文字"


def test_shared_cache(fixture_app, fake):
    before = tdx_calls(fixture_app)
    errors = []

    def worker():
        try:
            live(fixture_app, fake["b"])
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"同時查詢時出錯：{errors[0]}"
    first = tdx_calls(fixture_app) - before
    assert first <= 2, f"10 個請求同時查同一條路線，上游被查了 {first} 次（應該最多 2 次）"
    for _ in range(5):
        live(fixture_app, fake["b"])
    assert tdx_calls(fixture_app) - before == first, "30 秒內再查，上游又被查了（快取沒有作用）"


def test_rate_limit_returns_stale(fake):
    s = AppServer("fake429-v2", {"BAIBAI_DISABLE_TDX": "1", "BAIBAI_TDX_FIXTURE": str(fake["path"]),
                                 "BAIBAI_TDX_FAKE_429_AFTER": "2", "BAIBAI_LIVE_TTL_S": "1"}).start()
    write_fixture(fake)
    try:
        first, _ = live(s, fake["a"])
        assert first["stale"] is False and first["next"], "第一次查詢應該正常"
        time.sleep(1.5)
        second, dt = live(s, fake["a"])
        assert dt < 1.0, f"上游 429 時花了 {dt:.1f} 秒才回應（應該直接回舊資料）"
        assert second["stale"] is True, "上游 429 時應該標 stale: true"
        assert second["next"] == first["next"], "上游 429 時應該回傳上一次的資料"
    finally:
        s.stop()


@pytest.mark.ui
def test_bus_detail_page(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        calls = []
        page.on("request", lambda req: calls.append(time.time()) if req.url.endswith("/api/bus/live") else None)
        type_to_results(page, app.base, text="我要坐公車去拜媽祖")
        box = page.get_by_test_id("bus-box").first
        box.wait_for(state="visible", timeout=20000)
        box.click()
        page.get_by_test_id("bus-detail").wait_for(state="visible", timeout=20000)
        page.get_by_test_id("bus-detail-map").wait_for(state="visible", timeout=10000)
        assert page.get_by_test_id("timetable-row").count() >= 1, "詳細頁沒有時刻表"
        page.get_by_test_id("bus-live").wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(8000)
        assert len(calls) >= 2, f"詳細頁開著 8 秒，只更新了 {len(calls)} 次（測試模式應每 3 秒一次）"
        page.get_by_test_id("bus-detail-close").click()
        page.wait_for_timeout(500)
        n = len(calls)
        page.wait_for_timeout(7000)
        assert len(calls) == n, "關掉詳細頁之後還在查即時動態"
        browser.close()
