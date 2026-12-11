"""瓦片缓存路径的测试（不联网）。"""

from locsim.tiles import TileCache


def test_cache_path_layout(tmp_path):
    cache = TileCache(root=tmp_path, use_ipv4=False)
    p = cache.path("8", 16, 53956, 24832)
    assert p == tmp_path / "amap" / "8" / "16" / "53956" / "24832.png"
    q = cache.path("8", 16, 53956, 24832, world=True)
    assert q == tmp_path / "esri" / "8" / "16" / "53956" / "24832.png"


def test_cached_file_returned_without_network(tmp_path):
    cache = TileCache(root=tmp_path, use_ipv4=False)
    p = cache.path("8", 16, 1, 1)
    p.parent.mkdir(parents=True)
    p.write_bytes(b"x" * 200)
    assert cache.get("8", 16, 1, 1) == p


def test_unknown_style_returns_none(tmp_path):
    cache = TileCache(root=tmp_path, use_ipv4=False)
    assert cache.get("99", 16, 1, 1) is None
