"""① 端到端語音流程（API 部分；瀏覽器實測在 test_ui.py）。"""
import time

import pytest

from conftest import MAX_REPLY_S, MAX_VOICE_S, SENTENCES, base_intent

IDS = [s["id"] for s in SENTENCES]


def check_intent(intent, expect, label):
    assert intent.get("deity") == expect["deity"], f"{label}：神明應為 {expect['deity']}，實際 {intent.get('deity')}"
    name = intent.get("temple_name")
    if expect["temple_name_contains"] is None:
        assert not name, f"{label}：不該解析出廟名，實際 {name}"
    else:
        assert name and expect["temple_name_contains"] in name, \
            f"{label}：廟名應含「{expect['temple_name_contains']}」，實際 {name}"
    assert abs(float(intent.get("speed_factor", 0)) - expect["speed_factor"]) < 1e-6, \
        f"{label}：速度係數應為 {expect['speed_factor']}，實際 {intent.get('speed_factor')}"
    assert (intent.get("max_walk_min") is not None) == expect["max_walk_min_set"], \
        f"{label}：「不要太遠」的步行上限設定不對，實際 {intent.get('max_walk_min')}"
    assert bool(intent.get("want_bus")) == expect["want_bus"], \
        f"{label}：坐公車應為 {expect['want_bus']}，實際 {intent.get('want_bus')}"


def test_health(app):
    data = app.get("/api/health").json()
    assert data["ok"] is True
    assert set(data.get("cache", {})) >= {"road_network", "dtm"}


@pytest.fixture(scope="module")
def warm(app, clips):
    """第一次辨識會載入模型，先暖機，速度只量之後的。"""
    app.voice(clips["s1"])


@pytest.mark.parametrize("sid", IDS)
def test_typed_intent(app, sid):
    s = next(x for x in SENTENCES if x["id"] == sid)
    r = app.post("/api/intent", json={"text": s["text"]})
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok", f"「{s['text']}」被判為 {data['status']}"
    check_intent(data["intent"], s["expect"], f"打字「{s['text']}」")


@pytest.mark.parametrize("sid", IDS)
def test_voice_intent_and_speed(app, clips, warm, sid):
    s = next(x for x in SENTENCES if x["id"] == sid)
    t0 = time.time()
    r = app.voice(clips[sid])
    elapsed = time.time() - t0
    assert r.status_code == 200, r.text[:300]
    data = r.json()
    assert data["status"] == "ok", f"「{s['text']}」被判為 {data['status']}，辨識結果：{data.get('text')}"
    assert data.get("text"), "沒有回傳辨識文字"
    check_intent(data["intent"], s["expect"], f"語音「{s['text']}」（辨識為「{data['text']}」）")
    assert elapsed <= MAX_VOICE_S, f"辨識花了 {elapsed:.1f} 秒，門檻 {MAX_VOICE_S} 秒"


def test_phone_format_48k_stereo(app, clips, warm):
    data = app.voice(clips["s2_48k"]).json()
    assert data["status"] == "ok", f"48 kHz 雙聲道錄音失敗：{data}"
    assert data["intent"]["deity"] == "媽祖", f"48 kHz 錄音辨識為「{data.get('text')}」"


def test_silence_gives_retry_prompt(app, clips):
    data = app.voice(clips["silence"]).json()
    assert data["status"] == "no_speech", f"無聲錄音應回 no_speech，實際 {data['status']}"
    assert data.get("message"), "沒有給長輩看的提示文字"


def test_unrelated_sentence_not_understood(app, clips, warm):
    data = app.voice(clips["neg"]).json()
    assert data["status"] == "not_understood", f"無關句子應回 not_understood，實際 {data['status']}（{data.get('text')}）"
    assert data.get("message"), "沒有給長輩看的提示文字"


def test_reply_speed(app, presets):
    # 暖機（路網、地形載入）用另一組起點和神明，計時用沒查過的組合，避免量到結果快取
    w = presets[1]
    app.post("/api/recommend", json={"start": {"lat": w["lat"], "lon": w["lon"]}, "intent": base_intent(deity="土地公")})
    p = presets[0]
    body = {"start": {"lat": p["lat"], "lon": p["lon"]}, "intent": base_intent(deity="媽祖")}
    t0 = time.time()
    data = app.post("/api/recommend", json=body).json()
    assert data.get("speech"), "推薦結果沒有語音回覆文字"
    r = app.post("/api/tts", json={"text": data["speech"]})
    elapsed = time.time() - t0
    assert r.status_code == 200 and r.headers.get("content-type", "").startswith("audio/wav")
    assert elapsed <= MAX_REPLY_S, f"按「對，幫我找」到拿到語音花了 {elapsed:.1f} 秒，門檻 {MAX_REPLY_S} 秒"


def test_tts_output_is_processed_audio(app):
    import numpy as np
    from conftest import read_wav
    r = app.post("/api/tts", json={"text": "前面五十公尺右轉"})
    assert r.status_code == 200
    x, sr = read_wav(r.content)
    assert len(x) / sr > 0.5, "語音太短"
    assert np.sqrt(np.mean(x ** 2)) > 0.02, "語音幾乎沒有聲音（響度正規化沒做？）"
    assert np.mean(np.abs(x) >= 0.999) < 0.001, "語音有削波（限幅沒做？）"
