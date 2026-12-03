"""從 TDX 下載服務範圍內的公車路線、停靠順序與班表，存成 data/transit_offline.json（離線時刻表）。

用法：python tools/build_transit.py（需要專案根目錄 .env 的 TDX_CLIENT_ID、TDX_CLIENT_SECRET）
班表含一週每天的班次（days 七碼：星期一到日）；資料來源：交通部 TDX 運輸資料流通服務。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from baibaigo import tdx  # noqa: E402
from baibaigo.transit import OFFLINE, fetch_network  # noqa: E402


def main():
    if not tdx.has_keys():
        sys.exit("請先在 .env 填 TDX_CLIENT_ID、TDX_CLIENT_SECRET")
    data = fetch_network()
    data["routes"] = [r for r in data["routes"] if r["trips"]]
    data["note"] = f"離線時刻表（{data['fetched']} 下載，含一週班次）；實際班次以客運公告為準。"
    OFFLINE.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"寫入 {OFFLINE}：{len(data['routes'])} 條路線（含班次），{OFFLINE.stat().st_size // 1024} KB")
    for r in data["routes"]:
        print(f"  {r['name']}（{r['area_name']}，方向 {r['direction']}）{len(r['stops'])} 站，{len(r['trips'])} 班")


if __name__ == "__main__":
    main()
