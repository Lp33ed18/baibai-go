"""⑤ 大眾運輸（完整版：TDX 即時 + 離線時刻表）。"""
import re

import pytest

from conftest import read_env_file, recommend

OPTION_KEYS = {"route_name", "board_stop", "alight_stop", "next_departure", "walk_min", "wait_min", "ride_min", "total_min"}


def check_transit(data, label):
    assert data["source"] in ("tdx", "offline"), f"{label}：source 不對"
    assert data["walk_only_min"] > 0
    assert data["recommend"] in ("walk", "bus")
    for o in data["options"]:
        assert OPTION_KEYS <= set(o), f"{label}：公車方案缺欄位 {sorted(OPTION_KEYS - set(o))}"
        assert re.fullmatch(r"\d{1,2}:\d{2}", o["next_departure"]), f"{label}：下一班時間格式不對：{o['next_departure']}"
        assert abs(o["walk_min"] + o["wait_min"] + o["ride_min"] - o["total_min"]) <= 2, f"{label}：時間加總不對"
    if data["options"] and data["recommend"] == "bus":
        best = min(o["total_min"] for o in data["options"])
        assert best <= data["walk_only_min"], f"{label}：推薦搭車，但搭車 {best} 分比走路 {data['walk_only_min']} 分還久"


def find_bus(server, presets, want_source):
    """預設起點 × 推薦的廟，回傳查得到公車方案的組數。"""
    found = 0
    for p in presets:
        for res in recommend(server, p, deity="媽祖", want_bus=True)["results"]:
            r = server.post("/api/transit", json={"start": {"lat": p["lat"], "lon": p["lon"]},
                                                  "temple_id": res["temple"]["id"]})
            assert r.status_code == 200, r.text[:300]
            data = r.json()
            label = f"{p['name']} → {res['temple']['name']}"
            assert data["source"] == want_source, f"{label}：資料來源應為 {want_source}，實際 {data['source']}"
            check_transit(data, label)
            found += bool(data["options"])
    return found


def test_tdx_live(app, presets):
    keys = read_env_file()
    missing = {"TDX_CLIENT_ID", "TDX_CLIENT_SECRET"} - keys
    if missing:
        pytest.fail(f"要在專案根目錄的 .env 填 {', '.join(sorted(missing))}", pytrace=False)
    assert find_bus(app, presets, "tdx") >= 1, "用 TDX 查不到任何一組公車方案"


def test_offline_timetable(presets, app_factory):
    offline = app_factory("offline", {"BAIBAI_DISABLE_TDX": "1"})
    assert find_bus(offline, presets, "offline") >= 1, "離線時刻表查不到任何一組公車方案"


def test_want_bus_attaches_transit(app, presets):
    results = recommend(app, presets[0], deity="媽祖", want_bus=True)["results"]
    assert any(r.get("transit") for r in results), "說了「坐公車」，推薦結果卻沒有附公車方案"


def test_long_walk_attaches_transit(app, presets):
    checked = 0
    for p in presets:
        for r in recommend(app, p, deity="媽祖", speed_factor=0.55, max_walk_min=5)["results"]:
            if r.get("route") and r["route"]["walk_min"] > 5:
                checked += 1
                assert r.get("transit") is not None, f"{p['name']} → {r['temple']['name']} 走 {r['route']['walk_min']:.0f} 分，超過上限卻沒附公車方案"
    assert checked >= 1, "找不到任何步行超過 5 分鐘的推薦，這項沒有驗到"
