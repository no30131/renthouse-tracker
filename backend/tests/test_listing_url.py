"""物件網址只收 http／https。

前端會 window.open(house.url)；若存進 javascript: 網址，點下去就在本站執行任意 JS，
能讀走 localStorage 裡的登入 token。網址來源有手動新增／編輯，以及爬蟲推送（ingest）。
"""

import pytest
from pydantic import ValidationError

import app.scheduler as scheduler
from app.models.house import House
from app.routers.houses import HouseCreate, HouseUpdate
from app.url_safety import is_safe_http_url
from fakes import CallCounter, FakeSession

SAFE = [
    "https://rent.591.com.tw/12345678",
    "http://example.com/a?b=1#c",
    "  https://example.com/padded  ",
    "HTTPS://EXAMPLE.COM/UPPER",
]
UNSAFE = [
    "javascript:alert(1)",
    "JavaScript:alert(document.cookie)",
    " javascript:alert(1)",
    "java\tscript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
    "//evil.example/path",
    "/houses/1",
    "https:evil.example",
    "https:\\\\evil.example",
    "https://",
    "https://exa mple.com",
    "https://example.com/\nset-cookie",
    "https://example.com/" + "a" * 2100,
    "",
    "ｊavascript:alert(1)",
    "ｈttps://example.com",
    "javascript%3Aalert(1)",
    "%6aavascript:alert(1)",
    "　javascript:alert(1)",
    None,
    123,
]


@pytest.mark.parametrize("url", SAFE)
def test_http_and_https_urls_are_safe(url):
    assert is_safe_http_url(url)


@pytest.mark.parametrize("url", UNSAFE)
def test_other_schemes_and_malformed_urls_are_unsafe(url):
    assert not is_safe_http_url(url)


@pytest.mark.parametrize("schema", [HouseCreate, HouseUpdate])
@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "//evil.example"])
def test_manual_create_and_update_reject_unsafe_url(schema, url):
    with pytest.raises(ValidationError):
        schema(title="t", address="a", url=url)


@pytest.mark.parametrize("schema", [HouseCreate, HouseUpdate])
def test_manual_create_and_update_accept_https_and_empty(schema):
    assert schema(title="t", address="a", url=" https://rent.591.com.tw/1 ").url == "https://rent.591.com.tw/1"
    assert schema(title="t", address="a", url=None).url is None
    assert schema(title="t", address="a", url="").url is None


@pytest.fixture
def ingest_env(monkeypatch):
    session = FakeSession({House: []})
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: session)
    monkeypatch.setattr(scheduler, "geocode", CallCounter((121.5, 25.0)))
    return session


def _listing(source_id: str, url):
    return {
        "source": "591",
        "source_id": source_id,
        "title": "整層住家",
        "address": "台北市大安區復興南路一段",
        "rent_price": 20000,
        "url": url,
    }


@pytest.mark.asyncio
async def test_ingest_keeps_listing_but_drops_unsafe_url(ingest_env):
    result = await scheduler.save_listings([_listing("U1", "javascript:alert(1)")])

    assert result["created"] == 1
    assert ingest_env.added[0].url is None


@pytest.mark.asyncio
async def test_ingest_keeps_safe_url(ingest_env):
    await scheduler.save_listings([_listing("U2", "https://rent.591.com.tw/U2")])

    assert ingest_env.added[0].url == "https://rent.591.com.tw/U2"


@pytest.mark.asyncio
async def test_ingest_stores_trimmed_url_like_manual_input(ingest_env):
    await scheduler.save_listings([_listing("U3", "  https://rent.591.com.tw/U3 \n")])

    assert ingest_env.added[0].url == "https://rent.591.com.tw/U3"


@pytest.mark.asyncio
async def test_ingest_never_overwrites_existing_house_url(ingest_env):
    house = House(
        source="591", source_id="U4", status="待確認", title="整層住家",
        address="台北市大安區復興南路一段", rent_price=20000,
        url="https://rent.591.com.tw/U4",
    )
    ingest_env.rows_by_model[House].append(house)

    await scheduler.save_listings([_listing("U4", "javascript:alert(1)")])

    assert house.url == "https://rent.591.com.tw/U4"
