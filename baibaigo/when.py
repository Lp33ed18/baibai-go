"""聽懂長輩說的出發時間：「明天早上七點」「12月5號七點半」「5號」「禮拜天下午兩點」「現在」。

規則（docs/acceptance_v2.md 第 10 節）：
- 有月有日：照用；那天已經過了就算明年。只有「幾號」：取最近一個還沒過的那天（這個月沒過用這個月，過了用下個月）。
- 禮拜幾：最近一個還沒過的（今天就是那天就算今天）。今天／明天／後天／大後天照字面。
- 幾點沒講早上下午：7～11 點算早上、12 點算中午、1～6 點算下午。
- 只講幾點沒講哪天：今天還沒過就算今天，過了就算明天。只講哪天沒講幾點：need_time，之後推薦出發時間。
- 一律回傳完整日期加星期幾的 label，確認時唸出來；放假日加上口語提醒。
"""
import json
import re
from datetime import datetime, timedelta
from functools import lru_cache

from .config import DATA
from .transit import TZ

WEEK = "一二三四五六日"
_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
NOW_WORDS = ["現在", "馬上", "等一下", "等下", "待會", "立刻", "趕快"]


@lru_cache(maxsize=1)
def holidays():
    path = DATA / "holidays.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("days", {})


def _cn_number(s):
    """國字數字（到九十九）→ 整數：「十二」12、「二十五」25、「兩」2。"""
    if "十" in s:
        a, _, b = s.partition("十")
        return (_CN.get(a, 1) if a else 1) * 10 + (_CN.get(b, 0) if b else 0)
    n = 0
    for ch in s:
        n = n * 10 + _CN[ch]
    return n


def normalize(text):
    """把國字數字換成阿拉伯數字（只給時間解析用，不改原句）；「禮拜天」「星期日」→「禮拜7」。"""
    t = re.sub(r"\s", "", text or "")
    t = re.sub(r"(禮拜|星期|週|周)(天|日)", lambda m: m.group(1) + "7|", t)
    # 星期幾先換，免得「禮拜三九點」的「三九」被當成 39
    t = re.sub(r"(禮拜|星期|週|周)([一二三四五六])", lambda m: m.group(1) + str(_CN[m.group(2)]) + "|", t)
    t = re.sub(r"[零〇一二兩三四五六七八九十]+", lambda m: str(_cn_number(m.group())), t)
    return t.replace("：", ":")


def _period(t):
    if re.search(r"凌晨", t):
        return "night"
    if re.search(r"早上|上午|清晨|一早|早晨", t):
        return "am"
    if "中午" in t:
        return "noon"
    if re.search(r"下午|午後", t):
        return "pm"
    if re.search(r"晚上|傍晚|晚間", t):
        return "eve"
    return None


def _hour(h, period):
    if period in ("am", "night"):
        return 0 if h == 12 else h
    if period == "noon":
        return 12 if h in (11, 12) else (h + 12 if h < 6 else h)
    if period in ("pm", "eve"):
        return h + 12 if h < 12 else h
    if 7 <= h <= 11:
        return h
    if 1 <= h <= 6:
        return h + 12
    return h  # 12、13～23、0


def parse(text, now=None):
    """回傳 None（沒講時間）或 dict：now、date、time、depart_at、need_time、label、holiday、holiday_note。"""
    now = now or datetime.now(TZ)
    t = normalize(text)
    today = now.date()
    date = None
    m = re.search(r"(\d{1,2})月(\d{1,2})(號|日)", t)
    if m:
        mo, d = int(m.group(1)), int(m.group(2))
        try:
            date = today.replace(month=mo, day=d)
            if date < today:
                date = date.replace(year=today.year + 1)
        except ValueError:
            date = None
    if date is None:
        m = re.search(r"(?<![\d月])(\d{1,2})(號|日)(?!本)", t)
        if m:
            d = int(m.group(1))
            y, mo = today.year, today.month
            for _ in range(3):
                try:
                    cand = today.replace(year=y, month=mo, day=d)
                    if cand >= today:
                        date = cand
                        break
                except ValueError:
                    pass
                y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    if date is None:
        for word, k in (("大後天", 3), ("後天", 2), ("明天", 1), ("今天", 0)):
            if word in t:
                date = today + timedelta(days=k)
                break
    if date is None:
        m = re.search(r"(下個?)?(禮拜|星期|週|周)([1-7])", t)
        if m:
            wd = int(m.group(3)) - 1
            if m.group(1):  # 下禮拜三 = 下一週（從下週一算）的星期三
                date = today + timedelta(days=7 - today.weekday() + wd)
            else:
                date = today + timedelta(days=(wd - today.weekday()) % 7)

    period = _period(t)
    hh = mm = None
    m = re.search(r"(\d{1,2})(點|時|:)(半|(\d{1,2})分?)?", t)
    if m:
        h = int(m.group(1))
        if h <= 24:
            hh = _hour(h, period) % 24
            mm = 30 if m.group(3) == "半" else int(m.group(4)) if m.group(4) else 0
            mm = min(mm, 59)
    elif period == "noon":
        hh, mm = 12, 0

    is_now = any(w in t for w in NOW_WORDS) and date is None and hh is None
    if date is None and hh is None and not is_now:
        return None
    if is_now:
        return {"now": True, "date": today.isoformat(), "time": now.strftime("%H:%M"), "depart_at": None,
                "need_time": False, "label": label(now, today, now_flag=True), "holiday": None, "holiday_note": None}
    if hh is not None and date is None:
        date = today
        if (hh, mm) <= (now.hour, now.minute):
            date = today + timedelta(days=1)
    out = {"now": False, "date": date.isoformat(), "time": None, "depart_at": None, "need_time": hh is None}
    dt = None
    if hh is not None:
        dt = datetime(date.year, date.month, date.day, hh, mm, tzinfo=TZ)
        out["time"] = f"{hh:02d}:{mm:02d}"
        out["depart_at"] = f"{date.isoformat()}T{hh:02d}:{mm:02d}"
    out["label"] = label(now, date, dt)
    out.update(holiday_info(date))
    return out


def holiday_info(date):
    name = holidays().get(date.isoformat())
    note = None
    if name:
        note = (f"{date.month}月{date.day}號是{name}，放假喔！公車那天不一定照平常開，"
                f"出門前要記得查一下客運公告有沒有開車喔。")
    return {"holiday": name, "holiday_note": note}


def clock_text(h, m):
    if h < 5:
        p = "凌晨"
    elif h < 11:
        p = "早上"
    elif h < 13:
        p = "中午"
    elif h < 18:
        p = "下午"
    else:
        p = "晚上"
    h12 = h if h <= 12 else h - 12
    return f"{p}{h12}點" + ("半" if m == 30 else f"{m}分" if m else "")


def label(now, date, dt=None, now_flag=False):
    """「明天（12月4號星期五）早上7點」；一定有星期幾。"""
    day = f"{date.month}月{date.day}號星期{WEEK[date.weekday()]}"
    rel = {0: "今天", 1: "明天", 2: "後天"}.get((date - now.date()).days)
    head = f"{rel}（{day}）" if rel else day
    if now_flag:
        return f"現在出發，{head}{clock_text(now.hour, now.minute)}"
    return head + (clock_text(dt.hour, dt.minute) if dt else "")
