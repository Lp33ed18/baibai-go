"""20 走路太遠又沒有公車的廟：要說請家人載、給 Google 地圖（使用者 2026-12-04 回報：中正大學找五穀（使用者的畫面）時，
開山廟走路 52 分、三元帥廟 68 分，卡片和路線頁什麼建議都沒有）。

使用者選的做法：照第 18 區（服務範圍外）的模式——
- 卡片：寫「走路要 N 分鐘，太遠了，建議請家人載，或用 Google 地圖看怎麼去」，加「用 Google 地圖查怎麼去」（只帶廟的座標）。
  不寫「沒有公車」：我們只查附近站牌，Google 地圖常常查得到要轉車的路線（使用者 2026-12-04 第二次回報，廣安宮）。
- 路線頁：同樣的框放在路線上面；走路路線還在（想走還是可以走）。
- 長輩模式：確認句說請家人載；按「對」帶到有 Google 地圖按鈕的路線頁，不直接開始帶路走 52 分鐘。
用離線時刻表（`offline`）：開山廟附近本來就沒有站牌，跟時間無關。"""
from urllib.parse import parse_qs, urlparse

import pytest

from conftest import launch, need_playwright, new_page, pw

NAME = "開山廟"


def check_link(link, t):
    href = link.get_attribute("href")
    u = urlparse(href)
    q = parse_qs(u.query)
    assert u.netloc == "www.google.com" and u.path == "/maps/dir/" and q.get("travelmode") == ["transit"], href
    lat, lon = map(float, q["destination"][0].split(","))
    assert abs(lat - t["lat"]) < 1e-4 and abs(lon - t["lon"]) < 1e-4, href
    assert "origin" not in q, "網址不能帶使用者的位置"
    assert link.get_attribute("target") == "_blank" and "noopener" in (link.get_attribute("rel") or "")


def young_results(page, base):
    page.goto(base + "/?test=1&mode=young")
    page.get_by_test_id("start-preset").select_option(label="國立中正大學")
    page.get_by_test_id("type-input").fill("我想去開山廟")
    page.get_by_test_id("type-submit").click()
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)
    res = page.evaluate("() => window.__baibai.results()")
    i = next(k for k, r in enumerate(res) if r["temple"]["name"] == NAME)
    r = res[i]
    assert r["route"] and r["route"]["walk_min"] > 20, "開山廟要有走路路線、超過 20 分鐘"
    assert not r["transit"]["options"] and r["transit"]["advice"] == "family", r["transit"]
    return i, r


@pytest.mark.ui
def test_card_family(offline):
    """20-1 卡片：寫太遠、請家人載、可以用 Google 地圖看，不說「沒有公車」；有 Google 地圖按鈕；按按鈕不會點進卡片。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        i, r = young_results(page, offline.base)
        card = page.get_by_test_id("result-card").nth(i)
        box = card.get_by_test_id("family-box")
        assert box.is_visible(), "卡片要有請家人載的框"
        text = box.inner_text()
        assert "家人載" in text and "Google 地圖看怎麼去" in text, text
        assert "沒有公車" not in text, f"Google 地圖可能查得到公車，不能說沒有公車：{text}"
        link = box.get_by_test_id("card-gmaps")
        check_link(link, r["temple"])
        page.context.on("page", lambda pg: pg.close())   # Google 地圖新分頁直接關掉
        link.click()
        page.wait_for_timeout(500)
        assert page.evaluate("() => location.hash") != "#route", "按 Google 地圖不能順便點進卡片"
        # 有公車的卡片不能出現這個框
        res = page.evaluate("() => window.__baibai.results()")
        for k, x in enumerate(res):
            if x["transit"] and x["transit"]["advice"] != "family":
                assert not page.get_by_test_id("result-card").nth(k).get_by_test_id("family-box").count()
        browser.close()


@pytest.mark.ui
def test_route_page_family(offline):
    """20-2 路線頁：上面有請家人載和 Google 地圖按鈕，走路路線還在；回清單點有公車的廟，框要收起來。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        i, r = young_results(page, offline.base)
        page.get_by_test_id("result-card").nth(i).locator("h2").click()
        page.wait_for_function("() => location.hash === '#route'", timeout=10000)
        box = page.get_by_test_id("far-box")
        box.wait_for(state="visible", timeout=10000)
        text = box.inner_text()
        assert "家人載" in text and r["temple"]["address"] in text, text
        check_link(page.get_by_test_id("gmaps-link"), r["temple"])
        assert page.get_by_test_id("choose-walk").is_visible() or page.get_by_test_id("sim-walk").is_visible(), \
            "走路路線要還在"
        assert page.evaluate("() => window.__baibai.routeId"), "要有走路路線"
        page.get_by_test_id("back-list").click()
        page.wait_for_function("() => location.hash === '#list'", timeout=10000)
        res = page.evaluate("() => window.__baibai.results()")
        k = next((k for k, x in enumerate(res) if x["route"] and x["transit"] and x["transit"]["options"]), None)
        if k is not None:
            page.get_by_test_id("result-card").nth(k).locator("h2").click()
            page.wait_for_function("() => location.hash === '#route'", timeout=10000)
            assert not page.get_by_test_id("far-box").is_visible(), "有公車的廟不能出現請家人載的框"
        browser.close()


@pytest.mark.ui
def test_elder_family(offline):
    """20-3 長輩模式：確認開山廟時說請家人載；按「對」→ 路線頁有 Google 地圖按鈕，不直接開始帶路。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(offline.base + "/?test=1&mode=elder")
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
        page.wait_for_function("() => !!window.__baibai.elderHear", timeout=5000)
        page.evaluate("t => window.__baibai.elderHear(t)", "我想去開山廟")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        names = page.evaluate("() => window.__baibai.elder.results.map(r => r.temple.name)")
        k = names.index(NAME)
        for j in range(1, k + 1):
            page.get_by_test_id("elder-switch").click()
            page.wait_for_function("j => window.__baibai.elder.idx === j", arg=j, timeout=10000)
        page.wait_for_timeout(200)
        assert "家人載" in page.get_by_test_id("elder-say").text_content()
        r = page.evaluate("() => { const E = window.__baibai.elder; return E.results[E.idx]; }")
        page.get_by_test_id("elder-yes").click()
        page.wait_for_function("() => location.hash === '#route'", timeout=10000)
        page.get_by_test_id("far-box").wait_for(state="visible", timeout=10000)
        assert "家人載" in page.get_by_test_id("far-box").inner_text()
        check_link(page.get_by_test_id("gmaps-link"), r["temple"])
        page.wait_for_timeout(500)
        picked = page.evaluate("() => document.getElementById('choose-walk').classList.contains('picked')")
        assert not picked, "不能直接開始帶路走 52 分鐘，要讓家人看 Google 地圖"
        browser.close()
