"""全專案共用的設定：路徑、服務範圍、預設起點、評分參數。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = ROOT / "cache"
STATIC = ROOT / "static"

# 服務範圍：嘉義縣民雄鄉、新港鄉（路網與地形只下載這個框）
SERVICE_TOWNS = ("民雄鄉", "新港鄉")
SERVICE_COUNTY = "嘉義縣"
BBOX = {"south": 23.495, "north": 23.600, "west": 120.295, "east": 120.515}

PRESETS = [
    {"name": "民雄火車站", "lat": 23.55566, "lon": 120.43167},
    {"name": "國立中正大學", "lat": 23.56339, "lon": 120.47472},
    {"name": "新港市區（新港鄉公所）", "lat": 23.55316, "lon": 120.34555},
]

# 步行評分
SPEED_NORMAL = 0.8      # 一般長輩速度係數
SPEED_LIMITED = 0.55    # 腳不好、拄拐杖
STEEP_SLOPE = -0.08     # 比這更陡的下坡要懲罰
STEEP_WEIGHT = 2.0      # 每公尺陡下坡折算的額外分鐘數 ×（1/60）
REST_DISCOUNT = 0.15    # 經過休息點附近的路段成本打折
REST_RADIUS_M = 30
CANDIDATES = 8          # 每次推薦先挑最近的幾間廟再算路線
DEFAULT_MAX_WALK_MIN = 10   # 說「不要太遠」時的步行上限
LONG_WALK_MIN = 15          # 超過就建議搭公車
OFF_ROUTE_M = 40
ARRIVE_M = 25

SOURCE_TEMPLES = "內政部全國宗教資訊網 寺廟登記資料（政府資料開放授權條款第 1 版）"
SOURCE_DTM = "內政部 20 公尺網格數值高程模型（嘉義縣，2025 年版，政府資料開放授權條款第 1 版）"
SOURCE_OSM = "© OpenStreetMap contributors（ODbL）"
