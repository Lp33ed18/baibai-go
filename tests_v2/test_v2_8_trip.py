"""8 搭公車帶路：走到站牌 → 等車 → 坐車 → 走到廟。"""

import pytest

from conftest import (densify, depart_str, find_bus_option, haversine_m, launch, need_playwright, new_page, off_point,
                      post_json, pw, recommend)

PHASES = ["walk_to_stop", "wait", "bus", "walk_to_temple", "arrived"]
MATCH_RANK = {"primary": 0, "secondary": 1, "nearest_primary": 2}


def make_trip(server, p, res, o, depart):
    body = {"start": {"lat": p["lat"], "lon": p["lon"]}, "temple_id": res["temple"]["id"], "option": o,
            "speed_factor": 0.8, "depart_at": depart}
    return post_json(server, "/api/trip", body).json()


def trip_pos(server, trip_id, lat, lon, source="sim"):
    return post_json(server, "/api/trip/position", {"trip_id": trip_id, "lat": lat, "lon": lon, "source": source}).json()


@pytest.fixture(scope="module")
def trip_case(app, presets):
    """找一個第一段走路有一點距離（≥ 150 公尺）的公車方案。"""
    depart = depart_str(1, "09:00")
    for p, res, o in find_bus_option(app, presets, depart_at=depart, want=30):
        trip = make_trip(app, p, res, o, depart)
        legs = trip.get("legs") or []
        if len(legs) == 4 and legs[0].get("route") and legs[0]["route"].get("length_m", 0) >= 150:
            return p, res, o, trip
    pytest.fail("找不到第一段走路 ≥ 150 公尺的公車方案（或 /api/trip 回傳的段數不對）", pytrace=False)


def test_trip_legs(trip_case):
    p, res, o, trip = trip_case
    assert trip.get("trip_id"), "/api/trip 沒有 trip_id"
    kinds = [leg["kind"] for leg in trip["legs"]]
    assert kinds == ["walk", "wait", "bus", "walk"], f"行程段落應為 走路/等車/坐車/走路，實際 {kinds}"
    w1, wait, bus, w2 = trip["legs"]
    stop = wait["stop"]
    end1 = w1["route"]["geometry"][-1]
    assert haversine_m(end1[0], end1[1], stop["lat"], stop["lon"]) <= 30, "第 1 段沒有走到上車站"
    assert bus["stops"][0]["name"] == o["board_stop"] and bus["stops"][-1]["name"] == o["alight_stop"], "坐車段的上下車站不對"
    assert len(bus["geometry"]) >= 2
    end2 = w2["route"]["geometry"][-1]
    t = res["temple"]
    assert haversine_m(end2[0], end2[1], t["lat"], t["lon"]) <= 30, "第 4 段沒有走到廟"


def run_trip(server, trip):
    """照順序走完 4 段，回傳每次回報的結果。"""
    w1, wait, bus, w2 = trip["legs"]
    out = []
    for lat, lon in densify(w1["route"]["geometry"], 10):
        out.append(trip_pos(server, trip["trip_id"], lat, lon))
    for _ in range(3):  # 在站牌等車
        out.append(trip_pos(server, trip["trip_id"], wait["stop"]["lat"], wait["stop"]["lon"]))
    for lat, lon in densify(bus["geometry"], 20):
        out.append(trip_pos(server, trip["trip_id"], lat, lon))
    for lat, lon in densify(w2["route"]["geometry"], 10):
        out.append(trip_pos(server, trip["trip_id"], lat, lon))
    return out


def test_trip_phases(app, trip_case):
    p, res, o, _ = trip_case
    trip = make_trip(app, p, res, o, depart_str(1, "09:00"))  # 新的行程，狀態從頭開始
    out = run_trip(app, trip)
    phases = [r["phase"] for r in out]
    order = []
    for ph in phases:
        assert ph in PHASES, f"不認得的段落 {ph}"
        if not order or order[-1] != ph:
            order.append(ph)
    assert order == PHASES, f"段落切換順序不對：{order}"
    bus_reports = [r for r in out if r["phase"] == "bus"]
    left = [r["stops_left"] for r in bus_reports]
    assert all(a >= b for a, b in zip(left, left[1:])), f"「再 N 站」不能增加：{left}"
    assert any(r.get("bell") for r in out if r["phase"] == "bus"), "下車前一站沒有提醒按下車鈴"
    assert all(not r.get("off_route") for r in out), "照著行程走卻被判偏離"
    assert out[-1].get("share_url", "").startswith("https://line.me/R/share?text="), "抵達時沒有 LINE 分享連結"


def test_walk_leg_off_route(app, trip_case):
    p, res, o, _ = trip_case
    trip = make_trip(app, p, res, o, depart_str(1, "09:00"))
    w1, wait = trip["legs"][0], trip["legs"][1]
    lat, lon = off_point(w1["route"]["geometry"])
    r = trip_pos(app, trip["trip_id"], lat, lon)
    assert r["off_route"] is True and r.get("new_route"), "第 1 段偏離 140 公尺以上應重新規劃"
    end = r["new_route"]["geometry"][-1]
    assert haversine_m(end[0], end[1], wait["stop"]["lat"], wait["stop"]["lon"]) <= 30, "重新規劃的路線沒有走到上車站"


def test_bus_leg_no_false_alarm(app, trip_case):
    p, res, o, _ = trip_case
    trip = make_trip(app, p, res, o, depart_str(1, "09:00"))
    w1, wait, bus, _ = trip["legs"]
    for lat, lon in densify(w1["route"]["geometry"], 10):
        trip_pos(app, trip["trip_id"], lat, lon)
    trip_pos(app, trip["trip_id"], wait["stop"]["lat"], wait["stop"]["lon"])
    board = bus["stops"][0]
    entered = 0
    for lat, lon in densify(bus["geometry"], 20)[:-3]:
        r = trip_pos(app, trip["trip_id"], lat, lon)
        assert not r.get("off_route"), f"坐車時被判偏離（段落 {r.get('phase')}）"
        if haversine_m(lat, lon, board["lat"], board["lon"]) >= 150 and                 haversine_m(lat, lon, bus["stops"][-1]["lat"], bus["stops"][-1]["lon"]) > 60:
            assert r["phase"] == "bus", f"沿著公車路線離開上車站 150 公尺了，段落卻是 {r['phase']}"
            entered += 1
    assert entered >= 1, "公車路線太短，測不到坐車段"


def test_sort_by_effective_time(app, presets):
    depart = depart_str(1, "09:00")
    checked = 0
    for p in presets:
        for deity in ["媽祖", "土地公"]:
            data = recommend(app, (p["lat"], p["lon"]), depart_at=depart, deity=deity)
            rows = []
            for res in data["results"]:
                if not res.get("route"):
                    continue
                tr = res.get("transit") or {}
                eff = tr["options"][0]["total_min"] if tr.get("recommend") == "bus" and tr.get("options") else res["route"]["walk_min"]
                rows.append((MATCH_RANK.get(res["match"], 9), eff, res["temple"]["name"]))
            for a, b in zip(rows, rows[1:]):
                if a[0] == b[0]:
                    checked += 1
                    assert a[1] <= b[1] + 0.5, f"{p['name']} 找{deity}：{a[2]}（{a[1]:.0f} 分）排在 {b[2]}（{b[1]:.0f} 分）前面"
    assert checked >= 1, "找不到可以比較排序的推薦結果"


@pytest.mark.ui
def test_bus_nav_in_browser(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1")
        page.get_by_test_id("depart-mode").select_option("custom")
        page.get_by_test_id("depart-day").select_option("tomorrow")
        page.get_by_test_id("depart-time").fill("09:00")
        page.get_by_test_id("depart-time").dispatch_event("change")
        page.get_by_test_id("start-preset").select_option(index=0)
        page.get_by_test_id("type-input").fill("我要坐公車去拜媽祖")
        page.get_by_test_id("type-submit").click()
        page.get_by_test_id("confirm-yes").wait_for(state="visible", timeout=30000)
        page.get_by_test_id("confirm-yes").click()
        # 第 11 區改操作：點有公車的卡片 → 在路線頁按「🚌 搭公車去」
        card = page.locator("[data-testid=result-card][data-has-bus='1']").first
        card.wait_for(state="visible", timeout=30000)
        card.locator("h2").click()   # 點標題（卡片中間是公車框，點了會開時刻表）
        btn = page.get_by_test_id("choose-bus")
        btn.wait_for(state="visible", timeout=10000)
        btn.click()
        page.get_by_test_id("trip-phase").wait_for(state="visible", timeout=20000)
        page.get_by_test_id("sim-speed").select_option("100")
        page.get_by_test_id("sim-walk").click()
        page.get_by_test_id("arrived").wait_for(state="visible", timeout=300000)
        page.wait_for_timeout(5000)  # 抵達的語音合成加播放
        log = page.evaluate("() => window.__baibai.phaseLog || []")
        plays = [x["t"] for x in page.evaluate("() => window.__baibai.playLog || []")]
        changes = [x for i, x in enumerate(log) if i == 0 or log[i - 1]["phase"] != x["phase"]]
        assert [x["phase"] for x in changes] == PHASES, f"模擬經過的段落是 {[x['phase'] for x in changes]}"
        # 每次段落切換（含抵達）之後、下一次切換之前（再寬限 3 秒）都要有語音
        silent = []
        for k, ch in enumerate(changes):
            end = changes[k + 1]["t"] + 3000 if k + 1 < len(changes) else float("inf")
            if not any(ch["t"] - 200 <= t <= end for t in plays):
                silent.append(ch["phase"])
        assert not silent, f"這些段落切換時沒有唸：{silent}"
        browser.close()
