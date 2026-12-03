"""5 再聽一次、自動唸開關、海拔圖上的「你在這裡」。"""
import pytest

from conftest import (cumulative_m, densify, interp_profile, launch, need_playwright, new_page, play_count, position,
                      pw, recommend, type_to_results)


@pytest.fixture(scope="module")
def walk(app, presets):
    p = presets[0]
    data = recommend(app, (p["lat"], p["lon"]), deity="媽祖")
    res = next((r for r in data["results"] if r.get("route")), None)
    assert res, "找不到有步行路線的推薦"
    return res["route"]


def test_progress_fields(app, walk):
    g = walk["geometry"]
    pts = densify(g, 10)
    cum = cumulative_m(pts)
    total = cum[-1]
    last_p, last_r = -1.0, total + 1
    checked = 0
    for (lat, lon), d in zip(pts, cum):
        if total - d < 30:  # 快到終點會判定抵達，最後一段不檢查
            break
        res = position(app, walk["route_id"], lat, lon, source="sim")
        for k in ("progress_m", "remaining_m", "elevation_m"):
            assert k in res, f"/api/position 少了 {k}"
        assert res["progress_m"] >= last_p - 2, f"已走距離倒退了：{last_p:.0f} → {res['progress_m']:.0f}"
        assert res["remaining_m"] <= last_r + 2, f"剩下距離變多了：{last_r:.0f} → {res['remaining_m']:.0f}"
        assert abs(res["progress_m"] - d) <= 20, f"已走 {res['progress_m']:.0f} 公尺，實際走了 {d:.0f} 公尺"
        assert abs(res["remaining_m"] - (total - d)) <= 20, f"剩下 {res['remaining_m']:.0f} 公尺，實際剩 {total - d:.0f} 公尺"
        z = interp_profile(walk["elevation_profile"], res["progress_m"])
        assert abs(res["elevation_m"] - z) <= 1.5, f"海拔 {res['elevation_m']:.1f} 和剖面 {z:.1f} 對不上"
        last_p, last_r = res["progress_m"], res["remaining_m"]
        checked += 1
    assert checked >= 5, "路線太短，檢查不到幾個點"


def open_nav(page, base):
    type_to_results(page, base)
    page.get_by_test_id("result-card").first.click()
    page.wait_for_timeout(4000)  # 等點卡片時的語音播完（播放次數穩定）


@pytest.mark.ui
def test_replay_button(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        open_nav(page, app.base)
        n = play_count(page)
        page.get_by_test_id("replay").click()
        page.wait_for_function(f"() => window.__baibai.playCount > {n}", timeout=15000)
        browser.close()


@pytest.mark.ui
def test_auto_say_off_is_silent(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        open_nav(page, app.base)
        box = page.get_by_test_id("auto-say")
        assert box.is_checked(), "自動唸預設應該是開的"
        box.uncheck()
        n = play_count(page)
        page.get_by_test_id("sim-speed").select_option("10")
        page.get_by_test_id("sim-walk").click()
        # 等到轉彎步驟真的換了 2 次（只看文字會被「往前走約 N 公尺」的距離變化騙過），或走到終點
        steps = [page.evaluate("() => window.__baibai.stepIndex")]
        for _ in range(360):
            k = page.evaluate("() => window.__baibai.stepIndex")
            if k is not None and k != steps[-1]:
                steps.append(k)
            if len(steps) >= 3 or page.get_by_test_id("arrived").is_visible():
                break
            page.wait_for_timeout(500)
        assert len(steps) >= 3 or page.get_by_test_id("arrived").is_visible(),             f"模擬走了 3 分鐘，轉彎步驟只換了 {len(steps) - 1} 次（window.__baibai.stepIndex 有更新嗎？）"
        page.wait_for_timeout(5000)  # 語音合成加播放要幾秒，等夠久才不會漏抓
        assert play_count(page) == n, f"自動唸關掉了，模擬走路時還是播了 {play_count(page) - n} 次"
        browser.close()


@pytest.mark.ui
def test_profile_marker_moves(app):
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        open_nav(page, app.base)
        page.get_by_test_id("sim-speed").select_option("10")
        page.get_by_test_id("sim-walk").click()
        prof = page.get_by_test_id("elevation-profile")
        page.wait_for_function("() => parseFloat(document.querySelector('[data-testid=elevation-profile]').dataset.progressM) > 0",
                               timeout=20000)
        a = float(prof.get_attribute("data-progress-m"))
        page.wait_for_timeout(4000)
        b = float(prof.get_attribute("data-progress-m"))
        assert b > a, f"模擬走路時海拔圖的位置沒有前進（{a:.0f} → {b:.0f}）"
        assert "你在這裡" in page.get_by_test_id("here-label").inner_text(), "海拔圖下方沒有「你在這裡」"
        browser.close()
