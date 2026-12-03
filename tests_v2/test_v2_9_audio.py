"""9 依雜訊強度調整前處理、錯字修正。

9-1、9-2 用第 1 版的 8 句合成語音，跑 tools/run_eval.py（粉紅噪音 0/5/10 dB）。
"""
import csv
import subprocess
import sys

import pytest

from conftest import GENERATED, ROOT, post_json

FIX = ROOT / "tests" / "fixtures" / "sentences.json"
OUT = ROOT / "build" / "eval" / "v2_synth.csv"


@pytest.fixture(scope="module")
def synth_table(clips):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.unlink(missing_ok=True)
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "run_eval.py"), "--clips", str(GENERATED),
                        "--sentences", str(FIX), "--out", str(OUT)],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and OUT.exists(), f"run_eval.py 失敗：{r.stderr.strip()[-500:]}"
    with open(OUT, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    avg = {}
    for snr in ("0", "5", "10"):
        sub = [x for x in rows if x["snr_db"] == snr]
        assert len(sub) == 8, f"{snr} dB 應該有 8 句，實際 {len(sub)}"
        avg[int(snr)] = (sum(float(x["cer_noisy"]) for x in sub) / 8, sum(float(x["cer_processed"]) for x in sub) / 8)
    return avg


@pytest.mark.slow
def test_0db_not_worse(synth_table):
    noisy, proc = synth_table[0]
    assert proc <= noisy + 0.02, f"0 dB：只加噪音 CER {noisy:.3f}，前處理後 {proc:.3f}（不能差超過 0.02）"


@pytest.mark.slow
def test_5_10db_keep_gains(synth_table):
    p5, p10 = synth_table[5][1], synth_table[10][1]
    assert p5 <= 0.145, f"5 dB 前處理後 CER {p5:.3f}，門檻 0.145"
    assert p10 <= 0.050, f"10 dB 前處理後 CER {p10:.3f}，門檻 0.050"


def test_text_fix_tudigong(app):
    data = post_json(app, "/api/intent", {"text": "我想拜土地宮"}).json()
    assert data["status"] == "ok", f"「我想拜土地宮」沒有被理解：{data.get('message')}"
    assert data["intent"]["deity"] == "土地公", f"「土地宮」應該修正成土地公，實際 {data['intent']['deity']}"
