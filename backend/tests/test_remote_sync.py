"""本機爬蟲 → 部署端 backend：登入、分批推送、遠端下架檢查。全部用 MockTransport，不連網。"""

import json

import httpx
import pytest

from app.services.remote_sync import RemoteBackend, verify_remote

BASE = "https://renthouse.example.com"
TOKEN = "jwt-token"


class FakeServer:
    """記錄收到的請求，依路徑回應。"""

    def __init__(self, houses=None, fail_patch_ids=(), login_status=200, ingest_status=200):
        self.requests: list[httpx.Request] = []
        self.houses = houses or []
        self.fail_patch_ids = set(fail_patch_ids)
        self.login_status = login_status
        self.ingest_status = ingest_status

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/api/auth/login":
            if self.login_status != 200:
                return httpx.Response(self.login_status, json={"detail": "bad"})
            return httpx.Response(200, json={"access_token": TOKEN, "token_type": "bearer"})
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"detail": "Invalid credentials"})
        if path == "/api/crawler/ingest":
            if self.ingest_status != 200:
                return httpx.Response(self.ingest_status)
            listings = json.loads(request.content)["listings"]
            return httpx.Response(200, json={
                "created": len(listings), "updated": 1, "skipped": 2,
                "created_titles": [{"title": item["source_id"]} for item in listings],
                "updated_titles": [{"title": "u"}],
            })
        if path == "/api/houses" and request.method == "GET":
            return httpx.Response(200, json=self.houses)
        if path.startswith("/api/houses/") and request.method == "PATCH":
            house_id = path.rsplit("/", 1)[1]
            if house_id in self.fail_patch_ids:
                return httpx.Response(500)
            return httpx.Response(200, json={"id": house_id, **json.loads(request.content)})
        return httpx.Response(404)

    def of(self, method: str, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method and r.url.path == path]


def backend_for(server: FakeServer, base=BASE, **kwargs) -> RemoteBackend:
    client = httpx.AsyncClient(transport=httpx.MockTransport(server.handler))
    return RemoteBackend(base, "admin", "secret", client=client, **kwargs)


# ---------- 連線與登入 ----------

def test_refuses_plain_http_to_remote_host():
    with pytest.raises(ValueError):
        RemoteBackend("http://renthouse.example.com", "admin", "secret",
                      client=httpx.AsyncClient())


def test_allows_plain_http_to_localhost():
    RemoteBackend("http://localhost:8000", "admin", "secret", client=httpx.AsyncClient())


@pytest.mark.parametrize("url", [
    "https://user:pass@renthouse.example.com",   # 帳密寫在網址裡，例外訊息會印出來
    "https://renthouse.example.com/?token=x",
    "https://renthouse.example.com/#frag",
    "ftp://renthouse.example.com",
    "http://0.0.0.0:8000",
    "HTTP://evil.example.com",
    "http://localhost@evil.example.com",
])
def test_rejects_unsafe_base_urls(url):
    with pytest.raises(ValueError):
        RemoteBackend(url, "admin", "secret", client=httpx.AsyncClient())


@pytest.mark.parametrize("url", ["https://RentHouse.Example.com/", "http://127.0.0.1:19033", "http://[::1]:8000"])
def test_accepts_safe_base_urls(url):
    RemoteBackend(url, "admin", "secret", client=httpx.AsyncClient())


@pytest.mark.asyncio
async def test_login_sends_form_credentials_and_uses_bearer_token():
    server = FakeServer()
    backend = backend_for(server)

    await backend.login()
    await backend.ingest([{"source_id": "a"}])

    login = server.of("POST", "/api/auth/login")[0]
    assert dict(httpx.QueryParams(login.content.decode())) == {"username": "admin", "password": "secret"}
    assert server.of("POST", "/api/crawler/ingest")[0].headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.asyncio
async def test_login_failure_raises():
    backend = backend_for(FakeServer(login_status=401))

    with pytest.raises(httpx.HTTPStatusError):
        await backend.login()


# ---------- 推送 ----------

@pytest.mark.asyncio
async def test_ingest_splits_into_chunks_and_aggregates_results():
    server = FakeServer()
    backend = backend_for(server, chunk_size=100)
    await backend.login()

    result = await backend.ingest([{"source_id": str(i)} for i in range(250)])

    sizes = [len(json.loads(r.content)["listings"]) for r in server.of("POST", "/api/crawler/ingest")]
    assert sizes == [100, 100, 50]
    assert result["created"] == 250
    assert result["updated"] == 3
    assert result["skipped"] == 6
    assert len(result["created_titles"]) == 250
    assert len(result["updated_titles"]) == 3


@pytest.mark.asyncio
async def test_ingest_with_no_listings_sends_nothing():
    server = FakeServer()
    backend = backend_for(server)
    await backend.login()

    result = await backend.ingest([])

    assert server.of("POST", "/api/crawler/ingest") == []
    assert result["created"] == 0


@pytest.mark.asyncio
async def test_ingest_server_error_raises():
    backend = backend_for(FakeServer(ingest_status=500))
    await backend.login()

    with pytest.raises(httpx.HTTPStatusError):
        await backend.ingest([{"source_id": "a"}])


# ---------- 遠端下架檢查 ----------

def house(house_id, status, source="591", source_id=None):
    return {
        "id": house_id, "status": status, "source": source, "source_id": source_id or house_id,
        "url": f"https://example.com/{house_id}", "title": f"物件{house_id}",
        "district": "板橋區", "size_ping": 30.0, "rent_price": 20000,
    }


@pytest.mark.asyncio
async def test_verify_checks_active_houses_and_marks_offline_ones():
    server = FakeServer(houses=[
        house("h1", "待確認"),
        house("h2", "考慮中"),
        house("h3", "已下架"),
        house("h4", "已租定"),
        house("h5", "已放棄"),
    ])
    backend = backend_for(server)
    await backend.login()
    checked = []

    async def check_alive(source, source_id, url):
        checked.append(source_id)
        return source_id != "h2"

    result = await verify_remote(backend, check_alive, {"已下架", "已租定", "已放棄"}, sources={"591"})

    assert sorted(checked) == ["h1", "h2"]
    patches = server.of("PATCH", "/api/houses/h2")
    assert [json.loads(p.content) for p in patches] == [{"status": "已下架"}]
    assert server.of("PATCH", "/api/houses/h1") == []
    assert result["checked"] == 2
    assert [e["title"] for e in result["offline_titles"]] == ["物件h2"]
    assert result["offline_titles"][0]["source"] == "591"


@pytest.mark.asyncio
async def test_verify_treats_checker_exception_as_still_online():
    server = FakeServer(houses=[house("h1", "待確認"), house("h2", "待確認")])
    backend = backend_for(server)
    await backend.login()

    async def check_alive(source, source_id, url):
        if source_id == "h1":
            raise RuntimeError("blocked")
        return False

    result = await verify_remote(backend, check_alive, set(), sources={"591"})

    assert server.of("PATCH", "/api/houses/h1") == []
    assert [e["title"] for e in result["offline_titles"]] == ["物件h2"]


@pytest.mark.asyncio
async def test_verify_continues_when_one_patch_fails():
    server = FakeServer(houses=[house("h1", "待確認"), house("h2", "待確認")], fail_patch_ids={"h1"})
    backend = backend_for(server)
    await backend.login()

    async def check_alive(source, source_id, url):
        return False

    result = await verify_remote(backend, check_alive, set(), sources={"591"})

    assert [e["title"] for e in result["offline_titles"]] == ["物件h2"]
    assert result["failed_updates"] == ["h1"]


@pytest.mark.asyncio
async def test_verify_never_follows_urls_from_remote_and_skips_unknown_sources():
    """部署端資料若被竄改，不能讓本機（家用網路）去打任意網址。"""
    server = FakeServer(houses=[
        house("h1", "待確認"),
        {**house("h2", "待確認", source="Manual"), "url": "http://127.0.0.1:1/"},
        house("h3", "待確認", source_id="../../admin"),
        {**house("h4", "待確認"), "source_id": None},
    ])
    backend = backend_for(server)
    await backend.login()
    received = []

    async def check_alive(source, source_id, url):
        received.append((source, source_id, url))
        return False

    result = await verify_remote(backend, check_alive, set(), sources={"591"})

    assert received == [("591", "h1", None)]
    assert result["checked"] == 1
    assert server.of("PATCH", "/api/houses/h2") == []
