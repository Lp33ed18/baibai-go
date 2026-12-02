"""大眾運輸：找「走到站牌 → 搭公車 → 走到廟」的方案，和純步行比較。

資料來源：
- 有 .env 的 TDX 金鑰：即時查 TDX（站牌、路線停靠順序、班表）。
- 沒有金鑰或設定 BAIBAI_DISABLE_TDX=1：讀 data/transit_offline.json（tools/build_transit.py 事先下載）。
"""
import json
import logging
import math
import os
from datetime import datetime

from . import tdx
from .config import CACHE, DATA

log = logging.getLogger(__name__)
OFFLINE = DATA / "transit_offline.json"
TDX_CACHE = CACHE / "transit_tdx.json"
WALK_RADIUS_M = 700
WALK_KMH = 3.0         # 長輩走到站牌的速度（約 0.8 × 一般步行）
BUS_KMH = 22.0         # 鄉間公車平均速度（沒有站間時間時的估計）


def km(a_lat, a_lon, b_lat, b_lon):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b_lon - a_lon) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


class Transit:
    def __init__(self):
        self.use_tdx = tdx.has_keys() and os.environ.get("BAIBAI_DISABLE_TDX") != "1"
        self.offline = json.loads(OFFLINE.read_text(encoding="utf-8")) if OFFLINE.exists() else None
        self._routes = None
        if self.use_tdx:
            self._routes = self._load_tdx()

    @staticmethod
    def _load_tdx():
        """TDX 模式：每天下載一次當地路線與今天的班次，存在 cache/ 裡（同一天重開不用再下載）。"""
        today = datetime.now().strftime("%Y-%m-%d")
        if TDX_CACHE.exists():
            data = json.loads(TDX_CACHE.read_text(encoding="utf-8"))
            if data.get("fetched", "").startswith(today):
                return data
        try:
            log.info("從 TDX 下載民雄、新港的公車路線與今天的班表…")
            data = fetch_network()
            TDX_CACHE.parent.mkdir(parents=True, exist_ok=True)
            TDX_CACHE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return data
        except Exception as e:
            log.warning("TDX 查詢失敗，改用離線時刻表：%s", e)
            return None

    @property
    def source(self):
        return "tdx" if self._routes is not None else "offline"

    # 路線資料格式：{"routes": [{name, area, direction, stops: [{name, uid, lat, lon}],
    #                            trips: [[每站的 "HH:MM" 或 null]]}]}

    # ----- 規劃 -----
    def plan(self, start, temple, walk_only_min):
        net = self._data()
        s_lat, s_lon = start
        t_lat, t_lon = temple["lat"], temple["lon"]
        now = datetime.now()
        now_min = now.hour * 60 + now.minute
        best_per_route = {}
        for r in net["routes"]:
            stops = r["stops"]
            near_s = [(km(s_lat, s_lon, st["lat"], st["lon"]) * 1000, i) for i, st in enumerate(stops)]
            near_t = [(km(t_lat, t_lon, st["lat"], st["lon"]) * 1000, j) for j, st in enumerate(stops)]
            near_s = [x for x in near_s if x[0] <= WALK_RADIUS_M]
            near_t = [x for x in near_t if x[0] <= WALK_RADIUS_M]
            if not near_s or not near_t:
                continue
            seg = [km(stops[k]["lat"], stops[k]["lon"], stops[k + 1]["lat"], stops[k + 1]["lon"]) for k in range(len(stops) - 1)]
            cum = [0.0]
            for d in seg:
                cum.append(cum[-1] + d)
            for ds, i in near_s:
                for dt, j in near_t:
                    if j <= i:
                        continue
                    walk1, walk2 = ds / 1000 / WALK_KMH * 60, dt / 1000 / WALK_KMH * 60
                    at_stop = now_min + walk1
                    trip = self._next_trip(r["trips"], i, j, cum, at_stop)
                    if trip is None:
                        continue
                    dep, arr = trip
                    o = {"route_name": r["name"], "board_stop": stops[i]["name"], "alight_stop": stops[j]["name"],
                         "next_departure": _hhmm(dep), "walk_min": round(walk1 + walk2),
                         "wait_min": round(dep - at_stop), "ride_min": round(arr - dep)}
                    o["total_min"] = o["walk_min"] + o["wait_min"] + o["ride_min"]
                    k = r["name"]
                    if k not in best_per_route or o["total_min"] < best_per_route[k]["total_min"]:
                        best_per_route[k] = o
        options = sorted(best_per_route.values(), key=lambda o: o["total_min"])[:3]
        recommend = "walk"
        if options and options[0]["total_min"] < walk_only_min and options[0]["wait_min"] <= 40:
            recommend = "bus"
        return {"source": self.source, "walk_only_min": round(walk_only_min, 1), "options": options,
                "recommend": recommend}

    @staticmethod
    def _next_trip(trips, i, j, cum, at_stop):
        """回傳最早一班在 at_stop 之後到上車站的 (上車時刻, 下車時刻)，單位：分鐘（可跨到明天）。"""
        best = None
        for day in (0, 1):
            for times in trips:
                if times[i] and times[j]:
                    dep, arr = _min(times[i]), _min(times[j])
                else:  # 班表只有部分站的時刻：用最近的已知時刻加上距離估算
                    known = [(k, _min(t)) for k, t in enumerate(times) if t]
                    if not known:
                        continue
                    k0, t0 = min(known, key=lambda kt: abs(kt[0] - i))
                    dep = t0 + (cum[i] - cum[k0]) / BUS_KMH * 60
                    arr = dep + (cum[j] - cum[i]) / BUS_KMH * 60
                dep += day * 24 * 60
                arr += day * 24 * 60
                if arr < dep or dep < at_stop:
                    continue
                if best is None or dep < best[0]:
                    best = (dep, arr)
            if best:
                return best
        return None

    def _data(self):
        if self._routes is not None:
            return self._routes
        return self.offline or {"routes": []}


# ---------- 從 TDX 下載當地路線 ----------

def _name(x):
    return (x or {}).get("Zh_tw") or ""


def _area_filter():
    from .config import BBOX
    return (f"Stops/any(s: s/StopPosition/PositionLat gt {BBOX['south']} and s/StopPosition/PositionLat lt {BBOX['north']}"
            f" and s/StopPosition/PositionLon gt {BBOX['west']} and s/StopPosition/PositionLon lt {BBOX['east']})")


def fetch_network():
    """服務範圍內有停靠站的路線（嘉義縣市區公車＋公路客運）→ 停靠順序與今天的班次（每站時刻）。"""
    weekday = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][datetime.now().weekday()]
    routes = []
    for area, path in (("嘉義縣公車", "City/ChiayiCounty"), ("公路客運", "InterCity")):
        sor = tdx.get(f"/basic/v2/Bus/StopOfRoute/{path}", **{"$filter": _area_filter()})
        uids = sorted({x["RouteUID"] for x in sor})
        sched = {}
        for k in range(0, len(uids), 40):
            batch = uids[k:k + 40]
            filt = " or ".join(f"RouteUID eq '{u}'" for u in batch)
            for sc in tdx.get(f"/basic/v2/Bus/Schedule/{path}", **{"$filter": filt}):
                sched[(sc.get("SubRouteUID"), sc.get("Direction"))] = sc
        seen = set()
        for x in sor:
            key = (x["SubRouteUID"], x.get("Direction"))
            if key in seen:
                continue
            seen.add(key)
            stops = [{"name": _name(st.get("StopName")), "uid": st.get("StopUID"),
                      "lat": st["StopPosition"]["PositionLat"], "lon": st["StopPosition"]["PositionLon"]}
                     for st in x.get("Stops", [])]
            if len(stops) < 2:
                continue
            index = {st["uid"]: i for i, st in enumerate(stops)}
            trips = []
            sc = sched.get(key) or {}
            for tt in sc.get("Timetables", []) or []:
                sd = tt.get("ServiceDay") or {}
                if sd and not sd.get(weekday, 0):
                    continue
                times = [None] * len(stops)
                for t in tt.get("StopTimes", []) or []:
                    i = index.get(t.get("StopUID"))
                    v = t.get("DepartureTime") or t.get("ArrivalTime")
                    if i is not None and v:
                        times[i] = v[:5]
                if any(times):
                    trips.append(times)
            for f in sc.get("Frequencys", []) or []:  # 固定班距的路線：展開成起站發車時間
                a, b, step = f.get("StartTime"), f.get("EndTime"), f.get("MinHeadwayMins") or 30
                if a and b:
                    t, end = _min(a), _min(b)
                    while t <= end:
                        times = [None] * len(stops)
                        times[0] = _hhmm(t)
                        trips.append(times)
                        t += step
            routes.append({"name": _name(x.get("SubRouteName")) or _name(x.get("RouteName")), "area": area,
                           "direction": x.get("Direction"), "stops": stops, "trips": trips})
    return {"routes": routes, "source": "交通部 TDX 運輸資料流通服務", "weekday": weekday,
            "fetched": datetime.now().isoformat(timespec="minutes")}


def _min(hhmm):
    h, m = map(int, hhmm[:5].split(":"))
    return h * 60 + m


def _hhmm(t):
    t = int(round(t)) % (24 * 60)
    return f"{t // 60:02d}:{t % 60:02d}"
