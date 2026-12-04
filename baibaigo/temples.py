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


_SUFFIX = re.compile(r"(廟|宮|寺|殿|堂|壇|亭|祠|院|府|館|巖|岩|宇)$")
# 只講廟名一部分時，這些字不算廟名（是神明、時間或一般用語；例如「福德」是土地公，不是某一間廟）
_NOT_NAME = ["王爺", "千歲", "觀音", "保生", "三官", "福德", "土地", "媽祖", "天后", "聖母", "上帝", "玄天", "大道",
             "佛祖", "文昌", "月老", "財神", "明天", "今天", "後天", "早上", "中午", "下午", "晚上", "現在", "附近",
             "拜拜", "沒有", "可以", "不要", "一間"]


def _stem(name):
    """「民雄五穀王廟」→「五穀王」：去掉地名前綴和廟、宮、寺等字。"""
    return _SUFFIX.sub("", _core(name))


def _is_name_part(part):
    words = _NOT_NAME + [k for ks in DEITY_KEYWORDS.values() for k in ks]
    return not any(part in w or w in part for w in words)


def find_in_text(text):
    """在一句話裡找當地廟名，回傳 (temple, 比對到的名稱) 或 (None, None)。

    先比整個廟名；比不到時，廟名（去掉地名和廟、宮…）的前面至少 2 個字出現在句子裡、
    而且只有一個廟名符合（同名的廟之後依起點取最近的），也算（「五穀」→ 五穀王廟）。"""
    best = None
    for t in local_temples():
        core = _core(t["name"])
        if len(core) < 3 or core not in text:
            continue
        score = len(core) + (5 if t["name"] != core and t["name"][:2] in text else 0)
        if best is None or score > best[0]:
            best = (score, t)
    if best:
        return best[1], best[1]["name"]
    hits = {}   # 比到的字數 → {廟名: 廟}
    for t in local_temples():
        stem = _stem(t["name"])
        k = next((n for n in range(len(stem), 1, -1) if stem[:n] in text and _is_name_part(stem[:n])), 0)
        if k:
            hits.setdefault(k, {}).setdefault(t["name"], t)
    if not hits:
        return _find_by_sound(text)
    names = hits[max(hits)]
    if len(names) != 1:   # 好幾間不同的廟都對得上：不猜
        return None, None
    t = next(iter(names.values()))
    return t, t["name"]


# ---------- 用拼音比廟名（語音辨識把廟名聽成同音字：「五穀王」→「武古王」「無辜」） ----------

_INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "r", "z", "c", "s",
             "y", "w")


def _pinyin(s):
    from pypinyin import lazy_pinyin
    return lazy_pinyin(s)


def _final(syl):
    return next((syl[len(i):] for i in _INITIALS if syl.startswith(i)), syl)


def _sound_score(a, b):
    """兩串拼音一個一個比：一樣 1 分，只有韻母一樣 0.5 分。"""
    return sum(1 if x == y else 0.5 if _final(x) == _final(y) else 0 for x, y in zip(a, b))


@lru_cache(maxsize=1)
def _sound_names():
    """[(廟名, 廟, 字數 n, 前 n 個字的拼音)]：每間廟名（去掉地名和廟、宮…）的各種長度前綴（至少 2 個字）。"""
    out = []
    for t in local_temples():
        stem = _stem(t["name"])
        py = _pinyin(stem)
        if len(py) != len(stem):   # 名字裡有不是中文的字：不用拼音比
            continue
        for n in range(len(stem), 1, -1):
            if _is_name_part(stem[:n]):
                out.append((t["name"], t, n, py[:n]))
    return out


def _find_by_sound(text):
    """字面比不到時用拼音比：3 個音以上最多差半分（例如聲母不同、韻母一樣），2 個音要完全一樣。
    最接近的有好幾個不同的廟名就不猜；句子裡對到的那幾個字是神明、時間、一般用語就不算。"""
    best, names = None, {}
    for run in re.findall(r"[一-鿿]+", text or ""):
        py = _pinyin(run)
        if len(py) != len(run):
            continue
        for name, t, n, want in _sound_names():
            for i in range(len(run) - n + 1):
                score = _sound_score(py[i:i + n], want)
                if score < (n if n == 2 else n - 0.5) or not _is_name_part(run[i:i + n]):
                    continue
                key = (n, score)
                if best is None or key > best:
                    best, names = key, {name: t}
                elif key == best:
                    names.setdefault(name, t)
    if len(names) != 1:
        return None, None
    t = next(iter(names.values()))
    return t, t["name"]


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
