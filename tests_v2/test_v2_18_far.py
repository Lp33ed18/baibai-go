"""18 服務範圍外的廟：不能點進去什麼都沒有（使用者 2026-12-04 回報：找「文昌」推薦北港聖安宮，路線頁空白）。

使用者選的做法：路線頁顯示地址、直線距離、「建議請家人載」，加一顆「用 Google 地圖查怎麼去」
（開 Google 地圖的大眾運輸路線，會轉乘；網址只帶廟的座標，不帶使用者的位置）。長輩模式確認時也說請家人載，
按「對」帶到這一頁（家人可以幫忙按 Google 地圖）。"""
from urllib.parse import parse_qs, urlparse

import pytest

from conftest import base_intent, launch, need_playwright, new_page, post_json, pw

CCU = {"lat": 23.56339, "lon": 120.47472}   # 國立中正大學


def far_result(server):
    data = post_json(server, "/api/recommend", {"start": CCU, "intent": base_intent(deity="文昌")}).json()
    r = data["results"][0]
    assert r["route"] is None and r["cross_county"], "民雄、新港沒有文昌廟，應該推薦服務範圍外最近的"
    return r


def test_far_advice(app):
    """18-1 範圍外的廟：建議請家人載、提到可以用 Google 地圖查。"""
    r = far_result(app)
    assert "家人載" in r["advice"] and "Google 地圖" in r["advice"], r["advice"]


def check_far_page(page, r):
    box = page.get_by_test_id("far-box")
    box.wait_for(state="visible", timeout=10000)
    text = box.inner_text()
    assert r["temple"]["address"] in text, f"要寫地址：{text}"
    assert "家人載" in text and "公里" in text, f"要寫距離和請家人載：{text}"
    link = page.get_by_test_id("gmaps-link")
    assert link.is_visible(), "要有「用 Google 地圖查怎麼去」"
    href = link.get_attribute("href")
    u = urlparse(href)
    q = parse_qs(u.query)
    assert u.scheme == "https" and u.netloc == "www.google.com" and u.path == "/maps/dir/", href
    assert q.get("api") == ["1"] and q.get("travelmode") == ["transit"], href
    lat, lon = map(float, q["destination"][0].split(","))
    assert abs(lat - r["temple"]["lat"]) < 1e-4 and abs(lon - r["temple"]["lon"]) < 1e-4, f"目的地要是廟的座標：{href}"
    assert "origin" not in q, "網址不能帶使用者的位置"
    assert link.get_attribute("target") == "_blank" and "noopener" in (link.get_attribute("rel") or "")
    assert not page.get_by_test_id("choose-walk").is_visible(), "範圍外沒有走路路線，不能出現走路按鈕"


@pytest.mark.ui
def test_young_far_page(app):
    """18-2 年輕人模式：打「文昌」→ 點第一張卡片 → 路線頁有地址、距離、請家人載、Google 地圖按鈕。"""
    need_playwright()
    r = far_result(app)
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=young")
        page.get_by_test_id("start-preset").select_option(label="國立中正大學")
        page.get_by_test_id("type-input").fill("文昌")
        page.get_by_test_id("type-submit").click()
        page.get_by_test_id("confirm-yes").click()
        card = page.get_by_test_id("result-card").first
        card.wait_for(state="visible", timeout=30000)
        card.locator("h2").click()
        page.wait_for_function("() => location.hash === '#route'", timeout=10000)
        check_far_page(page, r)
        page.get_by_test_id("back-list").click()   # 回清單再點一間有路線的：範圍外的框要收起來
        page.wait_for_function("() => location.hash === '#list'", timeout=10000)
        assert not page.get_by_test_id("far-box").is_visible()
        browser.close()


@pytest.mark.ui
def test_elder_far(app):
    """18-3 長輩模式：說「我想去拜文昌」→ 確認句說請家人載；按「對」→ 帶到有 Google 地圖按鈕的那一頁。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=elder")
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
        page.wait_for_function("() => !!window.__baibai.elderHear", timeout=5000)
        page.evaluate("t => window.__baibai.elderHear(t)", "我想去拜文昌")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        assert "家人載" in page.get_by_test_id("elder-say").text_content()
        r = page.evaluate("() => { const E = window.__baibai.elder; return E.results[E.idx]; }")
        assert r["route"] is None
        page.get_by_test_id("elder-yes").click()
        page.wait_for_function("() => location.hash === '#route'", timeout=10000)
        check_far_page(page, r)
        browser.close()
