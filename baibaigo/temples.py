"""廟宇資料：內政部寺廟登記資料（data.gov.tw 8203）。

data/temples.json 由 tools/build_temples.py 從 https://religion.moi.gov.tw/Report/temple.xml 產生。
配祀只收人工查證過、附來源的資料（data/secondary_deities.json）。
"""
import json
import math
import re
from functools import lru_cache

from .config import DATA, SERVICE_COUNTY, SERVICE_TOWNS, SOURCE_TEMPLES

DEITY_KEYWORDS = {
    "媽祖": ["天上聖母", "媽祖", "天后", "聖母"],
    "月老": ["月下老人", "月老"],
    "文昌": ["文昌"],
    "土地公": ["福德", "土地公", "財神"],
    "保生大帝": ["保生大帝", "大道公", "吳真人"],
    "玄天上帝": ["玄天上帝", "上帝公", "真武大帝", "北極"],
    "觀音佛祖": ["觀音", "觀世音", "佛祖", "釋迦", "牟尼", "三聖佛"],
    "王爺千歲": ["王爺", "千歲", "代王"],
    "三山國王": ["三山國王"],
    "三官大帝": ["三官大帝"],
}
# 首頁的分類按鈕（順序就是畫面上的順序）；「其他」= 不屬於上面任何一類
CATEGORIES = [
    ("媽祖", "媽祖"), ("土地公", "土地公"), ("保生大帝", "保生大帝"), ("玄天上帝", "上帝公"),
    ("觀音佛祖", "觀音佛祖"), ("王爺千歲", "王爺千歲"), ("三山國王", "三山國王"), ("三官大帝", "三官大帝"),
    ("月老", "月老（求姻緣）"), ("文昌", "文昌（考試讀書）"), ("其他", "其他神明"),
]
# 「聖母」太寬（例如順天聖母、瑤池金母不是媽祖），媽祖另外排除這些
NOT_MAZU = ["順天聖母", "註生", "地母", "金母", "王母"]

_PREFIX = re.compile(r"^(財團法人)?(台灣省|臺灣省)?(嘉義縣)?")


def short_name(official, address):
    """「財團法人台灣省嘉義縣新港奉天宮」→「新港奉天宮」；太短的名字前面加上村里。"""
    name = _PREFIX.sub("", official).replace("民雄鄉", "民雄").replace("新港鄉", "新港")
    return name or official


def deity_match(deity_text, deity):
    text = deity_text or ""
    if deity == "其他":
        return not any(deity_match(text, d) for d in DEITY_KEYWORDS)
    if not any(k in text for k in DEITY_KEYWORDS[deity]):
        return False
    if deity == "媽祖" and not any(k in text for k in ["天上聖母", "媽祖", "天后"]):
        return not any(k in text for k in NOT_MAZU)
    return True


def categories():
    """分類按鈕：[{id, label, count}]，count = 當地主祀加配祀有這位神明的廟數。"""
    local = local_temples()
    out = []
    for key, label in CATEGORIES:
        n = sum(1 for t in local if deity_match(t["deity"], key)
                or (key != "其他" and any(deity_match(d["name"], key) for d in t["secondary_deities"])))
        out.append({"id": key, "label": label, "count": n})
    return out


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


@lru_cache(maxsize=1)
def all_temples():
    rows = json.loads((DATA / "temples.json").read_text(encoding="utf-8"))
    secondary = {}
    path = DATA / "secondary_deities.json"
    if path.exists():
        for item in json.loads(path.read_text(encoding="utf-8")):
            secondary.setdefault(item["temple_id"], []).append({"name": item["deity"], "source": item["source"]})
    out = []
    for r in rows:
        if r["lat"] is None:
            continue
        local = r["county"] == SERVICE_COUNTY and any(t in r["address"] for t in SERVICE_TOWNS)
        out.append({
            "id": r["id"],
            "name": short_name(r["name"], r["address"]),
            "official_name": r["name"],
            "deity": r["deity"],
            "secondary_deities": secondary.get(r["id"], []),
            "address": r["address"],
            "county": r["county"],
            "lat": r["lat"],
            "lon": r["lon"],
            "local": local,
            "source": SOURCE_TEMPLES,
        })
    return out


@lru_cache(maxsize=1)
def local_temples():
    return [t for t in all_temples() if t["local"]]


def by_id(temple_id):
    return next((t for t in all_temples() if t["id"] == temple_id), None)


def public(t):
    """回傳給前端的欄位。"""
    return {k: t[k] for k in ("id", "name", "deity", "secondary_deities", "address", "lat", "lon", "source")}


# ---------- 廟名比對 ----------

def _core(name):
    """去掉地名前綴的核心名稱：「新港奉天宮」→「奉天宮」。"""
    return re.sub(r"^(民雄|新港)", "", name)


def find_in_text(text):
    """在一句話裡找當地廟名，回傳 (temple, 比對到的名稱) 或 (None, None)。"""
    best = None
    for t in local_temples():
        core = _core(t["name"])
        if len(core) < 3 or core not in text:
            continue
        score = len(core) + (5 if t["name"] != core and t["name"][:2] in text else 0)
        if best is None or score > best[0]:
            best = (score, t)
    return (best[1], best[1]["name"]) if best else (None, None)


def resolve_name(name, lat, lon):
    """把意圖裡的廟名對到一間廟；同名時取離起點最近的。"""
    if not name:
        return None
    exact = [t for t in local_temples() if t["name"] == name or t["official_name"] == name]
    if not exact:
        core = _core(name)
        exact = [t for t in local_temples() if core and (core in t["name"] or t["name"] in name)]
        place = name[:2] if name[:2] in ("民雄", "新港") else None
        if place:
            exact = [t for t in exact if place in t["name"] or place[:2] + "鄉" in t["address"]] or exact
    if not exact:
        return None
    return min(exact, key=lambda t: haversine_km(lat, lon, t["lat"], t["lon"]))
