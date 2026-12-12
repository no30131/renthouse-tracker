"""docker-compose.yml 是本機開發用的，所有 port 只能綁 127.0.0.1。

Docker 對外開的 port 會繞過主機防火牆（ufw、macOS 防火牆），寫成 "5432:5432"
等於把資料庫開給同一個網路（咖啡廳 Wi-Fi、VPS 的公網）上的所有人。
"""

from pathlib import Path

import yaml

COMPOSE_FILE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _services() -> dict:
    return yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))["services"]


def test_every_published_port_is_bound_to_localhost():
    exposed = [
        f"{name}: {port}"
        for name, service in _services().items()
        for port in service.get("ports", [])
        if not str(port).startswith("127.0.0.1:")
    ]

    assert exposed == []
