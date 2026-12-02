"""② 路線、海拔、地圖。"""
import time

import pytest

from conftest import DEITY_KEYWORDS, haversine_m, recommend

DEITIES = ["媽祖", "月老", "土地公"]


def has_keyword(text, deity):
    return any(k in (text or "") for k in DEITY_KEYWORDS[deity])


def check_result(res, deity, start):
    t = res["temple"]
    label = f"推薦「{t.get('name')}」"
    assert t.get("name") and t.get("lat") and t.get("lon"), f"{label}：廟的基本資料不完整"
    assert "內政部" in (t.get("source") or ""), f"{label}：沒有標註內政部資料來源"
    match = res.get("match")
    assert match in ("primary", "secondary", "nearest_primary"), f"{label}：match 欄位不對：{match}"
    if deity:
        if match == "secondary":
            sec = [d for d in t.get("secondary_deities", []) if has_keyword(d.get("name"), deity)]
            assert sec, f"{label}：標為配祀，但配祀清單沒有{deity}"
            assert all(d.get("source") for d in sec), f"{label}：配祀沒有附查證來源"
        else:
            assert has_keyword(t.get("deity"), deity), f"{label}：主祀「{t.get('deity')}」不是{deity}"

    if res.get("cross_county"):
        assert res.get("route") is None, f"{label}：跨縣市不該算步行路線"
        assert res.get("straight_km", 0) > 0, f"{label}：沒有直線距離"
        assert any(w in (res.get("advice") or "") for w in ["搭車", "公車", "載"]), \
            f"{label}：跨縣市沒有建議搭車或請家人載"
        return

    route = res.get("route")
    assert route, f"{label}：不是跨縣市，卻沒有步行路線"
    g = route["geometry"]
    assert len(g) >= 2, f"{label}：路線座標太少"
    assert haversine_m(*g[0], start["lat"], start["lon"]) < 300, f"{label}：路線起點離出發點超過 300 公尺"
    assert haversine_m(*g[-1], t["lat"], t["lon"]) < 300, f"{label}：路線終點離廟超過 300 公尺"
    assert route["walk_min"] > 0 and route["length_m"] > 0
    for k in ["climb_m", "descent_m", "steep_descent_m"]:
        assert route[k] >= 0, f"{label}：{k} 不該是負的"
    prof = route["elevation_profile"]
    assert len(prof) >= 2, f"{label}：海拔剖面太少點"
    dists = [p[0] for p in prof]
    assert dists == sorted(dists), f"{label}：海拔剖面的距離沒有遞增"
    assert all(-10 < p[1] < 600 for p in prof), f"{label}：海拔數字不合理（嘉義平原應在 -10–600 公尺）"
    assert isinstance(route["rest_points"], list)
    for rp in route["rest_points"]:
        assert rp.get("kind") and rp.get("lat") and rp.get("lon"), f"{label}：休息點資料不完整"
    assert isinstance(route["warnings"], list)
    assert len(route["steps"]) >= 1 and all(s.get("instruction") for s in route["steps"]), f"{label}：沒有逐步指示"
    assert route.get("route_id"), f"{label}：沒有 route_id（導航要用）"


@pytest.mark.parametrize("deity", DEITIES)
@pytest.mark.parametrize("preset_idx", [0, 1, 2])
def test_recommend_by_deity(app, presets, preset_idx, deity):
    p = presets[preset_idx]
    data = recommend(app, p, deity=deity)
    results = data["results"]
    assert 1 <= len(results) <= 3, f"從{p['name']}找{deity}：結果數 {len(results)}，應為 1–3"
    for res in results:
        check_result(res, deity, p)
    assert data.get("speech"), "沒有語音回覆文字"
    assert any("OSM" in n for n in data.get("notes", [])), "沒有「OSM 資料可能不完整」的提醒"


def test_generic_request(app, presets):
    data = recommend(app, presets[0])
    assert 1 <= len(data["results"]) <= 3
    for res in data["results"]:
        check_result(res, None, presets[0])


def test_temple_by_name(app, presets):
    p = next(x for x in presets if "新港" in x["name"])
    data = recommend(app, p, temple_name="新港奉天宮")
    assert "奉天宮" in data["results"][0]["temple"]["name"], "指定廟名卻沒有排第一"


def test_cane_is_slower(app, presets):
    p = next(x for x in presets if "新港" in x["name"])
    normal = recommend(app, p, temple_name="新港奉天宮")["results"][0]["route"]["walk_min"]
    cane = recommend(app, p, temple_name="新港奉天宮", speed_factor=0.55)["results"][0]["route"]["walk_min"]
    ratio = cane / normal
    assert 1.35 <= ratio <= 1.56, f"拄拐杖 {cane:.1f} 分 / 一般 {normal:.1f} 分 = {ratio:.2f}，應約 1.45"


@pytest.mark.parametrize("preset_idx", [0, 1, 2])
def test_wenchang_falls_back_to_beigang(app, presets, preset_idx):
    p = presets[preset_idx]
    res = recommend(app, p, deity="文昌")["results"][0]
    assert "聖安宮" in res["temple"]["name"], f"文昌應推薦北港聖安宮，實際 {res['temple']['name']}"
    assert res["match"] == "nearest_primary"
    assert res["cross_county"] is True
    assert 5 <= res["straight_km"] <= 30, f"直線距離 {res['straight_km']} 公里不合理"
    check_result(res, "文昌", p)


def test_cache_survives_restart(app, presets, app_factory):
    recommend(app, presets[0], deity="媽祖")  # 確保快取已建立
    cache = app.get("/api/health").json()["cache"]
    assert cache["road_network"] and cache["dtm"], f"路網或地形沒有快取：{cache}"
    second = app_factory("cache-restart")
    c2 = second.get("/api/health").json()["cache"]
    assert c2.get("road_network") and c2.get("dtm"), f"重新啟動後快取不見了：{c2}"
    t0 = time.time()
    recommend(second, presets[0], deity="媽祖")
    assert time.time() - t0 < 60, "重新啟動後第一次推薦超過 60 秒，快取可能沒用到"
