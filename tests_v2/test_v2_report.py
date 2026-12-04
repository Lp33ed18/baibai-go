"""真人錄音報告：把 data/human/ 的錄音送進完整的語音流程（/api/voice），統計 CER 與意圖正確率。

只報數字、不算通過或失敗（除非程式本身出錯）。沒有錄音就略過。
結果寫到 build/eval/human_v2.json 與 build/eval/human_v2.csv，verify_v2.py 會印出摘要。
"""
import csv
import json
import time

from conftest import ROOT

HUMAN = ROOT / "data" / "human"
OUT_JSON = ROOT / "build" / "eval" / "human_v2.json"
OUT_CSV = ROOT / "build" / "eval" / "human_v2.csv"


def cer(ref, hyp):
    import re
    norm = lambda s: re.sub(r"[^\w]|_", "", s or "")  # noqa: E731
    ref, hyp = norm(ref), norm(hyp)
    d = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, hc in enumerate(hyp, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rc != hc))
    return d[len(hyp)] / max(1, len(ref))


def intent_errors(it, e):
    errs = []
    if it.get("deity") != e["deity"]:
        errs.append(f"神明={it.get('deity')}")
    name = it.get("temple_name")
    want = e["temple_name_contains"]
    if (want is None and name) or (want and not (name and want in name)):
        errs.append(f"廟名={name}")
    if abs(float(it.get("speed_factor", 0)) - e["speed_factor"]) > 1e-6:
        errs.append(f"速度={it.get('speed_factor')}")
    if (it.get("max_walk_min") is not None) != e["max_walk_min_set"]:
        errs.append("不要太遠")
    if bool(it.get("want_bus")) != e["want_bus"]:
        errs.append("公車")
    return errs


GROUPS = ["國語（安靜、穩定雜訊）", "國語（電風扇）", "台語", "開發者錄音"]


def group_of(s):
    if s.get("source") == "dev":   # tools/review_dev.py 從開發者版本的錄音加進來的
        return "開發者錄音"
    if s.get("lang") == "nan":
        return "台語"
    n = int(s["id"][1:]) if s["id"][1:].isdigit() else 0
    return "國語（安靜、穩定雜訊）" if n <= 8 else "國語（電風扇）"


def test_human_report(app):
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    index = HUMAN / "sentences.json"
    if not index.exists():
        OUT_JSON.write_text(json.dumps({"groups": [], "csv": None}, ensure_ascii=False), encoding="utf-8")
        return
    rows = []
    for s in json.loads(index.read_text(encoding="utf-8")):
        clip = HUMAN / f"clip_{s['id']}.wav"
        if not clip.exists():
            continue
        t0 = time.time()
        r = app.voice(clip)
        dt = time.time() - t0
        assert r.status_code == 200, f"{s['id']}：/api/voice 回 {r.status_code}"
        d = r.json()
        errs = intent_errors(d.get("intent") or {}, s["expect"]) if d.get("status") == "ok" else [d.get("status")]
        rows.append({"id": s["id"], "group": group_of(s), "reference": s["text"], "said": s.get("say", s["text"]),
                     "text": d.get("text", ""), "cer": round(cer(s["text"], d.get("text", "")), 4),
                     "status": d.get("status"), "intent_ok": not errs, "intent_errors": "、".join(map(str, errs)),
                     "seconds": round(dt, 2)})
    with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["id"])
        w.writeheader()
        w.writerows(rows)
    groups = []
    for name in GROUPS:
        sub = [r for r in rows if r["group"] == name]
        if sub:
            groups.append({"name": name, "n": len(sub), "cer": sum(r["cer"] for r in sub) / len(sub),
                           "intent_ok": sum(r["intent_ok"] for r in sub), "max_s": max(r["seconds"] for r in sub)})
    OUT_JSON.write_text(json.dumps({"groups": groups, "csv": str(OUT_CSV.relative_to(ROOT))}, ensure_ascii=False, indent=1),
                        encoding="utf-8")
