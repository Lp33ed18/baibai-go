"""地形高度：內政部 20 公尺網格數值高程模型（嘉義縣分幅，2025 年版）。

第一次執行時下載嘉義縣分幅壓縮檔（約 33 MB），只取服務範圍內的格點存成 cache/dtm.npz。
來源索引：data.gov.tw 資料集 176927（政府資料開放授權條款第 1 版）。
座標系統：TWD97 TM2（EPSG:3826），高程 TWVD2001。
"""
import io
import logging
import ssl
import urllib.parse
import urllib.request
import zipfile

import numpy as np
from pyproj import Transformer

from .config import BBOX, CACHE

log = logging.getLogger(__name__)

ZIP_URL = ("https://www.tgos.tw/MDE/VirtualDir_TC/Product/e0be7bc8-714c-40b5-9658-b9269a1a73df/"
           + urllib.parse.quote("分幅_嘉義縣20MDEM(2025).zip"))
CACHE_FILE = CACHE / "dtm.npz"
STEP = 20.0

_to_tm2 = Transformer.from_crs("EPSG:4326", "EPSG:3826", always_xy=True)


def _bbox_tm2(margin=200.0):
    xs, ys = _to_tm2.transform([BBOX["west"], BBOX["east"], BBOX["west"], BBOX["east"]],
                               [BBOX["south"], BBOX["south"], BBOX["north"], BBOX["north"]])
    return min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin


def build_cache():
    CACHE.mkdir(parents=True, exist_ok=True)
    log.info("下載地形資料（內政部 20 m DEM，嘉義縣，約 33 MB）…")
    # 用 Windows 的憑證驗證（truststore）：TGOS 的憑證缺 Subject Key Identifier，
    # Python 3.13 內建的 OpenSSL 嚴格模式會拒絕，但 Windows 驗證可以通過
    import truststore
    ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    with urllib.request.urlopen(ZIP_URL, timeout=600, context=ctx) as r:
        raw = r.read()
    x0, x1, y0, y1 = _bbox_tm2()
    pts = []
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name in z.namelist():
            if not name.endswith(".hdr"):
                continue
            hdr = [s.strip() for s in z.read(name).decode("big5", "replace").splitlines()]
            # 檔頭第 9–12 行：欄數、列數、第一個格點的 E、N（不確定是上緣或下緣，上下都放寬一幅）
            ncols, nrows, ex, ny = int(hdr[8]), int(hdr[9]), float(hdr[10]), float(hdr[11])
            span_y = nrows * STEP
            if ex > x1 or ex + ncols * STEP < x0 or ny - span_y > y1 or ny + span_y < y0:
                continue
            data = np.array(z.read(name[:-4] + ".grd").split(), dtype=np.float64).reshape(-1, 3)
            keep = (data[:, 0] >= x0) & (data[:, 0] <= x1) & (data[:, 1] >= y0) & (data[:, 1] <= y1)
            pts.append(data[keep])
    pts = np.concatenate(pts)
    gx0, gy0 = pts[:, 0].min(), pts[:, 1].min()
    ix = np.round((pts[:, 0] - gx0) / STEP).astype(int)
    iy = np.round((pts[:, 1] - gy0) / STEP).astype(int)
    grid = np.full((iy.max() + 1, ix.max() + 1), np.nan, dtype=np.float32)
    grid[iy, ix] = pts[:, 2]
    np.savez_compressed(CACHE_FILE, x0=gx0, y0=gy0, step=STEP, z=grid)
    log.info("地形快取完成：%d×%d 格", grid.shape[1], grid.shape[0])


class Terrain:
    def __init__(self):
        if not CACHE_FILE.exists():
            build_cache()
        d = np.load(CACHE_FILE)
        self.x0, self.y0, self.step = float(d["x0"]), float(d["y0"]), float(d["step"])
        z = d["z"].astype(np.float64)
        if np.isnan(z).any():  # 少數缺值用整體中位數補，避免路線中斷
            z[np.isnan(z)] = np.nanmedian(z)
        self.z = z

    def elevation(self, lats, lons):
        """雙線性內插；輸入可為純量或陣列（WGS84）。"""
        x, y = _to_tm2.transform(np.asarray(lons, dtype=float), np.asarray(lats, dtype=float))
        fx = np.clip((np.asarray(x) - self.x0) / self.step, 0, self.z.shape[1] - 1.001)
        fy = np.clip((np.asarray(y) - self.y0) / self.step, 0, self.z.shape[0] - 1.001)
        i, j = np.floor(fy).astype(int), np.floor(fx).astype(int)
        dy, dx = fy - i, fx - j
        z = self.z
        return (z[i, j] * (1 - dx) * (1 - dy) + z[i, j + 1] * dx * (1 - dy)
                + z[i + 1, j] * (1 - dx) * dy + z[i + 1, j + 1] * dx * dy)


def cached():
    return CACHE_FILE.exists()
