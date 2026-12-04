"""意圖擷取（規則式）：神明、廟名、行動狀況、步行上限、要不要坐公車。"""
import re

from . import temples, when
from .config import DEFAULT_MAX_WALK_MIN, SPEED_LIMITED, SPEED_NORMAL

DEITY_WORDS = [
    ("月老", ["月老", "月下老人", "姻緣", "求緣", "桃花", "對象"]),
    ("文昌", ["文昌", "考試", "讀書", "學業", "功名", "考運"]),
    ("土地公", ["土地公", "福德", "財神", "求財", "發財"]),
    ("媽祖", ["媽祖", "天上聖母", "天后"]),
    ("保生大帝", ["保生大帝", "大道公"]),
    ("玄天上帝", ["玄天上帝", "上帝公", "真武大帝"]),
    ("觀音佛祖", ["觀音", "觀世音", "佛祖"]),
    ("王爺千歲", ["王爺", "千歲"]),
    ("三山國王", ["三山國王"]),
    ("三官大帝", ["三官大帝"]),
]
LIMITED_WORDS = ["腳不好", "拐杖", "走不動", "膝蓋", "行動不便", "腳痛", "腳會痛", "腿不好", "走不快"]
NEAR_WORDS = ["不要太遠", "不要走太遠", "近一點", "近一些", "走不遠", "不要走太久", "附近就好"]
BUS_WORDS = ["公車", "客運", "坐車", "搭車", "巴士"]
TEMPLE_WORDS = ["拜", "廟", "宮", "寺", "神明", "參拜", "上香", "祈福", "求"]

LABEL_SPEED = {SPEED_LIMITED: "腳不好，走慢一點"}
# 長輩確認時的回答
NEXT_WORDS = ["換一間", "換一個", "換別間", "下一間", "別間", "其他間", "不要這間", "不要這個", "不是這間", "這間不要", "太遠"]
NO_WORDS = ["不對", "不是", "錯了", "說錯", "聽錯", "不要", "不用", "不行", "沒有"]
YES_WORDS = ["對", "是", "好", "沒錯", "可以", "走吧", "出發", "嗯", "OK", "ok", "要"]
# 問「有想去的嗎」之後，表示沒有特別想去哪
ANY_WORDS = ["沒有", "都可以", "隨便", "附近的就好", "附近就好", "不知道", "都好"]


def answer(text):
    """「對／不對／換一間」→ "yes"、"no"、"next" 或 None。"""
    t = re.sub(r"[\s，。！？,.!?]", "", text or "")
    if not t:
        return None
    if any(w in t for w in NEXT_WORDS):
        return "next"
    if any(w in t for w in NO_WORDS):
        return "no"
    if any(w in t for w in YES_WORDS) and len(t) <= 8:
        return "yes"
    return None


def parse(text, now=None):
    """回傳 {"status", "intent", "message", "answer"}；intent["when"] 是聽到的出發時間（when.parse）。"""
    t = re.sub(r"\s", "", text or "")
    intent = {"deity": None, "temple_name": None, "speed_factor": SPEED_NORMAL,
              "max_walk_min": None, "want_bus": False, "when": None}
    if not t:
        return {"status": "no_speech", "intent": intent, "answer": None,
                "message": "沒有聽到聲音，請再按一次，靠近一點說。"}
    intent["when"] = when.parse(t, now)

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

    ans = answer(t)
    # 只有時間（「今天」「明天八點」）不算聽懂要去拜拜；長輩模式在對話中途會自己接住只講時間的回答
    understood = (temple or intent["deity"] or intent["speed_factor"] != SPEED_NORMAL
                  or intent["max_walk_min"] or intent["want_bus"]
                  or any(w in t for w in TEMPLE_WORDS))
    # 沒說要去哪（沒有神明也沒有廟名）：狀態照舊（第 1 版要求「我想去拜拜」是 ok），網頁看 need_what 決定先問一次
    extra = {"need_what": not (intent["temple_name"] or intent["deity"]),
             "any_place": any(w in t for w in ANY_WORDS)}
    if not understood:
        return {"status": "not_understood", "intent": intent, "answer": ans, **extra,
                "message": "我聽不太懂，可以說「我想去拜拜」或「附近有拜媽祖的廟嗎」。"}
    return {"status": "ok", "intent": intent, "answer": ans, **extra,
            "message": "我聽到：" + "、".join(chips(intent)) + "。對嗎？"}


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
    w = intent.get("when")
    if w:
        out.append(w["label"] + ("出發" if not w.get("now") else ""))
    return out
