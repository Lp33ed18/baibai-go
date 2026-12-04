"""19 長輩模式確認時可以回上一間（使用者 2026-12-04 提議）。

- 第二間開始有「⬅️ 上一間」（`elder-prev`），和「🔄 換一間」同一排；第一間沒有。
- 最後一間：不再跳回一開始，「換一間」藏起來，句子說這是最後一間、可以按上一間；剛剛找到的廟都留著。
- 回到上一間：重新唸那一間的確認句。"""
import pytest

from conftest import launch, need_playwright, new_page, pw


def elder_page(browser, base):
    page = new_page(browser)
    page.goto(base + "/?test=1&mode=elder")
    page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
    page.wait_for_function("() => !!window.__baibai.elderHear", timeout=5000)
    return page


def say_text(page):
    return page.get_by_test_id("elder-say").text_content() or ""


def state(page):
    return page.evaluate("() => { const E = window.__baibai.elder; return {idx: E.idx, step: E.step, "
                         "names: E.results.map(r => r.temple.name)}; }")


def vis(page, tid):
    return page.get_by_test_id(tid).is_visible()


def wait_idx(page, k):
    page.wait_for_function("k => window.__baibai.elder.idx === k", arg=k, timeout=10000)
    page.wait_for_timeout(200)


@pytest.mark.ui
def test_prev_button(app):
    """19-1 第一間沒有上一間；換一間之後有；按上一間回到第一間、重新唸第一間。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        page.evaluate("t => window.__baibai.elderHear(t)", "我想去拜土地公")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        s = state(page)
        assert len(s["names"]) >= 2, "土地公廟應該不只一間"
        assert not vis(page, "elder-prev"), "第一間不能有「上一間」"
        page.get_by_test_id("elder-switch").click()
        wait_idx(page, 1)
        assert vis(page, "elder-prev") and "上一間" in page.get_by_test_id("elder-prev").inner_text()
        assert s["names"][1] in say_text(page)
        page.get_by_test_id("elder-prev").click()
        wait_idx(page, 0)
        assert f"推薦您去{s['names'][0]}" in say_text(page), f"要重新唸第一間：{say_text(page)}"
        assert not vis(page, "elder-prev") and vis(page, "elder-switch")
        assert state(page)["step"] == "confirm"
        browser.close()


@pytest.mark.ui
def test_last_temple_keeps_results(app):
    """19-2 換到最後一間：換一間藏起來、上一間還在、大按鈕不出現，說這是最後一間；再說「換一間」也不會重來。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        page.evaluate("t => window.__baibai.elderHear(t)", "我想去拜土地公")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        names = state(page)["names"]
        for k in range(1, len(names)):
            page.get_by_test_id("elder-switch").click()
            wait_idx(page, k)
        assert not vis(page, "elder-switch"), "最後一間不能再有「換一間」"
        assert vis(page, "elder-prev") and vis(page, "elder-yes") and vis(page, "elder-no")
        assert not vis(page, "elder-talk"), "最後一間還在確認，大按鈕不能出現"
        assert "最後一間" in say_text(page) and names[-1] in say_text(page), say_text(page)
        page.evaluate("t => window.__baibai.elderHear(t)", "換一間")   # 用說的（或打字）也一樣
        page.wait_for_timeout(800)
        s = state(page)
        assert s["step"] == "confirm" and s["idx"] == len(names) - 1 and s["names"] == names, f"不能跳回一開始：{s}"
        assert "最後一間" in say_text(page)
        page.get_by_test_id("elder-prev").click()
        wait_idx(page, len(names) - 2)
        assert vis(page, "elder-switch")
        browser.close()
