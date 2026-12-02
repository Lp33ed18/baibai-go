"""①③④ 的瀏覽器實測：用假麥克風播放測試語音，實際點網頁。

需要：pip install playwright，再執行 python -m playwright install chromium
"""
import pytest

pytestmark = pytest.mark.ui
try:
    import playwright.sync_api as pw
except ImportError:
    pw = None


@pytest.fixture(autouse=True)
def _need_playwright():
    if pw is None:
        pytest.fail("沒有安裝 playwright：pip install -r requirements-dev.txt，再執行 python -m playwright install chromium",
                    pytrace=False)


def launch(p, wav_path):
    return p.chromium.launch(args=[
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={wav_path}%noloop",
        "--autoplay-policy=no-user-gesture-required",
    ])


def talk_to_results(page, base):
    page.goto(base + "/?test=1")
    page.get_by_test_id("start-preset").select_option(index=0)
    page.get_by_test_id("talk-button").click()
    page.get_by_test_id("confirm-text").wait_for(state="visible", timeout=30000)
    chips = page.get_by_test_id("confirm-intent").inner_text()
    assert "媽祖" in chips, f"確認畫面解析出的條件是「{chips}」，應含媽祖"
    page.get_by_test_id("confirm-yes").click()
    page.get_by_test_id("result-card").first.wait_for(state="visible", timeout=30000)


def test_voice_flow_in_browser(app, clips):
    with pw.sync_playwright() as p:
        browser = launch(p, clips["s2"])
        page = browser.new_page()
        page.goto(app.base + "/?test=1")
        size = page.get_by_test_id("talk-button").evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        assert size >= 24, f"主按鈕字級 {size}px，應 ≥ 24px"
        # 不按第二下：測試語音念完後的停頓要自動送出
        talk_to_results(page, app.base)
        page.wait_for_function("() => (window.__baibai && window.__baibai.playCount) > 0", timeout=15000)
        browser.close()


def test_silence_shows_retry(app, clips):
    with pw.sync_playwright() as p:
        browser = launch(p, clips["silence"])
        page = browser.new_page()
        page.goto(app.base + "/?test=1")
        page.get_by_test_id("talk-button").click()
        page.get_by_test_id("retry-prompt").wait_for(state="visible", timeout=30000)
        browser.close()


def test_simulated_walk_arrives(app, clips):
    with pw.sync_playwright() as p:
        browser = launch(p, clips["s2"])
        page = browser.new_page()
        talk_to_results(page, app.base)
        page.get_by_test_id("result-card").first.click()
        page.get_by_test_id("sim-speed").select_option("100")
        page.get_by_test_id("sim-walk").click()
        page.get_by_test_id("arrived").wait_for(state="visible", timeout=180000)
        href = page.get_by_test_id("notify-family").get_attribute("href") or ""
        assert href.startswith("https://line.me/R/share?text="), f"通知家人連結不對：{href}"
        browser.close()


def test_drag_off_route_warns(app, clips):
    with pw.sync_playwright() as p:
        browser = launch(p, clips["s2"])
        page = browser.new_page()
        talk_to_results(page, app.base)
        page.get_by_test_id("result-card").first.click()
        page.get_by_test_id("sim-walk").click()
        dot = page.get_by_test_id("sim-dot")
        dot.wait_for(state="visible", timeout=10000)
        box = dot.bounding_box()
        m = page.get_by_test_id("map").bounding_box()
        assert m["width"] >= 300 and m["height"] >= 300, "地圖太小，拖曳測不出走錯路"
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        # 拖到離點最遠的地圖角落，確保實際距離遠超過 150 公尺
        tx = m["x"] + 10 if x > m["x"] + m["width"] / 2 else m["x"] + m["width"] - 10
        ty = m["y"] + 10 if y > m["y"] + m["height"] / 2 else m["y"] + m["height"] - 10
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(tx, ty, steps=15)
        page.mouse.up()
        page.get_by_test_id("offroute-alert").wait_for(state="visible", timeout=15000)
        browser.close()


def test_compare_page(app, clips):
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(app.base + "/compare")
        page.get_by_test_id("compare-upload").set_input_files(str(clips["s2"]))
        page.get_by_test_id("compare-snr").select_option("5")
        page.get_by_test_id("compare-run").click()
        page.get_by_test_id("compare-result").wait_for(state="visible", timeout=60000)
        assert page.get_by_test_id("eq-before").count() == 1 and page.get_by_test_id("eq-after").count() == 1
        browser.close()
