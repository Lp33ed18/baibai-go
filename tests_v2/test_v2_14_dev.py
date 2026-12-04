"""14 開發者版本：python app.py --dev 會把每次 /api/voice 的錄音存起來（WAV＋JSON），
之後用 tools/review_dev.py 聽、改正句子、加入真人測試（data/human/）。
一般 python app.py（上架版）不存任何錄音。契約見 docs/acceptance_v2.md 第 14 節。"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time

import pytest
import requests

from conftest import (GENERATED, ROOT, AppServer, finish_recording, launch, need_playwright, new_page, pw)

DEV_DIR = ROOT / "build" / "verify_v2" / "dev_recordings"   # 測試用的資料夾，不碰真正的 data/dev_recordings/
REAL_DIR = ROOT / "data" / "dev_recordings"


class DevServer(AppServer):
    """用 python app.py --dev 啟動（真的走 --dev 參數），錄音存到 BAIBAI_DEV_DIR。"""

    def start(self):
        orig = subprocess.Popen

        def popen(args, *a, **kw):
            return orig(list(args) + ["--dev"], *a, **kw)
        subprocess.Popen = popen
        try:
            return super().start()
        finally:
            subprocess.Popen = orig


@pytest.fixture(scope="module")
def dev():
    shutil.rmtree(DEV_DIR, ignore_errors=True)
    s = DevServer("dev", {"BAIBAI_DEV_DIR": str(DEV_DIR)}).start()
    yield s
    s.stop()


def voice(server, wav, **form):
    with open(wav, "rb") as f:
        return server.post("/api/voice", files={"audio": ("rec.wav", f, "audio/wav")}, data=form)


def real_count():
    return len(list(REAL_DIR.glob("*.wav"))) if REAL_DIR.exists() else 0


def meta(rid):
    return json.loads((DEV_DIR / f"{rid}.json").read_text(encoding="utf-8"))


# ---------- API ----------

def test_release_saves_nothing(app):
    """14-1 一般版：不存錄音、沒有 dev_id、標記 API 不能用。"""
    assert app.get("/api/health").json().get("dev") is False, "/api/health 要回 dev: false"
    before = real_count()
    r = voice(app, GENERATED / "clip_s2.wav", mode="elder", step="ask")
    assert r.status_code == 200 and "dev_id" not in r.json(), f"一般版不能回 dev_id：{r.json().get('dev_id')}"
    assert real_count() == before, "一般版存了錄音"
    assert app.post("/api/dev/label", json={"id": "x", "label": "yes"}).status_code == 404, "一般版不能有標記 API"


def test_dev_saves_wav_and_json(dev):
    """14-2 開發者版：每次 /api/voice 存 WAV＋JSON（時間、模式、步驟、辨識文字、意圖）。"""
    assert dev.get("/api/health").json().get("dev") is True, "/api/health 要回 dev: true"
    r = voice(dev, GENERATED / "clip_s2.wav", mode="elder", step="ask")
    assert r.status_code == 200, r.text[:200]
    rid = r.json().get("dev_id")
    assert rid, "開發者版要回 dev_id"
    wav = DEV_DIR / f"{rid}.wav"
    assert wav.exists() and wav.stat().st_size > 1000, "WAV 沒有存"
    assert wav.read_bytes() == (GENERATED / "clip_s2.wav").read_bytes(), "存的要是原本收到的錄音"
    m = meta(rid)
    for k in ["id", "time", "mode", "step", "text", "status", "intent", "label"]:
        assert k in m, f"JSON 少了 {k}：{m}"
    assert m["mode"] == "elder" and m["step"] == "ask" and m["label"] is None
    assert m["text"] == r.json()["text"] and m["intent"]["deity"] == "媽祖"
    assert not REAL_DIR.exists() or not (REAL_DIR / f"{rid}.wav").exists(), "測試的錄音不能存到真正的資料夾"


def test_dev_label(dev):
    """14-3 按了對／不對：記到那筆錄音；不合法的 id 或標記要拒絕。"""
    rid = voice(dev, GENERATED / "clip_s2.wav", mode="young", step="ask").json()["dev_id"]
    r = dev.post("/api/dev/label", json={"id": rid, "label": "no"})
    assert r.status_code == 200, r.text[:200]
    assert meta(rid)["label"] == "no"
    assert dev.post("/api/dev/label", json={"id": "../../app", "label": "yes"}).status_code in (400, 404)
    assert dev.post("/api/dev/label", json={"id": "20991231-000000-zzzz", "label": "yes"}).status_code == 404
    assert dev.post("/api/dev/label", json={"id": rid, "label": "maybe"}).status_code in (400, 422)


def test_silence_also_saved(dev):
    """14-4 沒聽到聲音的也存（才知道是不是收音問題）。"""
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000 * 2)
    r = dev.post("/api/voice", files={"audio": ("rec.wav", buf.getvalue(), "audio/wav")}, data={"mode": "elder", "step": "ask"})
    d = r.json()
    assert d["status"] == "no_speech" and d.get("dev_id"), f"沒聲音也要存：{d}"
    assert meta(d["dev_id"])["status"] == "no_speech"


def test_gitignore():
    """14-5 錄音不進 git。"""
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/dev_recordings/" in lines, ".gitignore 要有 data/dev_recordings/"


def test_help_mentions_dev():
    """14-6 python app.py --help 看得到 --dev，並提醒分享 ngrok 時不要用。"""
    out = subprocess.run([sys.executable, str(ROOT / "app.py"), "--help"], capture_output=True, text=True,
                         encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"), timeout=60).stdout
    assert "--dev" in out and "ngrok" in out, out


# ---------- 瀏覽器 ----------

@pytest.mark.ui
def test_dev_banner(app, dev):
    """14-7 開發者版畫面上有「開發者版本：會存錄音」；一般版沒有。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p)
        page = new_page(browser)
        page.goto(dev.base + "/?mode=elder")
        page.get_by_test_id("dev-banner").wait_for(state="visible", timeout=10000)
        assert "開發者版本：會存錄音" in page.get_by_test_id("dev-banner").inner_text()
        page2 = new_page(browser)
        page2.goto(app.base + "/?mode=elder")
        page2.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
        page2.wait_for_timeout(1500)
        assert not page2.get_by_test_id("dev-banner").is_visible(), "一般版不能出現開發者橫幅"
        browser.close()


@pytest.mark.ui
def test_dev_elder_records_and_labels(dev):
    """14-8 長輩模式講一句、按「對」：那筆錄音的 JSON 記下 mode=elder、step=ask、label=yes。"""
    need_playwright()
    with pw.sync_playwright() as p:
        browser = launch(p, GENERATED / "clip_s2.wav")
        page = new_page(browser)
        page.goto(dev.base + "/?test=1&mode=elder")
        page.get_by_test_id("elder-talk").wait_for(state="visible", timeout=15000)
        page.get_by_test_id("elder-talk").click()
        finish_recording(page, "elder-talk", 4000)
        page.get_by_test_id("elder-yes").wait_for(state="visible", timeout=60000)
        rid = page.evaluate("() => window.__baibai.lastDevId")
        assert rid, "網頁要記住這次錄音的 dev_id"
        page.get_by_test_id("elder-yes").click()
        t0 = time.time()
        while meta(rid)["label"] is None and time.time() - t0 < 10:
            time.sleep(0.3)
        m = meta(rid)
        assert m["mode"] == "elder" and m["step"] == "ask" and m["label"] == "yes", m
        browser.close()


# ---------- 整理工具 ----------

def load_review():
    spec = importlib.util.spec_from_file_location("review_dev", ROOT / "tools" / "review_dev.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_review_add_to_tests(tmp_path):
    """14-9 review_dev：列出錄音；「加入測試」複製成 data/human/ 的格式，expect 用改正後的句子算。"""
    rv = load_review()
    src, human = tmp_path / "dev", tmp_path / "human"
    src.mkdir()
    human.mkdir()
    (human / "sentences.json").write_text(json.dumps([{"id": "h1", "lang": "zh", "text": "我想去拜拜",
                                                       "expect": {"deity": None}}], ensure_ascii=False), encoding="utf-8")
    rid = "20261204-101500-ab12"
    shutil.copy(GENERATED / "clip_s2.wav", src / f"{rid}.wav")
    (src / f"{rid}.json").write_text(json.dumps({"id": rid, "time": "2026-12-04T10:15:00", "mode": "elder", "step": "ask",
                                                 "text": "附近有拜馬祖的廟嗎", "status": "ok", "intent": {}, "label": "no"},
                                                ensure_ascii=False), encoding="utf-8")
    recs = rv.list_recordings(src)
    assert [r["id"] for r in recs] == [rid] and recs[0]["text"] == "附近有拜馬祖的廟嗎"
    hid = rv.add_to_tests(recs[0], "附近有拜媽祖的廟嗎", src, human)
    assert (human / f"clip_{hid}.wav").read_bytes() == (src / f"{rid}.wav").read_bytes()
    entries = json.loads((human / "sentences.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in entries] == ["h1", hid], "原本的句子要保留、新的加在後面"
    e = entries[-1]
    assert e["text"] == "附近有拜媽祖的廟嗎" and e["source"] == "dev" and e["lang"] == "zh"
    assert e["expect"] == {"deity": "媽祖", "temple_name_contains": None, "speed_factor": e["expect"]["speed_factor"],
                           "max_walk_min_set": False, "want_bus": False}
    assert rv.add_to_tests(recs[0], "附近有拜媽祖的廟嗎", src, human) == hid
    assert len(json.loads((human / "sentences.json").read_text(encoding="utf-8"))) == 2, "同一筆加兩次不能重複"
    assert json.loads((src / f"{rid}.json").read_text(encoding="utf-8")).get("actual") == "附近有拜媽祖的廟嗎", "要記下改正後的句子"


def test_report_dev_group():
    """14-10 真人報告多一組「開發者錄音」（只報數字，不影響 OK）。"""
    spec = importlib.util.spec_from_file_location("report_v2", ROOT / "tests_v2" / "test_v2_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.group_of({"id": "d20261204101500ab12", "lang": "zh", "source": "dev"}) == "開發者錄音"
    assert mod.group_of({"id": "h3", "lang": "zh"}) == "國語（安靜、穩定雜訊）"
    assert "開發者錄音" in mod.GROUPS
