"""TDX 運輸資料流通服務的連線（金鑰只從 .env 讀：TDX_CLIENT_ID、TDX_CLIENT_SECRET）。"""
import os
import time

import requests

TOKEN_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
BASE = "https://tdx.transportdata.tw/api"

_token = {"value": None, "exp": 0.0}


def has_keys():
    return bool(os.environ.get("TDX_CLIENT_ID") and os.environ.get("TDX_CLIENT_SECRET"))


def _auth():
    if _token["value"] and time.time() < _token["exp"] - 60:
        return _token["value"]
    r = requests.post(TOKEN_URL, data={"grant_type": "client_credentials",
                                       "client_id": os.environ["TDX_CLIENT_ID"],
                                       "client_secret": os.environ["TDX_CLIENT_SECRET"]}, timeout=20)
    r.raise_for_status()
    d = r.json()
    _token.update(value=d["access_token"], exp=time.time() + d.get("expires_in", 3600))
    return _token["value"]


_last = [0.0]
MIN_GAP_S = 0.6  # 免費會員有每秒呼叫次數上限，兩次呼叫之間至少隔一下


calls = [0]  # 呼叫上游的次數（/api/health 的 tdx_calls）


class RateLimited(Exception):
    """上游回 429（超過呼叫上限）。"""


def get(path, _wait=True, **params):
    """_wait=False：遇到 429 直接丟 RateLimited，不等（即時動態用，不能讓使用者等一分鐘）。"""
    params.setdefault("$format", "JSON")
    for attempt in range(10):
        wait = _last[0] + MIN_GAP_S - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        calls[0] += 1
        r = requests.get(BASE + path, params=params, timeout=60,
                         headers={"Authorization": f"Bearer {_auth()}", "Accept-Encoding": "gzip"})
        if r.status_code == 429 and not _wait:
            raise RateLimited(path)
        if r.status_code == 429:  # 超過呼叫上限（班表 API 每分鐘 5 次）：等到額度重置再試
            reset = r.headers.get("RateLimit-Reset") or r.headers.get("Retry-After") or "15"
            time.sleep(min(65.0, float(reset) + 1))
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()
