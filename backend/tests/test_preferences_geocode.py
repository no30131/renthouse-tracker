"""設定頁儲存：地址沒變就不重打 Geocoding，也不清掉現居通勤快取。"""

import pytest

import app.routers.preferences as prefs
from fakes import CallCounter, FakeSession, point, user

CACHE = [{"travel_mode": "DRIVE", "arrival_time": "09:00:00", "estimated_time_mins": 20,
          "distance_km": 8.0, "calculated_at": "2026-01-01T00:00:00Z"}]


@pytest.fixture
def patched(monkeypatch):
    geocode = CallCounter((121.56, 25.03))
    geocode_district = CallCounter((121.46, 25.01, "新北市板橋區"))
    monkeypatch.setattr(prefs, "geocode", geocode)
    monkeypatch.setattr(prefs, "geocode_with_district", geocode_district)
    monkeypatch.setattr(prefs, "_user_to_response", lambda u: u)
    return geocode, geocode_district


def saved_user(**overrides):
    base = dict(
        company_address="台北市信義區市府路1號",
        company_coordinates=point(121.56, 25.03),
        current_address="新北市板橋區文化路一段",
        current_coordinates=point(121.46, 25.01),
        current_district="新北市板橋區",
        current_commute_cache=list(CACHE),
    )
    base.update(overrides)
    return user(**base)


async def save(monkeypatch, u, **fields):
    monkeypatch.setattr(prefs, "_get_user", lambda db, name: u)
    body = prefs.PreferencesUpdate(**fields)
    return await prefs.update_preferences(body, db=FakeSession(), current_user="admin")


@pytest.mark.asyncio
async def test_unchanged_addresses_do_not_call_geocoding(monkeypatch, patched):
    geocode, geocode_district = patched
    u = saved_user()

    await save(monkeypatch, u,
               wishlist=["陽台"],
               company_address="台北市信義區市府路1號",
               current_address="新北市板橋區文化路一段")

    assert geocode.calls == []
    assert geocode_district.calls == []
    assert u.current_commute_cache == CACHE
    assert u.company_coordinates is not None
    assert u.current_coordinates is not None


@pytest.mark.asyncio
async def test_changed_company_address_is_geocoded(monkeypatch, patched):
    geocode, geocode_district = patched
    u = saved_user()

    await save(monkeypatch, u,
               company_address="台北市大安區新公司",
               current_address="新北市板橋區文化路一段")

    assert geocode.calls == [("台北市大安區新公司",)]
    assert geocode_district.calls == []


@pytest.mark.asyncio
async def test_changed_current_address_is_geocoded_and_cache_cleared(monkeypatch, patched):
    _, geocode_district = patched
    u = saved_user()

    await save(monkeypatch, u, current_address="新北市中和區新家")

    assert geocode_district.calls == [("新北市中和區新家",)]
    assert u.current_commute_cache is None


@pytest.mark.asyncio
async def test_changed_company_address_invalidates_current_commute_cache(monkeypatch, patched):
    u = saved_user()

    await save(monkeypatch, u,
               company_address="台北市大安區新公司",
               current_address="新北市板橋區文化路一段")

    assert u.current_commute_cache is None


@pytest.mark.asyncio
async def test_changed_arrival_times_invalidate_current_commute_cache(monkeypatch, patched):
    u = saved_user(commute_arrival_times=["09:00"])

    await save(monkeypatch, u,
               company_address="台北市信義區市府路1號",
               commute_arrival_times=["08:30", "09:00"],
               current_address="新北市板橋區文化路一段")

    assert u.current_commute_cache is None


@pytest.mark.asyncio
async def test_same_arrival_times_keep_current_commute_cache(monkeypatch, patched):
    u = saved_user(commute_arrival_times=["09:00"])

    await save(monkeypatch, u,
               company_address="台北市信義區市府路1號",
               commute_arrival_times=["09:00"],
               current_address="新北市板橋區文化路一段")

    assert u.current_commute_cache == CACHE


@pytest.mark.asyncio
async def test_unchanged_address_with_missing_coords_is_retried(monkeypatch, patched):
    geocode, geocode_district = patched
    u = saved_user(company_coordinates=None, current_coordinates=None)

    await save(monkeypatch, u,
               company_address="台北市信義區市府路1號",
               current_address="新北市板橋區文化路一段")

    assert len(geocode.calls) == 1
    assert len(geocode_district.calls) == 1


@pytest.mark.asyncio
async def test_clearing_addresses_clears_coords_without_calling_api(monkeypatch, patched):
    geocode, geocode_district = patched
    u = saved_user()

    await save(monkeypatch, u, company_address=None, current_address=None)

    assert geocode.calls == []
    assert geocode_district.calls == []
    assert u.company_coordinates is None
    assert u.current_coordinates is None
    assert u.current_commute_cache is None
