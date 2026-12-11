"""网络小工具：把连接限制在 IPv4。

Windows 上如果 IPv6 不通，Python 会逐个地址重试，每次新建连接可能卡到超时
（本机实测 60 秒）。地图每次滚屏、更新检查每次启动都要建连接，不处理基本不可用。
"""

from __future__ import annotations

import socket

_patched = False


def force_ipv4() -> None:
    """让 getaddrinfo 优先只返回 IPv4 地址（幂等）。"""
    global _patched
    if _patched:
        return
    _patched = True
    original = socket.getaddrinfo

    def patched(host, port, family=0, type=0, proto=0, flags=0):
        result = original(host, port, family, type, proto, flags)
        if family in (0, socket.AF_UNSPEC):
            v4 = [r for r in result if r[0] == socket.AF_INET]
            return v4 or result
        return result

    socket.getaddrinfo = patched
