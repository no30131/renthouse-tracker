"""
爬蟲搜尋條件設定（範例預設值）

這裡調整你想抓的物件條件，不是機密資訊所以不放 .env。
個人條件請寫在同目錄的 crawler_config_local.py（已被 .gitignore 排除），
裡面定義的同名變數會覆蓋這裡的預設值。
"""

# 資料來源清單，每日任務會依序全部抓取後合併去重
PROVIDERS = ["591"]

# 來源名稱 → "模組路徑:函式名"；模組不存在時該來源自動略過
PROVIDER_MODULES: dict[str, str] = {
    "591": "app.services.crawler_private:fetch_591_listings",
}

# 縣市 ID 清單（台北=1, 基隆=2, 新北=3, 桃園=6）
REGION_IDS = [1]

# 行政區 ID（空 list = 整個縣市都抓）
SECTION_IDS: list[int] = []

# Per-region 行政區限制：{region_id: [section_id, ...]}，覆蓋 SECTION_IDS
REGION_SECTION_IDS: dict[int, list[int]] = {}

# 房屋類型：1=整層住家、2=獨立套房、3=分租套房、4=雅房；多種用逗號分隔（例如 "1,2"），
# 591 搜尋一次只認一個類型，每種會分開搜
KIND = "1"

# 租金範圍（0 = 不限）
RENT_MIN = 0
RENT_MAX = 30000

# 最小坪數（0 = 不限）
AREA_MIN = 0

# 篩選條件
PET = False   # 只要可養寵物
COOK = False  # 只要可開伙
HAS_IMAGE = True

# 每次最多抓幾頁（每頁 30 筆）
MAX_PAGES = 5

# 標題關鍵字黑名單（包含任一字串即跳過）
EXCLUDE_KEYWORDS: list[str] = ["共生", "共享", "分租", "雅房", "套房"]

# 行政區黑名單（district 欄位包含任一字串即跳過）
EXCLUDE_DISTRICTS: list[str] = []

# 樓層排除（看 591 樓層欄位，例如 "3F/5F"）
EXCLUDE_BASEMENT = True          # 地下室（B1 等）
EXCLUDE_ROOFTOP_ADDITION = True  # 頂樓加蓋
EXCLUDE_TOP_FLOOR = True         # 所在樓層＝總樓層（含 1F/1F 的平房、透天）

# 排程 Cron（台北時間）
# 格式：分 時 日 月 週
CRON = "0 8 * * *"  # 每天早上 8 點

try:
    from app.crawler_config_local import *  # noqa: E402,F401,F403
except ModuleNotFoundError:
    pass
