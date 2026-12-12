"""每日爬蟲存檔：Google Geocoding 只在「真的需要座標」時才打。"""

import pytest
from geoalchemy2.shape import to_shape

import app.scheduler as scheduler
from app.models.house import House
from fakes import CallCounter, FakeSession, point

NEW_COORDS = (121.46, 25.01)


def listing(source_id: str, address: str = "新北市板橋區文化路一段", **extra) -> dict:
    item = {
        "source": "591",
        "source_id": source_id,
        "title": "整層住家兩房",
        "address": address,
        "rent_price": 20000,
        "district": "板橋區",
        "floor": "3F/5F",
        "size_ping": 30,
        "parking": "附車位",
    }
    item.update(extra)
    return item


def existing_house(source_id: str, address: str, coords) -> House:
    return House(
        source="591",
        source_id=source_id,
        status="待確認",
        title="整層住家兩房",
        address=address,
        rent_price=20000,
        parking="附車位",
        coordinates=coords,
    )


@pytest.fixture
def env(monkeypatch):
    session = FakeSession({House: []})
    geocode = CallCounter(NEW_COORDS)
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: session)
    monkeypatch.setattr(scheduler, "geocode", geocode)
    return session, geocode


@pytest.mark.asyncio
async def test_existing_house_with_coords_and_same_address_is_not_geocoded(env):
    session, geocode = env
    session.rows_by_model[House].append(
        existing_house("A1", "新北市板橋區文化路一段", point(121.0, 25.0))
    )

    await scheduler.save_listings([listing("A1")])

    assert geocode.calls == []


@pytest.mark.asyncio
async def test_new_house_is_geocoded_once_and_coords_saved(env):
    session, geocode = env

    result = await scheduler.save_listings([listing("N1")])

    assert result["created"] == 1
    assert len(geocode.calls) == 1
    created = session.added[0]
    assert (to_shape(created.coordinates).x, to_shape(created.coordinates).y) == NEW_COORDS


@pytest.mark.asyncio
async def test_existing_house_missing_coords_gets_backfilled(env):
    session, geocode = env
    house = existing_house("A2", "新北市板橋區文化路一段", None)
    session.rows_by_model[House].append(house)

    await scheduler.save_listings([listing("A2")])

    assert len(geocode.calls) == 1
    assert house.coordinates is not None
    assert (to_shape(house.coordinates).x, to_shape(house.coordinates).y) == NEW_COORDS


@pytest.mark.asyncio
async def test_existing_house_with_coords_keeps_them_even_if_crawler_address_differs(env):
    session, geocode = env
    house = existing_house("A3", "新北市板橋區文化路一段100號", point(121.0, 25.0))
    session.rows_by_model[House].append(house)

    await scheduler.save_listings([listing("A3", address="新北市板橋區")])

    assert geocode.calls == []
    assert (to_shape(house.coordinates).x, to_shape(house.coordinates).y) == (121.0, 25.0)


@pytest.mark.asyncio
async def test_same_address_in_one_batch_is_geocoded_only_once(env):
    _, geocode = env

    await scheduler.save_listings([
        listing("N2", address="新北市板橋區"),
        listing("N3", address="新北市板橋區"),
        listing("N4", address="新北市板橋區"),
    ])

    assert len(geocode.calls) == 1


@pytest.mark.asyncio
async def test_provider_supplied_coords_skip_geocoding(env):
    _, geocode = env

    await scheduler.save_listings([listing("N5", coordinates=(121.5, 25.05))])

    assert geocode.calls == []


@pytest.mark.asyncio
async def test_failed_geocode_is_not_retried_within_same_batch(env, monkeypatch):
    _, _ = env
    failing = CallCounter(None)
    monkeypatch.setattr(scheduler, "geocode", failing)

    await scheduler.save_listings([
        listing("N6", address="查無此地"),
        listing("N7", address="查無此地"),
    ])

    assert len(failing.calls) == 1
