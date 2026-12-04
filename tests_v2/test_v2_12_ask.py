"""12 長輩回饋：錄音自己按結束（最長 20 秒）、沒說去哪先老實說聽到什麼並問一次。
步驟見 docs/test_steps_v2_12.md。"""
import io
import struct
import time
import wave
from datetime import timedelta

import pytest

from conftest import (GENERATED, ROOT, launch, local_now, need_playwright, new_page, post_json, pw)

WEEK = "一二三四五六日"


def said(server, text):
    return post_json(server, "/api/intent", {"text": text}).json()


# ---------- API ----------

def test_need_what_flag(app):
    """12-1"""
    for text in ["我要去拜拜", "帶我去廟裡", "明天早上八點去拜拜"]:
        r = said(app, text)
        assert r.get("need_what") is True, f"「{text}」沒說要去哪，need_what 應該是 true，實際 {r.get('need_what')}"
    assert said(app, "我想去拜拜")["status"] == "ok", "「我想去拜拜」要照第 1 版判為 ok"
    w = said(app, "明天早上八點去拜拜")["intent"]["when"]
    tomorrow = (local_now() + timedelta(days=1)).date().isoformat()
    assert w and w["depart_at"] == f"{tomorrow}T08:00", f"時間要聽出來：{w}"


def test_need_what_false(app):
    """12-2"""
    for text in ["附近有拜媽祖的廟嗎", "我想去新港奉天宮"]:
        r = said(app, text)
        assert r.get("need_what") is False, f"「{text}」有說要去哪，need_what 應該是 false，實際 {r.get('need_what')}"


# ---------- 瀏覽器小工具 ----------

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


def recording(page):
    return page.evaluate("() => window.__baibai.recording ? window.__baibai.recording() : {on: null}")


def week_tomorrow():
    return "星期" + WEEK[(local_now() + timedelta(days=1)).weekday()]


# ---------- 長輩模式：沒說去哪先問一次 ----------

@pytest.mark.ui
def test_elder_asks_where(app):
    """12-3、12-4"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "我要去拜拜")
        wait_say(page, "有想去")
        assert "我要去拜拜" in say_text(page), f"要老實說聽到的句子：{say_text(page)}"
        page.wait_for_timeout(1500)
        assert not page.get_by_test_id("elder-yes").is_visible(), "沒說去哪就直接推薦了"
        assert page.evaluate("location.hash") == "#elder"
        hear(page, "媽祖")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = say_text(page)
        assert "媽祖" in t and "星期" in t, f"回答媽祖之後，確認句要有媽祖和星期幾：{t}"
        browser.close()


@pytest.mark.ui
def test_elder_no_preference(app):
    """12-5 問了之後說「沒有」：直接推薦附近的廟，不再問。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "我要去拜拜")
        wait_say(page, "有想去")
        hear(page, "沒有")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        assert "有想去" not in say_text(page), "只問一次，說「沒有」就要推薦"
        browser.close()


@pytest.mark.ui
def test_elder_keeps_time(app):
    """12-6 先講的時間要記住。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "明天早上八點去拜拜")
        wait_say(page, "有想去")
        hear(page, "土地公")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        t = say_text(page)
        assert "土地公" in t and week_tomorrow() in t and "早上8點" in t, f"確認句要有土地公和明天早上8點：{t}"
        browser.close()


@pytest.mark.ui
def test_elder_fresh_start(app):
    """12-7 上一次搜過土地公，這次只說「我要去拜拜」不能沿用。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = elder_page(browser, app.base)
        hear(page, "我想去拜土地公")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        page.get_by_test_id("elder-yes").click()
        page.wait_for_function("() => location.hash === '#route'", timeout=20000)
        page.go_back()   # 回到長輩畫面（第一次進來的網址沒有 #elder，所以看大按鈕）
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=10000)
        hear(page, "我要去拜拜")
        wait_say(page, "有想去")
        assert "土地公" not in say_text(page), f"沿用了上一次的土地公：{say_text(page)}"
        browser.close()


# ---------- 錄音自己按結束 ----------

def tts_frames(server, text):
    r = server.post("/api/tts", json={"text": text})
    assert r.status_code == 200, r.text[:200]
    with wave.open(io.BytesIO(r.content)) as w:
        return w.getparams(), w.readframes(w.getnframes())


def pause_wav(server):
    """「附近有拜媽祖的廟嗎」＋ 3 秒靜音 ＋「明天早上八點出發」。"""
    p1, a = tts_frames(server, "附近有拜媽祖的廟嗎")
    p2, b = tts_frames(server, "明天早上八點出發")
    assert (p1.nchannels, p1.sampwidth, p1.framerate) == (p2.nchannels, p2.sampwidth, p2.framerate)
    gap = b"\x00" * (p1.sampwidth * p1.nchannels * p1.framerate * 3)
    path = ROOT / "build" / "verify_v2" / "pause.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(p1.nchannels)
        w.setsampwidth(p1.sampwidth)
        w.setframerate(p1.framerate)
        w.writeframes(a + gap + b)
    return path, (len(a) + len(gap) + len(b)) / (p1.sampwidth * p1.nchannels * p1.framerate)


@pytest.mark.ui
def test_pause_not_cut(app):
    """12-8 中間停 3 秒，講完才按結束：不能被切成兩半。"""
    need_playwright()
    path, secs = pause_wav(app)
    with pw.sync_playwright() as p:
        browser = launch(p, path)
        page = elder_page(browser, app.base)
        page.get_by_test_id("elder-talk").click()
        t0 = time.time()
        while time.time() - t0 < secs + 1.5:
            page.wait_for_timeout(500)
            assert recording(page).get("on") is True, f"第 {time.time() - t0:.1f} 秒錄音就自己停了（停頓不能切掉）"
        page.get_by_test_id("elder-talk").click()
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=60000)
        t = say_text(page)
        assert "媽祖" in t and week_tomorrow() in t and "早上8點" in t, f"兩段話都要聽到（媽祖、明天早上8點）：{t}"
        browser.close()


@pytest.mark.ui
def test_auto_stop_at_20s(app):
    """12-9 不按結束：20 秒自動結束並送出。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p, GENERATED / "clip_s2.wav")
        page = elder_page(browser, app.base)
        page.get_by_test_id("elder-talk").click()
        t0 = time.time()
        page.wait_for_timeout(15000)
        assert recording(page).get("on") is True, "還沒 20 秒錄音就停了"
        while recording(page).get("on") and time.time() - t0 < 30:
            page.wait_for_timeout(200)
        took = time.time() - t0
        assert 19 <= took <= 23, f"應該在 20 秒左右自動結束，實際 {took:.1f} 秒"
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=40000)
        browser.close()


@pytest.mark.ui
def test_young_manual_stop(app):
    """12-10 年輕人模式也是自己按結束。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p, GENERATED / "clip_s2.wav")
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=young")
        page.get_by_test_id("start-preset").select_option(index=0)
        page.get_by_test_id("talk-button").click()
        page.wait_for_timeout(5000)
        assert recording(page).get("on") is True, "年輕人模式講完停一下就自己停了"
        page.get_by_test_id("talk-button").click()
        page.get_by_test_id("confirm-text").wait_for(state="visible", timeout=30000)
        assert "媽祖" in page.get_by_test_id("confirm-intent").inner_text()
        browser.close()


@pytest.mark.ui
def test_young_asks_where(app):
    """12-11 年輕人模式打「我要去拜拜」：先問有沒有想去的。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=young")
        page.get_by_test_id("start-preset").select_option(index=0)
        page.get_by_test_id("type-input").fill("我要去拜拜")
        page.get_by_test_id("type-submit").click()
        page.get_by_test_id("confirm-text").wait_for(state="visible", timeout=30000)
        t = page.get_by_test_id("confirm-text").inner_text()
        assert "我要去拜拜" in t and "有想去" in t, f"確認畫面要老實說聽到的並問有沒有想去：{t}"
        yes = page.get_by_test_id("confirm-yes")
        assert "推薦附近" in yes.inner_text(), f"按鈕應該是「沒有，推薦附近的」：{yes.inner_text()}"
        yes.click()
        page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)
        browser.close()
