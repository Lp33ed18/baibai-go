"""1 火車站繞路與起點接路。"""
import math
import random
import time

import pytest

from conftest import (CACHE, MAX_REPLY_S, haversine_m, local_temples, point_seg_m, preset_named,
                      recommend, recommend_named, temple_named)


def station(presets):
    return preset_named(presets, "民雄火車站")


def test_station_to_qingcheng_no_detour(app, presets, road_segments):
    st = station(presets)
    t = temple_named("慶誠宮")
    res = recommend_named(app, (st["lat"], st["lon"]), t)
    route = res["route"]
    assert route, "民雄慶誠宮應該有步行路線"
    straight = haversine_m(st["lat"], st["lon"], t["lat"], t["lon"])
    # 真實街道從站前到慶誠宮最短約 1.7 倍直線距離，所以門檻用 1.8 倍；真的繞到後站會被下面的 95 巷檢查抓到
    assert route["length_m"] <= straight * 1.8, \
        f"路線 {route['length_m']:.0f} 公尺，直線只有 {straight:.0f} 公尺（超過 1.8 倍，繞路了）"
    back = [(a, b) for a, b, name in road_segments if "建國路一段95巷" in name]
    assert back, "路網裡找不到建國路一段95巷（路網資料不對？）"
    # 只在路口橫越或經過巷口不算；沿著 95 巷走超過 20 公尺才算「經過」
    near = lambda q: min(point_seg_m(tuple(q), a, b) for a, b in back) < 8  # noqa: E731
    g = route["geometry"][1:]
    along = sum(haversine_m(a[0], a[1], b[0], b[1]) for a, b in zip(g, g[1:]) if near(a) and near(b))
    assert along <= 20, f"路線還是沿著後站的建國路一段95巷走了 {along:.0f} 公尺"


def test_station_nearby_west_temples(app, presets):
    st = station(presets)
    near = [t for t in local_temples()
            if t["lon"] < st["lon"] and haversine_m(st["lat"], st["lon"], t["lat"], t["lon"]) <= 800]
    assert near, "民雄火車站西側 800 公尺內找不到在地廟（資料不對？）"
    bad = []
    for t in near:
        res = recommend_named(app, (st["lat"], st["lon"]), t)
        if not res.get("route"):
            bad.append(f"{t['name']}：沒有步行路線")
            continue
        straight = haversine_m(st["lat"], st["lon"], t["lat"], t["lon"])
        if res["route"]["length_m"] > straight * 1.6 + 150:
            bad.append(f"{t['name']}：路線 {res['route']['length_m']:.0f} 公尺，直線 {straight:.0f} 公尺")
    assert not bad, "從民雄火車站到附近的廟有繞路：" + "；".join(bad)


@pytest.fixture(scope="module")
def road_segments():
    """從快取的步行路網取出所有路段（測試自己算最近路段，不依賴主程式）。"""
    import osmnx as ox
    path = CACHE / "walk.graphml"
    assert path.exists(), "找不到 cache/walk.graphml（主程式啟動時應該已經下載）"
    G = ox.load_graphml(path)
    segs = []
    for u, v, d in G.edges(data=True):
        if "geometry" in d:
            pts = [(y, x) for x, y in d["geometry"].coords]
        else:
            pts = [(G.nodes[u]["y"], G.nodes[u]["x"]), (G.nodes[v]["y"], G.nodes[v]["x"])]
        name = d.get("name") or ""
        name = "、".join(name) if isinstance(name, list) else str(name)
        segs.extend((a, b, name) for a, b in zip(pts, pts[1:]))
    return segs


def nearest_road_m(p, segs):
    # 先用粗略距離篩選，再精算
    lat, lon = p
    c = math.cos(math.radians(lat))
    cand = [s for s in segs if min(abs(s[0][0] - lat) + abs(s[0][1] - lon) * c, abs(s[1][0] - lat) + abs(s[1][1] - lon) * c) < 0.01]
    return min(point_seg_m(p, a, b) for a, b, _ in (cand or segs))


def random_starts(n=20, seed=7):
    """在民雄、新港的在地廟附近 150–600 公尺隨機取點（固定亂數種子，每次一樣）。"""
    rng = random.Random(seed)
    temples = sorted(local_temples(), key=lambda t: t["id"])
    out = []
    while len(out) < n:
        t = rng.choice(temples)
        ang, r = rng.uniform(0, 2 * math.pi), rng.uniform(150, 600)
        lat = t["lat"] + r * math.sin(ang) / 110574
        lon = t["lon"] + r * math.cos(ang) / (111320 * math.cos(math.radians(t["lat"])))
        out.append((lat, lon))
    return out


def test_start_snaps_to_nearest_segment(app, road_segments):
    bad = []
    for lat, lon in random_starts():
        data = recommend(app, (lat, lon))
        res = next((r for r in data["results"] if r.get("route")), None)
        assert res, f"起點 ({lat:.5f}, {lon:.5f}) 沒有任何步行路線"
        g = res["route"]["geometry"]
        assert haversine_m(lat, lon, g[0][0], g[0][1]) < 1, "路線第 1 點應該就是起點"
        snap = haversine_m(lat, lon, g[1][0], g[1][1])
        best = nearest_road_m((lat, lon), road_segments)
        if snap > best + 1.0:
            bad.append(f"({lat:.5f}, {lon:.5f}) 接到 {snap:.0f} 公尺外，最近的路只有 {best:.0f} 公尺")
    assert not bad, f"{len(bad)}/20 個起點沒有接到最近的路段：" + "；".join(bad[:5])


def test_recommend_still_fast(app, presets):
    recommend(app, (presets[1]["lat"], presets[1]["lon"]), deity="土地公")  # 暖機
    for p in presets:
        t0 = time.time()
        recommend(app, (p["lat"], p["lon"]), deity="媽祖")
        dt = time.time() - t0
        assert dt <= MAX_REPLY_S, f"{p['name']} 推薦花了 {dt:.1f} 秒（門檻 {MAX_REPLY_S:.0f} 秒）"
