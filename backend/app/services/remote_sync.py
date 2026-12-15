"""本機每日任務與部署端 backend 之間的同步。

本機抓到的物件先用本機的搜尋條件過濾，再推到部署端的 /api/crawler/ingest，
由部署端做 geocoding、存檔；物件狀態檢查的結果也回寫部署端。
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Iterable
from typing import Any
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

OFFLINE_STATUS = "已下架"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_SAFE_SOURCE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

CheckAlive = Callable[[str, str | None, str | None], Awaitable[bool]]
FilterListings = Callable[[list[dict[str, Any]]], tuple[list[dict[str, Any]], int]]


def _require_secure_url(base_url: str) -> str:
    """帳密會隨登入送出：遠端一律要 HTTPS，只有本機開發允許 HTTP。

    也拒絕網址內嵌帳密、query、fragment：httpx 的例外訊息會原樣印出網址。
    """
    parsed = urlparse(base_url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("部署端網址不可內嵌帳密、query 或 fragment")
    if parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname in _LOCAL_HOSTS):
        return base_url.rstrip("/")
    raise ValueError(f"部署端網址必須是 https（本機開發除外）：{base_url}")


class RemoteBackend:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        client: httpx.AsyncClient | None = None,
        chunk_size: int = 100,
    ):
        self.base_url = _require_secure_url(base_url)
        self._username = username
        self._password = password
        # ingest 會在部署端同步做 geocoding，一批可能要跑幾十秒
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10))
        self._chunk_size = chunk_size
        self._token: str | None = None

    async def __aenter__(self) -> "RemoteBackend":
        return self

    async def __aexit__(self, *exc) -> None:
        await self._client.aclose()

    async def login(self) -> None:
        resp = await self._client.post(
            f"{self.base_url}/api/auth/login",
            data={"username": self._username, "password": self._password},
        )
        resp.raise_for_status()
        self._token = resp.json()["access_token"]

    async def _headers(self) -> dict[str, str]:
        if self._token is None:
            await self.login()
        return {"Authorization": f"Bearer {self._token}"}

    async def ingest(self, listings: list[dict[str, Any]]) -> dict[str, Any]:
        """分批推送，彙總各批的統計與標題清單。"""
        total: dict[str, Any] = {
            "created": 0, "updated": 0, "skipped": 0,
            "created_titles": [], "updated_titles": [],
        }
        for start in range(0, len(listings), self._chunk_size):
            chunk = listings[start:start + self._chunk_size]
            resp = await self._client.post(
                f"{self.base_url}/api/crawler/ingest",
                json={"listings": chunk},
                headers=await self._headers(),
            )
            resp.raise_for_status()
            part = resp.json()
            for key in ("created", "updated", "skipped"):
                total[key] += part.get(key, 0)
            for key in ("created_titles", "updated_titles"):
                total[key].extend(part.get(key) or [])
        return total

    async def record_run(self, run: dict[str, Any]) -> None:
        """存一筆匯入紀錄到部署端（網站的「匯入紀錄」頁看得到）。"""
        resp = await self._client.post(
            f"{self.base_url}/api/import-runs", json=run, headers=await self._headers()
        )
        resp.raise_for_status()

    async def list_houses(self) -> list[dict[str, Any]]:
        resp = await self._client.get(f"{self.base_url}/api/houses", headers=await self._headers())
        resp.raise_for_status()
        return resp.json()

    async def mark_offline(self, house_id: str) -> None:
        resp = await self._client.patch(
            f"{self.base_url}/api/houses/{house_id}",
            json={"status": OFFLINE_STATUS},
            headers=await self._headers(),
        )
        resp.raise_for_status()


async def push_listings(
    backend: RemoteBackend,
    listings: list[dict[str, Any]],
    filter_fn: FilterListings,
) -> dict[str, Any]:
    """先用本機條件過濾再推送；部署端沒有本機設定，不會再過濾一次。"""
    kept, filtered_out = filter_fn(listings)
    result = await backend.ingest(kept)
    result["skipped"] += filtered_out
    return result


def _log_entry(house: dict[str, Any]) -> dict[str, Any]:
    entry = {key: house.get(key) for key in ("title", "district", "size_ping", "rent_price", "source")}
    entry["house_id"] = house.get("id")
    return entry


def _checkable(house: dict[str, Any], skip: set[str], sources: set[str]) -> bool:
    source_id = house.get("source_id")
    return (
        house.get("status") not in skip
        and house.get("source") in sources
        and isinstance(source_id, str)
        and _SAFE_SOURCE_ID.fullmatch(source_id) is not None
    )


async def verify_remote(
    backend: RemoteBackend,
    check_alive: CheckAlive,
    skip_statuses: Iterable[str],
    *,
    sources: Iterable[str],
    concurrency: int = 5,
) -> dict[str, Any]:
    """檢查部署端未結案物件是否仍在線，下架的回寫狀態。

    只檢查 sources 指定的來源、且 source_id 格式安全的物件；url 一律不傳給檢查函式。
    部署端資料若被竄改，也不能讓本機去請求任意網址（本機在內網，能連到部署端連不到的機器）。
    """
    skip, allowed = set(skip_statuses), set(sources)
    candidates = [h for h in await backend.list_houses() if _checkable(h, skip, allowed)]
    semaphore = asyncio.Semaphore(concurrency)

    async def _check(house: dict[str, Any]) -> bool:
        async with semaphore:
            try:
                return await check_alive(house["source"], house["source_id"], None)
            except Exception as exc:
                # 請求失敗時無法確認，保守視為仍在線，避免誤標下架
                logger.warning("下架檢查失敗 %s：%s", house.get("id"), exc)
                return True

    alive_flags = await asyncio.gather(*(_check(h) for h in candidates))

    offline: list[dict[str, Any]] = []
    failed: list[str] = []
    for house, alive in zip(candidates, alive_flags):
        if alive:
            continue
        try:
            await backend.mark_offline(house["id"])
        except httpx.HTTPError as exc:
            logger.warning("回寫下架狀態失敗 %s：%s", house["id"], exc)
            failed.append(house["id"])
            continue
        offline.append(_log_entry(house))

    return {"checked": len(candidates), "offline_titles": offline, "failed_updates": failed}
