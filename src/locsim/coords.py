"""坐标工具：GCJ-02 ↔ WGS-84 转换、坐标解析、Web Mercator 瓦片编号。

iOS 的模拟定位接口使用 WGS-84；国内地图服务（高德、腾讯）使用 GCJ-02。
两者在国内相差 400~700 米，所以输入/输出必须区分清楚。
"""

from __future__ import annotations

import math

_A = 6378245.0
_EE = 0.00669342162296594323


def out_of_china(lng: float, lat: float) -> bool:
    """粗略判断坐标是否在中国境外（境外不做偏移）。"""
    return not (73.66 < lng < 135.05 and 3.86 < lat < 53.55)


def _transform_lat(x: float, y: float) -> float:
    r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    r += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return r


def _transform_lng(x: float, y: float) -> float:
    r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return r


def _delta(lng: float, lat: float) -> tuple[float, float]:
    dlat = _transform_lat(lng - 105.0, lat - 35.0)
    dlng = _transform_lng(lng - 105.0, lat - 35.0)
    rad = lat / 180.0 * math.pi
    magic = 1 - _EE * math.sin(rad) ** 2
    sq = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_A * (1 - _EE)) / (magic * sq) * math.pi)
    dlng = (dlng * 180.0) / (_A / sq * math.cos(rad) * math.pi)
    return dlng, dlat


def gcj_to_wgs(lng: float, lat: float) -> tuple[float, float]:
    """GCJ-02（高德/腾讯）→ WGS-84（GPS）。"""
    if out_of_china(lng, lat):
        return lng, lat
    dlng, dlat = _delta(lng, lat)
    return lng - dlng, lat - dlat


def wgs_to_gcj(lng: float, lat: float) -> tuple[float, float]:
    """WGS-84（GPS）→ GCJ-02（高德/腾讯）。"""
    if out_of_china(lng, lat):
        return lng, lat
    dlng, dlat = _delta(lng, lat)
    return lng + dlng, lat + dlat


def parse_coords(text: str, lng_first: bool = True) -> tuple[float, float]:
    """解析 ``"116.39,39.90"`` / ``"116.39 39.90"`` 之类的输入，返回 (lng, lat)。

    自动识别顺序：若第一个数不可能当纬度（|v| > 90）而第二个可以，就按纬度在前的顺序理解。
    """
    parts = [p for p in text.replace("，", ",").replace(",", " ").split() if p]
    if len(parts) < 2:
        raise ValueError("需要两个数字：经度,纬度")
    try:
        a, b = float(parts[0]), float(parts[1])
    except ValueError:
        raise ValueError("坐标必须是十进制数字") from None

    if abs(a) <= 90 and abs(b) > 90:
        lng, lat = b, a
    elif lng_first:
        lng, lat = a, b
    else:
        lat, lng = a, b

    if not (-180 <= lng <= 180):
        raise ValueError(f"经度超出范围：{lng}")
    if not (-90 <= lat <= 90):
        raise ValueError(f"纬度超出范围：{lat}")
    return lng, lat


# ---------------------------------------------------------------- Web Mercator

def lng_to_x(lng: float, zoom: int) -> float:
    return (lng + 180.0) / 360.0 * (2 ** zoom)


def lat_to_y(lat: float, zoom: int) -> float:
    lat = max(min(lat, 85.05112878), -85.05112878)
    r = math.radians(lat)
    return (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * (2 ** zoom)


def x_to_lng(x: float, zoom: int) -> float:
    return x / (2 ** zoom) * 360.0 - 180.0


def y_to_lat(y: float, zoom: int) -> float:
    n = math.pi - 2 * math.pi * y / (2 ** zoom)
    return math.degrees(math.atan(0.5 * (math.exp(n) - math.exp(-n))))


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """两点间球面距离（米）。"""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def random_point() -> tuple[float, float]:
    """地球上均匀随机的一点，返回 (lng, lat)，WGS-84。

    按球面面积均匀采样（纬度用 asin 而不是线性），避免把两极采样过密。
    """
    import random

    lat = math.degrees(math.asin(2 * random.random() - 1))
    lng = random.random() * 360.0 - 180.0
    return lng, lat
