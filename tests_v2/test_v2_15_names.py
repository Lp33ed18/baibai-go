"""15 只講廟名的一部分也找得到（使用者 2026-12-04 回報：說「五穀」找不到五穀王廟）。

規則：整個廟名比對不到時，廟名去掉地名和「廟、宮、寺…」之後的前面幾個字（至少 2 個字）出現在句子裡，
而且只有一個廟名（同名的算一個）符合，就當作說了那間廟；和神明名稱、時間用語重疊的不算（「福德」是土地公、不是某一間廟）。"""
import pytest

from conftest import launch, need_playwright, new_page, post_json, pw


def said(server, text):
    return post_json(server, "/api/intent", {"text": text}).json()


def test_partial_name(app):
    """15-1 「五穀」「五穀王」「我想去五穀王那間」→ 五穀王廟。"""
    for text in ["五穀", "五穀王", "我想去五穀王那間", "帶我去五穀"]:
        r = said(app, text)
        assert r["intent"]["temple_name"] == "五穀王廟", f"「{text}」應該找到五穀王廟，實際 {r['intent']['temple_name']}"
        assert r["need_what"] is False and r["status"] == "ok", f"「{text}」有說要去哪：{r}"


def test_partial_name_not_overreach(app):
    """15-2 不能亂配：神明名稱、時間、一般的句子不能被當成廟名。"""
    for text in ["我要去拜拜", "明天早上八點", "我想去拜土地公", "附近有拜媽祖的廟嗎", "我腳不好，不要走太遠",
                 "福德", "王爺", "觀音", "沒有", "都可以"]:
        r = said(app, text)
        assert r["intent"]["temple_name"] is None, f"「{text}」不應該配到廟名，實際 {r['intent']['temple_name']}"


def test_full_name_still_wins(app):
    """15-3 整個廟名照舊：「新港奉天宮」「我想去新港奉天宮」。"""
    for text in ["新港奉天宮", "我想去新港奉天宮"]:
        assert said(app, text)["intent"]["temple_name"] == "新港奉天宮", text


def test_ambiguous_prefix(app):
    """15-4 前兩個字有好幾間不同名字的廟（「代天」可能是代天宮或代天府）：不猜；同名的（兩間廣興宮）照舊算一間。"""
    r = said(app, "代天")
    assert r["intent"]["temple_name"] is None, f"「代天」有好幾間不同的廟，不能猜：{r['intent']['temple_name']}"
    assert said(app, "廣興")["intent"]["temple_name"] == "廣興宮", "兩間都叫廣興宮：算一間（之後取離起點近的）"


@pytest.mark.ui
def test_elder_partial_name(app):
    """15-5 長輩模式說「五穀」：直接推薦五穀王廟，不再問想去哪。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=elder")
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
        page.wait_for_function("() => !!window.__baibai.elderHear", timeout=5000)
        page.evaluate("t => window.__baibai.elderHear(t)", "五穀")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = page.get_by_test_id("elder-say").text_content()
        assert "五穀王廟" in t and "有想去" not in t, f"要直接推薦五穀王廟：{t}"
        browser.close()


@pytest.mark.ui
def test_young_partial_name(app):
    """15-6 年輕人模式打「五穀」：確認畫面是五穀王廟，不問有沒有想去的。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=young")
        page.get_by_test_id("start-preset").select_option(index=0)
        page.get_by_test_id("type-input").fill("五穀")
        page.get_by_test_id("type-submit").click()
        page.get_by_test_id("confirm-text").wait_for(state="visible", timeout=30000)
        assert "有想去" not in page.get_by_test_id("confirm-text").inner_text()
        assert "五穀王廟" in page.get_by_test_id("confirm-intent").inner_text()
        page.get_by_test_id("confirm-yes").click()
        page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)
        assert "五穀王廟" in page.get_by_test_id("result-card").first.inner_text()
        browser.close()
