"""匯入紀錄：每次每日任務的結果存進資料庫，網站上登入後查看。"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import ValidationError

import app.routers.import_runs as import_runs
import app.scheduler as scheduler
from app.auth import get_current_user
from app.main import app
from app.models.house import House
from app.models.import_run import ImportRun
from app.services.import_runs import MAX_ENTRIES
from app.services.remote_sync import RemoteBackend, verify_remote
from fakes import CallCounter, FakeSession

TAIPEI = timezone(timedelta(hours=8))


def entry(title="獨立套房", **extra) -> dict:
    item = {"house_id": str(uuid.uuid4()), "title": title, "district": "東區",
            "size_ping": 10.0, "rent_price": 9000, "source": "591"}
    item.update(extra)
    return item


# ---------- 輸入驗證 ----------

def test_payload_accepts_entries_without_house_id_and_missing_counts():
    run = import_runs.ImportRunCreate(created=[entry(house_id=None)])
    assert run.created[0].house_id is None
    assert run.fetched is None and run.updated == [] and run.offline == []


@pytest.mark.parametrize("bad", [
    {"fetched": -1},
    {"checked": -5},
    {"created": [entry(title="x" * 501)]},
    {"created": [entry(rent_price=-1)]},
    {"created": [entry(house_id="../../admin")]},
    {"created": [entry()] * 2001},
    {"ran_at": "2026-12-12T12:00:00"},  # 沒有時區
    # 資料庫是 32 位元整數，太大的數字要在驗證時擋下，不能變成 500
    {"fetched": 2**31},
    {"checked": 2**31},
    {"created": [entry(size_ping=float("inf"))]},
    {"created": [entry(size_ping=float("nan"))]},
    {"created": [entry(size_ping=100_000)]},
    {"created": [entry(rent_price=10**8)]},
    # PostgreSQL 的 JSONB 不收 NUL 字元
    {"created": [entry(title="a\x00b")]},
    {"created": [entry(district="東\x00區")]},
    {"created": [entry(source="5\x0091")]},
    # 三份清單合計也有上限
    {"created": [entry()] * 1000, "updated": [entry()] * 1000, "offline": [entry()]},
], ids=["fetched", "checked", "title", "rent", "house_id", "too-many", "naive-time",
        "fetched-overflow", "checked-overflow", "size-inf", "size-nan", "size-huge", "rent-huge",
        "title-nul", "district-nul", "source-nul", "too-many-in-total"])
def test_payload_rejects_bad_input(bad):
    with pytest.raises(ValidationError):
        import_runs.ImportRunCreate(**bad)


def test_payload_accepts_exactly_the_total_limit():
    run = import_runs.ImportRunCreate(created=[entry()] * 1000, updated=[entry()] * 1000)
    assert len(run.created) + len(run.updated) == MAX_ENTRIES


def test_payload_rejects_time_far_in_the_future():
    with pytest.raises(ValidationError):
        import_runs.ImportRunCreate(ran_at=datetime.now(timezone.utc) + timedelta(days=2))


# ---------- 新增與列出 ----------

def test_create_stores_run_with_given_time():
    db = FakeSession({ImportRun: []})
    ran_at = datetime(2026, 12, 12, 21, 31, tzinfo=TAIPEI)
    payload = import_runs.ImportRunCreate(
        ran_at=ran_at, fetched=30, skipped=0, checked=30,
        created=[entry("A"), entry("B")], offline=[entry("C")],
    )

    out = import_runs.create_import_run(payload, db, None)

    [saved] = db.added
    assert saved.ran_at == ran_at
    assert (saved.fetched, saved.skipped, saved.checked) == (30, 0, 30)
    assert [e["title"] for e in saved.created] == ["A", "B"]
    assert saved.updated == []
    assert [e["title"] for e in saved.offline] == ["C"]
    assert out.id == saved.id


def test_create_defaults_time_to_now():
    db = FakeSession({ImportRun: []})
    before = datetime.now(timezone.utc)
    import_runs.create_import_run(import_runs.ImportRunCreate(), db, None)
    assert db.added[0].ran_at >= before


def run_at(day: int, **kw) -> ImportRun:
    return ImportRun(id=uuid.uuid4(), ran_at=datetime(2026, 12, day, 12, tzinfo=TAIPEI),
                     created=kw.get("created", []), updated=[], offline=[])


def test_list_returns_newest_first_and_respects_limit():
    db = FakeSession({ImportRun: [run_at(12), run_at(14), run_at(13)]})

    runs = import_runs.list_import_runs(limit=2, db=db, _=None)

    assert [r.ran_at.day for r in runs] == [14, 13]


def test_list_order_is_stable_when_ran_at_ties():
    low, high = uuid.UUID(int=1), uuid.UUID(int=2)
    same = datetime(2026, 12, 12, 12, tzinfo=TAIPEI)
    rows = [ImportRun(id=i, ran_at=same, created=[], updated=[], offline=[]) for i in (low, high)]

    runs = import_runs.list_import_runs(limit=30, db=FakeSession({ImportRun: rows}), _=None)

    assert [r.id for r in runs] == [high, low]


def test_list_response_keeps_entries_for_display():
    db = FakeSession({ImportRun: [run_at(12, created=[entry("台南套房")])]})
    [run] = import_runs.list_import_runs(limit=30, db=db, _=None)
    assert run.created[0].title == "台南套房"


@pytest.mark.parametrize("limit,status", [(50, 200), (51, 422), (0, 422)])
def test_list_limit_is_capped(limit, status):
    from fastapi.testclient import TestClient

    from app.database import get_db

    app.dependency_overrides[get_current_user] = lambda: "u"
    app.dependency_overrides[get_db] = lambda: FakeSession({ImportRun: []})
    try:
        resp = TestClient(app).get("/api/import-runs", params={"limit": limit})
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == status


def test_both_endpoints_require_login():
    routes = [r for r in app.routes if getattr(r, "path", "").startswith("/api/import-runs")]
    assert {m for r in routes for m in r.methods} >= {"GET", "POST"}
    for route in routes:
        deps = [d.call for d in route.dependant.dependencies]
        assert get_current_user in deps, f"{route.path} {route.methods} 沒有要求登入"


# ---------- 紀錄裡的物件要帶 id，網站才能連到詳情頁 ----------

@pytest.mark.asyncio
async def test_saved_listings_report_house_ids(monkeypatch):
    session = FakeSession({House: []})
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: session)
    monkeypatch.setattr(scheduler, "geocode", CallCounter(None))

    result = await scheduler.save_listings(
        [{"source": "591", "source_id": "1", "title": "套房", "address": "台南市東區"}],
        apply_filters=False,
    )

    [created] = result["created_titles"]
    assert session.added[0].id is not None
    assert created["house_id"] == str(session.added[0].id)


class _VerifyBackend(RemoteBackend):
    def __init__(self, houses):
        self._houses = houses

    async def list_houses(self):
        return self._houses

    async def mark_offline(self, house_id):
        pass


@pytest.mark.asyncio
async def test_offline_entries_report_house_ids():
    hid = str(uuid.uuid4())
    backend = _VerifyBackend([{"id": hid, "status": "待確認", "source": "591", "source_id": "123",
                               "title": "下架的", "district": "東區", "size_ping": 9, "rent_price": 8000}])

    async def gone(*_):
        return False

    result = await verify_remote(backend, gone, [], sources=["591"])

    assert result["offline_titles"][0]["house_id"] == hid


# ---------- 本機上傳紀錄 ----------

@pytest.mark.asyncio
async def test_record_run_posts_to_api_with_token():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"access_token": "t"})
        seen.append(request)
        return httpx.Response(201, json={"id": "x"})

    backend = RemoteBackend("https://example.com", "u", "p",
                            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await backend.record_run({"fetched": 3, "created": []})

    assert seen[0].method == "POST" and seen[0].url.path == "/api/import-runs"
    assert seen[0].headers["Authorization"] == "Bearer t"
    assert json.loads(seen[0].content) == {"fetched": 3, "created": []}


@pytest.mark.asyncio
async def test_record_run_raises_on_server_error():
    def handler(request):
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(500)

    backend = RemoteBackend("https://example.com", "u", "p",
                            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(httpx.HTTPStatusError):
        await backend.record_run({})


# ---------- 伺服器排程：寫進資料庫，不寫檔案（容器是唯讀的） ----------

@pytest.mark.asyncio
async def test_server_daily_job_records_run_in_database(monkeypatch, tmp_path):
    session = FakeSession({ImportRun: []})
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: session)
    monkeypatch.setattr(scheduler, "LOG_DIR", tmp_path / "logs", raising=False)

    async def fake_crawl():
        return {"created": 1, "updated": 0, "skipped": 2,
                "created_titles": [entry("新物件")], "updated_titles": []}

    async def fake_verify():
        return {"checked": 5, "offline_titles": [entry("下架")]}

    monkeypatch.setattr(scheduler, "run_crawler", fake_crawl)
    monkeypatch.setattr(scheduler, "run_verification", fake_verify)

    await scheduler.run_daily_job()

    [run] = session.added
    assert isinstance(run, ImportRun)
    assert run.skipped == 2 and run.checked == 5
    assert [e["title"] for e in run.created] == ["新物件"]
    assert [e["title"] for e in run.offline] == ["下架"]
    assert not (tmp_path / "logs").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("crawl_result", [
    {"error": "connection refused"},
    {"skipped": True, "reason": "already_running"},
], ids=["crawl-failed", "already-running"])
async def test_server_daily_job_does_not_record_a_failed_crawl_as_a_normal_run(monkeypatch, crawl_result):
    # 失敗或被略過的那次若照樣存，頁面會顯示「沒有新增、更新或下架」，看起來像成功
    session = FakeSession({ImportRun: []})
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: session)

    async def fake_crawl():
        return crawl_result

    async def fake_verify():
        return {"checked": 5, "offline_titles": []}

    monkeypatch.setattr(scheduler, "run_crawler", fake_crawl)
    monkeypatch.setattr(scheduler, "run_verification", fake_verify)

    await scheduler.run_daily_job()

    assert session.added == []


def test_payload_keeps_the_run_when_entries_exceed_the_limit():
    # 物件已經存進資料庫了，紀錄不該因為筆數太多就整筆丟掉
    crawl = {"skipped": 0, "created_titles": [entry(f"新{i}") for i in range(1500)],
             "updated_titles": [entry(f"更{i}") for i in range(1000)]}
    verify = {"checked": 3, "offline_titles": [entry("下架")]}

    payload = scheduler.import_run_payload(crawl, verify, fetched=2501)

    total = len(payload.created) + len(payload.updated) + len(payload.offline)
    assert total == MAX_ENTRIES
    assert len(payload.created) == 1500
    assert payload.created[0].title == "新0"
    assert payload.fetched == 2501 and payload.checked == 3
