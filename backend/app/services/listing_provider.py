"""
租屋物件資料提供者介面

實作自動化抓取邏輯時，請在此模組實作 fetch_listings()，
並回傳符合以下 schema 的物件清單：

    [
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
            "raw_data":   dict | None,   # 原始 JSON，供除錯用
        },
        ...
    ]

排程由 scheduler.py 控制，預設停用（CRAWLER_ENABLED=false）。
啟用前請確認符合目標平台的使用條款。

資料來源（provider）由 crawler_config 設定：
- PROVIDERS：要依序抓取的來源名稱
- PROVIDER_MODULES：來源名稱 → "模組路徑:函式名"

provider 函式需接受 fetch_listings() 的全部關鍵字參數（用不到的可用 **kwargs 吸收）。
模組不存在（例如私有爬蟲未隨 repo 發佈）時自動略過。
"""

import importlib
import logging
from typing import Any

logger = logging.getLogger(__name__)


def _load_provider(name: str, modules: dict[str, str]):
    target = modules.get(name)
    if not target:
        logger.warning("未註冊的 provider：%s（請在 PROVIDER_MODULES 設定）", name)
        return None
    module_path, _, func_name = target.partition(":")
    try:
        module = importlib.import_module(module_path)
    except ModuleNotFoundError:
        logger.info("provider %s 的模組不存在，略過", name)
        return None
    return getattr(module, func_name)


async def fetch_listings(
    region_id: int,
    section_ids: list[int] | None = None,
    kind: str = "",
    rent_min: int = 0,
    rent_max: int = 0,
    area_min: int = 0,
    pet: bool = False,
    cook: bool = False,
    has_image: bool = True,
    max_pages: int = 3,
) -> list[dict[str, Any]]:
    import app.crawler_config as cc

    criteria = dict(
        region_id=region_id,
        section_ids=section_ids,
        kind=kind,
        rent_min=rent_min,
        rent_max=rent_max,
        area_min=area_min,
        pet=pet,
        cook=cook,
        has_image=has_image,
        max_pages=max_pages,
    )

    results: list[dict[str, Any]] = []
    for name in cc.PROVIDERS:
        fetch = _load_provider(name, cc.PROVIDER_MODULES)
        if fetch is not None:
            results.extend(await fetch(**criteria))
    return results
