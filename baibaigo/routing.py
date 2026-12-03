"""步行路網與路線評分。

路網：OpenStreetMap 步行路網（osmnx），第一次執行時下載並存成 cache/walk.graphml。
評分：cost = 預估步行時間 + 陡下坡懲罰，經過休息點附近的路段打折（等同休息點加分）。
步行速度：Tobler 公式 6·e^(−3.5·|坡度+0.05|) km/h × 長輩速度係數。
"""
import json
import logging
import math
import uuid

import networkx as nx
import numpy as np

from .config import (BBOX, CACHE, REST_DISCOUNT, REST_RADIUS_M, SPEED_LIMITED, SPEED_NORMAL,
                     STEEP_SLOPE, STEEP_WEIGHT)

log = logging.getLogger(__name__)
GRAPH_FILE = CACHE / "walk.graphml"
POI_FILE = CACHE / "rest_points.json"
SAMPLE_M = 20.0
REST_TAGS = {"amenity": ["bench", "place_of_worship", "toilets", "shelter"],
             "shop": ["convenience"], "leisure": ["park"]}
REST_KIND = {"bench": "座椅", "place_of_worship": "廟宇", "toilets": "廁所", "shelter": "涼亭",
             "convenience": "便利商店", "park": "公園"}


def cached():
    return GRAPH_FILE.exists() and POI_FILE.exists()


def _bbox():
    return (BBOX["west"], BBOX["south"], BBOX["east"], BBOX["north"])


def download():
    import osmnx as ox
    CACHE.mkdir(parents=True, exist_ok=True)
    if not GRAPH_FILE.exists():
        log.info("下載 OpenStreetMap 步行路網（民雄、新港）…")
        G = ox.graph_from_bbox(_bbox(), network_type="walk", simplify=True, retain_all=False)
        ox.save_graphml(G, GRAPH_FILE)
    if not POI_FILE.exists():
        log.info("下載休息點（便利商店、公園、座椅、廟宇）…")
        gdf = ox.features_from_bbox(_bbox(), REST_TAGS)
        pts = []
        for _, row in gdf.iterrows():
            kind = None
            for col in ("amenity", "shop", "leisure"):
                v = row.get(col)
                if isinstance(v, str) and v in REST_KIND:
                    kind = REST_KIND[v]
                    break
            if not kind:
                continue
            c = row.geometry.centroid
            name = row.get("name")
            pts.append({"name": name if isinstance(name, str) else kind, "kind": kind,
                        "lat": round(c.y, 6), "lon": round(c.x, 6)})
        POI_FILE.write_text(json.dumps(pts, ensure_ascii=False), encoding="utf-8")


# ---------- 幾何小工具（局部平面近似，民雄緯度約 23.5°） ----------

M_PER_DEG_LAT = 111320.0


def _xy(lat, lon, lat0):
    return (np.asarray(lon) * M_PER_DEG_LAT * math.cos(math.radians(lat0)), np.asarray(lat) * M_PER_DEG_LAT)


def tobler_kmh(slope):
    return 6.0 * np.exp(-3.5 * np.abs(slope + 0.05))


def bearing(a, b):
    """a、b 為 (lat, lon)，回傳方位角（度，北=0、順時針）。"""
    dy = b[0] - a[0]
    dx = (b[1] - a[1]) * math.cos(math.radians(a[0]))
    return math.degrees(math.atan2(dx, dy)) % 360


def dist_m(a, b):
    dy = (b[0] - a[0]) * M_PER_DEG_LAT
    dx = (b[1] - a[1]) * M_PER_DEG_LAT * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def resample_line(coords, step=SAMPLE_M):
    """沿折線每隔 step 公尺取點（含頭尾），回傳 [(lat, lon)], [累積距離]。"""
    out, dists = [coords[0]], [0.0]
    total = 0.0
    carry = 0.0
    for a, b in zip(coords, coords[1:]):
        seg = dist_m(a, b)
        if seg == 0:
            continue
        pos = step - carry
        while pos < seg:
            t = pos / seg
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            dists.append(total + pos)
            pos += step
        carry = seg - (pos - step)
        total += seg
    if dists[-1] < total:
        out.append(coords[-1])
        dists.append(total)
    return out, dists


class Network:
    def __init__(self, terrain):
        import osmnx as ox
        if not cached():
            download()
        self.terrain = terrain
        G = ox.load_graphml(GRAPH_FILE)
        self.G = G
        self.rest = json.loads(POI_FILE.read_text(encoding="utf-8"))
        self.lat0 = (BBOX["south"] + BBOX["north"]) / 2
        nodes = list(G.nodes)
        self.node_ids = np.array(nodes)
        self.node_lat = np.array([G.nodes[n]["y"] for n in nodes])
        self.node_lon = np.array([G.nodes[n]["x"] for n in nodes])
        self._nx, self._ny = _xy(self.node_lat, self.node_lon, self.lat0)
        rx, ry = _xy([p["lat"] for p in self.rest], [p["lon"] for p in self.rest], self.lat0)
        self._rest_xy = np.column_stack([rx, ry]) if len(self.rest) else np.zeros((0, 2))
        self._prepare_edges()
        self._prepare_segments()
        self.routes = {}

    # ----- 起點接到最近的路段（不是最近的路口） -----
    def _prepare_segments(self):
        """把每條路拆成小線段（平面座標），找最近路段時一次算完。雙向的路只取一個方向。"""
        G = self.G
        ax, ay, bx, by, owner, seg_i = [], [], [], [], [], []
        self._seg_edges = []
        seen = set()
        for u, v, k, d in G.edges(keys=True, data=True):
            if u == v or (v, u) in seen:
                continue
            seen.add((u, v))
            coords = self._edge_coords(u, v, d)
            x, y = _xy([c[0] for c in coords], [c[1] for c in coords], self.lat0)
            e = len(self._seg_edges)
            self._seg_edges.append((u, v, k, coords))
            for i in range(len(coords) - 1):
                ax.append(x[i]); ay.append(y[i]); bx.append(x[i + 1]); by.append(y[i + 1])
                owner.append(e); seg_i.append(i)
        self._sa = np.array([ax, ay]).T
        self._sb = np.array([bx, by]).T
        self._sowner = np.array(owner)
        self._sidx = np.array(seg_i)

    def snap(self, lat, lon):
        """回傳最近路段上的投影點與兩端節點：{point, dist_m, ends: [(node, 從投影點走到該節點的座標, 比例)]}。"""
        px, py = _xy(lat, lon, self.lat0)
        d = self._sb - self._sa
        L2 = (d ** 2).sum(axis=1)
        t = np.where(L2 > 0, ((px - self._sa[:, 0]) * d[:, 0] + (py - self._sa[:, 1]) * d[:, 1]) / np.where(L2 > 0, L2, 1), 0)
        t = np.clip(t, 0, 1)
        qx, qy = self._sa[:, 0] + t * d[:, 0], self._sa[:, 1] + t * d[:, 1]
        dist2 = (qx - px) ** 2 + (qy - py) ** 2
        j = int(np.argmin(dist2))
        u, v, k, coords = self._seg_edges[self._sowner[j]]
        i, tj = int(self._sidx[j]), float(t[j])
        a, b = coords[i], coords[i + 1]
        p = (a[0] + (b[0] - a[0]) * tj, a[1] + (b[1] - a[1]) * tj)
        to_u = [p] + list(reversed(coords[: i + 1]))
        to_v = [p] + list(coords[i + 1:])
        total = sum(dist_m(x, y) for x, y in zip(coords, coords[1:])) or 1.0
        frac_u = sum(dist_m(x, y) for x, y in zip(to_u, to_u[1:])) / total
        return {"point": p, "dist_m": float(math.sqrt(dist2[j])), "edge": (u, v, k),
                "ends": [(u, to_u, frac_u), (v, to_v, 1.0 - frac_u)]}

    def _head(self, snap, end, f):
        """從投影點走到路段一端的那一小段：座標與成本、統計（依比例分攤整條路段）。"""
        u, v, k = snap["edge"]
        node, coords, frac = snap["ends"][end]
        G = self.G
        d = G[u][v][k] if node == v or not G.has_edge(v, u) else min(G[v][u].values(), key=lambda x: self._weight(x, f))
        return {"node": node, "coords": coords, "cost": self._weight(d, f) * frac,
                "t1": d["t1"] * frac, "steep": d["steep_m"] * frac, "climb": d["climb_m"] * frac,
                "descent": d["descent_m"] * frac, "stairs": d["stairs"]}

    def _tail(self, snap, end, f):
        """從路段一端的節點走到目的地投影點的那一小段（head 的反方向）。"""
        u, v, k = snap["edge"]
        node, coords, frac = snap["ends"][end]
        G = self.G
        # 從 node 走向投影點：node 是 u 就是 u→v 方向，node 是 v 就是 v→u 方向
        d = G[u][v][k] if node == u or not G.has_edge(v, u) else min(G[v][u].values(), key=lambda x: self._weight(x, f))
        return {"node": node, "coords": list(reversed(coords)), "cost": self._weight(d, f) * frac,
                "t1": d["t1"] * frac, "steep": d["steep_m"] * frac, "climb": d["climb_m"] * frac,
                "descent": d["descent_m"] * frac, "stairs": d["stairs"]}

    def best_to(self, reach, lat, lon, f):
        """目的地也接到最近的路段：回傳 (成本, 節點路徑, head, tail) 或 None。"""
        s = self.snap(lat, lon)
        best = None
        for end in (0, 1):
            tl = self._tail(s, end, f)
            if tl["node"] not in reach:
                continue
            c, path, head = reach[tl["node"]]
            if best is None or c + tl["cost"] < best[0]:
                best = (c + tl["cost"], path, head, tl)
        return best

    def reach_from(self, lat, lon, f):
        """從起點出發到所有節點的最低成本：{node: (成本, 節點路徑, head)}。"""
        s = self.snap(lat, lon)
        best = {}
        key = self._weight_key(f)
        for end in (0, 1):
            h = self._head(s, end, f)
            dist, paths = nx.single_source_dijkstra(self.G, h["node"], weight=key)
            for n, c in dist.items():
                c += h["cost"]
                if n not in best or c < best[n][0]:
                    best[n] = (c, paths[n], h)
        return best

    # ----- 預先算每條邊的坡度、時間、陡下坡長度 -----
    def _edge_coords(self, u, v, data):
        G = self.G
        if "geometry" in data:
            coords = [(y, x) for x, y in data["geometry"].coords]
            if dist_m(coords[0], (G.nodes[u]["y"], G.nodes[u]["x"])) > dist_m(coords[-1], (G.nodes[u]["y"], G.nodes[u]["x"])):
                coords.reverse()
        else:
            coords = [(G.nodes[u]["y"], G.nodes[u]["x"]), (G.nodes[v]["y"], G.nodes[v]["x"])]
        return coords

    def _prepare_edges(self):
        G = self.G
        edges = list(G.edges(keys=True, data=True))
        all_pts, owners = [], []
        samples = []
        for i, (u, v, k, d) in enumerate(edges):
            pts, dists = resample_line(self._edge_coords(u, v, d))
            samples.append((pts, dists))
            all_pts.extend(pts)
            owners.extend([i] * len(pts))
        lat = np.array([p[0] for p in all_pts])
        lon = np.array([p[1] for p in all_pts])
        elev = self.terrain.elevation(lat, lon)
        owners = np.array(owners)
        # 休息點：每條邊的取樣點離任何休息點小於 REST_RADIUS_M 就算經過
        near = np.zeros(len(all_pts), dtype=bool)
        if len(self._rest_xy):
            from scipy.spatial import cKDTree
            tree = cKDTree(self._rest_xy)
            px, py = _xy(lat, lon, self.lat0)
            dd, _ = tree.query(np.column_stack([px, py]))
            near = dd < REST_RADIUS_M
        pos = 0
        for i, (u, v, k, d) in enumerate(edges):
            pts, dists = samples[i]
            n = len(pts)
            z = elev[pos: pos + n]
            seg_len = np.diff(dists)
            seg_len[seg_len <= 0] = 1e-6
            slope = np.diff(z) / seg_len
            slope = np.clip(slope, -0.5, 0.5)
            minutes = float(np.sum(seg_len / (tobler_kmh(slope) * 1000 / 60)))  # 速度係數 1 的分鐘數
            steep = float(np.sum(seg_len[slope < STEEP_SLOPE]))
            d["t1"] = minutes
            d["steep_m"] = steep
            d["climb_m"] = float(np.sum(np.maximum(np.diff(z), 0)))
            d["descent_m"] = float(np.sum(np.maximum(-np.diff(z), 0)))
            d["rest"] = bool(near[pos: pos + n].any())
            d["stairs"] = d.get("highway") == "steps"
            for f, key in ((SPEED_NORMAL, "w_n"), (SPEED_LIMITED, "w_l")):
                d[key] = self._weight(d, f)
            pos += n

    @staticmethod
    def _weight(d, f):
        cost = d["t1"] / f + STEEP_WEIGHT * d["steep_m"] / 60.0
        return cost * (1 - REST_DISCOUNT) if d["rest"] else cost

    def _weight_key(self, f):
        if abs(f - SPEED_NORMAL) < 1e-6:
            return "w_n"
        if abs(f - SPEED_LIMITED) < 1e-6:
            return "w_l"
        return lambda u, v, data: min(self._weight(d, f) for d in data.values())

    # ----- 查詢 -----
    def nearest_node(self, lat, lon):
        x, y = _xy(lat, lon, self.lat0)
        i = int(np.argmin((self._nx - x) ** 2 + (self._ny - y) ** 2))
        return self.node_ids[i], float(math.hypot(self._nx[i] - x, self._ny[i] - y))

    def shortest_from(self, lat, lon, speed_factor):
        src, _ = self.nearest_node(lat, lon)
        dist, paths = nx.single_source_dijkstra(self.G, src, weight=self._weight_key(speed_factor))
        return src, dist, paths

    def _best_edge(self, u, v, f):
        return min(self.G[u][v].values(), key=lambda d: self._weight(d, f))

    def build_route(self, path, speed_factor, start, dest, temple, head=None, tail=None):
        """把節點路徑組成前端要的路線資料，並登記 route_id 供導航用。

        head：起點接到最近路段後、走到第一個節點的那一小段（reach_from 給的），座標第 2 點就是投影點。
        """
        G = self.G
        coords = [start]
        t1 = steep = climb = descent = 0.0
        stairs = False
        if head:
            coords.extend(head["coords"])
            t1, steep, climb, descent, stairs = head["t1"], head["steep"], head["climb"], head["descent"], head["stairs"]
        for u, v in zip(path, path[1:]):
            d = self._best_edge(u, v, speed_factor)
            ec = self._edge_coords(u, v, d)
            coords.extend(ec[1:] if dist_m(coords[-1], ec[0]) < 1 else ec)
            t1 += d["t1"]
            steep += d["steep_m"]
            climb += d["climb_m"]
            descent += d["descent_m"]
            stairs |= d["stairs"]
        if len(path) == 1 and not head:
            coords.append((G.nodes[path[0]]["y"], G.nodes[path[0]]["x"]))
        if tail:
            coords.extend(tail["coords"])
            t1 += tail["t1"]
            steep += tail["steep"]
            climb += tail["climb"]
            descent += tail["descent"]
            stairs |= tail["stairs"]
        # 起點、終點接到路網的那一小段（直線）也算進步行時間
        coords.append(dest)
        # 去掉重複點（第 2 點是投影點，一定保留）
        coords = [c for i, c in enumerate(coords) if i <= 1 or dist_m(c, coords[i - 1]) > 0.5]
        if len(coords) < 2:
            coords = [start, dest]
        first_link = dist_m(start, coords[1]) if len(coords) > 1 else 0
        last_link = dist_m(coords[-2], dest) if len(coords) > 1 else 0
        t1 += (first_link + last_link) / (tobler_kmh(0.0) * 1000 / 60)

        samples, sd = resample_line(coords)
        elev = self.terrain.elevation([p[0] for p in samples], [p[1] for p in samples])
        length = sd[-1]
        rest_points = self._rest_along(coords)
        warnings = []
        if stairs:
            warnings.append("路上有階梯，請扶好欄杆慢慢走")
        if steep > 30:
            warnings.append(f"有約 {steep:.0f} 公尺的陡下坡，請放慢腳步")
        walk_min = t1 / speed_factor
        route_id = uuid.uuid4().hex[:12]
        steps = make_steps(coords, temple["name"])
        route = {
            "route_id": route_id,
            "geometry": [[round(float(a), 6), round(float(b), 6)] for a, b in coords],
            "walk_min": round(float(walk_min), 1),
            "length_m": round(float(length), 1),
            "climb_m": round(float(climb), 1),
            "descent_m": round(float(descent), 1),
            "steep_descent_m": round(float(steep), 1),
            "rest_points": rest_points,
            "warnings": warnings,
            "elevation_profile": [[round(float(dd), 1), round(float(z), 1)] for dd, z in zip(sd, elev)],
            "steps": steps,
        }
        self.routes[route_id] = {"route": route, "temple": temple, "speed_factor": speed_factor,
                                 "cum": cumulative(coords), "step_idx": 0}
        return route

    def _rest_along(self, coords, radius=REST_RADIUS_M):
        if not len(self._rest_xy):
            return []
        pts, _ = resample_line(coords, 10)
        px, py = _xy([p[0] for p in pts], [p[1] for p in pts], self.lat0)
        from scipy.spatial import cKDTree
        tree = cKDTree(np.column_stack([px, py]))
        dd, _ = tree.query(self._rest_xy)
        seen, out = set(), []
        for i in np.flatnonzero(dd < radius):
            p = self.rest[i]
            key = (p["name"], p["kind"])
            if key in seen:
                continue
            seen.add(key)
            out.append(p)
        return out[:20]

    def route_to(self, lat, lon, temple, speed_factor):
        """單一目的地（重新規劃、走到站牌用）。temple 只需要 name、lat、lon。"""
        best = self.best_to(self.reach_from(lat, lon, speed_factor), temple["lat"], temple["lon"], speed_factor)
        if best is None:
            raise ValueError("找不到路")
        _, path, head, tail = best
        return self.build_route(path, speed_factor, (lat, lon), (temple["lat"], temple["lon"]), temple, head=head, tail=tail)


def cumulative(coords):
    out = [0.0]
    for a, b in zip(coords, coords[1:]):
        out.append(out[-1] + dist_m(a, b))
    return out


TURN_WORDS = [(30, None), (60, "稍微{side}轉"), (135, "{side}轉"), (180, "向{side}迴轉")]


def make_steps(coords, temple_name):
    """依轉彎角度產生逐步指示。轉角大於 30 度才算一個轉彎。"""
    pts, dists = resample_line(coords, 10)
    steps = []
    last_turn_d = 0.0
    k = 3  # 用前後 30 公尺的方向判斷轉彎，避免小鋸齒
    i = k
    while i < len(pts) - k:
        b1 = bearing(pts[i - k], pts[i])
        b2 = bearing(pts[i], pts[i + k])
        diff = (b2 - b1 + 540) % 360 - 180
        ang = abs(diff)
        if ang >= 30:
            side = "右" if diff > 0 else "左"
            word = next(w for lim, w in TURN_WORDS if ang < lim or lim == 180)
            if word:
                seg = dists[i] - last_turn_d
                steps.append({"instruction": f"直走約 {round(seg / 10) * 10:.0f} 公尺後，" + word.format(side=side),
                              "lat": round(pts[i][0], 6), "lon": round(pts[i][1], 6), "at_m": round(dists[i], 1)})
                last_turn_d = dists[i]
                i += k * 2
                continue
        i += 1
    remain = dists[-1] - last_turn_d
    steps.append({"instruction": f"再直走約 {max(10, round(remain / 10) * 10):.0f} 公尺，就到{temple_name}了",
                  "lat": round(coords[-1][0], 6), "lon": round(coords[-1][1], 6), "at_m": round(dists[-1], 1)})
    return steps
