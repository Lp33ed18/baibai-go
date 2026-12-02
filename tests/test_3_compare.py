"""③ 處理前後比較頁（API 與整批 CER 表；網頁實測在 test_ui.py）。"""
import base64
import csv
import math
import re
import subprocess
import sys

import numpy as np
import pytest

from conftest import GENERATED, FIXTURES, ROOT, SENTENCES, read_wav, sentence


def normalize(text):
    return re.sub(r"[^\w]|_", "", text or "")


def cer(ref, hyp):
    ref, hyp = normalize(ref), normalize(hyp)
    d = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, hc in enumerate(hyp, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rc != hc))
    return d[len(hyp)] / max(1, len(ref))


def high_ratio(x, sr, cutoff=2000):
    spec = np.abs(np.fft.rfft(x)) ** 2
    freqs = np.fft.rfftfreq(len(x), 1 / sr)
    return spec[freqs >= cutoff].sum() / max(spec.sum(), 1e-12)


@pytest.mark.parametrize("snr", [0, 5, 10])
def test_compare_input(app, clips, snr):
    s = sentence("s2")
    with open(clips["s2"], "rb") as f:
        r = app.post("/api/compare/input", files={"audio": ("a.wav", f, "audio/wav")},
                     data={"snr": str(snr), "reference": s["text"]})
    assert r.status_code == 200, r.text[:300]
    data = r.json()
    for side in ["noisy", "processed"]:
        x = data[side]
        label = f"{snr} dB {side}"
        assert isinstance(x.get("text"), str), f"{label}：沒有辨識文字"
        assert x["cer"] >= 0
        assert abs(x["cer"] - cer(s["text"], x["text"])) < 0.05, \
            f"{label}：回報 CER {x['cer']:.3f}，依回傳文字重算是 {cer(s['text'], x['text']):.3f}"
        assert len(x["waveform"]) > 100, f"{label}：波形資料太少"
        assert base64.b64decode(x["spectrogram_png_b64"])[:8] == b"\x89PNG\r\n\x1a\n", f"{label}：頻譜圖不是 PNG"
        audio, sr = read_wav(base64.b64decode(x["wav_b64"]))
        assert len(audio) / sr > 0.5, f"{label}：音檔太短"


def test_compare_output_eq(app):
    r = app.post("/api/compare/output", json={"text": "附近有拜媽祖的廟，走路大約十分鐘"})
    assert r.status_code == 200
    data = r.json()
    before, sr1 = read_wav(base64.b64decode(data["before_wav_b64"]))
    after, sr2 = read_wav(base64.b64decode(data["after_wav_b64"]))
    hb, ha = high_ratio(before, sr1), high_ratio(after, sr2)
    assert ha > hb, f"EQ 後 2 kHz 以上能量比例 {ha:.3f} 沒有比 EQ 前 {hb:.3f} 高"
    assert np.mean(np.abs(after) >= 0.999) < 0.001, "EQ 後有削波"


@pytest.mark.slow
def test_eval_table(clips):
    out = ROOT / "build" / "eval" / "table.csv"
    out.unlink(missing_ok=True)
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "run_eval.py"), "--clips", str(GENERATED),
         "--sentences", str(FIXTURES / "sentences.json"), "--out", str(out)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    assert r.returncode == 0, f"run_eval.py 失敗：{r.stderr[-800:]}"
    with open(out, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    cols = {"id", "snr_db", "reference", "text_noisy", "cer_noisy", "text_processed", "cer_processed"}
    assert rows and cols <= set(rows[0]), f"CSV 欄位應含 {sorted(cols)}"
    got = {(row["id"], int(float(row["snr_db"]))) for row in rows}
    want = {(s["id"], snr) for s in SENTENCES for snr in (0, 5, 10)}
    assert want <= got, f"CER 表缺少：{sorted(want - got)}"
    for row in rows:
        for k in ("cer_noisy", "cer_processed"):
            v = float(row[k])
            assert math.isfinite(v) and v >= 0, f"{row['id']} {row['snr_db']} dB 的 {k} 不是有效數字：{row[k]}"
