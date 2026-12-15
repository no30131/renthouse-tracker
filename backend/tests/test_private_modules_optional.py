"""公開版不含私有模組（爬蟲 provider、下架檢查、個人設定）時，程式仍要能 import 與運作。"""

import importlib
import sys
import types

import pytest

import app.crawler_config as cc
import app.services.listing_provider as lp

# 公開 repo 裡的 services 模組；其餘都視為本機私有，測試時一律擋掉
PUBLIC_SERVICES = {
    "air_quality", "climate", "commute", "forecast", "geocoding", "import_runs", "isochrone",
    "listing_provider", "parking", "real_price", "remote_sync", "scraper",
}


def _is_private(fullname: str) -> bool:
    if fullname == "app.crawler_config_local":
        return True
    parts = fullname.split(".")
    return len(parts) == 3 and parts[:2] == ["app", "services"] and parts[2] not in PUBLIC_SERVICES


class _BlockPrivate:
    def find_spec(self, fullname, path=None, target=None):
        if _is_private(fullname):
            raise ModuleNotFoundError(f"No module named {fullname!r}", name=fullname)
        return None


@pytest.fixture
def without_private_modules(monkeypatch):
    """模擬公開 repo：私有模組都不存在。"""
    for name in [n for n in sys.modules if _is_private(n)]:
        monkeypatch.delitem(sys.modules, name)
    blocker = _BlockPrivate()
    sys.meta_path.insert(0, blocker)
    try:
        yield
    finally:
        sys.meta_path.remove(blocker)
        importlib.reload(cc)


def test_scheduler_imports_without_private_modules(without_private_modules):
    importlib.reload(cc)
    import app.scheduler as scheduler

    importlib.reload(scheduler)


def test_crawler_router_imports_without_private_modules(without_private_modules, monkeypatch):
    importlib.reload(cc)
    monkeypatch.delitem(sys.modules, "app.scheduler", raising=False)
    import app.routers.crawler as crawler_router

    importlib.reload(crawler_router)


def test_local_config_overrides_defaults(monkeypatch):
    local = types.ModuleType("app.crawler_config_local")
    local.RENT_MAX = 98765
    local.PROVIDERS = ["591", "extra"]
    monkeypatch.setitem(sys.modules, "app.crawler_config_local", local)
    try:
        importlib.reload(cc)
        assert cc.RENT_MAX == 98765
        assert cc.PROVIDERS == ["591", "extra"]
    finally:
        monkeypatch.setitem(sys.modules, "app.crawler_config_local", None)
        importlib.reload(cc)
    monkeypatch.delitem(sys.modules, "app.crawler_config_local")
    importlib.reload(cc)


def test_defaults_without_local_config_only_use_591(without_private_modules):
    importlib.reload(cc)
    assert cc.PROVIDERS == ["591"]
    assert set(cc.PROVIDER_MODULES) == {"591"}


# ---------- listing_provider：依設定動態載入 provider ----------

CRITERIA = dict(
    region_id=1, section_ids=None, kind="1", rent_min=0, rent_max=30000,
    area_min=0, pet=False, cook=False, has_image=True, max_pages=2,
)


def _fake_provider_module(name: str, rows: list[dict], calls: list):
    mod = types.ModuleType(name)

    async def fetch(**kwargs):
        calls.append(kwargs)
        return rows

    mod.fetch = fetch
    return mod


@pytest.mark.asyncio
async def test_providers_loaded_from_config_and_merged_in_order(monkeypatch):
    calls_a, calls_b = [], []
    monkeypatch.setitem(sys.modules, "fake_a", _fake_provider_module("fake_a", [{"source_id": "a"}], calls_a))
    monkeypatch.setitem(sys.modules, "fake_b", _fake_provider_module("fake_b", [{"source_id": "b"}], calls_b))
    monkeypatch.setattr(cc, "PROVIDERS", ["A", "B"])
    monkeypatch.setattr(cc, "PROVIDER_MODULES", {"A": "fake_a:fetch", "B": "fake_b:fetch"})

    rows = await lp.fetch_listings(**CRITERIA)

    assert [r["source_id"] for r in rows] == ["a", "b"]
    assert calls_a == [CRITERIA]
    assert calls_b == [CRITERIA]


@pytest.mark.asyncio
async def test_missing_provider_module_is_skipped(monkeypatch):
    calls = []
    monkeypatch.setitem(sys.modules, "fake_ok", _fake_provider_module("fake_ok", [{"source_id": "ok"}], calls))
    monkeypatch.setitem(sys.modules, "fake_missing", None)
    monkeypatch.setattr(cc, "PROVIDERS", ["missing", "ok"])
    monkeypatch.setattr(cc, "PROVIDER_MODULES", {"missing": "fake_missing:fetch", "ok": "fake_ok:fetch"})

    rows = await lp.fetch_listings(**CRITERIA)

    assert [r["source_id"] for r in rows] == ["ok"]


@pytest.mark.asyncio
async def test_unknown_provider_name_is_skipped(monkeypatch):
    monkeypatch.setattr(cc, "PROVIDERS", ["not-registered"])
    monkeypatch.setattr(cc, "PROVIDER_MODULES", {})

    assert await lp.fetch_listings(**CRITERIA) == []
