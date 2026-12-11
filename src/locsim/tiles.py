"""在线底图瓦片：高德栅格瓦片 + 磁盘缓存 + 多线程长连接。

只做一件事——把 (style, z, x, y) 变成本地 PNG 路径。坐标系约定：瓦片编号由
GCJ-02 经纬度算出（高德的规定），调用方负责在显示/落点前转换。
"""

from __future__ import annotations

import http.client
import os
import threading
import time
from pathlib import Path
from typing import Optional

from . import backend
from .net import force_ipv4

TILE_SIZE = 256
MIN_ZOOM = 3
MAX_ZOOM = 18

#: 高德瓦片样式：8 = 街道图，6 = 卫星图
HOSTS = {"8": "webrd01.is.autonavi.com", "6": "webst01.is.autonavi.com"}

#: 高德只在中国境内有详细底图（境外 z10 以上是空白瓦片），境外改用 Esri
#: 的公开底图。两者坐标系不同：高德是 GCJ-02，Esri 是 WGS-84。因为
#: ``coords.out_of_china`` 之外 GCJ 与 WGS 完全相同，同一套坐标可以通用。
ESRI_HOST = "server.arcgisonline.com"
ESRI_LAYER = {"8": "World_Street_Map", "6": "World_Imagery"}

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _as_png(data: bytes) -> bytes:
    """Tk 只认 PNG/GIF，而 Esri 的瓦片是 JPEG，这里转一下。"""
    if data.startswith(PNG_MAGIC):
        return data
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


class TileCache:
    """线程安全的瓦片缓存：内存里只有路径，图片对象由 UI 层管。"""

    def __init__(self, root: Optional[Path] = None, use_ipv4: bool = True):
        if use_ipv4 and os.name == "nt":
            force_ipv4()
        self.root = Path(root) if root else backend.STATE_DIR / "tiles"
        self.root.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()

    def path(self, style: str, z: int, x: int, y: int, world: bool = False) -> Path:
        source = "esri" if world else "amap"
        return self.root / source / style / str(z) / str(x) / f"{y}.png"

    def _conn(self, host: str) -> http.client.HTTPSConnection:
        conn = getattr(self._local, "conn", None)
        if conn is None or getattr(self._local, "host", None) != host:
            conn = http.client.HTTPSConnection(host, timeout=8)
            self._local.conn = conn
            self._local.host = host
        return conn

    def _drop_conn(self) -> None:
        try:
            self._local.conn.close()
        except Exception:
            pass
        self._local.conn = None

    def get(self, style: str, z: int, x: int, y: int,
            world: bool = False) -> Optional[Path]:
        """返回瓦片文件路径；失败返回 None（调用方画占位色块即可）。"""
        p = self.path(style, z, x, y, world)
        if p.exists() and p.stat().st_size > 100:
            with open(p, "rb") as fh:
                if fh.read(8) == PNG_MAGIC:      # 老缓存里可能有 JPEG，重新下载
                    return p

        if world:
            layer = ESRI_LAYER.get(style)
            if not layer:
                return None
            host = ESRI_HOST
            url = f"/ArcGIS/rest/services/{layer}/MapServer/tile/{z}/{y}/{x}"
        else:
            host = HOSTS.get(style)
            if not host:
                return None
            url = f"/appmaptile?lang=zh_cn&size=1&scale=1&style={style}&x={x}&y={y}&z={z}"

        for attempt in range(2):
            try:
                conn = self._conn(host)
                conn.request("GET", url, headers={"User-Agent": USER_AGENT,
                                                  "Referer": "https://www.amap.com/"})
                resp = conn.getresponse()
                data = resp.read()
                if resp.status != 200 or len(data) < 100:
                    raise OSError(f"HTTP {resp.status}")
                data = _as_png(data)
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(p)
                return p
            except Exception:
                self._drop_conn()
                if attempt == 0:
                    time.sleep(0.2)
        return None
