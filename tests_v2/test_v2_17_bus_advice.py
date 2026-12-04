"""17 走路還是搭公車的建議（使用者 2026-12-04 回報：搭公車 142 分比走路 204 分快，卻建議走路）。

使用者確認的規則：
- 拿掉「等車 40 分鐘以內才建議搭車」：公車比走路早到就建議搭公車，並告訴長輩「幾點出門、搭幾點那班、大約幾點到」（在家等）。
- 走路超過 20 分鐘就太遠：有公車（等不到 2 小時）就建議搭公車、說幾點出門（就算比走路晚到）；
  沒有公車、或末班車過了／要等 2 小時以上 → 建議請家人載。
- 第 1 版契約不變：`recommend` 是 "bus" 時，搭車總時間一定不比走路久。網頁照新的 `advice`（bus／walk／family）顯示。
時間用離線時刻表、固定星期五 13:53，結果不受執行當天影響。"""
import os
from datetime import datetime, timedelta

import pytest

from conftest import launch, local_now, need_playwright, new_page, post_json, pw, temple_named

CCU = (23.56339, 120.47472)   # 國立中正大學（預設起點）
NOWHERE = (23.5720, 120.3700)  # 1.5 公里內沒有站牌的田野（民雄、新港之間）


def next_weekday(wd):
    d = local_now().date() + timedelta(days=1)
    while d.weekday() != wd:
        d += timedelta(days=1)
    return d


def friday(hhmm):
    h, m = map(int, hhmm.split(":"))
    d = next_weekday(4)
    return datetime(d.year, d.month, d.day, h, m)


@pytest.fixture(scope="module")
def transit():
    old = os.environ.get("BAIBAI_DISABLE_TDX")
    os.environ["BAIBAI_DISABLE_TDX"] = "1"
    from baibaigo.transit import Transit
    t = Transit()
    if old is None:
        os.environ.pop("BAIBAI_DISABLE_TDX")
    else:
        os.environ["BAIBAI_DISABLE_TDX"] = old
    assert t.source == "offline"
    return t


def fengtian():
    return temple_named("奉天宮")


# ---------- 規則（直接呼叫 transit.plan） ----------

def test_user_case(transit):
    """17-1 使用者的例子：中正大學 → 新港奉天宮，星期五 13:53，走路 204 分。
    106 公車 15:34 那班（等 94 分）比走路早到 → 建議搭公車，15:27 出門（走 7 分到站）、大約 16:13 到。"""
    r = transit.plan(CCU, fengtian(), 204, friday("13:53"))
    o = r["options"][0]
    assert o["route_name"] == "106" and o["next_departure"] == "15:34", o
    assert r["advice"] == "bus" and r["recommend"] == "bus", f"公車比走路早到，要建議搭公車：{r['advice']}／{r['recommend']}"
    assert o["leave_at"] == "15:27" and o["arrive_at"] == "16:13", f"幾點出門、幾點到不對：{o.get('leave_at')}、{o.get('arrive_at')}"


def test_far_walk_bus_later(transit):
    """17-2 走路 25 分（超過 20 分）但公車要等很久、比走路晚到：還是建議搭公車（在家等），
    第 1 版的 recommend 維持 walk（契約：建議搭車時搭車不能比走路久）。"""
    r = transit.plan(CCU, fengtian(), 25, friday("13:53"))
    assert r["options"][0]["total_min"] > 25
    assert r["advice"] == "bus", f"走路超過 20 分鐘、有公車：要建議搭公車，實際 {r['advice']}"
    assert r["recommend"] == "walk", "第 1 版契約：搭車比走路久時 recommend 不能是 bus"


def test_short_walk_bus_later(transit):
    """17-3 走路 15 分（不到 20 分）、公車比較晚到 → 建議走路。"""
    r = transit.plan(CCU, fengtian(), 15, friday("13:53"))
    assert r["advice"] == "walk" and r["recommend"] == "walk" and not r["note"]


def test_last_bus_gone_far(transit):
    """17-4 末班車過了、走路 204 分 → 建議請家人載（照舊說末班車已經過了）。"""
    r = transit.plan(CCU, fengtian(), 204, friday("23:30"))
    assert r["options"] and all(o["wait_min"] > 120 for o in r["options"])
    assert r["advice"] == "family" and r["recommend"] == "walk"
    assert "末班車已經過了" in r["note"] and "家人載" in r["note"], r["note"]


def test_no_bus(transit):
    """17-5 附近沒有公車：走路 30 分 → 請家人載；走路 15 分 → 走路、不提醒。"""
    far = transit.plan(NOWHERE, fengtian(), 30, friday("13:53"))
    assert not far["options"]
    assert far["advice"] == "family" and "太遠" in far["note"] and "家人載" in far["note"], far
    near = transit.plan(NOWHERE, fengtian(), 15, friday("13:53"))
    assert near["advice"] == "walk" and not near["note"], near


def test_api_fields(offline):
    """17-6 /api/transit 也有 advice 和每個方案的 leave_at、arrive_at（HH:MM）。"""
    t = fengtian()
    r = post_json(offline, "/api/transit", {"start": {"lat": CCU[0], "lon": CCU[1]}, "temple_id": t["id"],
                                            "depart_at": friday("13:53").strftime("%Y-%m-%dT%H:%M")}).json()
    assert r["advice"] in ("bus", "walk", "family")
    for o in r["options"]:
        assert len(o["leave_at"]) == 5 and len(o["arrive_at"]) == 5, o


# ---------- 網頁 ----------

def bus_text(o):
    return f"{o['leave_at']} 出門" if o["wait_min"] > 10 else f"搭 {o['next_departure']}"


@pytest.mark.ui
def test_young_shows_leave_time(app):
    """17-7 年輕人模式：中正大學找新港奉天宮，卡片公車框和「搭公車去」按鈕寫幾點出門、幾點到；建議的按鈕照 advice。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=young")
        page.get_by_test_id("start-preset").select_option(label="國立中正大學")
        page.get_by_test_id("type-input").fill("我想去新港奉天宮")
        page.get_by_test_id("type-submit").click()
        page.get_by_test_id("confirm-yes").click()
        page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)
        res = page.evaluate("() => window.__baibai.results()")
        i = next(k for k, r in enumerate(res) if r["temple"]["name"] == "新港奉天宮")
        tr = res[i]["transit"]
        assert tr and tr["options"], "中正大學到新港奉天宮應該有公車"
        o = tr["options"][0]
        card = page.get_by_test_id("result-card").nth(i)
        assert bus_text(o) in card.inner_text() and f"{o['arrive_at']} 到" in card.inner_text(), card.inner_text()
        card.locator("h2").click()
        page.get_by_test_id("choose-bus").wait_for(state="visible", timeout=10000)
        btn = page.get_by_test_id("choose-bus").inner_text()
        assert f"{o['arrive_at']} 到" in btn, f"搭公車按鈕要寫大約幾點到：{btn}"
        rec = page.locator("[data-testid^=choose-][data-recommended='1']").first.get_attribute("data-testid")
        assert rec == ("choose-bus" if tr["advice"] == "bus" else "choose-walk"), f"建議的按鈕和 advice 不一致：{rec}／{tr['advice']}"
        browser.close()


@pytest.mark.ui
def test_elder_says_leave_time(app):
    """17-8 長輩模式：建議搭公車時，確認句唸幾點出門（等超過 10 分鐘時）和大約幾點到。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(app.base + "/?test=1&mode=elder")
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
        page.wait_for_function("() => !!window.__baibai.elderHear", timeout=5000)
        page.evaluate("t => window.__baibai.elderHear(t)", "我想去新港奉天宮")
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=30000)
        st = page.evaluate("() => { const E = window.__baibai.elder; return E.results[E.idx]; }")
        tr = st["transit"]
        t = page.get_by_test_id("elder-say").text_content()
        if tr and tr["advice"] == "bus":
            o = tr["options"][0]
            assert bus_text(o) in t and f"{o['arrive_at']} 到" in t, f"要說幾點出門、幾點到：{t}"
        elif tr and tr["advice"] == "family":
            assert "家人載" in t, t
        browser.close()
