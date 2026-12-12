"""物件網址的格式檢查：只收絕對路徑的 http／https 網址。

前端會用 window.open 打開物件網址；javascript:、data: 這類網址一旦存進資料庫，
點下去就會在本站執行，能讀走 localStorage 裡的登入 token。
"""

from urllib.parse import urlsplit

MAX_URL_LENGTH = 2048
_ALLOWED_SCHEMES = {"http", "https"}


def is_safe_http_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    url = value.strip()
    if not url or len(url) > MAX_URL_LENGTH:
        return False
    # 瀏覽器解析網址時會忽略中間的 tab／換行（"java\tscript:" 仍會被當成 javascript:），
    # 空白與控制字元一律不收，就不必猜瀏覽器怎麼解讀
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return False
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
    except ValueError:
        return False
    return parts.scheme.lower() in _ALLOWED_SCHEMES and bool(hostname)


def safe_url_or_none(value: object) -> str | None:
    """給外部推來的原始資料用：合格就回傳去掉前後空白的網址，不合格回 None，不拋例外。"""
    return value.strip() if is_safe_http_url(value) else None


def clean_listing_url(value: str | None) -> str | None:
    """給 pydantic 驗證用：空字串視為沒填，不合格就拋 ValueError（API 回 422）。"""
    if value is None or not value.strip():
        return None
    if not is_safe_http_url(value):
        raise ValueError("網址只接受 http:// 或 https:// 開頭的完整網址")
    return value.strip()
