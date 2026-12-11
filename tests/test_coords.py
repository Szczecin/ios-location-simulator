"""坐标转换与瓦片数学的单元测试（不需要设备）。"""

import math

import pytest

from locsim import coords


def test_gcj_to_wgs_known_point():
    # 天安门：高德坐标 → iOS 写入的 WGS-84
    lng, lat = coords.gcj_to_wgs(116.397428, 39.909230)
    assert lng == pytest.approx(116.391184, abs=1e-5)
    assert lat == pytest.approx(39.907826, abs=1e-5)


def test_offset_is_real():
    lng, lat = 116.397428, 39.909230
    wlng, wlat = coords.gcj_to_wgs(lng, lat)
    d = coords.distance_m(lat, lng, wlat, wlng)
    assert 300 < d < 800


def test_roundtrip():
    # 两个方向互为近似逆，残余误差在 1e-5 度（约 1~2 米）量级，对定位足够
    for lng, lat in [(116.3912, 39.9073), (121.4737, 31.2304), (113.2644, 23.1291)]:
        back = coords.wgs_to_gcj(*coords.gcj_to_wgs(lng, lat))
        assert back[0] == pytest.approx(lng, abs=3e-5)
        assert back[1] == pytest.approx(lat, abs=3e-5)


def test_outside_china_untouched():
    for lng, lat in [(-74.045843, 40.690008), (139.6917, 35.6895)]:
        assert coords.gcj_to_wgs(lng, lat) == (lng, lat)
        assert coords.wgs_to_gcj(lng, lat) == (lng, lat)


@pytest.mark.parametrize("text,expected", [
    ("116.391,39.908", (116.391, 39.908)),
    ("116.391 39.908", (116.391, 39.908)),
    ("116.391，39.908", (116.391, 39.908)),
    ("39.908,116.391", (116.391, 39.908)),   # 纬度在前也能认出来
])
def test_parse_coords(text, expected):
    lng, lat = coords.parse_coords(text)
    assert (lng, lat) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", "116", "abc,def", "200,30", "113,95"])
def test_parse_coords_rejects(text):
    with pytest.raises(ValueError):
        coords.parse_coords(text)


def test_mercator_roundtrip():
    for z in (3, 10, 16, 18):
        for lng, lat in [(116.391, 39.908), (-0.127, 51.507), (139.69, 35.68)]:
            x, y = coords.lng_to_x(lng, z), coords.lat_to_y(lat, z)
            assert coords.x_to_lng(x, z) == pytest.approx(lng, abs=1e-9)
            assert coords.y_to_lat(y, z) == pytest.approx(lat, abs=1e-9)


def test_mercator_tile_index_at_beijing():
    # z16 下天安门的瓦片编号（等同于在线的 slippy map 计算）
    assert math.floor(coords.lng_to_x(116.391184, 16)) == 53956
    assert math.floor(coords.lat_to_y(39.907826, 16)) == 24832


def test_random_point_is_on_earth():
    seen = set()
    for _ in range(200):
        lng, lat = coords.random_point()
        assert -180 <= lng <= 180
        assert -90 <= lat <= 90
        seen.add((round(lng, 3), round(lat, 3)))
    assert len(seen) > 190          # 确实在随机，不是常量


def test_random_point_is_area_uniform():
    # 纬度按 asin 采样，落在 |lat|<30 的比例应接近 0.5，而不是 1/3
    below = sum(1 for _ in range(4000) if abs(coords.random_point()[1]) < 30)
    assert 0.44 < below / 4000 < 0.56
