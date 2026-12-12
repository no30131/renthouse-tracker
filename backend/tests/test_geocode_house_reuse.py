"""單筆／全部重算：物件已有座標就沿用，只重算通勤，不再打 Geocoding。"""

import uuid

import pytest
from fastapi import HTTPException

import app.routers.houses as houses
from app.models.house import House
from app.models.user import User
from fakes import CallCounter, FakeSession, point, user

COMMUTE = {"duration_mins": 30, "distance_km": 12.3}


def make_house(coords, district="新北市板橋區") -> House:
    return House(
        id=uuid.uuid4(),
        title="整層",
        address="新北市板橋區文化路一段",
        district=district,
        coordinates=coords,
    )


@pytest.fixture
def patched(monkeypatch):
    geocode = CallCounter((121.46, 25.01, "新北市板橋區"))
    commute = CallCounter(COMMUTE)
    monkeypatch.setattr(houses, "geocode_with_district", geocode)
    monkeypatch.setattr(houses, "calculate_commute", commute)
    return geocode, commute


def session_with(house: House) -> FakeSession:
    owner = user(
        company_coordinates=point(121.56, 25.03),
        commute_arrival_times=["08:30", "09:00"],
    )
    return FakeSession({House: [house], User: [owner]})


@pytest.mark.asyncio
async def test_house_with_coords_reuses_them_and_only_recalculates_commute(patched):
    geocode, commute = patched
    house = make_house(point(121.0, 25.0))

    result = await houses.geocode_house(house.id, db=session_with(house), current_user="admin")

    assert geocode.calls == []
    assert len(commute.calls) == 4  # 2 個抵達時間 × 2 種交通方式
    assert result["coordinates"] == {"lng": 121.0, "lat": 25.0}
    assert result["district"] == "新北市板橋區"


@pytest.mark.asyncio
async def test_house_without_coords_is_geocoded(patched):
    geocode, _ = patched
    house = make_house(None, district=None)

    result = await houses.geocode_house(house.id, db=session_with(house), current_user="admin")

    assert len(geocode.calls) == 1
    assert result["coordinates"] == {"lng": 121.46, "lat": 25.01}
    assert house.district == "新北市板橋區"


@pytest.mark.asyncio
async def test_house_with_coords_but_no_district_is_geocoded_to_backfill_district(patched):
    geocode, _ = patched
    house = make_house(point(121.0, 25.0), district=None)

    await houses.geocode_house(house.id, db=session_with(house), current_user="admin")

    assert len(geocode.calls) == 1
    assert house.district == "新北市板橋區"


@pytest.mark.asyncio
async def test_house_without_coords_and_geocode_failure_returns_422(monkeypatch, patched):
    monkeypatch.setattr(houses, "geocode_with_district", CallCounter(None))
    house = make_house(None)

    with pytest.raises(HTTPException) as exc:
        await houses.geocode_house(house.id, db=session_with(house), current_user="admin")

    assert exc.value.status_code == 422
