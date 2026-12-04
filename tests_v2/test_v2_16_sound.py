"""16 語音辨識把廟名聽成同音字也找得到（使用者 2026-12-04：五穀王廟會聽錯）。

實測（Windows 語音合成 → 辨識）：「帶我去五穀」→「帶我去無辜」、「我要去拜五穀王」→「我要去拜武古王」，
加雜訊後還有「武古王廟」「古古王廟」「魯古王」。規則：字面比不到廟名時，用拼音（不看聲調）比；
3 個音以上可以差一點（韻母一樣算一半），2 個音要拼音完全一樣；好幾個廟名一樣接近就不猜；
神明、時間、一般用語不算。"""
import json

import pytest

from conftest import ROOT, SENTENCES, post_json


def said(server, text):
    return post_json(server, "/api/intent", {"text": text}).json()


@pytest.mark.parametrize("text", ["我想去武古王廟", "古古王廟", "我要去拜武古王", "帶我去無辜", "我要去拜魯古王", "舞鼓王廟"])
def test_sound_alike_name(app, text):
    """16-1 辨識成同音字（實測出現過的）→ 五穀王廟。"""
    r = said(app, text)
    assert r["intent"]["temple_name"] == "五穀王廟", f"「{text}」應該找到五穀王廟，實際 {r['intent']['temple_name']}"
    assert r["need_what"] is False


EVERYDAY = ["我想去拜拜", "我要去拜拜", "明天早上八點", "今天下午三點出發", "後天早上七點", "附近有拜媽祖的廟嗎",
            "我腳不好，不要走太遠", "我要坐公車", "帶我去廟裡", "沒有", "都可以", "隨便", "不對", "換一間", "好", "對",
            "可以", "不要", "我想去拜土地公", "我想去拜觀音", "我想求姻緣", "我要考試", "我想去拜王爺", "現在出發",
            "我聽不懂", "謝謝", "你好", "附近就好", "走路去", "我住在民雄", "新港"]


def test_sound_no_overreach(app):
    """16-2 一般的話不能被拼音比成廟名。"""
    bad = {t: said(app, t)["intent"]["temple_name"] for t in EVERYDAY}
    bad = {t: n for t, n in bad.items() if n}
    assert not bad, f"這些話不應該配到廟名：{bad}"


def test_fixture_sentences_unchanged(app):
    """16-3 第 1 版 8 句和真人錄音的句子：廟名結果和預期一樣（拼音比對不能多配）。"""
    sents = list(SENTENCES)
    human = ROOT / "tools" / "human_sentences.json"
    if human.exists():
        sents += json.loads(human.read_text(encoding="utf-8"))
    for s in sents:
        want = s["expect"]["temple_name_contains"]
        got = said(app, s["text"])["intent"]["temple_name"]
        assert (got is None) == (want is None) and (not want or want in got), f"「{s['text']}」廟名應該是 {want}，實際 {got}"


def tts_voice(server, text):
    r = server.post("/api/tts", json={"text": text})
    assert r.status_code == 200, r.text[:200]
    return server.post("/api/voice", files={"audio": ("rec.wav", r.content, "audio/wav")}).json()


@pytest.mark.parametrize("text", ["帶我去五穀", "我要去拜五穀王"])
def test_voice_end_to_end(app, text):
    """16-4 用合成語音講（辨識成「無辜」「武古王」）→ 整個流程靠拼音比對找到五穀王廟。"""
    d = tts_voice(app, text)
    assert d["intent"]["temple_name"] == "五穀王廟", f"說「{text}」辨識成「{d['text']}」，廟名 {d['intent']['temple_name']}"
