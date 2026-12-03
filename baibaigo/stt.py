"""語音辨識：faster-whisper small（CPU int8），輸出轉成台灣繁體。

第一次執行會從 Hugging Face 下載模型（約 0.5 GB）。
音訊用 numpy 陣列傳入，不經過 av 解碼（av 19 與 faster-whisper 1.2.1 不相容）。
"""
import os
import threading

import numpy as np

PROMPT = ("以下是長輩說的繁體中文：拜拜、媽祖、月老、姻緣、文昌、土地公、福德正神、民雄、新港、"
          "奉天宮、大士爺廟、慶誠宮、腳不好、拄拐杖、不要太遠、坐公車。")

# 常見的同音誤辨，辨識後修正
FIXES = {
    "柺": "拐", "馬祖": "媽祖", "鳴雄": "民雄", "名雄": "民雄", "大事爺": "大士爺", "大師爺": "大士爺",
    "因緣": "姻緣", "叫不好": "腳不好", "腳步好": "腳不好", "主拐杖": "拄拐杖", "住拐杖": "拄拐杖",
    "文長": "文昌", "新崗": "新港", "鳳天宮": "奉天宮", "坐工車": "坐公車", "土地宮": "土地公",
}

_model = None
_lock = threading.Lock()
_cc = None


def load():
    global _model, _cc
    if _model is None:
        from faster_whisper import WhisperModel
        from opencc import OpenCC
        threads = min(8, os.cpu_count() or 4)
        _model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=threads)
        _cc = OpenCC("s2twp")
    return _model


def fix_text(text):
    for wrong, right in FIXES.items():
        text = text.replace(wrong, right)
    return text


def transcribe(x16k):
    """16 kHz float32 → 繁體中文字串。"""
    model = load()
    with _lock:
        segs, _ = model.transcribe(np.asarray(x16k, dtype=np.float32), language="zh", beam_size=5,
                                   vad_filter=False, initial_prompt=PROMPT, condition_on_previous_text=False)
        text = "".join(s.text for s in segs).strip()
    return fix_text(_cc.convert(text))
