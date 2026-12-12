"""從物件標題或內文的關鍵字判斷停車便利性（houses.parking 欄位）。"""

import re

# houses.parking 欄位的值域
PARKING_VALUES = ["附車位", "路邊可停"]

# 否定拆兩類：無車位只擋「附車位」；不好停只擋「路邊可停」
_PARKING_NO_CARPORT_RE = re.compile(r"(無|沒有|不含|不附)\s*(汽車)?車位|車位\s*[：:]?\s*無")
_PARKING_HARD_STREET_RE = re.compile(r"(不好|不方便|不易|難)\s*停")
# (?<!機)(?<!機車) 排除「機車位」「機車車位」——只認汽車車位
_PARKING_ATTACHED_RE = re.compile(
    r"(含|附|贈|送|配|有|租)[^。\n，,]{0,6}(?<!機)(?<!機車)車位"
    r"|(?<!機)(?<!機車)車位[^。\n，,]{0,4}(含|另租|可租|出租|加租)"
)
_PARKING_STREET_RE = re.compile(
    r"(門口|巷口|巷內|巷弄|巷子|路邊|附近|周邊|樓下)[^。\n，,]{0,8}(可停|好停|停車)"
    r"|停車(方便|便利|容易)|(方便|好)停車"
)


def parking_from_text(content: str) -> str | None:
    """回傳「附車位」「路邊可停」或 None（判斷不出來）。"""
    if not content:
        return None
    if _PARKING_ATTACHED_RE.search(content) and not _PARKING_NO_CARPORT_RE.search(content):
        return "附車位"
    if _PARKING_STREET_RE.search(content) and not _PARKING_HARD_STREET_RE.search(content):
        return "路邊可停"
    return None
