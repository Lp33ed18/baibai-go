"""6 出發時間與一週班表。

6-1、6-2、6-3 用離線時刻表（BAIBAI_DISABLE_TDX=1），結果才會固定。
"""
import json
import re

import pytest

from conftest import (CACHE, DATA, depart_str, haversine_m, launch, local_temples, need_playwright, new_page,
                      next_date_with_weekday, post_json, pw, recommend, to_min, type_to_results, weekday_of)

DAYS_RE = re.compile(r"^[01]{7}$")


@pytest.fixture(scope="module")
def offline_data():
    path = DATA / "transit_offline.json"
    assert path.exists(), "找不到 data/transit_offline.json"
    return json.loads(path.read_text(encoding="utf-8"))


def find_route(data, option):
    for r in data["routes"]:
        if r.get("subroute_uid") == option.get("subroute_uid") and r.get("direction") == option.get("direction"):
            return r
    return None


def expected_departure(route, i, j, wd, earliest_min):
    """該星期 wd 在 earliest_min 之後最早一班的上車時刻。
    回傳 (時刻或 None, 是否明確)。只要有一班當天行駛的車在上/下車站沒有時刻，就算不明確（不拿來驗）。"""
    best = None
    for trip in route["trips"]:
        assert isinstance(trip, dict) and "days" in trip, f"路線 {route.get('name')} 的班次不是一週格式（缺 days）"
        if trip["days"][wd] != "1":
            continue
        a, b = trip["times"][i], trip["times"][j]
        if not a or not b:
            return None, False
        if to_min(a) >= earliest_min and (best is None or to_min(a) < to_min(best)):
            best = a
    return best, True


def check_option(data, o, wd, depart_min, label):
    """驗過了就回傳照時刻表可接受的下一班集合；資料不明確（不能拿來驗）回傳 None。"""
    for k in ("option_id", "area", "route_uid", "subroute_uid", "direction", "board_index", "alight_index",
              "walk_to_stop_min", "walk_from_stop_min"):
        assert k in o, f"{label}：公車方案少了 {k}"
    route = find_route(data, o)
    assert route, f"{label}：離線時刻表裡找不到這條路線（{o['route_name']}）"
    i, j = o["board_index"], o["alight_index"]
    assert route["stops"][i]["name"] == o["board_stop"] and route["stops"][j]["name"] == o["alight_stop"], \
        f"{label}：board_index/alight_index 和站名對不上"
    lo, hi = depart_min + o["walk_to_stop_min"] - 1, depart_min + o["walk_to_stop_min"] + 1
    exp_lo, ok1 = expected_departure(route, i, j, wd, lo)
    exp_hi, ok2 = expected_departure(route, i, j, wd, hi)
    if not (ok1 and ok2) or exp_lo is None:
        return None
    allowed = {exp_lo, exp_hi} - {None}  # 走到站牌的分鐘數有四捨五入，剛好卡在邊界的班次兩種都接受
    assert o["next_departure"] in allowed, \
        f"{label}：下一班是 {o['next_departure']}，照時刻表應該是 {' 或 '.join(sorted(allowed))}"
    return allowed


def test_tomorrow_7am(offline, presets, offline_data):
    depart = depart_str(1, "07:00")
    wd = weekday_of(1)
    checked = 0
    for p in presets:
        for deity in ["媽祖", "土地公", None]:
            data = recommend(offline, (p["lat"], p["lon"]), depart_at=depart, deity=deity, want_bus=True)
            for res in data["results"]:
                for o in (res.get("transit") or {}).get("options") or []:
                    label = f"{p['name']} → {res['temple']['name']}（{o['route_name']}）"
                    assert to_min(o["next_departure"]) >= 7 * 60 or o.get("wait_min", 0) > 600, \
                        f"{label}：指定 07:00 出發，下一班卻是 {o['next_departure']}"
                    checked += check_option(offline_data, o, wd, 7 * 60, label) is not None
    assert checked >= 1, "找不到可以拿時刻表核對的公車方案"


def weekday_sunday_differs(data):
    """找 (路線, 上車站, 下車站)：星期三和星期日 07:00 後最早的班次不同，而且兩天都明確。"""
    for r in data["routes"]:
        n = len(r["stops"])
        for i in range(n - 1):
            for j in range(i + 1, n):
                a, ok1 = expected_departure(r, i, j, 2, 7 * 60)
                b, ok2 = expected_departure(r, i, j, 6, 7 * 60)
                if ok1 and ok2 and a and b and a != b:
                    yield r, i, j


def test_weekday_vs_sunday(offline, offline_data):
    temples = local_temples()
    for r, i, j in weekday_sunday_differs(offline_data):
        s, t_stop = r["stops"][i], r["stops"][j]
        near = [t for t in temples if haversine_m(t_stop["lat"], t_stop["lon"], t["lat"], t["lon"]) <= 400
                and haversine_m(s["lat"], s["lon"], t["lat"], t["lon"]) >= 2000]
        if not near:
            continue
        got = {}
        for wd in (2, 6):
            body = {"start": {"lat": s["lat"], "lon": s["lon"]}, "temple_id": near[0]["id"],
                    "depart_at": f"{next_date_with_weekday(wd)}T07:00"}
            tr = post_json(offline, "/api/transit", body).json()
            o = next((x for x in tr["options"] if x.get("subroute_uid") == r.get("subroute_uid")
                      and x.get("direction") == r.get("direction")), None)
            if o is None:
                break
            label = f"{'星期三' if wd == 2 else '星期日'} {s['name']} → {near[0]['name']}"
            allowed = check_option(offline_data, o, wd, 7 * 60, label)
            if allowed is None:
                break
            got[wd] = allowed
        # 兩天照時刻表的答案必須不同，才能證明真的有看星期（各自是否正確 check_option 已經驗過）
        if len(got) == 2 and not (got[2] & got[6]):
            return
    pytest.fail("找不到可以比較星期三和星期日班次的路線（離線時刻表沒有星期資訊？）", pytrace=False)


def test_last_bus_gone(offline, presets):
    depart = depart_str(0, "23:30")
    found = 0
    for p in presets:
        data = recommend(offline, (p["lat"], p["lon"]), deity="媽祖", want_bus=True, depart_at=depart)
        for res in data["results"]:
            tr = res.get("transit")
            if not tr or not tr.get("options"):
                continue
            if all(o["wait_min"] > 120 for o in tr["options"]):
                found += 1
                assert "末班車已經過了" in (tr.get("note") or ""), f"{res['temple']['name']}：等車都超過 2 小時，卻沒有說末班車已經過了"
                assert tr["recommend"] == "walk", f"{res['temple']['name']}：末班車已經過了還建議搭車"
    assert found >= 1, "23:30 出發卻找不到「末班已過」的情況（測試前提不成立）"


def check_week_format(data, label):
    assert data.get("routes"), f"{label}：沒有路線"
    for r in data["routes"]:
        for k in ("route_uid", "subroute_uid", "area", "direction", "stops", "trips"):
            assert k in r, f"{label}：路線 {r.get('name')} 少了 {k}"
        for trip in r["trips"]:
            assert isinstance(trip, dict) and DAYS_RE.match(trip.get("days", "")), \
                f"{label}：路線 {r.get('name')} 的班次沒有 7 碼星期資訊"
            assert len(trip["times"]) == len(r["stops"]), f"{label}：路線 {r.get('name')} 的時刻數和站數不同"


def test_week_format(app, offline_data):
    check_week_format(offline_data, "離線時刻表")
    path = CACHE / "transit_tdx.json"
    assert path.exists(), "主程式有 TDX 金鑰，應該有 cache/transit_tdx.json"
    check_week_format(json.loads(path.read_text(encoding="utf-8")), "TDX 快取")


@pytest.mark.ui
def test_depart_time_in_browser(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        sent = []
        page.on("request", lambda req: sent.append(json.loads(req.post_data or "{}"))
                if req.url.endswith("/api/recommend") and req.method == "POST" else None)
        type_to_results(page, app.base, text="我要坐公車去拜媽祖")
        page.get_by_test_id("depart-mode").select_option("custom")
        page.get_by_test_id("depart-day").select_option("tomorrow")
        page.get_by_test_id("depart-time").fill("07:00")
        page.get_by_test_id("depart-time").dispatch_event("change")
        want = depart_str(1, "07:00")
        for _ in range(60):
            if any(s.get("depart_at") == want for s in sent):
                break
            page.wait_for_timeout(250)
        assert any(s.get("depart_at") == want for s in sent), \
            f"選了明天 07:00，送出的 depart_at 是 {[s.get('depart_at') for s in sent]}"
        browser.close()
