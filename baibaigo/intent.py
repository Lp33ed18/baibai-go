"""意圖擷取（規則式）：神明、廟名、行動狀況、步行上限、要不要坐公車。"""
import re

from . import temples
from .config import DEFAULT_MAX_WALK_MIN, SPEED_LIMITED, SPEED_NORMAL

DEITY_WORDS = [
    ("月老", ["月老", "月下老人", "姻緣", "求緣", "桃花", "對象"]),
    ("文昌", ["文昌", "考試", "讀書", "學業", "功名", "考運"]),
    ("土地公", ["土地公", "福德", "財神", "求財", "發財"]),
    ("媽祖", ["媽祖", "天上聖母", "天后"]),
]
LIMITED_WORDS = ["腳不好", "拐杖", "走不動", "膝蓋", "行動不便", "腳痛", "腳會痛", "腿不好", "走不快"]
NEAR_WORDS = ["不要太遠", "不要走太遠", "近一點", "近一些", "走不遠", "不要走太久", "附近就好"]
BUS_WORDS = ["公車", "客運", "坐車", "搭車", "巴士"]
TEMPLE_WORDS = ["拜", "廟", "宮", "寺", "神明", "參拜", "上香", "祈福", "求"]

LABEL_SPEED = {SPEED_LIMITED: "腳不好，走慢一點"}


def parse(text):
    """回傳 {"status", "intent", "message"}。"""
    t = re.sub(r"\s", "", text or "")
    intent = {"deity": None, "temple_name": None, "speed_factor": SPEED_NORMAL,
              "max_walk_min": None, "want_bus": False}
    if not t:
        return {"status": "no_speech", "intent": intent, "message": "沒有聽到聲音，請再按一次，靠近一點說。"}

    temple, name = temples.find_in_text(t)
    if temple:
        intent["temple_name"] = name
    for deity, words in DEITY_WORDS:
        if any(w in t for w in words):
            intent["deity"] = deity
            break
    if any(w in t for w in LIMITED_WORDS):
        intent["speed_factor"] = SPEED_LIMITED
    if any(w in t for w in NEAR_WORDS):
        intent["max_walk_min"] = DEFAULT_MAX_WALK_MIN
    if any(w in t for w in BUS_WORDS):
        intent["want_bus"] = True

    understood = (temple or intent["deity"] or intent["speed_factor"] != SPEED_NORMAL
                  or intent["max_walk_min"] or intent["want_bus"] or any(w in t for w in TEMPLE_WORDS))
    if not understood:
        return {"status": "not_understood", "intent": intent,
                "message": "我聽不太懂，可以說「我想去拜拜」或「附近有拜媽祖的廟嗎」。"}
    return {"status": "ok", "intent": intent, "message": "我聽到：" + "、".join(chips(intent)) + "。對嗎？"}


def chips(intent):
    """確認畫面上顯示的條件。"""
    out = []
    if intent.get("temple_name"):
        out.append(intent["temple_name"])
    if intent.get("deity"):
        out.append("拜" + intent["deity"])
    if not out:
        out.append("找附近的廟")
    if intent.get("speed_factor") == SPEED_LIMITED:
        out.append("腳不好，走慢一點")
    if intent.get("max_walk_min"):
        out.append(f"走路 {intent['max_walk_min']} 分鐘內")
    if intent.get("want_bus"):
        out.append("坐公車")
    return out
