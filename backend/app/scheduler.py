"""
APScheduler 排程模組

負責定時觸發租屋物件抓取，並將結果套用
等時圈過濾 → 去重 → 新增/更新 流程。
"""

import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy.orm import Session

import app.crawler_config as cc
from app.database import SessionLocal
from app.models.house import House
from app.models.user import User
from app.services.listing_provider import fetch_listings
from app.services.geocoding import geocode
from app.services.import_runs import MAX_ENTRIES, ImportRunCreate, build_import_run
from app.services.parking import parking_from_text
from app.url_safety import safe_url_or_none

logger = logging.getLogger(__name__)

# 爬蟲最近一次執行結果（供 API 查詢用）
crawler_status: dict = {
    "last_run": None,
    "last_result": None,
    "running": False,
}

_COMPARE_FIELDS = ["title", "rent_price", "address", "parking"]
_SKIP_VERIFY_STATUSES = {"已下架", "已租定", "已放棄"}


def _tags_text(item: dict) -> str:
    raw_tags = item.get("tags") or (item.get("raw_data") or {}).get("tags") or []
    return " ".join(
        t.get("name") or t.get("label") or str(t) if isinstance(t, dict) else str(t)
        for t in raw_tags
    )


def _meets_conditions(item: dict) -> bool:
    title_and_tags = item.get("title", "") + " " + _tags_text(item)
    if any(kw in title_and_tags for kw in cc.EXCLUDE_KEYWORDS):
        return False

    district = item.get("district") or ""
    if any(d in district for d in cc.EXCLUDE_DISTRICTS):
        return False

    # 591 樓層欄位：地下室含 B；NF/NF 表示當層 == 總樓層
    floor_str = item.get("floor") or ""
    if cc.EXCLUDE_ROOFTOP_ADDITION and "頂樓加蓋" in floor_str:
        return False
    if cc.EXCLUDE_BASEMENT and "B" in floor_str.upper():
        return False
    _m = re.match(r"(\d+)F/(\d+)F", floor_str, re.IGNORECASE)
    if cc.EXCLUDE_TOP_FLOOR and _m and _m.group(1) == _m.group(2):
        return False

    # 坪數、寵物、開伙沒寫（None）就保留，交由人工判斷
    size_ping = item.get("size_ping")
    if cc.AREA_MIN and size_ping is not None and size_ping < cc.AREA_MIN:
        return False
    if cc.PET and item.get("pet_friendly") is False:
        return False
    if cc.COOK and item.get("cooking_allowed") is False:
        return False
    return True


def filter_listings(listings: list[dict]) -> tuple[list[dict], int]:
    """依 crawler_config 的條件過濾，回傳（留下的物件, 略過筆數）。

    要在有個人設定的那一端呼叫：部署端的 image 不含 crawler_config_local.py，
    用公開版預設值過濾會丟掉本機要的物件。
    """
    kept: list[dict] = []
    for item in listings:
        if not item.get("source_id") or not _meets_conditions(item):
            continue
        item = dict(item)
        # 搜尋時已要求可養寵物／可開伙，沒寫的就是符合
        if cc.PET and item.get("pet_friendly") is None:
            item["pet_friendly"] = True
        if cc.COOK and item.get("cooking_allowed") is None:
            item["cooking_allowed"] = True
        kept.append(item)
    return kept, len(listings) - len(kept)


async def save_listings(all_listings: list[dict], *, apply_filters: bool = True) -> dict:
    """將爬蟲結果做條件過濾、geocoding 後存入 DB。

    伺服器排程用預設的 apply_filters=True；ingest API 收的是本機已用個人條件
    過濾過的物件，傳 False，免得被部署端的公開版預設條件再刪一輪。
    """
    created = updated = skipped = 0
    created_entries: list[dict] = []
    updated_entries: list[dict] = []
    # 爬蟲清單的地址常常只到行政區，同一批大量重複；查不到（None）也記下，避免同批重試
    geocode_cache: dict[str, tuple[float, float] | None] = {}
    db: Session = SessionLocal()
    try:
        for item in all_listings:
            source_id = item.get("source_id")
            if not source_id or (apply_filters and not _meets_conditions(item)):
                skipped += 1
                continue

            title = item.get("title", "")
            # 停車：provider 未判定時，用 591 列表現成的「有車位」tag / price_has_carport 補上，
            # 再退回標題關鍵字（只用既有資料，不另爬詳情頁）
            if not item.get("parking"):
                raw_data = item.get("raw_data") or {}
                if "車位" in _tags_text(item) or str(raw_data.get("price_has_carport")) == "1":
                    item["parking"] = "附車位"
                else:
                    item["parking"] = parking_from_text(title)

            address = item.get("address", "")
            source = item.get("source", "Crawler")
            existing = db.query(House).filter(
                House.source == source,
                House.source_id == source_id,
            ).first()

            # provider 若已提供座標，直接沿用；否則只在「新物件／舊物件沒座標」時才 geocode。
            # 每日爬蟲大多是重複出現的舊物件，若每筆都打 Google 會被重複計費。
            # 舊物件地址變動不重查：爬蟲地址多半只到行政區，重查會把手動補的精確座標蓋成行政區中心。
            coords = item.get("coordinates")
            needs_coords = existing is None or existing.coordinates is None
            if coords is None and address and needs_coords:
                if address not in geocode_cache:
                    geocode_cache[address] = await geocode(address)
                coords = geocode_cache[address]

            if existing:
                changed = False
                for field in _COMPARE_FIELDS:
                    new_val = item.get(field)
                    if new_val is not None and getattr(existing, field) != new_val:
                        setattr(existing, field, new_val)
                        changed = True
                if coords and needs_coords:
                    existing.coordinates = from_shape(Point(*coords), srid=4326)
                    changed = True
                if changed:
                    db.commit()
                    updated += 1
                    updated_entries.append(_house_log_entry(existing))
            else:
                house = House(
                    # 明確給 id，匯入紀錄才一定帶得到 house_id，不靠資料庫寫入後回填
                    id=uuid.uuid4(),
                    source=source,
                    source_id=source_id,
                    status="待確認",
                    title=item.get("title", ""),
                    address=address,
                    rent_price=item.get("rent_price"),
                    # ingest 收的是外部推來的原始資料，網址不合格只丟掉網址、物件照存
                    url=safe_url_or_none(item.get("url")),
                    district=item.get("district"),
                    floor=item.get("floor"),
                    size_ping=item.get("size_ping"),
                    pet_friendly=(
                        item["pet_friendly"] if item.get("pet_friendly") is not None
                        else (True if cc.PET else None)
                    ),
                    cooking_allowed=(
                        item["cooking_allowed"] if item.get("cooking_allowed") is not None
                        else (True if cc.COOK else None)
                    ),
                    parking=item.get("parking"),
                    raw_data=item.get("raw_data"),
                )
                if coords:
                    lng, lat = coords
                    house.coordinates = from_shape(Point(lng, lat), srid=4326)
                db.add(house)
                db.commit()
                created += 1
                created_entries.append(_house_log_entry(house))
    finally:
        db.close()

    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "created_titles": created_entries,
        "updated_titles": updated_entries,
    }


# 591 region_id → 縣市，用來補地址前綴
_CITY_PREFIX = {1: "台北市", 2: "基隆市", 3: "新北市", 6: "桃園市", 15: "台南市"}

_TW_CITIES = (
    "台北市", "新北市", "桃園市", "台中市", "台南市", "高雄市", "基隆市", "新竹市", "嘉義市",
    "新竹縣", "苗栗縣", "彰化縣", "南投縣", "雲林縣", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
    "台東縣", "澎湖縣", "金門縣", "連江縣",
)
_TW_CITY_PREFIXES = _TW_CITIES + tuple(c.replace("台", "臺") for c in _TW_CITIES if "台" in c)


def _with_city(address: str, city: str) -> str:
    """地址沒寫縣市時補上；只寫行政區的地址，geocoder 可能定位到別縣市的同名區。"""
    if not city or not address or address.startswith(_TW_CITY_PREFIXES):
        return address
    return city + address


async def collect_listings() -> list[dict]:
    """依 crawler_config 逐縣市抓取物件並合併（去重交給 save_listings）。

    伺服器排程（run_crawler）與本機推送腳本共用。
    """
    all_listings: list[dict] = []
    # 591 的 kind 帶 "1,2" 只會認第一個，多種類型要分開搜
    kinds = [k.strip() for k in str(cc.KIND).split(",") if k.strip()] or [""]
    for region_id in cc.REGION_IDS:
        section_ids = cc.REGION_SECTION_IDS.get(region_id) or cc.SECTION_IDS or None
        city = _CITY_PREFIX.get(region_id, "")
        for kind in kinds:
            partial = await fetch_listings(
                region_id=region_id,
                section_ids=section_ids,
                kind=kind,
                rent_min=cc.RENT_MIN,
                rent_max=cc.RENT_MAX,
                area_min=cc.AREA_MIN,
                pet=cc.PET,
                cook=cc.COOK,
                has_image=cc.HAS_IMAGE,
                max_pages=cc.MAX_PAGES,
            )
            for item in partial:
                item["address"] = _with_city(item.get("address", ""), city)
            all_listings.extend(partial)
    return all_listings


async def run_crawler() -> dict:
    """執行一次物件抓取並處理結果，回傳統計資訊。"""
    if crawler_status["running"]:
        logger.info("爬蟲已在執行中，跳過本次排程")
        return {"skipped": True, "reason": "already_running"}

    crawler_status["running"] = True
    crawler_status["last_run"] = datetime.now(timezone.utc).isoformat()

    try:
        result = await save_listings(await collect_listings())
        logger.info("爬蟲完成: %s", result)
        crawler_status["last_result"] = result
        return result

    except Exception as exc:
        logger.error("爬蟲執行失敗: %s", exc, exc_info=True)
        crawler_status["last_result"] = {"error": str(exc)}
        return {"error": str(exc)}
    finally:
        crawler_status["running"] = False


async def run_verification() -> dict:
    """檢查所有非下架物件是否仍在線，下架的標記為「已下架」，回傳變動清單。"""
    db: Session = SessionLocal()
    try:
        from app.services.listing_checker import check_listing_alive

        candidates = (
            db.query(House)
            .filter(House.status.notin_(_SKIP_VERIFY_STATUSES))
            .all()
        )

        async def _check_one(house: House) -> bool:
            return await check_listing_alive(house.source, house.source_id, house.url)

        results = await asyncio.gather(*[_check_one(h) for h in candidates])

        offline_entries: list[dict] = []
        for house, alive in zip(candidates, results):
            if not alive:
                house.status = "已下架"
                offline_entries.append(_house_log_entry(house))

        if offline_entries:
            db.commit()

        return {"checked": len(candidates), "offline_titles": offline_entries}
    finally:
        db.close()


def _house_log_entry(house: House) -> dict:
    """匯入紀錄要的欄位：當下的標題／行政區／坪數／租金／來源，加上 id 供網站連到詳情頁。"""
    return {
        "house_id": str(house.id) if house.id else None,
        "title": house.title,
        "district": house.district,
        "size_ping": house.size_ping,
        "rent_price": house.rent_price,
        "source": house.source,
    }


def import_run_payload(
    crawl_result: dict, verify_result: dict, *, fetched: int | None = None
) -> ImportRunCreate:
    """把一次每日任務的結果整理成匯入紀錄（本機每日任務與伺服器排程共用）。

    物件此時已經存進資料庫，清單超過上限就依新增、更新、下架的順序截掉後面的，紀錄照樣保存。
    """
    lists = {
        "created": crawl_result.get("created_titles") or [],
        "updated": crawl_result.get("updated_titles") or [],
        "offline": verify_result.get("offline_titles") or [],
    }
    room = MAX_ENTRIES
    for key, entries in lists.items():
        if len(entries) > room:
            logger.warning("匯入紀錄的%s清單有 %d 筆，超過上限只保留 %d 筆", key, len(entries), room)
        lists[key] = entries[:room]
        room -= len(lists[key])
    return ImportRunCreate(
        fetched=fetched,
        skipped=crawl_result.get("skipped"),
        checked=verify_result.get("checked"),
        **lists,
    )


async def run_daily_job() -> dict:
    """每日定時任務：跑爬蟲 → 驗證下架 → 存一筆匯入紀錄（容器檔案系統唯讀，不寫檔）。"""
    crawl_result = await run_crawler()
    verify_result = await run_verification()
    # 失敗或因上一次還在跑而略過時，清單是空的；存成紀錄會看起來像「這次沒有變動」，所以不存。
    # 失敗原因已寫在 log 與 /api/crawler/status。
    if "error" in crawl_result or crawl_result.get("skipped") is True:
        logger.warning("本次爬蟲沒有正常完成，不寫匯入紀錄")
        return {"crawl": crawl_result, "verify": verify_result}
    db: Session = SessionLocal()
    try:
        db.add(build_import_run(import_run_payload(crawl_result, verify_result)))
        db.commit()
    finally:
        db.close()
    return {"crawl": crawl_result, "verify": verify_result}


def create_scheduler() -> AsyncIOScheduler:
    """建立並設定 APScheduler 排程器。"""
    scheduler = AsyncIOScheduler(timezone="Asia/Taipei")

    parts = cc.CRON.split()
    if len(parts) == 5:
        minute, hour, day, month, day_of_week = parts
    else:
        minute, hour, day, month, day_of_week = "0", "8", "*", "*", "*"

    scheduler.add_job(
        run_daily_job,
        CronTrigger(
            minute=minute,
            hour=hour,
            day=day,
            month=month,
            day_of_week=day_of_week,
            timezone="Asia/Taipei",
        ),
        id="listing_crawler",
        name="租屋物件每日排程（爬蟲＋驗證下架＋寫匯入紀錄）",
        replace_existing=True,
        misfire_grace_time=60 * 10,
    )

    return scheduler
