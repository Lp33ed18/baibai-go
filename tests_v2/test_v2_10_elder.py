"""10 長輩說話模式：聽懂出發時間、對／不對、放假日提醒、推薦出發時間、改用年輕人模式。"""
import json
import struct
import wave
from datetime import timedelta

import pytest

from conftest import (finish_recording, DATA, GENERATED, ROOT, depart_str, haversine_m, launch, local_now, need_playwright, new_page,
                      post_json, pw, recommend, temple_named, to_min, type_to_results)

WEEK = "一二三四五六日"


def said(server, text):
    return post_json(server, "/api/intent", {"text": text}).json()


def when_of(server, text):
    w = said(server, text)["intent"].get("when")
    assert w, f"「{text}」應該聽得出時間，intent.when 是空的"
    assert "星期" in w["label"], f"「{text}」的確認文字一定要有星期幾：{w['label']}"
    return w


def week_of(date_str):
    from datetime import date
    return "星期" + WEEK[date.fromisoformat(date_str).weekday()]


# ---------- 時間說法（API） ----------

def test_time_phrases(app):
    today = local_now().date()
    w = when_of(app, "我想去拜媽祖，明天早上七點出發")
    assert w["depart_at"] == depart_str(1, "07:00"), f"明天早上七點 → {w['depart_at']}"
    assert "明天" in w["label"] and week_of(w["date"]) in w["label"], f"label 要有「明天」和正確的星期：{w['label']}"
    assert said(app, "我想去拜媽祖，明天早上七點出發")["intent"]["deity"] == "媽祖"

    assert when_of(app, "後天下午兩點")["depart_at"] == depart_str(2, "14:00")
    assert when_of(app, "後天七點半")["depart_at"] == depart_str(2, "07:30"), "沒講早上下午，7 點算早上"
    assert when_of(app, "後天兩點")["depart_at"] == depart_str(2, "14:00"), "沒講早上下午，2 點算下午"

    w = when_of(app, "後天")
    assert w["need_time"] is True and not w.get("depart_at"), "只講哪天沒講幾點，need_time 要是 true"

    target = today + timedelta(days=10)  # 只講「幾號」：取最近一個還沒過的那天
    w = when_of(app, f"{target.day}號早上九點")
    assert w["date"] == target.isoformat(), f"「{target.day}號」應該是 {target}，實際 {w['date']}"
    assert week_of(w["date"]) in w["label"]

    w = when_of(app, f"{target.month}月{target.day}號下午三點")
    assert w["depart_at"] == f"{target.isoformat()}T15:00"

    for k in range(7):  # 禮拜幾：最近一個還沒過的
        d = today + timedelta(days=k)
        name = "天" if d.weekday() == 6 else WEEK[d.weekday()]
        w = when_of(app, f"禮拜{name}早上十點")
        assert w["date"] == d.isoformat(), f"「禮拜{name}」應該是 {d}，實際 {w['date']}"


def test_confirm_answers(app):
    for text, want in [("對", "yes"), ("沒錯", "yes"), ("好", "yes"), ("不對", "no"), ("不是", "no"),
                       ("換一間", "next"), ("不是這間", "next")]:
        got = said(app, text).get("answer")
        assert got == want, f"「{text}」應該是 {want}，實際 {got}"
    r = said(app, "不對，是土地公")
    assert r["answer"] == "no" and r["intent"]["deity"] == "土地公", "「不對，是土地公」要聽出更正的內容"


def test_holiday_note(app):
    data = json.loads((DATA / "holidays.json").read_text(encoding="utf-8"))
    days = data["days"]
    for y in ("2026", "2027"):
        assert any(d.startswith(y) and "春節" in n for d, n in days.items()), f"放假日資料沒有 {y} 年的春節"
    today = local_now().date()
    future = sorted(d for d in days if d > today.isoformat())
    assert future, "放假日資料裡沒有今天以後的日子"
    from datetime import date
    d = date.fromisoformat(future[0])
    w = when_of(app, f"{d.month}月{d.day}號早上八點")
    assert w["holiday"] == days[future[0]], f"{d} 是 {days[future[0]]}，卻沒有提醒"
    assert "客運公告" in (w.get("holiday_note") or ""), "放假日要提醒查客運公告"
    plain = today + timedelta(days=1)
    while plain.isoformat() in days:
        plain += timedelta(days=1)
    assert not when_of(app, f"{plain.month}月{plain.day}號早上八點").get("holiday"), "不是放假日卻說放假"


def test_suggest_times(offline, presets):
    date = depart_str(1, "07:00")[:10]
    checked = 0
    for p in presets:
        for deity in ["媽祖", "土地公"]:
            body = {"start": {"lat": p["lat"], "lon": p["lon"]}, "intent": {"deity": deity, "want_bus": True},
                    "suggest_date": date}
            data = post_json(offline, "/api/recommend", body).json()
            for r in data["results"]:
                if not r.get("route"):
                    continue
                s = r.get("suggest")
                assert s and s["kind"] in ("bus", "walk") and s["times"], f"{r['temple']['name']} 沒有推薦出發時間"
                # 第 11 區改規則：不是今天、沒給 suggest_from 時從 07:00 起算；走路照起算時間出發（不再寫死 08:00）
                assert s.get("from") == "07:00", f"沒給時間的明天應該從 07:00 起算，實際 {s.get('from')}"
                frm = to_min(s["from"])
                if s["kind"] == "walk":
                    assert s["times"][0]["leave"] == s["from"]
                else:
                    deps = [to_min(x["departure"]) for x in s["times"]]
                    assert deps == sorted(deps) and len(set(deps)) == len(deps), "推薦的班次要由早到晚、不重複"
                    for x in s["times"]:
                        assert to_min(x["leave"]) >= frm, "推薦的出門時間要在起算時間以後"
                        assert to_min(x["leave"]) < to_min(x["departure"]), "出門時間要比上車早"
                checked += 1
    assert checked >= 3, "推薦出發時間檢查不到幾間廟"


def test_start_from_text(app):
    t = temple_named("奉天宮")
    r = app.get("/api/place", params={"q": "新港奉天宮"})
    assert r.status_code == 200, r.text[:200]
    d = r.json()
    assert haversine_m(d["lat"], d["lon"], t["lat"], t["lon"]) < 50, "打「新港奉天宮」當起點，座標不對"
    assert app.get("/api/place", params={"q": "火星基地"}).status_code == 404


# ---------- 瀏覽器 ----------

def silent_wav():
    path = ROOT / "build" / "verify_v2" / "silence.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<h", 0) * 16000 * 2)
    return path


def elder_page(browser, base):
    page = new_page(browser)
    page.goto(base + "/?test=1&mode=elder")
    page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
    return page


@pytest.mark.ui
def test_elder_voice_confirm_then_nav(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p, GENERATED / "clip_s2.wav")   # 「附近有拜媽祖的廟嗎」
        page = elder_page(browser, app.base)
        page.get_by_test_id("elder-talk").click()
        finish_recording(page, "elder-talk", 4000)   # 第 12 區改操作：講完要自己按一下結束
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=60000)
        text = page.get_by_test_id("elder-say").inner_text()
        assert "媽祖" in text and "星期" in text and "對" in text, f"確認時要唸出聽到的內容和星期幾：{text}"
        assert page.evaluate("location.hash") == "#elder", "還沒說「對」就開始帶路了"
        page.get_by_test_id("elder-yes").click()
        page.wait_for_function("() => location.hash === '#route'", timeout=20000)
        page.get_by_test_id("instruction").wait_for(state="visible", timeout=10000)
        browser.close()


@pytest.mark.ui
def test_elder_misses_then_type_and_switch(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p, silent_wav())
        page = elder_page(browser, app.base)
        for k in range(2):  # 兩次都沒聽到
            page.get_by_test_id("elder-talk").click()
            finish_recording(page, "elder-talk", 2000)   # 第 12 區改操作：講完要自己按一下結束
            page.wait_for_function("() => /聽不|聽不清楚/.test(document.querySelector('[data-testid=elder-say]').innerText)",
                                   timeout=40000)
            if k == 0:
                page.wait_for_timeout(500)
        page.get_by_test_id("elder-help").wait_for(state="visible", timeout=10000)
        assert "打字" in page.get_by_test_id("elder-say").inner_text(), "聽不清楚兩次要提醒可以請家人幫忙或自己打字"
        page.get_by_test_id("elder-type").fill("我想去拜土地公，明天早上八點")
        page.get_by_test_id("elder-type-submit").click()
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        text = page.get_by_test_id("elder-say").inner_text()
        tomorrow = local_now().date() + timedelta(days=1)
        assert "土地公" in text and "星期" + WEEK[tomorrow.weekday()] in text and "早上8點" in text, f"確認內容不對：{text}"
        page.get_by_test_id("elder-yes").click()
        page.get_by_test_id("elder-go").wait_for(state="visible", timeout=10000)   # 明天才出發：先不帶路
        page.get_by_test_id("to-young").click()   # 改用年輕人模式，條件帶過去
        page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)
        assert page.evaluate("location.hash") == "#list"
        assert page.get_by_test_id("depart-mode").input_value() == "custom"
        assert page.get_by_test_id("depart-day").input_value() == "tomorrow"
        assert page.get_by_test_id("depart-time").input_value() == "08:00"
        browser.close()


@pytest.mark.ui
def test_young_suggest_time(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        sent = []
        page.on("request", lambda req: sent.append(json.loads(req.post_data or "{}"))
                if req.url.endswith("/api/recommend") and req.method == "POST" else None)
        type_to_results(page, app.base, text="我要坐公車去拜媽祖")
        page.get_by_test_id("depart-mode").select_option("suggest")
        page.get_by_test_id("depart-day").select_option("tomorrow")
        # 第 11 區改規則：推薦模式也可以選「大概幾點以後」
        assert page.get_by_test_id("depart-time").is_enabled(), "推薦模式時間欄要可以選"
        page.get_by_test_id("depart-time").fill("13:00")
        page.get_by_test_id("depart-time").dispatch_event("change")
        page.wait_for_function("""() => { const b = [...document.querySelectorAll('[data-testid=suggest-time][data-departure]')];
            return b.length && b.every(x => x.dataset.departure >= '13:00'); }""", timeout=30000)
        assert any(s.get("suggest_date") == depart_str(1, "00:00")[:10] and s.get("suggest_from") == "13:00"
                   for s in sent), "選了推薦時間 13:00 卻沒有送 suggest_date／suggest_from"
        card = page.locator("[data-testid=result-card]:has([data-testid=suggest-more])").first
        n_btn = card.locator("[data-testid=suggest-time]").count()
        card.get_by_test_id("suggest-more").click()
        items = card.locator("[data-testid=suggest-all-item]")
        items.first.wait_for(state="visible", timeout=5000)
        assert items.count() >= n_btn, f"全部班次 {items.count()} 班，比推薦的 {n_btn} 班還少"
        btn = items.last
        leave = btn.get_attribute("data-leave")
        btn.click()
        want = depart_str(1, leave)
        for _ in range(60):
            if any(s.get("depart_at") == want for s in sent):
                break
            page.wait_for_timeout(250)
        assert any(s.get("depart_at") == want for s in sent), f"點了推薦的 {leave}，送出的 depart_at 不是 {want}"
        assert page.get_by_test_id("depart-mode").input_value() == "custom"
        browser.close()
