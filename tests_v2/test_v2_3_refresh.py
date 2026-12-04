"""3 有推薦結果後，換起點會即時重新推薦（瀏覽器）。"""
import json

import pytest

from conftest import free_map_point, haversine_m, launch, need_playwright, new_page, pw, type_to_results

pytestmark = pytest.mark.ui


def capture_recommend(page):
    """記錄頁面送出的每一次 /api/recommend 的內容。"""
    sent = []
    page.on("request", lambda req: sent.append(json.loads(req.post_data or "{}"))
            if req.url.endswith("/api/recommend") and req.method == "POST" else None)
    return sent


def cards_text(page):
    return page.get_by_test_id("result-card").all_inner_texts()


def test_change_preset_refreshes(app, presets):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        sent = capture_recommend(page)
        type_to_results(page, app.base, preset_index=0)
        assert len(sent) == 1
        before = cards_text(page)
        page.get_by_test_id("start-preset").select_option(index=2)
        for _ in range(60):
            if len(sent) >= 2:
                break
            page.wait_for_timeout(250)
        assert len(sent) >= 2, "換了起點，卻沒有重新推薦"
        st = sent[-1]["start"]
        assert haversine_m(st["lat"], st["lon"], presets[2]["lat"], presets[2]["lon"]) < 5, "重新推薦用的不是新起點"
        page.wait_for_function("old => [...document.querySelectorAll('[data-testid=result-card]')].map(e => e.innerText).join('|') !== old",
                               arg="|".join(before), timeout=30000)
        browser.close()


def test_map_click_sets_start_and_refreshes(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        sent = capture_recommend(page)
        type_to_results(page, app.base, preset_index=0)
        # 第 11 區改操作：要先按「📍 改出發地點」才會用點地圖改起點
        pick = page.get_by_test_id("start-pick")
        pick.click()
        assert pick.get_attribute("aria-pressed") == "true", "按了「改出發地點」按鈕沒有變成開著"
        assert page.get_by_test_id("start-pick-hint").is_visible(), "按了「改出發地點」要有提示文字"
        x, y = free_map_point(page, 0.15, 0.8)
        want = page.evaluate("([x, y]) => window.__baibai.pointToLatLng(x, y)", [x, y])
        page.mouse.click(x, y)
        for _ in range(60):
            if len(sent) >= 2:
                break
            page.wait_for_timeout(250)
        assert page.get_by_test_id("start-preset").input_value() == "map", "點地圖後，起點選單應切到「在地圖上點一下」"
        assert len(sent) >= 2, "在地圖上點了新起點，卻沒有重新推薦"
        st = sent[-1]["start"]
        assert haversine_m(st["lat"], st["lon"], want["lat"], want["lon"]) < 30, "重新推薦的起點不是點的位置"
        assert pick.get_attribute("aria-pressed") == "false", "改完起點後「改出發地點」要自動關掉"
        browser.close()
