"""導航：依目前位置判斷進度、走錯路與抵達，抵達時產生 LINE 分享網址。"""
import math
from urllib.parse import quote

from .config import ARRIVE_M, OFF_ROUTE_M
from .routing import M_PER_DEG_LAT

SHARE = "https://line.me/R/share?text="
FAR_M = 1000  # 手機定位離路線超過這個距離，先問使用者要不要從這裡重新出發


def share_url(temple_name):
    text = f"我已經平安走到{temple_name}了，拜完會再跟你說。（拜拜 Go）"
    return SHARE + quote(text, safe="")


def project(coords, cum, lat, lon):
    """把位置投影到折線上，回傳 (離路線距離 m, 沿線位置 m)。"""
    c = math.cos(math.radians(lat))
    best = (float("inf"), 0.0)
    px, py = lon * M_PER_DEG_LAT * c, lat * M_PER_DEG_LAT
    for i in range(len(coords) - 1):
        ax, ay = coords[i][1] * M_PER_DEG_LAT * c, coords[i][0] * M_PER_DEG_LAT
        bx, by = coords[i + 1][1] * M_PER_DEG_LAT * c, coords[i + 1][0] * M_PER_DEG_LAT
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
        qx, qy = ax + t * dx, ay + t * dy
        d = math.hypot(px - qx, py - qy)
        if d < best[0]:
            best = (d, cum[i] + t * math.sqrt(L2))
    return best


def elevation_at(profile, d):
    """海拔剖面 [[距離, 海拔], …] 在距離 d 的海拔（線性內插）。"""
    if not profile:
        return None
    if d <= profile[0][0]:
        return profile[0][1]
    for (d0, z0), (d1, z1) in zip(profile, profile[1:]):
        if d <= d1:
            return z0 if d1 == d0 else z0 + (z1 - z0) * (d - d0) / (d1 - d0)
    return profile[-1][1]


def position(net, route_id, lat, lon, source="sim", allow_far=False):
    info = net.routes.get(route_id)
    if info is None:
        return None
    route, temple = info["route"], info["temple"]
    coords, cum = route["geometry"], info["cum"]
    dist, along = project(coords, cum, lat, lon)
    total = cum[-1]
    z = elevation_at(route.get("elevation_profile"), along)
    out = {"off_route": False, "distance_to_route_m": round(dist, 1), "instruction": None,
           "arrived": False, "share_url": None, "new_route": None, "far": False,
           "progress_m": round(along, 1), "remaining_m": round(max(0.0, total - along), 1),
           "elevation_m": None if z is None else round(z, 1), "step_index": None}

    if dist > FAR_M and source == "gps" and not allow_far:
        out.update(off_route=True, far=True,
                   instruction=f"手機定位離路線大約 {dist / 1000:.1f} 公里，要從這裡重新找路嗎？")
        return out

    if dist > OFF_ROUTE_M:
        new = net.route_to(lat, lon, temple, info["speed_factor"])
        out.update(off_route=True, new_route=new,
                   instruction=f"好像走錯路了，沒關係，已經幫您重新找路，{new['steps'][0]['instruction']}")
        return out

    to_end = math.hypot((coords[-1][0] - lat) * M_PER_DEG_LAT,
                        (coords[-1][1] - lon) * M_PER_DEG_LAT * math.cos(math.radians(lat)))
    if total - along <= ARRIVE_M and to_end <= ARRIVE_M + 10:
        out.update(arrived=True, share_url=share_url(temple["name"]),
                   instruction=f"到了，這裡就是{temple['name']}。要通知家人嗎？")
        return out

    steps = route["steps"]
    nxt = next((s for s in steps if s["at_m"] > along + 5), steps[-1])
    ahead = max(0.0, nxt["at_m"] - along)
    turn = nxt["instruction"].split("，", 1)[-1]
    if ahead <= 15:
        out["instruction"] = turn
    else:
        out["instruction"] = f"往前走約 {round(ahead / 10) * 10:.0f} 公尺，{turn}"
    out["step_index"] = steps.index(nxt)
    return out
