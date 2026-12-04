"""整理開發者版本存下來的錄音（python app.py --dev 存在 data/dev_recordings/）。

用法：
  python tools/review_dev.py            一筆一筆看：播放、看辨識結果、改正實際說的句子、決定要不要加入測試
  python tools/review_dev.py --list     只列出全部錄音
  python tools/review_dev.py --all      連已經看過的也再看一次

「加入測試」會把錄音複製成 data/human/clip_<id>.wav，並在 data/human/sentences.json 加一筆
（格式和 tools/record_human.py 錄的一樣，expect 用改正後的句子經過 intent.parse 算出來）。
之後 python verify_v2.py 的真人報告會多一組「開發者錄音」（只報數字，不影響 OK）。
data/dev_recordings/ 和 data/human/ 都在 .gitignore 裡，不會上傳。
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DEV_DIR = ROOT / "data" / "dev_recordings"
HUMAN_DIR = ROOT / "data" / "human"
LABEL_TEXT = {"yes": "按了對", "no": "按了不對", "next": "按了換一間", None: "沒按"}


def list_recordings(src=DEV_DIR):
    """回傳每筆錄音的 JSON（依時間排序），只列有 WAV 的。"""
    out = []
    for j in sorted(Path(src).glob("*.json")):
        if not j.with_suffix(".wav").exists():
            continue
        try:
            out.append(json.loads(j.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            continue
    return sorted(out, key=lambda r: (r.get("time") or "", r.get("id") or ""))


def human_id(rec):
    return "d" + "".join(c for c in rec["id"] if c.isalnum())


def expect_of(text):
    from baibaigo import intent
    it = intent.parse(text)["intent"]
    return {"deity": it["deity"], "temple_name_contains": it["temple_name"], "speed_factor": it["speed_factor"],
            "max_walk_min_set": it["max_walk_min"] is not None, "want_bus": bool(it["want_bus"])}


def _save_meta(src, rec):
    p = Path(src) / f"{rec['id']}.json"
    p.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")


def mark(rec, actual, src=DEV_DIR):
    """記下看過、實際說的句子。"""
    rec["actual"] = actual
    rec["reviewed"] = True
    _save_meta(src, rec)


def add_to_tests(rec, actual, src=DEV_DIR, human=HUMAN_DIR):
    """複製到 data/human/；同一筆加第二次只更新句子，不重複。回傳 data/human 裡的 id。"""
    src, human = Path(src), Path(human)
    human.mkdir(parents=True, exist_ok=True)
    hid = human_id(rec)
    shutil.copyfile(src / f"{rec['id']}.wav", human / f"clip_{hid}.wav")
    index = human / "sentences.json"
    entries = json.loads(index.read_text(encoding="utf-8")) if index.exists() else []
    entry = {"id": hid, "lang": "zh", "text": actual, "source": "dev", "expect": expect_of(actual)}
    for k, e in enumerate(entries):
        if e.get("id") == hid:
            entries[k] = entry
            break
    else:
        entries.append(entry)
    index.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    mark(rec, actual, src)
    rec["added"] = hid
    _save_meta(src, rec)
    return hid


def play(path):
    try:
        import winsound
        winsound.PlaySound(str(path), winsound.SND_FILENAME)
    except ImportError:
        print(f"（這台電腦沒辦法直接播放，請自己打開 {path}）")


def show(rec, k, n):
    print(f"\n[{k}/{n}] {rec['id']}　{rec.get('time', '')}　{rec.get('mode')}／{rec.get('step')}　{LABEL_TEXT.get(rec.get('label'), rec.get('label'))}")
    print(f"  辨識：{rec.get('text') or '（沒聽到）'}　狀態：{rec.get('status')}")
    if rec.get("actual"):
        print(f"  已改正：{rec['actual']}" + (f"（已加入測試 {rec['added']}）" if rec.get("added") else ""))


def review(recs, src):
    n = len(recs)
    for k, rec in enumerate(recs, 1):
        show(rec, k, n)
        wav = Path(src) / f"{rec['id']}.wav"
        while True:
            play(wav)
            cmd = input("  Enter 繼續／r 再聽一次／q 結束：").strip().lower()
            if cmd == "q":
                return
            if cmd != "r":
                break
        actual = input(f"  實際說的句子（直接 Enter = 辨識正確「{rec.get('text') or ''}」）：").strip() or (rec.get("text") or "")
        if not actual:
            print("  沒有句子，略過。")
            mark(rec, "", src)
            continue
        if input("  加入測試？(y/N)：").strip().lower() == "y":
            hid = add_to_tests(rec, actual, src)
            print(f"  已加入 data/human/clip_{hid}.wav")
        else:
            mark(rec, actual, src)


def main():
    ap = argparse.ArgumentParser(description="整理開發者版本存下來的錄音")
    ap.add_argument("--list", action="store_true", help="只列出錄音")
    ap.add_argument("--all", action="store_true", help="連已經看過的也再看一次")
    ap.add_argument("--dir", default=str(DEV_DIR), help="錄音資料夾（預設 data/dev_recordings）")
    args = ap.parse_args()
    recs = list_recordings(args.dir)
    if not recs:
        print(f"{args.dir} 裡沒有錄音。用 python app.py --dev 開啟開發者版本，講幾句話就會存下來。")
        return
    if args.list:
        for k, r in enumerate(recs, 1):
            show(r, k, len(recs))
        return
    todo = recs if args.all else [r for r in recs if not r.get("reviewed")]
    print(f"共 {len(recs)} 筆，還沒看過 {len(todo)} 筆。")
    review(todo, args.dir)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
