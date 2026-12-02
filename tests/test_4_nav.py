"""④ GPS、導航、LINE（API 部分；模擬走路與拖曳在 test_ui.py）。"""
import math
from urllib.parse import unquote

import pytest

from conftest import densify, first_walk_route, haversine_m, recommend

SHARE_PREFIX = "https://line.me/R/share?text="


@pytest.fixture(scope="module")
def walk(app, presets):
    return first_walk_route(app, presets)


def position(app, route_id, lat, lon):
    r = app.post("/api/position", json={"route_id": route_id, "lat": lat, "lon": lon})
    assert r.status_code == 200, r.text[:300]
    return r.json()


def test_walk_along_route_to_arrival(app, walk):
    _, res = walk
    route = res["route"]
    pts = densify(route["geometry"], 10)
    instructions, last = [], None
    for k, (lat, lon) in enumerate(pts):
        last = position(app, route["route_id"], lat, lon)
        assert last["off_route"] is False, f"照著路線走卻被判走錯路（距離路線 {last.get('distance_to_route_m')} 公尺）"
        if k < len(pts) // 2:
            assert last["arrived"] is False, "才走到一半就判定抵達"
        if last.get("instruction") and (not instructions or instructions[-1] != last["instruction"]):
            instructions.append(last["instruction"])
    assert len(instructions) >= min(2, len(route["steps"])), f"一路走下來只收到 {instructions}"
    assert last["arrived"] is True, "走到終點卻沒有判定抵達"
    url = last.get("share_url") or ""
    assert url.startswith(SHARE_PREFIX), f"抵達時的分享網址不對：{url}"
    assert res["temple"]["name"] in unquote(url[len(SHARE_PREFIX):]), "分享訊息裡沒有廟名"


def off_route_point(geometry, offset_m=150, need_m=140):
    """從路線中段往垂直方向偏 offset_m 公尺，並確認離整條路線最近也有 need_m 公尺。"""
    dense = densify(geometry, 5)
    n = len(geometry)
    for i in sorted(range(1, n), key=lambda j: abs(j - n // 2)):
        (a_lat, a_lon), (b_lat, b_lon) = geometry[i - 1], geometry[i]
        c = math.cos(math.radians(a_lat))
        dy, dx = (b_lat - a_lat) * 111320, (b_lon - a_lon) * 111320 * c
        norm = math.hypot(dx, dy)
        if norm < 1:
            continue
        for sign in (1, -1):
            lat = b_lat + sign * (dx / norm) * offset_m / 111320
            lon = b_lon - sign * (dy / norm) * offset_m / (111320 * c)
            if min(haversine_m(lat, lon, p_lat, p_lon) for p_lat, p_lon in dense) >= need_m:
                return lat, lon
    pytest.fail("找不到離路線 140 公尺以上的偏離點（路線太短或太彎）", pytrace=False)


def test_off_route_reroutes(app, presets, walk):
    p, first = walk
    # 重新要一次推薦，避免沿用剛剛已經走完的導航狀態
    res = next(r for r in recommend(app, p, temple_name=first["temple"]["name"])["results"] if r.get("route"))
    route = res["route"]
    off_lat, off_lon = off_route_point(route["geometry"])

    data = position(app, route["route_id"], off_lat, off_lon)
    assert data["off_route"] is True, f"偏離 150 公尺沒有判定走錯路（回報距離 {data.get('distance_to_route_m')}）"
    assert data["distance_to_route_m"] >= 100
    assert any(w in (data.get("instruction") or "") for w in ["走錯", "偏離"]), f"沒有走錯路的語音提示：{data.get('instruction')}"
    new = data.get("new_route")
    assert new and new.get("route_id"), "沒有重新規劃路線"
    assert haversine_m(*new["geometry"][0], off_lat, off_lon) < 300, "新路線不是從目前位置出發"
    t = res["temple"]
    assert haversine_m(*new["geometry"][-1], t["lat"], t["lon"]) < 300, "新路線沒有通到同一間廟"
