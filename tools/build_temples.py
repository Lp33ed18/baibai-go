"""從內政部寺廟登記資料產生 data/temples.json。

來源：data.gov.tw 資料集 8203，https://religion.moi.gov.tw/Report/temple.xml
授權：政府資料開放授權條款第 1 版

用法：python tools/build_temples.py [temple.xml]（不給檔案就直接下載）
只保留推薦會用到的欄位（不含電話與負責人）。
"""
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

URL = "https://religion.moi.gov.tw/Report/temple.xml"
OUT = Path(__file__).resolve().parent.parent / "data" / "temples.json"


def to_float(s):
    try:
        return round(float(s), 6)
    except (TypeError, ValueError):
        return None


def main():
    if len(sys.argv) > 1:
        raw = Path(sys.argv[1]).read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=120) as r:
            raw = r.read()
    root = ET.fromstring(raw)
    rows = []
    for item in root:
        d = {c.tag: (c.text or "").strip() for c in item}
        lat, lon = to_float(d.get("WGS84Y")), to_float(d.get("WGS84X"))
        if lat is not None and not (21 < lat < 27 and 118 < lon < 123):
            lat = lon = None
        rows.append({"id": d.get("編號"), "name": d.get("寺廟名稱"), "deity": d.get("主祀神祇"),
                     "county": d.get("行政區"), "address": d.get("地址"), "religion": d.get("教別"),
                     "lat": lat, "lon": lon})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"寫入 {OUT}：{len(rows)} 筆，有座標 {sum(r['lat'] is not None for r in rows)} 筆")


if __name__ == "__main__":
    main()
