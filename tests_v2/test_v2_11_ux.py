"""11 操作改善：推薦時間可以選幾點以後、寫出用哪個時間算、改出發地點按鈕、走路／搭公車再選一次、
換頁或按按鈕立刻切掉語音、分頁圖示。計畫見 docs/test_plan_v2_11.md。"""
from datetime import date as Date, timedelta

import pytest

from conftest import (finish_recording, GENERATED, depart_str, free_map_point, launch, local_now, need_playwright, new_page, post_json,
                      pw, to_min, type_to_results)

WEEK = "一二三四五六日"


def week_of(date_str):
    return "星期" + WEEK[Date.fromisoformat(date_str).weekday()]


def now_min():
    n = local_now()
    return n.hour * 60 + n.minute


def suggest_body(p, deity, date, frm=None):
    body = {"start": {"lat": p["lat"], "lon": p["lon"]}, "intent": {"deity": deity, "want_bus": True},
            "suggest_date": date}
    if frm:
        body["suggest_from"] = frm
    return body


def each_suggest(server, presets, date, frm=None):
    """所有預設起點 × 媽祖／土地公，回傳 [(廟名, suggest)]。"""
    out = []
    for p in presets:
        for deity in ["媽祖", "土地公"]:
            data = post_json(server, "/api/recommend", suggest_body(p, deity, date, frm)).json()
            for r in data["results"]:
                if r.get("route"):
                    out.append((r["temple"]["name"], r.get("suggest"), r))
    return out


def check_bus(name, s, frm_min):
    deps = [to_min(x["departure"]) for x in s["times"]]
    assert len(s["times"]) <= 3, f"{name}：推薦最多 3 班，實際 {len(s['times'])}"
    assert deps == sorted(deps) and len(set(deps)) == len(deps), f"{name}：推薦的班次要由早到晚、不重複"
    for x in s["times"]:
        assert to_min(x["leave"]) >= frm_min, f"{name}：出門 {x['leave']} 比選的時間早"
        assert to_min(x["leave"]) < to_min(x["departure"]), f"{name}：出門時間要比上車早"
    all_ = s.get("all")
    assert isinstance(all_, list) and all_, f"{name}：公車推薦要有 all（那天全部班次）"
    all_deps = [x["departure"] for x in all_]
    assert all(x["departure"] in all_deps for x in s["times"]), f"{name}：推薦的 3 班要在全部班次裡"
    assert all(to_min(x["leave"]) >= frm_min for x in all_), f"{name}：全部班次裡有比選的時間早的"


# ---------- 第 1 件：推薦時間可以選幾點以後（API） ----------

def test_suggest_from_time(offline, presets):
    """11-1 明天、從 13:00 開始推薦。"""
    date = depart_str(1, "00:00")[:10]
    checked = 0
    for name, s, _ in each_suggest(offline, presets, date, "13:00"):
        assert s and s["kind"] in ("bus", "walk") and s["times"], f"{name} 沒有推薦出發時間"
        assert s.get("from") == "13:00", f"{name}：suggest.from 應該是 13:00，實際 {s.get('from')}"
        if s["kind"] == "bus":
            check_bus(name, s, 13 * 60)
        else:
            x = s["times"][0]
            assert x["leave"] == "13:00", f"{name}：走路要照選的時間出發，實際 {x['leave']}"
            assert to_min(x["arrive"]) == 13 * 60 + x["walk_min"], f"{name}：走路到達時間不對 {x}"
        checked += 1
    assert checked >= 3, "檢查不到幾間廟"


def test_suggest_today_from_now(offline, presets):
    """11-2 今天、沒給時間：從現在開始，已經開走的不推薦。"""
    today = local_now().date().isoformat()
    checked = 0
    for name, s, _ in each_suggest(offline, presets, today):
        assert s and s.get("from"), f"{name}：沒有 suggest.from"
        assert abs(to_min(s["from"]) - now_min()) <= 2, f"{name}：今天應該從現在開始，實際從 {s['from']}"
        if s["kind"] == "bus":
            check_bus(name, s, now_min() - 1)
        checked += 1
    assert checked >= 3, "檢查不到幾間廟"


def test_suggest_late_no_bus(offline, presets):
    """11-3 明天 23:30 以後：不能出錯，沒車要說清楚。"""
    date = depart_str(1, "00:00")[:10]
    checked = 0
    for name, s, _ in each_suggest(offline, presets, date, "23:30"):
        assert s and s["times"], f"{name} 沒有推薦"
        if s["kind"] == "bus":
            check_bus(name, s, 23 * 60 + 30)
        else:
            assert "沒有公車" in (s.get("note") or ""), f"{name}：23:30 以後沒車，要說明「沒有公車」，實際 note={s.get('note')}"
        checked += 1
    assert checked >= 3


def test_suggest_from_bad_format(offline, presets):
    p = presets[0]
    body = suggest_body(p, "媽祖", depart_str(1, "00:00")[:10], "下午")
    assert post_json(offline, "/api/recommend", body, ok=False).status_code == 400, "suggest_from 格式錯要回 400"


def test_elder_today_from_now(offline, presets):
    """11-4 長輩只說「今天」：一樣從現在開始推薦。"""
    w = post_json(offline, "/api/intent", {"text": "我今天想去拜媽祖"}).json()["intent"]["when"]
    assert w and w["need_time"], "「今天」沒講幾點，need_time 應該是 true"
    checked = 0
    for name, s, _ in each_suggest(offline, presets, w["date"]):
        assert abs(to_min(s["from"]) - now_min()) <= 2, f"{name}：只說今天，應該從現在開始，實際 {s['from']}"
        checked += 1
    assert checked >= 1


# ---------- 第 2 件：寫出用哪個時間算（API） ----------

def rec(server, p, **extra):
    body = {"start": {"lat": p["lat"], "lon": p["lon"]}, "intent": {"deity": "媽祖", "want_bus": True}, **extra}
    return post_json(server, "/api/recommend", body).json()


def test_basis_now(offline, presets):
    """11-5"""
    b = rec(offline, presets[0]).get("basis")
    assert b, "回傳沒有 basis"
    assert b["now"] is True and "現在" in b["label"] and "星期" in b["label"], f"現在出發的 basis 不對：{b}"


def test_basis_custom(offline, presets):
    """11-6"""
    want = depart_str(1, "09:00")
    b = rec(offline, presets[0], depart_at=want).get("basis")
    assert b and b["now"] is False and b["depart_at"] == want, f"basis 不對：{b}"
    assert "明天" in b["label"] and week_of(want[:10]) in b["label"] and "早上9點" in b["label"], f"label：{b['label']}"


def test_basis_suggest_uses_from(offline, presets):
    """11-7 推薦模式：公車框也用選的時間算，不再偷用 07:00。"""
    date = depart_str(1, "00:00")[:10]
    checked = 0
    for p in presets:
        data = rec(offline, p, suggest_date=date, suggest_from="13:00")
        assert data["basis"]["depart_at"] == f"{date}T13:00", f"basis.depart_at 不對：{data['basis']}"
        for r in data["results"]:
            for o in (r.get("transit") or {}).get("options") or []:
                if o.get("departure_day", 0) == 0:
                    assert to_min(o["next_departure"]) >= 13 * 60, f"公車框用的不是 13:00：下一班 {o['next_departure']}"
                    checked += 1
    assert checked >= 1, "找不到可以檢查的公車框"


# ---------- 第 6 件：分頁圖示（API） ----------

def test_favicon(app):
    """11-17"""
    r = app.get("/favicon.ico")
    assert r.status_code == 200, f"/favicon.ico 回 {r.status_code}"
    html = app.get("/").text
    assert 'rel="icon"' in html and "🏮" in html, "首頁要有 🏮 分頁圖示"


# ---------- 瀏覽器小工具 ----------

def speaking(page):
    return page.evaluate("() => window.__baibai.speaking ? window.__baibai.speaking() : {playing: null}")


def wait_speaking(page, timeout=20000):
    page.wait_for_function("() => window.__baibai.speaking && window.__baibai.speaking().playing === true",
                           timeout=timeout)


def stopped_within(page, ms=500, old_text=None):
    """ms 毫秒內語音停掉（或換成別句）。"""
    for _ in range(ms // 50 + 1):
        s = speaking(page)
        if s.get("playing") is False or (old_text is not None and s.get("text") != old_text):
            return True
        page.wait_for_timeout(50)
    return False


def bus_results(page, base):
    """明天 09:00 出發、我要坐公車去拜媽祖 → 卡片出現（白天才一定有公車）。"""
    page.goto(base + "/?test=1")
    page.get_by_test_id("depart-mode").select_option("custom")
    page.get_by_test_id("depart-day").select_option("tomorrow")
    page.get_by_test_id("depart-time").fill("09:00")
    page.get_by_test_id("depart-time").dispatch_event("change")
    page.get_by_test_id("start-preset").select_option(index=0)
    page.get_by_test_id("type-input").fill("我要坐公車去拜媽祖")
    page.get_by_test_id("type-submit").click()
    page.get_by_test_id("confirm-yes").wait_for(state="visible", timeout=30000)
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)


def capture_recommend(page):
    import json
    sent = []
    page.on("request", lambda req: sent.append(json.loads(req.post_data or "{}"))
            if req.url.endswith("/api/recommend") and req.method == "POST" else None)
    return sent


# ---------- 第 2 件：清單上方寫出用哪個時間算（瀏覽器） ----------

@pytest.mark.ui
def test_basis_line(app):
    """11-8"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        type_to_results(page, app.base)
        line = page.get_by_test_id("basis-line")
        line.wait_for(state="visible", timeout=10000)
        assert "現在" in line.inner_text(), f"現在出發時要寫「現在」：{line.inner_text()}"
        page.get_by_test_id("depart-mode").select_option("custom")
        page.get_by_test_id("depart-day").select_option("tomorrow")
        page.get_by_test_id("depart-time").fill("09:00")
        page.get_by_test_id("depart-time").dispatch_event("change")
        wk = week_of(depart_str(1, "09:00")[:10])
        page.wait_for_function("wk => { const t = document.querySelector('[data-testid=basis-line]').innerText;"
                               " return t.includes('明天') && t.includes(wk); }", arg=wk, timeout=30000)
        browser.close()


# ---------- 第 3 件：改出發地點按鈕（瀏覽器） ----------

@pytest.mark.ui
def test_map_click_without_pick_does_nothing(app):
    """11-9 沒按「改出發地點」，點地圖不會改起點。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        sent = capture_recommend(page)
        type_to_results(page, app.base, preset_index=0)
        page.get_by_test_id("start-pick").wait_for(state="visible", timeout=10000)
        assert page.get_by_test_id("start-pick").get_attribute("aria-pressed") == "false"
        before_sent, before_preset = len(sent), page.get_by_test_id("start-preset").input_value()
        x, y = free_map_point(page, 0.15, 0.8)
        page.mouse.click(x, y)
        page.wait_for_timeout(3000)
        assert len(sent) == before_sent, "沒按「改出發地點」，點地圖卻重新推薦了"
        assert page.get_by_test_id("start-preset").input_value() == before_preset, "沒按「改出發地點」，起點卻變了"
        browser.close()


# ---------- 第 4 件：走路／搭公車兩顆大按鈕（瀏覽器） ----------

@pytest.mark.ui
def test_choose_buttons_with_bus(app):
    """11-10"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        bus_results(page, app.base)
        assert page.locator("[data-testid=walk-nav], [data-testid=bus-nav]").count() == 0, "卡片上的小連結應該拿掉"
        card = page.locator("[data-testid=result-card][data-has-bus='1']").first
        card.wait_for(state="visible", timeout=10000)
        want_bus = "建議搭車" in card.inner_text()
        card.locator("h2").click()   # 點標題（卡片中間是公車框，點了會開時刻表）
        page.get_by_test_id("choose-walk").wait_for(state="visible", timeout=10000)
        page.get_by_test_id("choose-bus").wait_for(state="visible", timeout=10000)
        rec_ = page.locator("[data-testid^=choose-][data-recommended='1']")
        assert rec_.count() == 1, f"建議的按鈕要剛好一顆，實際 {rec_.count()}"
        got = rec_.first.get_attribute("data-testid")
        assert got == ("choose-bus" if want_bus else "choose-walk"), f"建議的是 {got}，跟卡片上的建議不一致"
        browser.close()


@pytest.mark.ui
def test_choose_buttons_walk_only(app):
    """11-11 沒有公車的廟：不用選，直接走路帶路（不出現選擇區，也不出現「搭公車去」）。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        type_to_results(page, app.base, text="附近有拜土地公的廟嗎")
        card = page.locator("[data-testid=result-card]:not([data-has-bus='1'])").first
        card.wait_for(state="visible", timeout=10000)
        card.click()
        page.get_by_test_id("instruction").wait_for(state="visible", timeout=10000)
        assert not page.get_by_test_id("choose-bus").is_visible(), "沒有公車的廟不該出現「搭公車去」"
        assert not page.get_by_test_id("choose-walk").is_visible(), "沒有公車的廟不用選，直接走路帶路"
        browser.close()


@pytest.mark.ui
def test_choose_bus_then_walk(app):
    """11-12"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        bus_results(page, app.base)
        page.locator("[data-testid=result-card][data-has-bus='1']").first.locator("h2").click()
        page.get_by_test_id("choose-bus").click()
        page.get_by_test_id("trip-phase").wait_for(state="visible", timeout=20000)
        page.get_by_test_id("choose-walk").click()
        page.get_by_test_id("trip-phase").wait_for(state="hidden", timeout=10000)
        assert len(page.evaluate("() => window.__baibai.route() || []")) > 1, "改回走路後，走路路線不見了"
        browser.close()


# ---------- 第 5 件：換頁或按按鈕立刻切掉語音（瀏覽器） ----------

def elder_page(browser, base):
    page = new_page(browser)
    page.goto(base + "/?test=1&mode=elder")
    page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
    return page


@pytest.mark.ui
def test_elder_no_stops_voice(app):
    """11-13 確認句還在唸時按「不對」，舊的 0.5 秒內停掉，最後唸的是請再說一次。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p, GENERATED / "clip_s2.wav")
        page = elder_page(browser, app.base)
        page.get_by_test_id("elder-talk").click()
        finish_recording(page, "elder-talk", 4000)   # 第 12 區改操作：講完要自己按一下結束
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=60000)
        wait_speaking(page)
        old = speaking(page)["text"]
        page.get_by_test_id("elder-no").click()
        assert stopped_within(page, 500, old), "按了「不對」，舊的語音沒有在 0.5 秒內停掉"
        page.wait_for_function("() => { const l = window.__baibai.playLog; return l.length && "
                               "l[l.length - 1].text.includes('再按一次大按鈕'); }", timeout=20000)
        page.wait_for_timeout(3000)
        log = page.evaluate("() => window.__baibai.playLog")
        assert "再按一次大按鈕" in log[-1]["text"], f"最後唸的不是請再說一次：{log[-1]['text']}"
        browser.close()


@pytest.mark.ui
def test_late_voice_dropped(app):
    """11-14 前一句的語音檔晚到，不能在新的一句之後播出來。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        type_to_results(page, app.base, text="附近有拜土地公的廟嗎")
        cards = page.get_by_test_id("result-card")
        assert cards.count() >= 2, "要兩張卡片才能測"
        held = []

        def hold_first(route):
            if not held:
                held.append(route)
            else:
                route.continue_()
        page.route("**/api/tts", hold_first)
        cards.nth(0).click()
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(100)
        assert held, "點卡片沒有送出語音請求"
        page.get_by_test_id("back-list").click()
        before = page.evaluate("() => window.__baibai.playCount")
        page.get_by_test_id("result-card").nth(1).click()
        page.wait_for_function(f"() => window.__baibai.playCount > {before}", timeout=20000)
        after_b = page.evaluate("() => window.__baibai.playCount")
        held[0].continue_()
        page.wait_for_timeout(3000)
        assert page.evaluate("() => window.__baibai.playCount") == after_b, "晚到的舊語音在新的一句之後播出來了"
        browser.close()


@pytest.mark.ui
def test_back_stops_voice(app):
    """11-15 年輕人模式：第一句還在唸時回清單，0.5 秒內停掉。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        type_to_results(page, app.base)
        page.get_by_test_id("result-card").first.click()
        wait_speaking(page)
        page.get_by_test_id("back-list").click()
        assert stopped_within(page, 500), "回清單後語音沒有在 0.5 秒內停掉"
        browser.close()


@pytest.mark.ui
def test_record_stops_voice(app):
    """11-16 開始錄音前先停掉語音。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p, GENERATED / "clip_s2.wav")
        page = elder_page(browser, app.base)
        page.get_by_test_id("elder-talk").click()
        finish_recording(page, "elder-talk", 4000)   # 第 12 區改操作：講完要自己按一下結束
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=60000)
        # 第 13 區改操作：確認時大按鈕藏起來，要先按「不對」大按鈕才會回來（回來時會唸「請再按一次大按鈕…」）
        page.get_by_test_id("elder-no").click()
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=5000)
        wait_speaking(page)
        page.get_by_test_id("elder-talk").click()
        assert stopped_within(page, 300), "開始錄音時語音還在播"
        browser.close()
