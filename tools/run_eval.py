"""整批評估：每段語音依 0、5、10 dB 混入噪音，比較「只混噪音」與「前處理後」的字元錯誤率。

用法：python tools/run_eval.py --clips <資料夾> --sentences <sentences.json> --out <CSV> [--noise <資料夾>]
- 每句的音檔是 <資料夾>/clip_<id>.wav；只處理 sentences.json 列出的 id。
- 沒給 --noise 時用程式產生的粉紅噪音；給了就依序輪流用資料夾裡的 WAV（例如廟會、鞭炮、街道錄音）。
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from baibaigo import audio, metrics, stt  # noqa: E402

SNRS = (0, 5, 10)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", required=True)
    ap.add_argument("--sentences", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--noise")
    args = ap.parse_args()

    sentences = json.loads(Path(args.sentences).read_text(encoding="utf-8"))
    noises = []
    if args.noise:
        for p in sorted(Path(args.noise).glob("*.wav")):
            x, sr = audio.read_wav_bytes(p.read_bytes())
            noises.append((p.name, audio.resample(x, sr)))
    stt.load()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for k, s in enumerate(sentences):
        clip = Path(args.clips) / f"clip_{s['id']}.wav"
        x, sr = audio.read_wav_bytes(clip.read_bytes())
        clean = audio.resample(x, sr)
        for snr in SNRS:
            if noises:
                name, n = noises[(k * len(SNRS) + SNRS.index(snr)) % len(noises)]
            else:
                name, n = "pink", audio.pink_noise(len(clean), seed=k * 10 + snr)
            noisy = audio.mix_snr(clean, n, snr)
            text_noisy = stt.transcribe(noisy)
            processed, _ = audio.preprocess(noisy, audio.SR)
            text_proc = stt.transcribe(processed) if processed is not None else ""
            row = {"id": s["id"], "snr_db": snr, "noise": name, "reference": s["text"],
                   "text_noisy": text_noisy, "cer_noisy": round(metrics.cer(s["text"], text_noisy), 4),
                   "text_processed": text_proc, "cer_processed": round(metrics.cer(s["text"], text_proc), 4)}
            rows.append(row)
            print(f"{s['id']} {snr:>2} dB  {row['cer_noisy']:.3f} → {row['cer_processed']:.3f}  {text_proc}", flush=True)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for snr in SNRS:
        sub = [r for r in rows if r["snr_db"] == snr]
        a = sum(r["cer_noisy"] for r in sub) / len(sub)
        b = sum(r["cer_processed"] for r in sub) / len(sub)
        print(f"平均 {snr:>2} dB：只混噪音 {a:.3f}，前處理後 {b:.3f}")
    print(f"寫入 {out}")


if __name__ == "__main__":
    main()
