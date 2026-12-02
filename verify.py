"""拜拜 Go 總驗收。跑完印出 OK 才算完成。

用法：
  python verify.py                         一般驗收（①–⑥，不含交件項目）
  python verify.py --quick                 開發中快速檢查（跳過整批 CER 表與瀏覽器實測，永遠不會印 OK）
  python verify.py --final --pdf 交件.pdf  交件前驗收（另外檢查乾淨安裝、PDF、tag、手動清單）
  python verify.py --human                 真人驗證：用 data/human/ 的錄音產出辨識率報告（不影響 OK）

驗收條件與介面契約：docs/acceptance.md
"""
import argparse
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "build" / "verify" / "report.xml"

AREAS = [
    ("test_1_voice", "① 端到端語音流程"),
    ("test_2_route", "② 路線、海拔、地圖"),
    ("test_3_compare", "③ 處理前後比較頁"),
    ("test_4_nav", "④ GPS、導航、LINE"),
    ("test_5_transit", "⑤ 大眾運輸"),
    ("test_6_delivery", "⑥ README、PDF、交件"),
    ("test_ui", "瀏覽器實測（①③④）"),
]


def run_human():
    human = ROOT / "data" / "human"
    sentences = human / "sentences.json"
    if not sentences.exists():
        print(f"找不到 {sentences}：把真人錄音 clip_<id>.wav 和對應的 sentences.json 放進 data/human/")
        return 1
    out = ROOT / "build" / "eval" / "human.csv"
    return subprocess.call([sys.executable, str(ROOT / "tools" / "run_eval.py"), "--clips", str(human),
                            "--sentences", str(sentences), "--out", str(out)], cwd=ROOT)


# 每一區最少要跑到的測試數，避免測試檔被刪掉或改名後「零項失敗」就印 OK
_BASE = {"test_1_voice": 22, "test_2_route": 16, "test_3_compare": 4, "test_4_nav": 2,
         "test_5_transit": 4, "test_6_delivery": 4, "test_ui": 0}
MIN_TESTS = {
    "quick": _BASE,
    "normal": dict(_BASE, test_3_compare=5, test_ui=5),
    "final": dict(_BASE, test_3_compare=5, test_ui=5, test_6_delivery=8),
    "subset": {k: 0 for k in _BASE},  # -k 只跑一部分，不檢查數量（也不會印 OK）
}


def summarize(mode):
    tree = ET.parse(REPORT)
    stats = {mod: {"pass": 0, "fail": []} for mod, _ in AREAS}
    other = {"pass": 0, "fail": []}
    for case in tree.iter("testcase"):
        mod = (case.get("classname") or "").split(".")[-1]
        bucket = stats.get(mod, other)
        problem = next((c for c in case if c.tag in ("failure", "error", "skipped")), None)
        if problem is None:
            bucket["pass"] += 1
        else:
            msg = (problem.get("message") or problem.text or "").strip().splitlines()
            reason = "（被跳過）" if problem.tag == "skipped" else ""
            bucket["fail"].append(f"{case.get('name')}{reason}：{msg[0] if msg else ''}"[:220])
    total_fail = 0
    for mod, title in AREAS:
        s = stats[mod]
        ran = s["pass"] + len(s["fail"])
        need = MIN_TESTS[mode][mod]
        if ran < need:
            s["fail"].append(f"只跑了 {ran} 項，這一區至少要有 {need} 項（測試檔被刪或改名？）")
        if not ran and not need:
            continue
        mark = "通過" if not s["fail"] else f"未通過 {len(s['fail'])} 項"
        print(f"\n{title}：{s['pass']} 項通過，{mark}")
        for f in s["fail"]:
            print(f"   x {f}")
        total_fail += len(s["fail"])
    if other["fail"]:
        print("\n其他錯誤：")
        for f in other["fail"]:
            print(f"   x {f}")
        total_fail += len(other["fail"])
    return total_fail


def main():
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="拜拜 Go 總驗收")
    ap.add_argument("--final", action="store_true", help="交件前驗收")
    ap.add_argument("--pdf", help="交件 PDF 路徑（搭配 --final）")
    ap.add_argument("--quick", action="store_true", help="跳過慢的測試，只看進度")
    ap.add_argument("--human", action="store_true", help="真人驗證報告")
    ap.add_argument("-k", help="只跑名稱符合的測試（除錯用，不會印 OK）")
    args = ap.parse_args()

    if args.human:
        return run_human()

    if args.final:
        marks = None
    elif args.quick:
        marks = "not final and not slow and not ui"
    else:
        marks = "not final"

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={REPORT}", "-o", "junit_family=xunit1"]
    if marks:
        cmd += ["-m", marks]
    if args.k:
        cmd += ["-k", args.k]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    if args.pdf:
        env["BAIBAI_PDF"] = str(Path(args.pdf).resolve())

    print("執行驗收測試中…（第一次跑會下載模型、路網、地形，可能要十幾分鐘）")
    REPORT.unlink(missing_ok=True)
    code = subprocess.call(cmd, cwd=ROOT, env=env)
    if not REPORT.exists():
        print("\n驗收程式本身出錯，沒有產生報告。")
        return 1
    mode = "final" if args.final else "quick" if args.quick else "normal"
    fails = summarize("subset" if args.k else mode)

    print()
    if code == 0 and fails == 0 and not args.quick and not args.k:
        print("全部通過（含交件項目）。" if args.final else "全部通過（交件前記得再跑 --final）。")
        print(f"速度門檻：辨識 ≤ {os.environ.get('BAIBAI_MAX_VOICE_S', '30')} 秒，"
              f"回覆 ≤ {os.environ.get('BAIBAI_MAX_REPLY_S', '5')} 秒")
        print("OK")
        return 0
    if code == 0 and fails == 0:
        print("這次跑的都通過，但 --quick / -k 只跑了一部分，不算完成。")
        return 2
    print(f"未通過：{fails} 項。不是 OK。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
