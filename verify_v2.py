"""拜拜 Go 第 2 版驗收。跑完印出 OK 才算通過（第 1 版的 verify.py 也要印出 OK）。

用法：
  python verify_v2.py           第 2 版驗收
  python verify_v2.py --quick   跳過瀏覽器實測與整批 CER（永遠不會印 OK）
  python verify_v2.py -k 名稱   只跑名稱符合的測試（除錯用，不會印 OK）

驗收條件與介面契約：docs/acceptance_v2.md
"""
import argparse
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "build" / "verify_v2" / "report.xml"
HUMAN_REPORT = ROOT / "build" / "eval" / "human_v2.json"

AREAS = [
    ("test_v2_1_route", "1 火車站繞路與起點接路"),
    ("test_v2_2_gps", "2 GPS 不會自己換路線"),
    ("test_v2_3_refresh", "3 換起點即時更新"),
    ("test_v2_4_simclick", "4 模擬中點地圖"),
    ("test_v2_5_voice_profile", "5 再聽一次與海拔位置"),
    ("test_v2_6_depart", "6 出發時間"),
    ("test_v2_7_busdetail", "7 公車詳細頁與即時動態"),
    ("test_v2_8_trip", "8 搭公車帶路"),
    ("test_v2_9_audio", "9 依雜訊調整前處理與錯字修正"),
    ("test_v2_10_elder", "10 長輩說話模式與推薦出發時間"),
    ("test_v2_11_ux", "11 操作改善（推薦時間、改出發地點、走路／搭車選擇、切語音、分頁圖示）"),
    ("test_v2_12_ask", "12 自己按結束錄音、沒說去哪先問"),
    ("test_v2_13_slots", "13 長輩模式地點時間分開記、確認只留按鈕"),
    ("test_v2_14_dev", "14 開發者版本（存錄音、整理工具）"),
    ("test_v2_15_names", "15 只講廟名的一部分也找得到"),
    ("test_v2_16_sound", "16 廟名聽成同音字也找得到（拼音比對）"),
    ("test_v2_17_bus_advice", "17 走路還是搭公車的建議（幾點出門、太遠請家人載）"),
    ("test_v2_18_far", "18 服務範圍外的廟（請家人載、Google 地圖）"),
    ("test_v2_19_prev", "19 長輩模式回上一間"),
    ("test_v2_20_family", "20 走路太遠又沒有公車（請家人載、Google 地圖）"),
    ("test_v2_report", "真人錄音報告（不算通過或失敗）"),
]

# 每一區最少要跑到的測試數，避免測試被刪掉或改名後「零項失敗」就印 OK
_NORMAL = {"test_v2_1_route": 4, "test_v2_2_gps": 3, "test_v2_3_refresh": 2, "test_v2_4_simclick": 2,
           "test_v2_5_voice_profile": 4, "test_v2_6_depart": 5, "test_v2_7_busdetail": 6, "test_v2_8_trip": 6,
           "test_v2_9_audio": 3, "test_v2_10_elder": 8, "test_v2_11_ux": 18, "test_v2_12_ask": 10, "test_v2_13_slots": 7, "test_v2_14_dev": 10, "test_v2_15_names": 6, "test_v2_16_sound": 10, "test_v2_17_bus_advice": 8, "test_v2_18_far": 3, "test_v2_19_prev": 2, "test_v2_20_family": 3,
           "test_v2_report": 1}
MIN_TESTS = {
    "normal": _NORMAL,
    "quick": dict(_NORMAL, test_v2_2_gps=2, test_v2_3_refresh=0, test_v2_4_simclick=0, test_v2_5_voice_profile=1,
                  test_v2_6_depart=4, test_v2_7_busdetail=5, test_v2_8_trip=5, test_v2_9_audio=1,
                  test_v2_10_elder=5, test_v2_11_ux=10, test_v2_12_ask=2, test_v2_13_slots=0, test_v2_14_dev=8, test_v2_15_names=4, test_v2_16_sound=10, test_v2_17_bus_advice=6, test_v2_18_far=1, test_v2_19_prev=0, test_v2_20_family=0),
    "subset": {k: 0 for k in _NORMAL},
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
            s["fail"].append(f"只跑了 {ran} 項，這一區至少要有 {need} 項（測試被刪或改名？）")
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


def print_human_report():
    if not HUMAN_REPORT.exists():
        return
    data = json.loads(HUMAN_REPORT.read_text(encoding="utf-8"))
    if not data.get("groups"):
        print("\n真人錄音報告：data/human/ 沒有錄音，略過。")
        return
    print("\n真人錄音報告（只報數字，不影響 OK）：")
    for g in data["groups"]:
        print(f"   {g['name']}：{g['n']} 句，CER {g['cer']:.3f}，意圖正確 {g['intent_ok']}/{g['n']}，"
              f"最久 {g['max_s']:.1f} 秒")
    print(f"   逐句結果：{data['csv']}")


def main():
    sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="拜拜 Go 第 2 版驗收")
    ap.add_argument("--quick", action="store_true", help="跳過瀏覽器實測與整批 CER")
    ap.add_argument("-k", help="只跑名稱符合的測試（除錯用，不會印 OK）")
    args = ap.parse_args()

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pytest", "tests_v2", "-q", "-p", "no:cacheprovider", f"--junitxml={REPORT}",
           "-o", "junit_family=xunit1"]
    if args.quick:
        cmd += ["-m", "not slow and not ui"]
    if args.k:
        cmd += ["-k", args.k]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

    print("執行第 2 版驗收測試中…")
    REPORT.unlink(missing_ok=True)
    HUMAN_REPORT.unlink(missing_ok=True)
    code = subprocess.call(cmd, cwd=ROOT, env=env)
    if not REPORT.exists():
        print("\n驗收程式本身出錯，沒有產生報告。")
        return 1
    fails = summarize("subset" if args.k else "quick" if args.quick else "normal")
    print_human_report()

    print()
    if code == 0 and fails == 0 and not args.quick and not args.k:
        print("第 2 版全部通過（第 1 版也要跑 python verify.py 印出 OK）。")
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
