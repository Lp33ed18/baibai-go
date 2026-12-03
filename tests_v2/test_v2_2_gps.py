"""2 GPS 離路線很遠時不會自己換路線。"""

import pytest

from conftest import (launch, need_playwright, new_page, off_point, position, pw, recommend, route_id,
                      type_to_results)


@pytest.fixture(scope="module")
def walk(app, presets):
    p = presets[0]
    data = recommend(app, (p["lat"], p["lon"]), deity="媽祖")
    res = next((r for r in data["results"] if r.get("route")), None)
    assert res, "找不到有步行路線的推薦"
    return p, res


def far_point(line, km=5.0):
    lat, lon = line[0]
    return lat - km * 1000 / 110574, lon  # 往南（仍在服務範圍的路網內）


def test_gps_far_needs_confirmation(app, walk):
    route = walk[1]["route"]
    lat, lon = far_point(route["geometry"])
    res = position(app, route["route_id"], lat, lon, source="gps")
    assert res.get("far") is True, f"GPS 離路線 5 公里，應回傳 far: true，實際 {res.get('far')}"
    assert res.get("off_route") is True, "GPS 離路線 5 公里，off_route 應為 true"
    assert res.get("new_route") is None, "還沒確認就自己重新規劃了"
    res2 = position(app, route["route_id"], lat, lon, source="gps", allow_far=True)
    assert res2.get("new_route"), "確認（allow_far）之後應該重新規劃"
    assert res2.get("far") is not True


def test_sim_off_route_still_reroutes(app, walk):
    route = walk[1]["route"]
    lat, lon = off_point(route["geometry"])
    res = position(app, route["route_id"], lat, lon, source="sim")
    assert res["off_route"] is True and res.get("new_route"), "模擬走路偏離 140 公尺以上應直接重新規劃"
    assert res.get("far") is not True


@pytest.mark.ui
def test_gps_far_confirm_in_browser(app, presets):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        # 手機位置：民雄火車站往南 5 公里（離任何路線都很遠）
        far = {"latitude": presets[0]["lat"] - 0.045, "longitude": presets[0]["lon"]}
        page = new_page(browser, geolocation=far, permissions=["geolocation"])
        type_to_results(page, app.base)
        page.get_by_test_id("result-card").first.click()
        before = route_id(page)
        assert before, "window.__baibai.routeId 沒有值"
        page.get_by_test_id("gps-nav").click()
        page.get_by_test_id("far-confirm").wait_for(state="visible", timeout=20000)
        page.get_by_test_id("far-no").click()
        page.wait_for_timeout(1500)
        assert route_id(page) == before, "按了「否」路線卻變了"
        page.get_by_test_id("gps-nav").click()
        page.get_by_test_id("far-confirm").wait_for(state="visible", timeout=20000)
        page.get_by_test_id("far-yes").click()
        page.wait_for_function(f"() => window.__baibai.routeId && window.__baibai.routeId !== {before!r}", timeout=20000)
        browser.close()
