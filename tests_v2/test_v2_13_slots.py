"""13 長輩模式：地點、時間哪個先講都可以（分開記、缺什麼問什麼）；確認時只留大按鈕。
使用者 2026-12-04 確認的行為見 docs/acceptance_v2.md 第 13 節。"""
from datetime import timedelta

import pytest

from conftest import launch, local_now, need_playwright, new_page, pw

WEEK = "一二三四五六日"


def elder_page(browser, base):
    page = new_page(browser)
    page.goto(base + "/?test=1&mode=elder")
    page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
    page.wait_for_function("() => !!window.__baibai.elderHear", timeout=5000)
    return page


def hear(page, text):
    page.evaluate("t => window.__baibai.elderHear(t)", text)


def say_text(page):
    return page.get_by_test_id("elder-say").text_content() or ""


def wait_say(page, part, timeout=30000):
    page.wait_for_function("p => (document.querySelector('[data-testid=elder-say]').textContent || '').includes(p)",
                           arg=part, timeout=timeout)


def asks_count(page):
    return page.evaluate("() => window.__baibai.elder.asks")


def week_tomorrow():
    return "星期" + WEEK[(local_now() + timedelta(days=1)).weekday()]


def visible(page, testid):
    return page.get_by_test_id(testid).is_visible()


# ---------- 地點、時間哪個先講都可以 ----------

@pytest.mark.ui
def test_time_first_then_place(app):
    """13-1 先講時間：說「好，…出發」並問要去哪；再講媽祖 → 確認句兩個都有。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "明天早上八點")
        wait_say(page, "有想去")
        t = say_text(page)
        assert t.startswith("好，") and "早上8點" in t and "出發" in t, f"只講時間：要先說「好，明天…早上8點出發」：{t}"
        page.wait_for_timeout(1000)
        assert not visible(page, "elder-yes"), "還沒講要去哪就推薦了"
        hear(page, "媽祖")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = say_text(page)
        assert "媽祖" in t and week_tomorrow() in t and "早上8點" in t, f"確認句要有媽祖和明天早上8點：{t}"
        browser.close()


@pytest.mark.ui
def test_vague_then_time_then_place(app):
    """13-2 「我要去拜拜」→ 問一次；回答只講時間 → 記住時間、再問要去哪；講土地公 → 確認。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "我要去拜拜")
        wait_say(page, "我要去拜拜")
        hear(page, "明天早上八點")
        wait_say(page, "早上8點")
        t = say_text(page)
        assert "有想去" in t, f"只回答時間：要再問一次想去哪：{t}"
        assert not visible(page, "elder-yes"), "只回答時間就推薦了"
        hear(page, "土地公")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = say_text(page)
        assert "土地公" in t and week_tomorrow() in t and "早上8點" in t, f"確認句要有土地公和明天早上8點：{t}"
        browser.close()


@pytest.mark.ui
def test_time_only_twice_then_nearby(app):
    """13-3 問地點最多兩次：一直只講時間 → 第三句就推薦附近的廟（用最後講的時間）。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "明天早上八點")
        wait_say(page, "早上8點")
        hear(page, "明天早上九點")
        wait_say(page, "早上9點")
        assert "有想去" in say_text(page), f"第二次只講時間：還要再問一次：{say_text(page)}"
        assert asks_count(page) == 2, f"應該問了 2 次，實際 {asks_count(page)}"
        hear(page, "明天下午三點")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = say_text(page)
        assert "附近" in t and "下午3點" in t and "有想去" not in t, f"問兩次都沒講地點：要推薦附近的廟、用下午3點：{t}"
        browser.close()


@pytest.mark.ui
def test_place_only_departs_now(app):
    """13-4 只講地點：不問時間，直接當作現在出發。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "我想去拜媽祖")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = say_text(page)
        assert "媽祖" in t and "現在" in t and "有想去" not in t, f"只講地點：要直接推薦、現在出發：{t}"
        browser.close()


# ---------- 確認時只留大按鈕 ----------

@pytest.mark.ui
def test_confirm_buttons_only(app):
    """13-5 確認時：紅色大按鈕藏起來，只有「對」「不對」「換一間」；換一間換別間廟。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "我想去拜土地公")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        page.wait_for_timeout(300)
        assert not visible(page, "elder-talk"), "確認時紅色大按鈕要藏起來"
        for tid, word in [("elder-yes", "對"), ("elder-no", "不對"), ("elder-switch", "換一間")]:
            assert visible(page, tid), f"確認時要看得到 {tid}"
            assert word in page.get_by_test_id(tid).inner_text(), f"{tid} 上面要寫「{word}」"
        assert "大按鈕說" not in say_text(page), f"確認句不要再叫長輩按大按鈕說話：{say_text(page)}"
        first = page.evaluate("() => window.__baibai.elder.results[window.__baibai.elder.idx].temple.name")
        assert page.evaluate("() => window.__baibai.elder.results.length") >= 2, "土地公廟應該不只一間"
        page.get_by_test_id("elder-switch").click()
        page.wait_for_function("n => !document.querySelector('[data-testid=elder-say]').textContent.includes('推薦您去' + n + '，')",
                               arg=first, timeout=10000)
        second = page.evaluate("() => window.__baibai.elder.results[window.__baibai.elder.idx].temple.name")
        assert second != first and second in say_text(page), f"換一間要換成別間：{first} → {second}"
        assert visible(page, "elder-yes") and not visible(page, "elder-talk")
        browser.close()


@pytest.mark.ui
def test_confirm_no_shows_talk(app):
    """13-6 按「不對」：按鈕收起來、大按鈕回來，請長輩再說一次；剛剛的時間保留。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "我想去拜媽祖，明天早上八點出發")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        page.get_by_test_id("elder-no").click()
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=5000)
        assert not visible(page, "elder-yes") and not visible(page, "elder-no") and not visible(page, "elder-switch")
        t = say_text(page)
        assert "再按一次大按鈕" in t and "什麼時候出發" in t, f"要請長輩再按一次大按鈕說：{t}"
        hear(page, "土地公")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = say_text(page)
        assert "土地公" in t and week_tomorrow() in t and "早上8點" in t, f"重說只改神明，時間要保留：{t}"
        browser.close()


@pytest.mark.ui
def test_suggest_buttons(app):
    """13-7 推薦出發時間時：按鈕是「好，就這個時間」「我要說別的時間」；後者讓大按鈕回來。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "明天去拜媽祖")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        assert page.evaluate("() => window.__baibai.elder.step") == "suggest"
        assert "好，就這個時間" in page.get_by_test_id("elder-yes").inner_text()
        assert "我要說別的時間" in page.get_by_test_id("elder-no").inner_text()
        assert not visible(page, "elder-switch"), "推薦時間時不用「換一間」"
        assert not visible(page, "elder-talk"), "推薦時間時紅色大按鈕要藏起來"
        page.get_by_test_id("elder-no").click()
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=5000)
        assert not visible(page, "elder-yes")
        hear(page, "早上九點")
        page.wait_for_function("() => window.__baibai.elder.step === 'confirm'", timeout=30000)
        t = say_text(page)
        assert "媽祖" in t and week_tomorrow() in t and "早上9點" in t, f"說了別的時間要照那個時間：{t}"
        assert "對" in page.get_by_test_id("elder-yes").inner_text() and "就這個時間" not in page.get_by_test_id("elder-yes").inner_text()
        browser.close()
