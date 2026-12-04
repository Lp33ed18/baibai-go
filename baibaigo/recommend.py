"""推薦：依意圖找廟，算步行路線並評分，取前 3 名。

找神明的順序：當地主祀 → 當地配祀（人工查證、附來源）→ 全台最近的主祀（可跨縣市）。
當地 = 嘉義縣民雄鄉、新港鄉（服務範圍）；範圍外的廟不算步行路線，改給直線距離與交通建議。
"""
from . import temples as T
from .config import CANDIDATES, LONG_WALK_MIN, SOURCE_OSM


def candidates(intent, lat, lon):
    """回傳 [(temple, match)]，依直線距離排序。"""
    if intent.get("temple_name"):
        t = T.resolve_name(intent["temple_name"], lat, lon)
        if t:
            rest = [x for x in _by_deity(intent.get("deity"), lat, lon) if x[0]["id"] != t["id"]]
            return [(t, "primary")] + rest
    return _by_deity(intent.get("deity"), lat, lon)


MAX_LOCAL_KM = 4.0  # 直線超過 4 公里的當地廟就不列入步行推薦（至少保留最近的 3 間）


def _near(items, lat, lon):
    items = sorted(items, key=lambda x: T.haversine_km(lat, lon, x[0]["lat"], x[0]["lon"]))
    close = [x for x in items if T.haversine_km(lat, lon, x[0]["lat"], x[0]["lon"]) <= MAX_LOCAL_KM]
    return close if len(close) >= 3 else items[:max(3, len(close))]


def _by_deity(deity, lat, lon):
    local = T.local_temples()
    if not deity:
        return _near([(t, "primary") for t in local], lat, lon)[:CANDIDATES]
    primary = [(t, "primary") for t in local if T.deity_match(t["deity"], deity)]
    secondary = [(t, "secondary") for t in local
                 if not T.deity_match(t["deity"], deity)
                 and any(T.deity_match(d["name"], deity) for d in t["secondary_deities"])]
    out = _near(primary, lat, lon)[:CANDIDATES] + _near(secondary, lat, lon)[:CANDIDATES]
    if out:
        return out
    far = [(t, "nearest_primary") for t in T.all_temples() if not t["local"] and T.deity_match(t["deity"], deity)]
    return _near(far, lat, lon)[:1]


def recommend(net, intent, lat, lon, transit=None, depart=None, top=3, suggest_date=None, suggest_from=None):
    f = float(intent.get("speed_factor") or 0.8)
    cands = candidates(intent, lat, lon)
    results = []
    local = [(t, m) for t, m in cands if t["local"]]
    if local:
        reach = net.reach_from(lat, lon, f)
        for t, match in local:
            best = net.best_to(reach, t["lat"], t["lon"], f)
            if best is None:
                continue
            cost, path, head, tail = best
            route = net.build_route(path, f, (lat, lon), (t["lat"], t["lon"]), t, head=head, tail=tail)
            results.append({"temple": T.public(t), "match": match, "cross_county": False,
                            "straight_km": round(T.haversine_km(lat, lon, t["lat"], t["lon"]), 2),
                            "advice": None, "route": route, "transit": None, "_cost": float(cost)})
    for t, match in cands:
        if t["local"]:
            continue
        km = T.haversine_km(lat, lon, t["lat"], t["lon"])
        place = t["county"] if t["county"] != "嘉義縣" else "服務範圍外"
        results.append({"temple": T.public(t), "match": match, "cross_county": True, "straight_km": round(km, 1),
                        "advice": f"這間廟在{place}，直線距離約 {km:.0f} 公里，走路太遠，建議請家人載您去；"
                                  "要搭車的話，可以用 Google 地圖查怎麼去。",
                        "route": None, "transit": None, "_cost": 1e9 + km})

    # 要搭公車或走太久的，先查公車方案，排序才能用「實際要花的時間」
    limit = intent.get("max_walk_min")
    for r in results:
        if transit is not None and r["route"] and (intent.get("want_bus") or r["route"]["walk_min"] > (limit or LONG_WALK_MIN)):
            r["transit"] = transit.plan((lat, lon), r["temple"], r["route"]["walk_min"], depart)

    # 排序：指定的廟排第一；有步行上限時，超過上限的往後排；同一類依實際要花的時間（建議搭車就算搭車時間）
    named_id = None
    if intent.get("temple_name") and cands:
        t = T.resolve_name(intent["temple_name"], lat, lon)
        named_id = t["id"] if t else None
    def key(r):
        over = bool(limit and r["route"] and r["route"]["walk_min"] > limit)
        is_named = r["temple"]["id"] == named_id
        match_rank = {"primary": 0, "secondary": 1, "nearest_primary": 2}[r["match"]]
        return (not is_named, over, match_rank, effective_min(r), r["_cost"])

    results.sort(key=key)
    results = results[:max(1, top)]
    for r in results:
        r.pop("_cost", None)
        if suggest_date and transit is not None and r["route"]:  # 幫我推薦出發時間
            r["suggest"] = transit.suggest((lat, lon), r["temple"], r["route"]["walk_min"], suggest_date,
                                           want_bus=bool(intent.get("want_bus")), start_time=suggest_from)

    return {"results": results, "speech": speech(results, intent),
            "notes": ["路網與休息點來自 OpenStreetMap，資料可能不完整（OSM 資料可能不完整），階梯只做提醒。",
                      f"地圖資料 {SOURCE_OSM}"]}


def effective_min(r):
    if r["route"] is None:
        return float("inf")
    tr = r.get("transit") or {}
    if tr.get("recommend") == "bus" and tr.get("options"):
        return tr["options"][0]["total_min"]
    return r["route"]["walk_min"]


def speech(results, intent):
    if not results:
        return "抱歉，附近找不到合適的廟。"
    r = results[0]
    name = r["temple"]["name"]
    if r["route"] is None:
        return f"附近沒有主祀{intent.get('deity') or ''}的廟。最近的是{name}，{r['advice']}"
    rt = r["route"]
    parts = [f"推薦您去{name}，走路大約 {int(rt['walk_min'] + 0.5)} 分鐘"]
    if r["match"] == "secondary":
        parts.append(f"廟裡有供奉{intent.get('deity')}")
    if rt["rest_points"]:
        parts.append(f"路上有 {len(rt['rest_points'])} 個地方可以休息")
    if rt["warnings"]:
        parts.append(rt["warnings"][0])
    if r.get("transit") and r["transit"].get("recommend") == "bus" and r["transit"]["options"]:
        o = min(r["transit"]["options"], key=lambda o: o["total_min"])
        parts.append(f"也可以到{o['board_stop']}搭{o['route_name']}，下一班 {o['next_departure']}")
    if len(results) > 1:
        parts.append(f"另外還有{'、'.join(x['temple']['name'] for x in results[1:])}")
    return "，".join(parts) + "。"
