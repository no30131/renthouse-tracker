"""
APScheduler 排程模組

負責定時觸發租屋物件抓取，並將結果套用
等時圈過濾 → 去重 → 新增/更新 流程。
"""

import asyncio
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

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
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"


async def save_listings(all_listings: list[dict]) -> dict:
    """將爬蟲結果做關鍵字過濾、geocoding、等時圈過濾後存入 DB。
    可供排程器和外部 ingest API 共用。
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
            if not source_id:
                skipped += 1
                continue

            title = item.get("title", "")
            raw_tags = item.get("tags") or (item.get("raw_data") or {}).get("tags") or []
            tags = [
                t.get("name") or t.get("label") or str(t) if isinstance(t, dict) else str(t)
                for t in raw_tags
            ]
            title_and_tags = title + " " + " ".join(tags)
            if any(kw in title_and_tags for kw in cc.EXCLUDE_KEYWORDS):
                skipped += 1
                continue

            # 停車：provider 未判定時，用 591 列表現成的「有車位」tag / price_has_carport 補上，
            # 再退回標題關鍵字（只用既有資料，不另爬詳情頁）
            if not item.get("parking"):
                raw_data = item.get("raw_data") or {}
                if any("車位" in t for t in tags) or str(raw_data.get("price_has_carport")) == "1":
                    item["parking"] = "附車位"
                else:
                    item["parking"] = parking_from_text(title)

            district = item.get("district") or ""
            if any(d in district for d in cc.EXCLUDE_DISTRICTS):
                skipped += 1
                continue

            # 排除頂樓加蓋：591 樓層欄位含「頂樓加蓋」字串，或 NF/NF 表示當層 == 總樓層
            floor_str = item.get("floor") or ""
            if "頂樓加蓋" in floor_str or "B" in floor_str.upper():
                skipped += 1
                continue
            _m = re.match(r"(\d+)F/(\d+)F", floor_str, re.IGNORECASE)
            if _m and _m.group(1) == _m.group(2):
                skipped += 1
                continue

            # 排除坪數已知且低於下限者（坪數未寫＝None 則保留，交由人工判斷）
            size_ping = item.get("size_ping")
            if cc.AREA_MIN and size_ping is not None and size_ping < cc.AREA_MIN:
                skipped += 1
                continue

            # 可寵可伙：若要求，排除內文明確標「不可（False）」者（未提＝None 則保留）
            if cc.PET and item.get("pet_friendly") is False:
                skipped += 1
                continue
            if cc.COOK and item.get("cooking_allowed") is False:
                skipped += 1
                continue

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


_CITY_PREFIX = {1: "台北市", 2: "基隆市", 3: "新北市"}


async def collect_listings() -> list[dict]:
    """依 crawler_config 逐縣市抓取物件並合併（去重交給 save_listings）。

    伺服器排程（run_crawler）與本機推送腳本共用。
    """
    all_listings: list[dict] = []
    for region_id in cc.REGION_IDS:
        section_ids = cc.REGION_SECTION_IDS.get(region_id) or cc.SECTION_IDS or None
        partial = await fetch_listings(
            region_id=region_id,
            section_ids=section_ids,
            kind=cc.KIND,
            rent_min=cc.RENT_MIN,
            rent_max=cc.RENT_MAX,
            area_min=cc.AREA_MIN,
            pet=cc.PET,
            cook=cc.COOK,
            has_image=cc.HAS_IMAGE,
            max_pages=cc.MAX_PAGES,
        )
        # 補城市前綴（地址不含縣市時，幫 geocoder 加上）
        city = _CITY_PREFIX.get(region_id, "")
        for item in partial:
            addr = item.get("address", "")
            if city and addr and not addr.startswith(("台北", "新北", "基隆", "桃園")):
                item["address"] = city + addr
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
    """擷取寫 log 需要的欄位（行政區／坪數／金額／來源／標題）。"""
    return {
        "title": house.title,
        "district": house.district,
        "size_ping": house.size_ping,
        "rent_price": house.rent_price,
        "source": house.source,
    }


def _format_log_entry(item: dict) -> str:
    district = item.get("district") or "-"
    size_ping = item.get("size_ping")
    size_str = f"{size_ping}坪" if size_ping is not None else "-"
    rent_price = item.get("rent_price")
    price_str = f"${rent_price:,}" if rent_price is not None else "-"
    source = item.get("source") or "-"
    return f"[{district}｜{size_str}｜{price_str}｜{source}] {item.get('title', '')}"


def _write_daily_log(crawl_result: dict, verify_result: dict) -> Path:
    """將本次爬蟲+驗證結果寫入 backend/logs/YYYYMMDD.md。"""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now(ZoneInfo("Asia/Taipei")).strftime("%Y%m%d")
    path = LOG_DIR / f"{today}.md"

    def _section(title: str, items: list[dict]) -> list[str]:
        lines = [f"## {title}"]
        lines += [f"- {_format_log_entry(item)}" for item in items] if items else ["- (無)"]
        lines.append("")
        return lines

    lines = [f"# {today} 每日爬蟲報告", ""]
    lines += _section("新增物件", crawl_result.get("created_titles") or [])
    lines += _section("更新物件", crawl_result.get("updated_titles") or [])
    lines += _section("已下架物件", verify_result.get("offline_titles") or [])

    path.write_text("\n".join(lines), encoding="utf-8")
    logger.info("每日報告已寫入 %s", path)
    return path


async def run_daily_job() -> dict:
    """每日定時任務：跑爬蟲 → 驗證下架 → 寫入當日 log。"""
    crawl_result = await run_crawler()
    verify_result = await run_verification()
    _write_daily_log(crawl_result, verify_result)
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
        name="租屋物件每日排程（爬蟲＋驗證下架＋寫log）",
        replace_existing=True,
        misfire_grace_time=60 * 10,
    )

    return scheduler
