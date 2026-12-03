"""4 模擬走路時在地圖上點一下，藍點跳過去（瀏覽器）。"""
import pytest

from conftest import free_map_point, haversine_m, launch, map_box, need_playwright, new_page, pw, route_id, type_to_results

pytestmark = pytest.mark.ui


def start_sim(page, base):
    type_to_results(page, base)
    page.get_by_test_id("result-card").first.click()
    page.get_by_test_id("sim-speed").select_option("1")
    page.get_by_test_id("sim-walk").click()
    page.get_by_test_id("sim-dot").wait_for(state="visible", timeout=10000)


def dot_center(page):
    b = page.get_by_test_id("sim-dot").bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def to_ll(page, x, y):
    return page.evaluate("([x, y]) => window.__baibai.pointToLatLng(x, y)", [x, y])


def dot_ll(page):
    return to_ll(page, *dot_center(page))


def gap_m(a, b):
    return haversine_m(a["lat"], a["lon"], b["lat"], b["lon"])


def test_click_far_moves_dot_and_reroutes(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        start_sim(page, app.base)
        before = route_id(page)
        m = map_box(page)
        x, y = dot_center(page)
        # 點離藍點最遠的角落附近、地圖本身的空白處
        fx = 0.12 if x > m["x"] + m["width"] / 2 else 0.88
        fy = 0.85 if y < m["y"] + m["height"] / 2 else 0.18
        tx, ty = free_map_point(page, fx, fy)
        want = to_ll(page, tx, ty)
        page.mouse.click(tx, ty)
        page.get_by_test_id("offroute-alert").wait_for(state="visible", timeout=20000)
        page.wait_for_function(f"() => window.__baibai.routeId !== {before!r}", timeout=20000)
        page.wait_for_timeout(500)
        d = gap_m(dot_ll(page), want)
        assert d <= 30, f"藍點沒有移到點的位置（差 {d:.0f} 公尺）"
        browser.close()


def test_click_on_route_moves_dot_only(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        start_sim(page, app.base)
        page.get_by_test_id("sim-speed").select_option("1")
        before = route_id(page)
        map_box(page)
        # 取路線前方約三分之一處的點（在畫面內，而且點下去是路線或地圖本身，不是廟標記）
        target = page.evaluate("""() => {
            const g = window.__baibai.route();
            const k = Math.floor(g.length / 3);
            for (let i = k; i < g.length; i++) {
                const pt = window.__baibai.latLngToPoint(g[i][0], g[i][1]);
                const m = document.querySelector('[data-testid=map]').getBoundingClientRect();
                if (!(pt.x > m.left + 60 && pt.x < m.right - 60 && pt.y > m.top + 60 && pt.y < m.bottom - 40)) continue;
                if (pt.y < 0 || pt.y > window.innerHeight) continue;
                const el = document.elementFromPoint(pt.x, pt.y);
                if (!el || el.closest('.leaflet-marker-icon, .leaflet-control, .leaflet-tooltip')) continue;
                return pt;
            }
            return null;
        }""")
        assert target, "路線上找不到在地圖畫面內的點"
        want = to_ll(page, target["x"], target["y"])
        page.mouse.click(target["x"], target["y"])
        page.wait_for_timeout(1500)
        # 1 倍速 1.5 秒只會再往前走 1～2 公尺
        d = gap_m(dot_ll(page), want)
        assert d <= 15, f"藍點沒有跳到點的位置（差 {d:.0f} 公尺）"
        assert route_id(page) == before, "點在路線上卻重新規劃了"
        assert not page.get_by_test_id("offroute-alert").is_visible(), "點在路線上卻出現偏離提示"
        browser.close()
