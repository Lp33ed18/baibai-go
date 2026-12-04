"""大眾運輸：找「走到站牌 → 搭公車 → 走到廟」的方案，和純步行比較。

資料來源：
- 有 .env 的 TDX 金鑰：查 TDX（站牌、路線停靠順序、一週班表），每天存一份在 cache/。
- 沒有金鑰或設定 BAIBAI_DISABLE_TDX=1：讀 data/transit_offline.json（tools/build_transit.py 事先下載）。

路線資料格式（FORMAT = 2）：
{"format": 2, "routes": [{name, area: "City/ChiayiCounty" | "InterCity", route_uid, subroute_uid, direction,
                          stops: [{name, uid, lat, lon}],
                          trips: [{days: "1111100"（星期一到日）, times: [每站的 "HH:MM" 或 null]}]}]}
"""
import json
import logging
import math
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import tdx
from .config import CACHE, DATA

log = logging.getLogger(__name__)
TZ = ZoneInfo("Asia/Taipei")
FORMAT = 2
OFFLINE = DATA / "transit_offline.json"
TDX_CACHE = CACHE / "transit_tdx.json"
WALK_RADIUS_M = 700
WALK_KMH = 3.0         # 長輩走到站牌的速度（約 0.8 × 一般步行）
BUS_KMH = 22.0         # 鄉間公車平均速度（沒有站間時間時的估計）
LONG_WAIT_MIN = 120    # 等車超過這麼久就不建議搭車
TOO_FAR_WALK_MIN = 20  # 走路超過這麼久就太遠：有公車就建議搭（在家等到時間再出門），沒有就請家人載
AREA_NAME = {"City/ChiayiCounty": "嘉義縣公車", "InterCity": "公路客運"}
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def km(a_lat, a_lon, b_lat, b_lon):
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b_lon - a_lon) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def parse_depart(s):
    """"YYYY-MM-DDTHH:MM"（台灣時間）→ datetime；沒給就是現在。"""
    if not s:
        return datetime.now(TZ).replace(second=0, microsecond=0)
    return datetime.strptime(s[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=TZ)


def _valid(data):
    return bool(data) and data.get("format") == FORMAT and all(
        isinstance(t, dict) for r in data.get("routes", []) for t in r.get("trips", []))


class Transit:
    def __init__(self):
        self.use_tdx = tdx.has_keys() and os.environ.get("BAIBAI_DISABLE_TDX") != "1"
        self.offline = None
        if OFFLINE.exists():
            data = json.loads(OFFLINE.read_text(encoding="utf-8"))
            if _valid(data):
                self.offline = data
            else:
                log.warning("data/transit_offline.json 是舊格式（沒有一週班表），請重跑 tools/build_transit.py")
        self._routes = self._load_tdx() if self.use_tdx else None

    @staticmethod
    def _load_tdx():
        """TDX 模式：每天下載一次當地路線與一週班表，存在 cache/ 裡（同一天重開不用再下載）。"""
        today = datetime.now(TZ).strftime("%Y-%m-%d")
        if TDX_CACHE.exists():
            data = json.loads(TDX_CACHE.read_text(encoding="utf-8"))
            if _valid(data) and data.get("fetched", "").startswith(today):
                return data
        try:
            log.info("從 TDX 下載民雄、新港的公車路線與一週班表…")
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

    def _data(self):
        if self._routes is not None:
            return self._routes
        return self.offline or {"routes": []}

    def find_route(self, option):
        for r in self._data()["routes"]:
            if r.get("subroute_uid") == option.get("subroute_uid") and r.get("direction") == option.get("direction"):
                return r
        return None

    # ----- 規劃 -----
    def plan(self, start, temple, walk_only_min, depart=None):
        depart = depart or parse_depart(None)
        s_lat, s_lon = start
        t_lat, t_lon = temple["lat"], temple["lon"]
        depart_min = depart.hour * 60 + depart.minute
        best_per_route = {}
        for r in self._data()["routes"]:
            stops = r["stops"]
            near_s = [(km(s_lat, s_lon, st["lat"], st["lon"]) * 1000, i) for i, st in enumerate(stops)]
            near_t = [(km(t_lat, t_lon, st["lat"], st["lon"]) * 1000, j) for j, st in enumerate(stops)]
            near_s = [x for x in near_s if x[0] <= WALK_RADIUS_M]
            near_t = [x for x in near_t if x[0] <= WALK_RADIUS_M]
            if not near_s or not near_t:
                continue
            cum = _cum_km(stops)
            for ds, i in near_s:
                for dt, j in near_t:
                    if j <= i:
                        continue
                    walk1, walk2 = ds / 1000 / WALK_KMH * 60, dt / 1000 / WALK_KMH * 60
                    at_stop = depart_min + walk1
                    trip = next_trip(r["trips"], i, j, cum, at_stop, depart.weekday())
                    if trip is None:
                        continue
                    dep, arr = trip
                    o = {"option_id": f"{r.get('subroute_uid')}-{r.get('direction')}-{i}-{j}",
                         "route_name": r["name"], "area": r.get("area"), "route_uid": r.get("route_uid"),
                         "subroute_uid": r.get("subroute_uid"), "direction": r.get("direction"),
                         "board_index": i, "alight_index": j,
                         "board_stop": stops[i]["name"], "alight_stop": stops[j]["name"],
                         "next_departure": _hhmm(dep), "departure_day": int(dep // (24 * 60)),
                         "walk_to_stop_min": round(walk1), "walk_from_stop_min": round(walk2),
                         "walk_min": round(walk1) + round(walk2),
                         "wait_min": round(dep - at_stop), "ride_min": round(arr - dep),
                         "leave_at": _hhmm(dep - walk1), "arrive_at": _hhmm(arr + walk2)}
                    o["total_min"] = o["walk_min"] + o["wait_min"] + o["ride_min"]
                    k = r["name"]
                    if k not in best_per_route or o["total_min"] < best_per_route[k]["total_min"]:
                        best_per_route[k] = o
        options = sorted(best_per_route.values(), key=lambda o: o["total_min"])[:3]
        # advice（網頁照這個顯示）：公車比走路早到、或走路超過 20 分鐘 → 搭公車（在家等到 leave_at 再出門）；
        # 沒有公車可搭又太遠 → 請家人載（family）。recommend 是第 1 版的欄位：建議搭車時搭車一定不比走路久。
        recommend, advice, note = "walk", "walk", None
        far = walk_only_min > TOO_FAR_WALK_MIN
        how = "請家人載" if far else "走路或請家人載"
        if options and all(o["wait_min"] > LONG_WAIT_MIN for o in options):
            first = min(options, key=lambda o: o["wait_min"])
            if first["departure_day"] > 0:
                note = f"今天的末班車已經過了，最早要等到明天 {first['next_departure']}，建議{how}。"
            else:
                note = f"下一班要等到 {first['next_departure']}，要等很久，建議{how}。"
            advice = "family" if far else "walk"
        elif options:
            if options[0]["total_min"] < walk_only_min or far:
                advice = "bus"
            if options[0]["total_min"] <= walk_only_min:
                recommend = "bus" if advice == "bus" else "walk"
        elif far:
            advice = "family"
            # 不寫「沒有公車」：我們只查附近站牌，Google 地圖常常查得到要轉車的路線（使用者 2026-12-04 回報）
            note = f"走路要 {round(walk_only_min)} 分鐘，太遠了，建議請家人載，或用 Google 地圖看怎麼去。"
        return {"source": self.source, "walk_only_min": round(walk_only_min, 1), "options": options,
                "recommend": recommend, "advice": advice, "note": note, "depart_at": depart.strftime("%Y-%m-%dT%H:%M")}

    # ----- 推薦出發時間 -----
    def suggest(self, start, temple, walk_only_min, date, n=3, want_bus=False, start_time=None):
        """推薦出發時間：那天「大概幾點以後」（start_time，"HH:MM"）出得了門的公車班次，往回推出門時間（留 5 分鐘）。

        start_time 沒給：今天＝現在，其他天＝07:00；今天的話一律不早於現在（已經開走的不推薦）。
        直接用那天的時刻表算全部班次（不再一班一班重新規劃）。
        回傳 {"kind": "bus", "from", "times": 前 n 班, "all": 全部（最多 30 班）}
        或 {"kind": "walk", "from", "times": [{"leave", "arrive", "walk_min"}], "note"}。
        """
        day = datetime.strptime(date, "%Y-%m-%d").date()
        now = datetime.now(TZ)
        now_min = now.hour * 60 + now.minute
        frm = _min(start_time) if start_time else (now_min if day == now.date() else 7 * 60)
        if day == now.date():
            frm = max(frm, now_min)
        walk = round(walk_only_min)
        best = {}
        for c in self._day_trips(start, temple, day.weekday()):
            leave = c["dep"] - c["walk1"] - 5
            if leave < frm or c["dep"] >= 24 * 60:
                continue
            total = c["walk1"] + c["walk2"] + round(c["arr"] - c["dep"]) + 5
            k = int(round(c["dep"]))
            if k not in best or total < best[k]["total_min"]:
                best[k] = {"leave": _hhmm(leave), "departure": _hhmm(c["dep"]), "route_name": c["route_name"],
                           "board_stop": c["board_stop"], "total_min": total}
        cands = [best[k] for k in sorted(best)]
        if cands:  # 繞遠路的班次（比最快的多 15 分鐘以上）不推薦
            fastest = min(x["total_min"] for x in cands)
            cands = [x for x in cands if x["total_min"] <= fastest + 15]
        cands = cands[:30]
        if cands and (want_bus or min(x["total_min"] for x in cands) < walk_only_min):
            return {"kind": "bus", "from": _hhmm(frm), "times": cands[:n], "all": cands}
        out = {"kind": "walk", "from": _hhmm(frm),
               "times": [{"leave": _hhmm(frm), "arrive": _hhmm(frm + walk), "walk_min": walk}], "note": None}
        if not cands:
            out["note"] = f"這天 {_hhmm(frm)} 以後沒有公車了，走路不用等車，隨時可以出發。"
        return out

    def _day_trips(self, start, temple, weekday):
        """那天（weekday）所有「走到站牌 → 坐車 → 走到廟」的班次：{dep, arr（分鐘）, walk1, walk2, route_name, board_stop}。"""
        s_lat, s_lon = start
        t_lat, t_lon = temple["lat"], temple["lon"]
        for r in self._data()["routes"]:
            stops = r["stops"]
            near_s = [(km(s_lat, s_lon, st["lat"], st["lon"]) * 1000, i) for i, st in enumerate(stops)]
            near_t = [(km(t_lat, t_lon, st["lat"], st["lon"]) * 1000, j) for j, st in enumerate(stops)]
            near_s = [x for x in near_s if x[0] <= WALK_RADIUS_M]
            near_t = [x for x in near_t if x[0] <= WALK_RADIUS_M]
            if not near_s or not near_t:
                continue
            cum = _cum_km(stops)
            for ds, i in near_s:
                for dt, j in near_t:
                    if j <= i:
                        continue
                    walk1, walk2 = round(ds / 1000 / WALK_KMH * 60), round(dt / 1000 / WALK_KMH * 60)
                    for trip in r["trips"]:
                        if trip["days"][weekday] != "1":
                            continue
                        dep, arr = _time_at(trip["times"], i, cum), _time_at(trip["times"], j, cum)
                        if dep is None or arr is None or arr < dep:
                            continue
                        yield {"dep": dep, "arr": arr, "walk1": walk1, "walk2": walk2,
                               "route_name": r["name"], "board_stop": stops[i]["name"]}

    # ----- 詳細頁用 -----
    def timetable(self, route, i, weekday):
        """這一天在第 i 站的所有發車時刻（班表沒寫這站的班次用估計值補上），由早到晚、不重複。"""
        cum = _cum_km(route["stops"])
        out = set()
        for trip in route["trips"]:
            if trip["days"][weekday] != "1":
                continue
            t = _time_at(trip["times"], i, cum)
            if t is not None and 0 <= t < 24 * 60:
                out.add(_hhmm(t))
        return sorted(out)

    def times_of(self, route, option, depart):
        """依推薦的上車時刻，回傳 (上車, 下車) 的 datetime。"""
        i, j = option["board_index"], option["alight_index"]
        day = depart.replace(hour=0, minute=0) + timedelta(days=option.get("departure_day", 0))
        dep = _min(option["next_departure"])
        cum = _cum_km(route["stops"])
        ride = None
        for trip in route["trips"]:
            a = _time_at(trip["times"], i, cum)
            if a is not None and _hhmm(a) == option["next_departure"]:
                b = _time_at(trip["times"], j, cum)
                if b is not None and b >= a:
                    ride = b - a
                    break
        if ride is None:
            ride = (cum[j] - cum[i]) / BUS_KMH * 60
        return day + timedelta(minutes=dep), day + timedelta(minutes=dep + ride)


def _cum_km(stops):
    cum = [0.0]
    for a, b in zip(stops, stops[1:]):
        cum.append(cum[-1] + km(a["lat"], a["lon"], b["lat"], b["lon"]))
    return cum


def _time_at(times, i, cum):
    """第 i 站的時刻（分鐘）；班表沒寫就用最近的已知時刻加上距離估算。"""
    if times[i]:
        return _min(times[i])
    known = [(k, _min(t)) for k, t in enumerate(times) if t]
    if not known:
        return None
    k0, t0 = min(known, key=lambda kt: abs(kt[0] - i))
    return t0 + (cum[i] - cum[k0]) / BUS_KMH * 60


def next_trip(trips, i, j, cum, at_stop, weekday):
    """出發當天（weekday）at_stop 之後最早一班到上車站的 (上車時刻, 下車時刻)，單位：分鐘（明天的加 1440）。"""
    for day in (0, 1, 2):
        wd = (weekday + day) % 7
        best = None
        for trip in trips:
            if trip["days"][wd] != "1":
                continue
            dep, arr = _time_at(trip["times"], i, cum), _time_at(trip["times"], j, cum)
            if dep is None or arr is None or arr < dep:
                continue
            dep += day * 24 * 60
            arr += day * 24 * 60
            if dep < at_stop:
                continue
            if best is None or dep < best[0]:
                best = (dep, arr)
        if best:
            return best
    return None


# ---------- 從 TDX 下載當地路線 ----------

def _name(x):
    return (x or {}).get("Zh_tw") or ""


def _area_filter():
    from .config import BBOX
    return (f"Stops/any(s: s/StopPosition/PositionLat gt {BBOX['south']} and s/StopPosition/PositionLat lt {BBOX['north']}"
            f" and s/StopPosition/PositionLon gt {BBOX['west']} and s/StopPosition/PositionLon lt {BBOX['east']})")


def _days(service_day):
    if not service_day:
        return "1111111"
    return "".join("1" if service_day.get(d) else "0" for d in WEEKDAYS)


def fetch_network():
    """服務範圍內有停靠站的路線（嘉義縣市區公車＋公路客運）→ 停靠順序與一週班次（每站時刻、行駛星期）。"""
    routes = []
    for path in ("City/ChiayiCounty", "InterCity"):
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
            raw = x.get("Stops", [])
            stops = [{"name": _name(st.get("StopName")), "uid": st.get("StopUID"),
                      "lat": st["StopPosition"]["PositionLat"], "lon": st["StopPosition"]["PositionLon"]}
                     for st in raw]
            if len(stops) < 2:
                continue
            by_seq = {st.get("StopSequence"): i for i, st in enumerate(raw) if st.get("StopSequence") is not None}
            merged = {}  # 同樣的每站時刻只留一筆，行駛星期合併
            sc = sched.get(key) or {}
            for tt in sc.get("Timetables", []) or []:
                times = [None] * len(stops)
                last = -1
                for t in tt.get("StopTimes", []) or []:
                    i = by_seq.get(t.get("StopSequence"))
                    if i is None:  # 沒有站序就用站牌代碼，從上一站之後找（環狀路線同一站會出現兩次）
                        i = next((k for k in range(last + 1, len(stops)) if stops[k]["uid"] == t.get("StopUID")), None)
                    v = t.get("DepartureTime") or t.get("ArrivalTime")
                    if i is not None and v:
                        times[i] = v[:5]
                        last = i
                if any(times):
                    _merge(merged, times, _days(tt.get("ServiceDay")))
            for f in sc.get("Frequencys", []) or []:  # 固定班距的路線：展開成起站發車時間
                a, b, step = f.get("StartTime"), f.get("EndTime"), f.get("MinHeadwayMins") or 30
                if a and b:
                    t, end = _min(a), _min(b)
                    while t <= end:
                        times = [None] * len(stops)
                        times[0] = _hhmm(t)
                        _merge(merged, times, _days(f.get("ServiceDay")))
                        t += step
            trips = [{"days": d, "times": list(tm)} for tm, d in merged.items()]
            trips.sort(key=lambda tr: min(_min(t) for t in tr["times"] if t))
            routes.append({"name": _name(x.get("SubRouteName")) or _name(x.get("RouteName")), "area": path,
                           "area_name": AREA_NAME[path], "route_uid": x.get("RouteUID"),
                           "subroute_uid": x.get("SubRouteUID"), "direction": x.get("Direction"),
                           "stops": stops, "trips": trips})
    return {"format": FORMAT, "routes": routes, "source": "交通部 TDX 運輸資料流通服務",
            "fetched": datetime.now(TZ).isoformat(timespec="minutes")}


def _merge(merged, times, days):
    k = tuple(times)
    old = merged.get(k, "0000000")
    merged[k] = "".join("1" if a == "1" or b == "1" else "0" for a, b in zip(old, days))


def _min(hhmm):
    h, m = map(int, hhmm[:5].split(":"))
    return h * 60 + m


def _hhmm(t):
    t = int(round(t)) % (24 * 60)
    return f"{t // 60:02d}:{t % 60:02d}"
