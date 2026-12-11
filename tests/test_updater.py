"""版本比较的测试（不联网）。"""

import pytest

from locsim import updater


@pytest.mark.parametrize("latest,current,expected", [
    ("11.75.0", "11.74.9", True),
    ("11.75.0", "11.75.0", False),
    ("11.75.1", "11.75.0", True),
    ("12.0.0", "11.99.99", True),
    ("11.75.0", None, True),
    ("", "11.75.0", False),
    ("11.9.0", "11.10.0", False),      # 数字比较，不是字符串比较
])
def test_is_newer(latest, current, expected):
    assert updater.is_newer(latest, current) is expected


def test_version_tuple():
    assert updater.version_tuple("11.75.0") == (11, 75, 0)
    assert updater.version_tuple("v2.1.3-beta") == (2, 1, 3)
