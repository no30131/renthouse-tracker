"""各縣市抓取＋補城市前綴，抽成 collect_listings() 讓本機推送與伺服器排程共用。"""

import uuid

import pytest

import app.crawler_config as cc
import app.routers.houses as houses
import app.scheduler as scheduler
from app.models.house import House


@pytest.mark.asyncio
async def test_collect_listings_fetches_each_region_and_prefixes_city(monkeypatch):
    calls = []

    async def fake_fetch(**kwargs):
        calls.append(kwargs)
        return [
            {"source_id": f"r{kwargs['region_id']}", "address": "板橋區文化路"},
            {"source_id": f"r{kwargs['region_id']}-full", "address": "新北市板橋區"},
        ]

    monkeypatch.setattr(scheduler, "fetch_listings", fake_fetch)
    monkeypatch.setattr(cc, "REGION_IDS", [1, 3])
    monkeypatch.setattr(cc, "KIND", "1")
    monkeypatch.setattr(cc, "REGION_SECTION_IDS", {3: [26]})
    monkeypatch.setattr(cc, "SECTION_IDS", [])

    listings = await scheduler.collect_listings()

    assert [c["region_id"] for c in calls] == [1, 3]
    assert calls[0]["section_ids"] is None
    assert calls[1]["section_ids"] == [26]
    assert [item["address"] for item in listings] == [
        "台北市板橋區文化路", "新北市板橋區", "新北市板橋區文化路", "新北市板橋區",
    ]


@pytest.mark.asyncio
async def test_run_crawler_saves_collected_listings(monkeypatch):
    collected = [{"source_id": "x"}]
    saved = []

    async def fake_collect():
        return collected

    async def fake_save(listings):
        saved.append(listings)
        return {"created": 1, "updated": 0, "skipped": 0}

    monkeypatch.setattr(scheduler, "collect_listings", fake_collect)
    monkeypatch.setattr(scheduler, "save_listings", fake_save)

    result = await scheduler.run_crawler()

    assert saved == [collected]
    assert result["created"] == 1


def test_house_response_includes_source_id_for_remote_verification():
    house = House(id=uuid.uuid4(), source="591", source_id="12345", title="t", address="a",
                  status="待確認", created_at=None, updated_at=None)
    house.created_at = house.updated_at = __import__("datetime").datetime(2026, 1, 1)

    assert houses._house_response(house).source_id == "12345"
