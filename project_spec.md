# Renthouse Tracker - 系統規格與開發藍圖 (Project Spec)

> **實作狀態標記說明**：✅ 已完成 ｜ 🚧 部分完成（骨架存在，有 TODO）｜ ❌ 未完成

## 1. 專案概述 (Project Overview)
本專案為一個租屋物件評估與管理系統，旨在透過整合通勤時間計算、生活圈等時圈分析以及氣候數據，輔助使用者客觀篩選並紀錄租屋物件。

## 2. 技術堆疊 (Tech Stack)
* **Backend Framework**: Python + FastAPI
* **API 文件**: Swagger UI（FastAPI 內建，路徑 `/docs`）
* **Database**: PostgreSQL + **PostGIS 擴充**（部署方式見第 10 節）
* **ORM / Database Toolkit**: SQLAlchemy（搭配 GeoAlchemy2 處理空間欄位）
* **DB 遷移**: Alembic
* **Background Jobs / Crawler Integration**: 使用 APScheduler（AsyncIOScheduler）定期執行排程抓取，透過可插拔的 `listing_provider` 介面取得物件資料；亦支援透過 `/api/crawler/ingest` 接收外部推送。
* **HTTP Client**: httpx（用於實價登錄 CSV 下載，直接呼叫政府 `/DownloadSeason` 端點）
* **Frontend**: React + Vite + TypeScript（含登入、設定、物件管理、等時圈地圖、實價登錄查詢等完整頁面）
* **套件管理（後端）**: uv
* **套件管理（前端）**: yarn
* **測試**: 後端 `cd backend && uv run python -m pytest tests`（不連資料庫）；前端 `cd frontend && yarn test`（Node 內建 `node --test`，不另裝框架）
* **本機開發 compose**: `docker-compose.yml` 只給本機用，port 一律綁 `127.0.0.1`（Docker 對外開的 port 會繞過防火牆，有測試把關）
* **Migration**: 部署端每次啟動都會在空資料庫或既有資料庫上跑 `alembic upgrade head`；
  `tests/test_migrations_fresh_db.py` 會照 revision 順序模擬空資料庫，同一欄位被加兩次、刪不存在的欄位都會失敗

---

## 3. 核心功能需求 (Core Features)

### 3.1 使用者偏好設定 (User Preferences)
* **條件與願望清單**: 條列式紀錄對租屋的期望（如：採光好、垃圾代收）。
* **現有租屋不滿清單**: 條列式紀錄目前居住地的缺點，作為新物件的避雷參考。
* **公司地址設定**: 設定一筆基準地點（公司/常用地點），用於計算通勤時間與生成等時圈。

### 3.2 物件紀錄與評估 (Property Tracking)
* **手動物件建檔**: 紀錄地區、租金、詳細地址、樓層、管理費、可否養寵、可否開伙、個人評分（1–10）、備忘等欄位。
* **URL 爬蟲輔助建檔**: 貼上租屋網站連結，後端自動解析並填入欄位（`POST /api/houses/scrape`）。
* **自動化資料關聯**: 新增物件時，後端須自動觸發以下行為：
    1. **地理編碼（Geocoding）**: 呼叫 Google Geocoding API，將文字地址轉為經緯度座標（`coordinates`）。✅
    2. **通勤時間計算**: 計算該地址至公司地址的汽/機車通勤時間。✅
    3. **氣候資料關聯**: 檢查並關聯該物件所屬行政區的氣候資料。✅

### 3.3 通勤與生活圈分析 (Commute & Isochrone Analysis)
* **點對點通勤預估**: 根據**抵達時間**（如早上 9:00），分別計算機車與汽車的預估行程時間與距離，並推算需幾點出發；抵達時間記錄於 `CommuteRecords.arrival_time`。✅
* **等時圈篩選 (Isochrone Map)**: 以公司地址為中心，生成「30 分鐘車程」的多邊形範圍 (GeoJSON)，快取於 `IsochroneCache`，用以快速判斷新物件是否落在合理通勤範圍內。✅

### 3.4 氣候數據追蹤 (Climate Data)
* **行政區氣候快取**: 以「行政區」為單位紀錄過去一年的平均濕度與降雨數據。✅
* **API 節流策略**: 僅在資料庫缺乏該行政區資料時，才向外部氣候 API 發出請求並將結果持久化至 DB。✅

### 3.5 爬蟲自動化串接 (Crawler Integration)
* **APScheduler 定期爬取**：透過 `listing_provider` 介面取得物件資料，以排程自動執行，亦可手動觸發或透過 Webhook 推送。✅
* **去重與更新邏輯**: 以 `(source, source_id)` 為唯一鍵。✅
  * 若 DB 中不存在該 `source_id` → 直接新增。
  * 若已存在 → 比對核心欄位（租金、地址、標題），若有變動則更新並記錄 `updated_at`，無變動則跳過。

---

## 4. 認證機制 (Authentication) ✅
本專案為個人使用工具，採**單一管理員帳號 + JWT**的輕量認證策略：
* 管理員帳密以環境變數設定（`ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH`），無需公開註冊。
* 登入後取得 JWT Token，前端存於 `localStorage`，後續 API 請求夾帶 `Authorization: Bearer <token>`。

---

## 5. 資料庫架構規劃 (Database Schema)

* **`User`** ✅
    * `id`: UUID
    * `username`: String (UNIQUE)
    * `password_hash`: String
    * `wishlist`: JSONB (願望清單)
    * `dislikes`: JSONB (不滿清單)
    * `company_label`: String (公司名稱標籤，例如：公司A)
    * `company_address`: String (公司文字地址)
    * `company_coordinates`: GEOMETRY(Point, 4326) (公司座標)
    * `current_address`: Text NULLABLE (現居地址)
    * `current_coordinates`: GEOMETRY(Point, 4326) NULLABLE (現居座標，由 Geocoding 自動填入)
    * `current_district`: String(100) NULLABLE (現居行政區)
    * `commute_arrival_times`: JSONB NULLABLE (使用者設定的目標抵達時間清單，例如：["09:00"]，未設定時預設 09:00)
    * `current_commute_cache`: JSONB NULLABLE (現居→公司通勤快取，格式同 CommuteRecords)

* **`Houses`** ✅
    * `id`: UUID
    * `source`: String (Manual, Crawler, FB_Group)
    * `source_id`: String NULLABLE (爬蟲來源的原始 ID，用於去重)
    * `url`: String NULLABLE (物件來源連結；只收絕對路徑的 http／https，見 `app/url_safety.py`。
      手動新增／編輯填不合格網址回 422；ingest 推來的不合格網址只丟掉網址、物件照存。
      前端打開前再用 `utils/safeUrl.ts` 檢查一次，並以 `noopener` 開新分頁)
    * `title`: String (物件名稱)
    * `address`: String (詳細地址)
    * `district`: String NULLABLE (行政區，例如：台北市中山區)
    * `coordinates`: GEOMETRY(Point, 4326) NULLABLE (經緯度，由 Geocoding 自動填入)
    * `rent_price`: Integer NULLABLE
    * `floor`: String NULLABLE
    * `size_ping`: Float NULLABLE (坪數，Alembic v2 新增)
    * `management_fee`: Integer NULLABLE
    * `pet_friendly`: Boolean NULLABLE
    * `cooking_allowed`: Boolean NULLABLE
    * `parking`: String(20) NULLABLE (停車判斷：「附車位」/「路邊可停」/ NULL。provider 可自行判定；未判定時由列表 tags／price_has_carport 判附車位、再退回標題關鍵字（`services/parking.py`）。前端列表以標題前綴 `(附車位)` 顯示並可篩選)
    * `status`: String (active / rented / dismissed / 待確認，手動新增預設 active，爬蟲預設 待確認)
    * `user_rating`: Integer NULLABLE (個人評分，範圍 1–10)
    * `notes`: Text NULLABLE (個人備忘)
    * `raw_data`: JSONB NULLABLE (爬蟲原始資料備份)
    * `created_at`: Timestamp
    * `updated_at`: Timestamp
    * **UNIQUE CONSTRAINT**: `(source, source_id)` WHERE `source_id IS NOT NULL`

* **`CommuteRecords`** ✅
    * `id`: UUID
    * `house_id`: UUID (Foreign Key → Houses)
    * `company_label`: String (對應 User 的公司標籤)
    * `travel_mode`: String (DRIVE, TWO_WHEELER)
    * `arrival_time`: Time (目標抵達時間，例如：09:00；出發時間由前端以 arrival_time - estimated_time_mins 推算)
    * `estimated_time_mins`: Integer
    * `distance_km`: Float
    * `calculated_at`: Timestamp

* **`IsochroneCache`** ✅
    * `id`: UUID (PK)
    * `company_address_key`: String (公司地址的 hash 或標籤)
    * `travel_mode`: String (DRIVE, TWO_WHEELER)
    * `duration_mins`: Integer (等時圈時間門檻，例如：30)
    * `polygon`: GEOMETRY(Polygon, 4326)
    * `generated_at`: Timestamp

* **`DistrictsClimate`** ✅
    * `district_name`: String (Primary Key)
    * `avg_humidity`: Float
    * `rainy_days_per_year`: Integer
    * `last_updated`: Timestamp

* **`RealPriceRecords`** ✅
    * `id`: String (UUID)
    * `transaction_type`: String (BUY / RENT)
    * `county`: String (縣市，例：台北市)
    * `street`: String (路段名稱，例：中山北路一段)
    * `year`: Integer (西元年)
    * `quarter`: Integer (1~4)
    * `price_min`: Float (買賣：最低每坪單價元；租賃：最低月租金總額元)
    * `price_avg`: Float (買賣：平均每坪單價元；租賃：平均月租金總額元)
    * `price_max`: Float (買賣：最高每坪單價元；租賃：最高月租金總額元)
    * `avg_size_ping`: Float NULLABLE (租賃專用：平均坪數)
    * `sample_count`: Integer (該季該路段筆數)
    * `created_at`: Timestamp
    * **UNIQUE CONSTRAINT**: `(county, street, transaction_type, year, quarter)`

* **`RealPriceSyncStatus`** ✅
    * `id`: Integer (PK, 固定為 1)
    * `status`: String (idle / running / done / error)
    * `total_quarters`: Integer
    * `done_quarters`: Integer
    * `message`: String NULLABLE
    * `started_at`: Timestamp NULLABLE
    * `finished_at`: Timestamp NULLABLE

* **`ImportRuns`**（`import_runs`，每日任務的匯入紀錄）✅
    * `id`: String (UUID)
    * `ran_at`: Timestamp（含時區；有索引，列表依此新到舊）
    * `fetched`: Integer NULLABLE（抓到幾筆；部署端自己的排程不知道過濾前的數量，留空）
    * `skipped`: Integer NULLABLE（不符條件略過幾筆）
    * `checked`: Integer NULLABLE（下架檢查了幾筆）
    * `created` / `updated` / `offline`: JSONB 陣列，每筆 `{house_id, title, district, size_ping, rent_price, source}`；
      `house_id` 可為 null（對不到物件時前端只顯示文字、不給連結）
    * `created_at`: Timestamp

---

## 6. API 端點規劃 (API Endpoints)

完整互動式文件由 Swagger UI 自動生成，路徑為 `/docs`。

### 認證 (Auth)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| POST | `/api/auth/login` | 登入，回傳 JWT Token | ✅ |

### 使用者偏好 (Preferences)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| GET | `/api/preferences` | 取得目前偏好設定（公司地址、現居地址、願望清單等）| ✅ |
| PUT | `/api/preferences` | 更新偏好設定（含現居地址，自動 Geocoding + 抓氣候）| ✅ |
| GET | `/api/preferences/current-residence/commute` | 取得現居→公司通勤快取 | ✅ |
| POST | `/api/preferences/current-residence/commute/refresh` | 重新計算現居→公司通勤並快取 | ✅ |
| GET | `/api/preferences/current-residence/air-quality` | 取得現居所在區的空氣品質 | ✅ |
| GET | `/api/preferences/current-residence/forecast` | 取得現居所在區的天氣預報 | ✅ |

### 物件管理 (Houses)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| GET | `/api/houses` | 列出物件（支援篩選：`status`, `district`, `min_rent`, `max_rent`, `pet_friendly`；回傳含 `source_id` 供本機下架檢查）| ✅ |
| POST | `/api/houses` | 手動新增物件（觸發 Geocoding + 通勤計算）| ✅ |
| POST | `/api/houses/scrape` | 貼入 URL，自動解析並回傳預填欄位（591 使用 Playwright 渲染頁面，從 DOM 提取完整欄位；其他網站使用 OG/Meta 降級）| ✅ |
| GET | `/api/houses/{id}` | 取得物件詳情（含通勤記錄）| ✅ |
| PATCH | `/api/houses/{id}` | 更新物件資訊（評分、備忘、狀態等）| ✅ |
| DELETE | `/api/houses/{id}` | 刪除物件 | ✅ |
| POST | `/api/houses/{id}/geocode` | 手動重新 geocode 單筆物件 | ✅ |
| GET | `/api/houses/{id}/air-quality` | 取得物件所在區的空氣品質 | ✅ |
| GET | `/api/houses/{id}/forecast` | 取得物件所在區的天氣預報 | ✅ |

### 通勤 (Commute)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| GET | `/api/houses/{id}/commute` | 取得該物件的通勤記錄 | ✅ |
| POST | `/api/houses/{id}/commute/refresh` | 重新計算通勤時間 | ✅ |

### 等時圈 (Isochrone)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| GET | `/api/isochrone` | 取得目前公司地址的等時圈 GeoJSON | ✅ |
| POST | `/api/isochrone/refresh` | 強制重新生成等時圈（快取失效）| ✅ |

### 氣候 (Climate)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| GET | `/api/climate/{district}` | 取得指定行政區的氣候資料 | ✅ |

### 實價登錄 (RealPrice)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| POST | `/api/real-price/sync` | 觸發背景下載任務（httpx 下載政府 CSV，10 年）| ✅ |
| GET | `/api/real-price/sync/status` | 查詢下載進度 | ✅ |
| GET | `/api/real-price/query?county=台北市&street=中山北路一段` | 查詢路段近 10 年買賣/租賃每坪統計 | ✅ |
| GET | `/api/real-price/debug` | 診斷：回傳縣市資料筆數與範例路段 | ✅ |
| GET | `/api/real-price/debug/csv-headers` | 診斷：下載並回傳 CSV 欄位名稱 | ✅ |

### 爬蟲排程 (Crawler)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| POST | `/api/crawler/run` | 手動觸發爬蟲（背景執行，需 JWT）| ✅ |
| GET | `/api/crawler/status` | 查詢爬蟲最近執行時間與結果（需 JWT）| ✅ |
| POST | `/api/crawler/ingest` | 接收外部推送的物件清單（需 JWT）| ✅ |

### 匯入紀錄 (ImportRuns)
| Method | Path | 說明 | 狀態 |
|--------|------|------|------|
| POST | `/api/import-runs` | 寫入一次每日任務的結果（需 JWT；新增＋更新＋下架合計最多 2000 筆，計數與數值有上限，字串不可含 NUL，`ran_at` 不得晚於現在 1 小時以上）| ✅ |
| GET | `/api/import-runs?limit=30` | 依執行時間新到舊列出（需 JWT；`limit` 1–50，預設 30）| ✅ |

---

## 7. 外部 API 與服務 (External Services)

1. **Google Geocoding API**: 將文字地址轉為經緯度座標（手動建檔與爬蟲資料皆需）。✅
2. **Google Maps Routes API**: 用於精準計算物件到公司的汽/機車通勤時間（含出發時間參數）。✅

**Google API 呼叫節流原則**（兩支都按次計費）✅：
* 爬蟲存檔只對「新物件」或「既有物件沒有座標」geocode；既有物件就算地址不同也沿用原座標（爬蟲地址多半只到行政區）；同一批次相同地址只查一次（查不到也不重試）。
* `POST /api/houses/{id}/geocode` 遇到已有座標且有行政區的物件直接沿用，只重算通勤（缺行政區才查，順便補 district）。
* `PUT /api/preferences` 地址沒變且已有座標時不重新 geocode；現居通勤快取只在現居地址、公司地址或抵達時間有變時才清除。
* 前端「全部重算」排除 已租定／已放棄／已下架 的物件。
3. **Mapbox Isochrone API（或 TravelTime API）**: 用於取得公司周邊 30 分鐘車程的多邊形範圍 (GeoJSON)。✅
4. **CWA（中央氣象署）或 Open-Meteo API**: 取得行政區層級的歷史濕度與降雨資料。✅（使用 Open-Meteo Archive API，無需 Key）
5. **物件資料來源**：透過可插拔的 `listing_provider` 介面取得物件清單，以 APScheduler 定期執行；亦支援 `/api/crawler/ingest` Webhook 接收外部推送。✅

---

## 8. 前端現有頁面清單

| 路由 | 元件 | 狀態 |
|------|------|------|
| `/login` | LoginPage | ✅ |
| `/` | HousesPage（物件列表＋篩選排序＋刪除，NavBar 含等時圈入口；進入詳情後回上頁可恢復排序篩選與滾動位置） | ✅ |
| `/houses/new` | NewHousePage（URL 自動帶入 + 手動填寫） | ✅ |
| `/houses/:id/edit` | EditHousePage（編輯欄位） | ✅ |
| `/houses/:id` | HouseDetailPage（完整資訊＋通勤時程預估＋現居 vs 此物件比較）| ✅ |
| `/preferences` | PreferencesPage（公司地址＋願望清單＋不滿清單） | ✅ |
| `/isochrone` | IsochronePage（Leaflet 地圖＋重新生成＋物件座標標記＋popup 含詳情連結） | ✅ |
| `/real-price` | RealPricePage（縣市＋路段查詢，買賣/租賃折線圖＋統計表，首次觸發政府資料下載） | ✅ |
| `/import-runs` | ImportRunsPage（最近 30 次每日任務：筆數摘要＋新增／更新／下架物件，可點進物件詳情；手機版導覽列可左右滑動） | ✅ |

---

## 9. 爬蟲自動化串接 ✅

以 APScheduler 在後端直接排程，由 `listing_provider.py` 提供物件資料。

### 架構

| 元件 | 路徑 |
|------|------|
| 物件資料 Provider 介面（多來源彙整） | `backend/app/services/listing_provider.py` |
| 591 Provider（Playwright，不隨 repo 發佈） | `backend/app/services/crawler_private.py` |
| 停車關鍵字判斷 | `backend/app/services/parking.py` |
| APScheduler 排程器 | `backend/app/scheduler.py` |
| 手動觸發 / 狀態查詢 API | `backend/app/routers/crawler.py` |

`listing_provider.fetch_listings()` 會依 `crawler_config.PROVIDERS` 清單依序抓取所有來源並合併，
再交由 `save_listings()` 統一過濾去重。各來源在 `PROVIDER_MODULES` 註冊為 `"模組路徑:函式名"`，
模組不存在時自動略過；provider 若已附經緯度（`coordinates`），會直接沿用、跳過 Google Geocoding。

### 搜尋條件設定

`backend/app/crawler_config.py` 是範例預設值；個人條件寫在 `backend/app/crawler_config_local.py`
（已被 .gitignore 排除），同名變數會覆蓋預設值：

```python
PROVIDERS = ["591"]   # 每日任務依序抓取的資料來源
PROVIDER_MODULES = {"591": "app.services.crawler_private:fetch_591_listings"}
REGION_IDS = [1, 3]   # 台北 + 新北
KIND = "1"            # 591 房型：1=整層住家、2=獨立套房…；多種用逗號分隔，會分開搜尋
RENT_MAX = 30000      # 租金上限
AREA_MIN = 25         # 25 坪以上
PET = True
COOK = True
EXCLUDE_BASEMENT = True           # 地下室
EXCLUDE_ROOFTOP_ADDITION = True   # 頂樓加蓋
EXCLUDE_TOP_FLOOR = True          # 所在樓層＝總樓層（含 1F/1F 平房、透天）
CRON = "0 8 * * *"    # 每天早上 8 點
```

### `.env` 只需設定開關

```
CRAWLER_ENABLED=true
```

### 爬蟲流程

1. 呼叫 `listing_provider.fetch_listings()` 取得物件清單（支援分頁）
2. 每筆物件套用 **條件過濾**（`filter_listings` 同一套規則）→ **(source, source_id) 查既有** → **geocoding（僅新物件或缺座標者）** → **新增或更新**

### Provider 介面 Schema

`fetch_listings()` 回傳格式：

```python
{
    "source":     str,           # 資料來源名稱
    "source_id":  str,           # 來源平台的物件 ID（用於去重）
    "title":      str,
    "address":    str,
    "district":   str | None,
    "rent_price": int | None,
    "floor":      str | None,
    "size_ping":  float | None,
    "url":        str | None,
    "raw_data":   dict | None,
}
```

### API 端點

| Method | Path | 說明 |
|--------|------|------|
| POST | `/api/crawler/run` | 手動立即觸發爬蟲（需 JWT）|
| GET | `/api/crawler/status` | 查詢最近一次執行時間與結果（需 JWT）|
| POST | `/api/crawler/ingest` | 接收外部推送的物件清單（本地爬蟲 + Webhook 共用）|

### 注意事項
- `listing_provider.py` 依 `PROVIDERS` 彙整多來源，各來源以 `source` 區分、`(source, source_id)` 去重
- 爬蟲僅抓清單摘要資料（address 通常只有行政區），詳細地址需另爬詳情頁或手動補充
### 本機抓取 → 部署端 ✅

抓取可以在本機跑、結果推到部署端：

1. `scheduler.collect_listings()` 依 `crawler_config` 逐縣市、逐房型抓取（伺服器排程 `run_crawler()` 也共用）。
   591 的 `kind` 一次只認一個值，`KIND = "1,2"` 會拆成兩次搜尋
2. `scheduler.filter_listings()` 在本機套用搜尋條件（關鍵字、行政區、樓層、坪數、寵物、開伙）。
   部署端的 image 不含本機設定檔，條件只能在本機套
3. `remote_sync.push_listings()` 推送過濾後的物件：`RemoteBackend` 登入部署端，分批（預設 100 筆）POST
   `/api/crawler/ingest`；部署端只做 geocoding、去重存檔（`save_listings(apply_filters=False)`），
   所以本機不需要 Google 金鑰
4. `remote_sync.verify_remote()` 取回部署端 `GET /api/houses`（含 `source_id`），在本機檢查未結案物件是否下架，
   下架的以 `PATCH /api/houses/{id}` 回寫 `已下架`；檢查失敗保守視為仍在線。
   只檢查呼叫端指定來源（`sources`）且 `source_id` 格式安全的物件，**不使用部署端回傳的 url**，
   避免部署端資料被竄改時讓本機去請求任意網址
5. 部署端網址必須是 https（本機開發的 localhost 除外），且不可內嵌帳密／query／fragment，因為登入會送出帳密
6. 本機需在 `backend/.env` 設 `BACKEND_URL`、`BACKEND_USER`、`BACKEND_PASS`；部署端保持 `CRAWLER_ENABLED=false`
7. 每次任務結束以 `scheduler.import_run_payload()` 組出匯入紀錄，`RemoteBackend.record_run()` POST 到
   `/api/import-runs`，網站「匯入紀錄」頁登入後可看。紀錄只存在部署端資料庫，不寫本機檔案；
   部署端自己的排程（`run_daily_job`）也是直接寫進同一張表，但爬蟲失敗或因上一次還在跑而略過時不寫，
   避免空紀錄看起來像「沒有變動」。清單合計超過 2000 筆時截斷後照樣保存（物件已入庫，紀錄不整筆丟掉）。
   新物件建立時明確給 UUID，紀錄裡才一定帶得到 `house_id`

---

## 10. 部署（Docker image＋GitHub Actions）

`.github/workflows/deploy-vps.yml`：PR 只跑測試；push 到 main（或推 `vX.Y.Z` tag）才建 image 推到 GHCR，
`DEPLOY_ENABLED=true` 時再 SSH 到主機部署。安全條件由 `backend/tests/test_deploy_workflow.py` 把關。

- **Image**：`ghcr.io/<repo owner>/renthouse-backend`、`renthouse-frontend`，前後端同一個版號（`sha-xxxxxxx` 或 `X.Y.Z`），不推 `latest`。
  從 git checkout 建置，被 `.gitignore` 排除的私有檔與 `.env` 不會進 image
- **前端網址**：前後端同網域，由反向代理把 `/api/*` 轉給後端、其餘給前端。
  網址在 build 時寫進 js（repo Variables 的 `PUBLIC_URL`），不寫死在 repo；
  本機 `docker-compose.yml` 沒給網址時用 `__API_URL__` 佔位，前端容器啟動時由 `docker-entrypoint.d/40-api-url.sh` 換掉
- **前端容器**：`nginx-unprivileged`（uid 101、聽 8080），`/assets/` 長快取（檔名帶 hash）、其餘 `no-cache`，可設成唯讀
- **後端容器**：啟動時先跑 `alembic upgrade head`；只寫 `/tmp`（uv 快取、Chromium），可用非 root、唯讀執行
  （需設 `HOME=/tmp`、`UV_NO_SYNC=1`、`UV_CACHE_DIR=/tmp/uv-cache`）
- **Repo 設定**：Variables `PUBLIC_URL`、`DEPLOY_ENABLED`；Secrets `DEPLOY_SSH_KEY`、`DEPLOY_KNOWN_HOSTS`、`DEPLOY_HOST`、`DEPLOY_PORT`（選填）。
  SSH 金鑰在主機端應以 `command=` 綁死只能執行部署腳本，CI 送出的字串只有 image tag
- 主機端的 compose、反向代理與部署腳本不在這個 repo

