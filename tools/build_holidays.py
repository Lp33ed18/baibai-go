"""下載行政院人事行政總處的「中華民國政府行政機關辦公日曆表」，存成 data/holidays.json。

用法：python tools/build_holidays.py
資料來源：政府資料開放平臺 https://data.gov.tw/dataset/14718（政府資料開放授權條款第 1 版）
只留「放假而且有備註」的日子（國定假日、春節、補假、調整放假），一般週末不列。
"""
import csv
import io
import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "holidays.json"
SOURCES = {  # 民國 115 年 = 2026、116 年 = 2027
    2026: "https://www.dgpa.gov.tw/FileConversion?filename=dgpa/files/202506/a52331bd-a189-466b-b0f0-cae3062bbf74.csv&nfix=&name=115.csv",
    2027: "https://www.dgpa.gov.tw/FileConversion?filename=dgpa/files/202607/f538b1ff-ba60-4c63-9477-10db8e6612d1.csv&nfix=&name=116.csv",
}


def decode(b):
    for enc in ("utf-8-sig", "cp950"):
        try:
            text = b.decode(enc)
            if "放假" in text or "備註" in text:
                return text
        except UnicodeDecodeError:
            continue
    sys.exit("看不懂日曆表的編碼")


def main():
    days = {}
    for year, url in SOURCES.items():
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        rows = list(csv.reader(io.StringIO(decode(r.content))))
        for row in rows[1:]:
            if len(row) < 4:
                continue
            date, _, off, note = (x.strip() for x in row[:4])
            if off == "2" and note:
                days[f"{date[:4]}-{date[4:6]}-{date[6:8]}"] = note
        print(f"{year}：{sum(1 for d in days if d.startswith(str(year)))} 天放假日")
    OUT.write_text(json.dumps({"source": "行政院人事行政總處 中華民國政府行政機關辦公日曆表（data.gov.tw 14718，政府資料開放授權條款第 1 版）",
                               "days": days}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"寫入 {OUT}")


if __name__ == "__main__":
    main()
