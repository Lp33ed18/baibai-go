"""搭公車帶路：走到站牌 → 等車 → 坐車 → 走到廟，依位置自動切換段落。"""
import math
import uuid

from . import nav
from .routing import M_PER_DEG_LAT

PHASES = ["walk_to_stop", "wait", "bus", "walk_to_temple", "arrived"]
AT_STOP_M = 30        # 離上車站這麼近就算到站牌
BOARDED_M = 100       # 沿公車路線離開上車站這麼遠就算上車了
BUS_LINE_M = 80       # 離公車路線這麼近才算在車上
ALIGHT_M = 50         # 離下車站這麼近就算下車了
ALIGHT_GRACE_M = 60   # 剛下車在站牌附近，不判走錯路
BELL_M = 300          # 離下車站這麼近也提醒按鈴（站很密時保險）

TRIPS = {}


def dist_m(a_lat, a_lon, b_lat, b_lon):
    return math.hypot((a_lat - b_lat) * M_PER_DEG_LAT, (a_lon - b_lon) * M_PER_DEG_LAT * math.cos(math.radians(a_lat)))


def _cum(coords):
    out = [0.0]
    for a, b in zip(coords, coords[1:]):
        out.append(out[-1] + dist_m(a[0], a[1], b[0], b[1]))
    return out


def create(net, transit, start, temple, option, speed_factor, depart):
    route = transit.find_route(option)
    if route is None:
        raise ValueError("時刻表裡找不到這條公車路線")
    i, j = option["board_index"], option["alight_index"]
    stops = route["stops"][i:j + 1]
    board, alight = stops[0], stops[-1]
    as_place = lambda st: {"id": f"stop-{st['uid']}", "name": f"{st['name']}站牌", "lat": st["lat"], "lon": st["lon"]}  # noqa: E731
    walk1 = net.route_to(start[0], start[1], as_place(board), speed_factor)
    walk2 = net.route_to(alight["lat"], alight["lon"], temple, speed_factor)
    dep, arr = transit.times_of(route, option, depart)
    geometry = [[s["lat"], s["lon"]] for s in stops]
    legs = [
        {"kind": "walk", "to": board["name"], "route": walk1},
        {"kind": "wait", "stop": board, "route_name": option["route_name"], "departure": dep.strftime("%H:%M")},
        {"kind": "bus", "route_name": option["route_name"], "stops": stops, "geometry": geometry,
         "departure": dep.strftime("%H:%M"), "arrival": arr.strftime("%H:%M")},
        {"kind": "walk", "to": temple["name"], "route": walk2},
    ]
    trip_id = uuid.uuid4().hex[:12]
    cum = _cum(geometry)
    TRIPS[trip_id] = {"legs": legs, "phase": 0, "temple": temple, "walk_ids": [walk1["route_id"], walk2["route_id"]],
                      "bus_cum": cum, "stop_at": cum[:], "along": 0.0, "speed_factor": speed_factor}
    return {"trip_id": trip_id, "legs": legs}


def position(net, trip_id, lat, lon, source="sim"):
    t = TRIPS.get(trip_id)
    if t is None:
        return None
    legs = t["legs"]
    board, alight = legs[1]["stop"], legs[2]["stops"][-1]
    route_name = legs[2]["route_name"]
    before = t["phase"]
    out = {"off_route": False, "new_route": None, "instruction": None, "stops_left": None, "bell": False,
           "share_url": None, "far": False}

    # 先判斷要不要換段落（可以一次跳過好幾段，例如模擬時直接點到很後面）
    if t["phase"] == 0 and dist_m(lat, lon, board["lat"], board["lon"]) <= AT_STOP_M:
        t["phase"] = 1
    if t["phase"] == 1:
        line_d, along = nav.project(legs[2]["geometry"], t["bus_cum"], lat, lon)
        if line_d <= BUS_LINE_M and along >= BOARDED_M:
            t["phase"] = 2
    if t["phase"] == 2:
        line_d, along = nav.project(legs[2]["geometry"], t["bus_cum"], lat, lon)
        t["along"] = max(t["along"], along)
        near_end = t["along"] >= t["stop_at"][-1] - ALIGHT_M - 30
        if dist_m(lat, lon, alight["lat"], alight["lon"]) <= ALIGHT_M and near_end:
            t["phase"] = 3

    ph = PHASES[t["phase"]]
    if ph == "walk_to_stop":
        r = nav.position(net, t["walk_ids"][0], lat, lon, source)
        out.update(_walk_fields(t, 0, r))
        if not out["off_route"] and r and r.get("instruction") and not r.get("arrived"):
            out["instruction"] = f"往{board['name']}站牌，{r['instruction']}"
        elif r and r.get("arrived"):
            out["instruction"] = f"快到{board['name']}站牌了"
    elif ph == "wait":
        out["instruction"] = f"到{board['name']}站牌了，在這裡等{route_name}，下一班 {legs[1]['departure']}。"
    elif ph == "bus":
        left = sum(1 for a in t["stop_at"][1:] if a > t["along"] + 20)
        left = max(1, left)
        out["stops_left"] = left
        out["bell"] = left <= 1 or dist_m(lat, lon, alight["lat"], alight["lon"]) <= BELL_M
        if out["bell"]:
            out["instruction"] = f"下一站{alight['name']}就要下車了，請按下車鈴。"
        else:
            out["instruction"] = f"坐在車上，再 {left} 站到{alight['name']}下車。"
    elif ph == "walk_to_temple":
        grace = dist_m(lat, lon, alight["lat"], alight["lon"]) <= ALIGHT_GRACE_M
        r = nav.position(net, t["walk_ids"][1], lat, lon, source)
        if grace and r and r.get("off_route"):
            r = {"instruction": f"下車了，接下來走路到{t['temple']['name']}。"}
        out.update(_walk_fields(t, 1, r))
        if r and r.get("arrived"):
            t["phase"] = 4
            ph = "arrived"
            out.update(share_url=r["share_url"], instruction=r["instruction"])
        elif before != 3 and not out["off_route"]:
            first = legs[3]["route"]["steps"][0]["instruction"] if legs[3]["route"]["steps"] else ""
            out["instruction"] = f"下車了，接下來走路到{t['temple']['name']}，{first}"
    if ph == "arrived":
        out["share_url"] = nav.share_url(t["temple"]["name"])
        out["instruction"] = out["instruction"] or f"到了，這裡就是{t['temple']['name']}。要通知家人嗎？"
    out.update(phase=ph, leg_index=min(t["phase"], 3), phase_changed=t["phase"] != before)
    return out


def _walk_fields(t, k, r):
    """走路段：沿用一般導航的結果；偏離時換成新路線（之後都照新路線判斷）。"""
    if not r:
        return {}
    res = {"instruction": r.get("instruction"), "far": bool(r.get("far")),
           "progress_m": r.get("progress_m"), "remaining_m": r.get("remaining_m"), "step_index": r.get("step_index")}
    if r.get("off_route"):
        res["off_route"] = True
        if r.get("new_route"):
            res["new_route"] = r["new_route"]
            t["walk_ids"][k] = r["new_route"]["route_id"]
            t["legs"][0 if k == 0 else 3]["route"] = r["new_route"]
    return res
