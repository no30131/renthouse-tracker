"""搜尋條件只在有個人設定的那一端（本機）套用：部署端的 image 不含本機設定檔，
用公開版預設值過濾會把本機要的物件（例如標題含「套房」）丟掉。"""

import pytest

import app.crawler_config as cc
import app.routers.crawler as crawler_router
import app.scheduler as scheduler
from app.models.house import House
from app.services import remote_sync
from app.services.remote_sync import RemoteBackend
from fakes import CallCounter, FakeSession


def listing(source_id: str, **extra) -> dict:
    item = {
        "source": "591",
        "source_id": source_id,
        "title": "獨立套房近成大",
        "address": "台南市東區大學路",
        "district": "東區",
        "floor": "3F/5F",
        "size_ping": 10,
        "rent_price": 9000,
    }
    item.update(extra)
    return item


@pytest.fixture
def conditions(monkeypatch):
    monkeypatch.setattr(cc, "EXCLUDE_KEYWORDS", ["分租"])
    monkeypatch.setattr(cc, "EXCLUDE_DISTRICTS", ["安南"])
    monkeypatch.setattr(cc, "AREA_MIN", 8)
    monkeypatch.setattr(cc, "PET", True)
    monkeypatch.setattr(cc, "COOK", True)
    monkeypatch.setattr(cc, "EXCLUDE_BASEMENT", True)
    monkeypatch.setattr(cc, "EXCLUDE_ROOFTOP_ADDITION", True)
    monkeypatch.setattr(cc, "EXCLUDE_TOP_FLOOR", True)


# ---------- filter_listings：依本機設定過濾 ----------

def test_filter_keeps_listing_that_meets_all_conditions(conditions):
    kept, skipped = scheduler.filter_listings([listing("ok")])
    assert [item["source_id"] for item in kept] == ["ok"]
    assert skipped == 0


@pytest.mark.parametrize("extra", [
    {"title": "分租雅房"},                     # 標題黑名單
    {"tags": [{"name": "分租"}]},              # tag 也算
    {"district": "安南區"},                    # 行政區黑名單
    {"floor": "頂樓加蓋/5F"},                  # 頂樓加蓋
    {"floor": "B1/5F"},                        # 地下室
    {"floor": "5F/5F"},                        # 在頂樓
    {"size_ping": 7.5},                        # 坪數不足
    {"pet_friendly": False},                   # 明確不可養寵物
    {"cooking_allowed": False},                # 明確不可開伙
], ids=["keyword", "tag", "district", "rooftop-addition", "basement", "top-floor",
        "area", "pet", "cook"])
def test_filter_drops_listing_that_fails_a_condition(conditions, extra):
    kept, skipped = scheduler.filter_listings([listing("bad", **extra), listing("ok")])
    assert [item["source_id"] for item in kept] == ["ok"]
    assert skipped == 1


@pytest.mark.parametrize("floor", ["頂樓加蓋/5F", "5F/5F", "1F/1F"])
def test_floor_rules_can_be_turned_off(monkeypatch, conditions, floor):
    monkeypatch.setattr(cc, "EXCLUDE_ROOFTOP_ADDITION", False)
    monkeypatch.setattr(cc, "EXCLUDE_TOP_FLOOR", False)
    kept, _ = scheduler.filter_listings([listing("a", floor=floor)])
    assert len(kept) == 1


def test_basement_still_excluded_when_other_floor_rules_are_off(monkeypatch, conditions):
    monkeypatch.setattr(cc, "EXCLUDE_ROOFTOP_ADDITION", False)
    monkeypatch.setattr(cc, "EXCLUDE_TOP_FLOOR", False)
    kept, skipped = scheduler.filter_listings([listing("a", floor="B1/5F")])
    assert kept == [] and skipped == 1


def test_basement_rule_can_be_turned_off(monkeypatch, conditions):
    monkeypatch.setattr(cc, "EXCLUDE_BASEMENT", False)
    kept, _ = scheduler.filter_listings([listing("a", floor="B1/5F")])
    assert len(kept) == 1


def test_filter_keeps_unknown_values_for_manual_review(conditions):
    """坪數、寵物、開伙沒寫（None）不代表不符合，留給人判斷。"""
    kept, _ = scheduler.filter_listings([
        listing("unknown", size_ping=None, pet_friendly=None, cooking_allowed=None),
    ])
    assert [item["source_id"] for item in kept] == ["unknown"]


def test_filter_marks_pet_and_cook_when_search_required_them(conditions):
    """591 搜尋已帶「可養寵物、可開伙」，沒寫的就是符合；部署端沒有本機設定，補不了這個推論。"""
    kept, _ = scheduler.filter_listings([listing("a", pet_friendly=None, cooking_allowed=None)])
    assert kept[0]["pet_friendly"] is True
    assert kept[0]["cooking_allowed"] is True


def test_filter_leaves_pet_and_cook_unknown_when_not_required(monkeypatch, conditions):
    monkeypatch.setattr(cc, "PET", False)
    monkeypatch.setattr(cc, "COOK", False)
    kept, _ = scheduler.filter_listings([listing("a", pet_friendly=None, cooking_allowed=None)])
    assert kept[0]["pet_friendly"] is None
    assert kept[0]["cooking_allowed"] is None


def test_filter_drops_listing_without_source_id(conditions):
    kept, skipped = scheduler.filter_listings([listing(""), {"title": "x"}])
    assert kept == []
    assert skipped == 2


def test_filter_with_empty_blacklists_keeps_titles_with_any_word(monkeypatch):
    monkeypatch.setattr(cc, "EXCLUDE_KEYWORDS", [])
    monkeypatch.setattr(cc, "EXCLUDE_DISTRICTS", [])
    monkeypatch.setattr(cc, "AREA_MIN", 0)
    monkeypatch.setattr(cc, "PET", False)
    monkeypatch.setattr(cc, "COOK", False)
    kept, _ = scheduler.filter_listings([listing("a", title="套房 分租 雅房")])
    assert len(kept) == 1


# ---------- 部署端 ingest 不再用自己的預設值過濾 ----------

@pytest.fixture
def server_env(monkeypatch):
    """模擬部署端：公開版預設黑名單含「套房」，坪數、寵物、開伙不設限。"""
    session = FakeSession({House: []})
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: session)
    monkeypatch.setattr(scheduler, "geocode", CallCounter((120.22, 22.99)))
    monkeypatch.setattr(cc, "EXCLUDE_KEYWORDS", ["共生", "共享", "分租", "雅房", "套房"])
    monkeypatch.setattr(cc, "EXCLUDE_DISTRICTS", [])
    monkeypatch.setattr(cc, "AREA_MIN", 0)
    monkeypatch.setattr(cc, "PET", False)
    monkeypatch.setattr(cc, "COOK", False)
    return session


@pytest.mark.asyncio
async def test_save_without_filters_keeps_listing_the_server_defaults_would_drop(server_env):
    result = await scheduler.save_listings([listing("studio")], apply_filters=False)
    assert result["created"] == 1
    assert [h.title for h in server_env.added] == ["獨立套房近成大"]


@pytest.mark.asyncio
async def test_save_still_filters_by_default_for_the_server_scheduler(server_env):
    result = await scheduler.save_listings([listing("studio")])
    assert result["created"] == 0
    assert result["skipped"] == 1


@pytest.mark.asyncio
async def test_save_without_filters_still_requires_source_id(server_env):
    result = await scheduler.save_listings([listing("")], apply_filters=False)
    assert result["created"] == 0
    assert result["skipped"] == 1


@pytest.mark.asyncio
async def test_ingest_endpoint_saves_without_server_side_filters(monkeypatch):
    calls = []

    async def fake_save(listings, **kwargs):
        calls.append(kwargs)
        return {"created": len(listings)}

    monkeypatch.setattr(crawler_router, "save_listings", fake_save)
    payload = crawler_router.IngestPayload(listings=[listing("a")])

    await crawler_router.ingest_listings(payload, None)

    assert calls == [{"apply_filters": False}]


# ---------- 本機推送：先過濾再送 ----------

class FakeBackend(RemoteBackend):
    def __init__(self):
        self.sent: list[list[dict]] = []

    async def ingest(self, listings):
        self.sent.append(listings)
        return {"created": len(listings), "updated": 0, "skipped": 0,
                "created_titles": [], "updated_titles": []}


@pytest.mark.asyncio
async def test_push_sends_only_listings_that_pass_the_filter():
    backend = FakeBackend()

    def keep_even(listings):
        kept = [item for item in listings if int(item["source_id"]) % 2 == 0]
        return kept, len(listings) - len(kept)

    result = await remote_sync.push_listings(backend, [{"source_id": str(i)} for i in range(5)], keep_even)

    assert [item["source_id"] for item in backend.sent[0]] == ["0", "2", "4"]
    assert result["created"] == 3
    assert result["skipped"] == 2  # 本機濾掉的也算進略過


# ---------- 多種房型：591 的 kind 一次只認一個值 ----------

@pytest.fixture
def capture_fetch(monkeypatch):
    calls = []

    async def fake_fetch(**kwargs):
        calls.append((kwargs["region_id"], kwargs["kind"]))
        return [{"source_id": f"{kwargs['region_id']}-{kwargs['kind']}", "address": ""}]

    monkeypatch.setattr(scheduler, "fetch_listings", fake_fetch)
    monkeypatch.setattr(cc, "REGION_SECTION_IDS", {})
    monkeypatch.setattr(cc, "SECTION_IDS", [])
    return calls


@pytest.mark.asyncio
async def test_collect_searches_each_kind_separately(monkeypatch, capture_fetch):
    monkeypatch.setattr(cc, "REGION_IDS", [15, 1])
    monkeypatch.setattr(cc, "KIND", "1,2")

    listings = await scheduler.collect_listings()

    assert capture_fetch == [(15, "1"), (15, "2"), (1, "1"), (1, "2")]
    assert len(listings) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("kind, expected", [("1", ["1"]), ("", [""]), (" 1 , 2 ", ["1", "2"])])
async def test_collect_single_or_empty_kind(monkeypatch, capture_fetch, kind, expected):
    monkeypatch.setattr(cc, "REGION_IDS", [15])
    monkeypatch.setattr(cc, "KIND", kind)

    await scheduler.collect_listings()

    assert [k for _, k in capture_fetch] == expected


# ---------- 台南的地址要補縣市 ----------

@pytest.mark.asyncio
async def test_collect_prefixes_tainan_addresses(monkeypatch):
    async def fake_fetch(**kwargs):
        return [
            {"source_id": "a", "address": "東區大學路"},
            {"source_id": "b", "address": "台南市東區大學路"},
            {"source_id": "c", "address": "臺南市東區大學路"},
        ]

    monkeypatch.setattr(scheduler, "fetch_listings", fake_fetch)
    monkeypatch.setattr(cc, "REGION_IDS", [15])
    monkeypatch.setattr(cc, "KIND", "1")
    monkeypatch.setattr(cc, "REGION_SECTION_IDS", {})
    monkeypatch.setattr(cc, "SECTION_IDS", [])

    listings = await scheduler.collect_listings()

    assert [item["address"] for item in listings] == [
        "台南市東區大學路", "台南市東區大學路", "臺南市東區大學路",
    ]
