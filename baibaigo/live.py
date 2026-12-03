"""公車即時動態：車子位置（RealTimeByFrequency）與到站預估（EstimatedTimeOfArrival）。

TDX 免費會員每分鐘只能查 5 次，所以伺服器端共用快取：
- 到站預估 30 秒、車子位置 60 秒內不重查（BAIBAI_LIVE_TTL_S 可改，測試用）。
- 同一條路線同時有很多人查，只有一個請求真的去問 TDX（single-flight），其他人等它的結果。
- TDX 回 429 時直接回上一次的資料並標 stale: true，不讓使用者等。

測試用環境變數：
- BAIBAI_TDX_FIXTURE：從這個 JSON 檔讀假資料（{"RealTimeByFrequency": [...], "EstimatedTimeOfArrival": [...]}），每次重讀。
- BAIBAI_TDX_FAKE_429_AFTER：上游被查超過 N 次之後一律當成 429。
"""
import json
import logging
import math
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from . import tdx
from .transit import TZ

log = logging.getLogger(__name__)
ENDPOINTS = {"RealTimeByFrequency": 60.0, "EstimatedTimeOfArrival": 30.0}
RETRY_AFTER_429_S = 20.0


class Live:
    def __init__(self):
        self.fixture = os.environ.get("BAIBAI_TDX_FIXTURE")
        self.fake_429_after = int(os.environ.get("BAIBAI_TDX_FAKE_429_AFTER") or 0)
        ttl = os.environ.get("BAIBAI_LIVE_TTL_S")
        self.ttl = {k: float(ttl) if ttl else v for k, v in ENDPOINTS.items()}
        self.cache = {}       # (endpoint, area, route_uid) → {"t": 時間, "data": [...]}
        self.locks = {}
        self.guard = threading.Lock()
        self.blocked_until = 0.0
        self.calls = 0        # 只算即時動態的上游呼叫（假資料也算）

    @property
    def enabled(self):
        return bool(self.fixture) or (tdx.has_keys() and os.environ.get("BAIBAI_DISABLE_TDX") != "1")

    def _upstream(self, endpoint, area, route_uid):
        if self.fake_429_after and self.calls >= self.fake_429_after:
            raise tdx.RateLimited(endpoint)
        self.calls += 1
        if self.fixture:
            data = json.loads(Path(self.fixture).read_text(encoding="utf-8")).get(endpoint, [])
            return [x for x in data if x.get("RouteUID") == route_uid]
        return tdx.get(f"/basic/v2/Bus/{endpoint}/{area}", _wait=False, **{"$filter": f"RouteUID eq '{route_uid}'"})

    def _get(self, endpoint, area, route_uid):
        """回傳 (資料, 是否為舊資料, 取得時間)。"""
        key = (endpoint, area, route_uid)
        with self.guard:
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:  # 同一個 key 同時只有一個請求去問上游
            hit = self.cache.get(key)
            now = time.time()
            if hit and now - hit["t"] < self.ttl[endpoint]:
                return hit["data"], False, hit["t"]
            if now < self.blocked_until:
                return (hit["data"], True, hit["t"]) if hit else ([], True, None)
            try:
                data = self._upstream(endpoint, area, route_uid)
            except tdx.RateLimited:
                self.blocked_until = time.time() + RETRY_AFTER_429_S
                log.info("TDX 即時動態超過呼叫上限，先回舊資料")
                return (hit["data"], True, hit["t"]) if hit else ([], True, None)
            except Exception as e:
                log.warning("TDX 即時動態查詢失敗：%s", e)
                return (hit["data"], True, hit["t"]) if hit else ([], True, None)
            self.cache[key] = {"t": time.time(), "data": data}
            return data, False, self.cache[key]["t"]

    def status(self, option, route):
        """某個公車方案的即時狀態：路上的車、下一班車在幾站外／幾分鐘到。"""
        if not self.enabled:
            return {"updated_at": None, "stale": True, "buses": [], "next": None,
                    "message": "沒有設定 TDX 金鑰，查不到即時動態，請看時刻表。"}
        area, uid, direction = option.get("area"), option.get("route_uid"), option.get("direction")
        sub = option.get("subroute_uid")
        pos, stale1, t1 = self._get("RealTimeByFrequency", area, uid)
        eta, stale2, t2 = self._get("EstimatedTimeOfArrival", area, uid)

        def same(x):
            if direction is not None and x.get("Direction") not in (None, direction):
                return False
            return not (sub and x.get("SubRouteUID") and x["SubRouteUID"] != sub)

        buses = []
        for x in pos:
            bp = x.get("BusPosition") or {}
            if same(x) and bp.get("PositionLat") is not None:
                buses.append({"plate": x.get("PlateNumb"), "lat": bp["PositionLat"], "lon": bp["PositionLon"],
                              "gps_time": x.get("GPSTime")})
        stops = route["stops"] if route else []
        board = option.get("board_index", 0)
        board_uid = stops[board]["uid"] if board < len(stops) else None
        nxt = None
        for x in eta:
            if not same(x) or x.get("StopUID") != board_uid or x.get("EstimateTime") is None or x["EstimateTime"] < 0:
                continue
            if nxt is None or x["EstimateTime"] < nxt["EstimateTime"]:
                nxt = x
        out_next = None
        if nxt:
            plate = nxt.get("PlateNumb")
            bus = next((b for b in buses if b["plate"] == plate), None)
            away = None
            if bus and stops:
                k = _nearest_stop(stops[:board + 1], bus["lat"], bus["lon"])
                away = board - k
            out_next = {"plate": plate, "stops_away": away, "minutes": round(nxt["EstimateTime"] / 60)}
        times = [t for t in (t1, t2) if t]
        updated = datetime.fromtimestamp(min(times), TZ).isoformat(timespec="seconds") if times else None
        message = None
        if not buses:
            message = "現在沒有車在路上，請看時刻表的下一班。"
            if out_next:
                message = f"還沒看到車的位置，預估 {out_next['minutes']} 分鐘後到站。"
        elif not out_next:
            message = "查不到這一站的到站時間，請看時刻表。"
        return {"updated_at": updated, "stale": bool(stale1 or stale2), "buses": buses, "next": out_next,
                "message": message}


def _nearest_stop(stops, lat, lon):
    c = math.cos(math.radians(lat))
    return min(range(len(stops)), key=lambda i: (stops[i]["lat"] - lat) ** 2 + ((stops[i]["lon"] - lon) * c) ** 2)
