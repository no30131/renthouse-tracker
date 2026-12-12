"""停車關鍵字判斷（公開模組，爬蟲各來源共用）。"""

import pytest

from app.services.parking import parking_from_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("近捷運 含車位 可寵", "附車位"),
        ("車位另租 每月3000", "附車位"),
        ("附機車位 採光好", None),
        ("無車位 但門口好停", "路邊可停"),
        ("巷口可停 生活機能佳", "路邊可停"),
        ("附近不好停", None),
        ("", None),
    ],
)
def test_parking_from_text(text, expected):
    assert parking_from_text(text) == expected
