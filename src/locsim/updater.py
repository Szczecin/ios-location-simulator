"""pymobiledevice3 的版本检查与升级。

iOS 出新版本时，往往要先升级 pymobiledevice3 才能继续使用开发者服务，所以这里
提供了一个“检查 + 一键升级”的入口，升级过程把 pip 的输出实时交给界面显示。
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import time
import urllib.request
from typing import Callable, Optional

from . import backend
from .net import force_ipv4

PACKAGE = "pymobiledevice3"

#: 版本查询的备用源（pip index 失败时）
FALLBACK_JSON = (
    "https://pypi.org/pypi/{pkg}/json",
)

#: 自动探测这些本地端口，走代理时 PyPI 往往快得多
LOCAL_PROXY_PORTS = (7897, 7890, 1080, 10809)


def version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", text or "")[:4])


def is_newer(latest: str, current: Optional[str]) -> bool:
    if not latest:
        return False
    if not current:
        return True
    return version_tuple(latest) > version_tuple(current)


def detect_proxy() -> Optional[str]:
    """确定下载/升级时用的代理：配置 > 环境变量 > 常见本地端口。"""
    cfg = backend.load_config()
    if cfg.get("pip_proxy"):
        return cfg["pip_proxy"]
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        if os.environ.get(key):
            return os.environ[key]
    for port in LOCAL_PROXY_PORTS:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return f"http://127.0.0.1:{port}"
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- pip 参数

def _pip_prefix() -> Optional[list[str]]:
    """``[python, -m, pip]``；找不到 Python 时返回 None。"""
    python = backend.pymd3_python()
    return [str(python), "-m", "pip"] if python else None


def _pip_extra() -> list[str]:
    """配置里追加的参数（镜像、代理等）。"""
    cfg = backend.load_config()
    extra = cfg.get("pip_args") or []
    if isinstance(extra, str):
        extra = extra.split()
    extra = [str(a) for a in extra]

    if "--proxy" not in extra and not any(
            k in os.environ for k in
            ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")):
        proxy = detect_proxy()
        if proxy:
            extra += ["--proxy", proxy]
    return extra


def pip_args() -> Optional[list[str]]:
    prefix = _pip_prefix()
    if not prefix:
        return None
    return prefix + ["install", "-U", PACKAGE] + _pip_extra()


# ---------------------------------------------------------------- 版本

def _version_from_pip(timeout: float = 25.0) -> Optional[str]:
    prefix = _pip_prefix()
    if not prefix:
        return None
    args = prefix + ["index", "versions", PACKAGE,
                     "--disable-pip-version-check"] + _pip_extra()
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout,
                           creationflags=backend.CREATE_NO_WINDOW)
    except Exception:
        return None
    out = (r.stdout or "") + (r.stderr or "")
    m = re.search(rf"^{re.escape(PACKAGE)} \(([^)]+)\)", out, re.M)
    if m:
        return m.group(1).strip()
    m = re.search(r"Available versions:\s*([^,\s]+)", out)
    return m.group(1).strip() if m else None


def _fetch_json(url: str, timeout: float) -> dict:
    force_ipv4()
    proxy = detect_proxy()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(
        {"http": proxy, "https": proxy} if proxy else {}))
    req = urllib.request.Request(url, headers={"User-Agent": "locsim-updater"})
    started = time.monotonic()
    with opener.open(req, timeout=timeout) as resp:
        chunks = []
        while True:
            if time.monotonic() - started > timeout:
                raise TimeoutError("总时长超限")
            chunk = resp.read(32768)
            if not chunk:
                break
            chunks.append(chunk)
    return json.loads(b"".join(chunks).decode("utf-8"))


def latest_version(timeout: float = 25.0) -> Optional[str]:
    """最新版本号。

    先问 pip（它天然沿用用户配置的镜像和代理，国内往往几秒就回），
    失败再退到 PyPI 的 JSON 接口。
    """
    version = _version_from_pip(timeout)
    if version:
        return version

    cfg = backend.load_config()
    sources = ([cfg["pypi_json"]] if cfg.get("pypi_json") else []) + \
              [s.format(pkg=PACKAGE) for s in FALLBACK_JSON]
    for url in sources:
        try:
            data = _fetch_json(url, 6.0)
            return data["info"]["version"]
        except Exception:
            continue
    return None


def check() -> tuple[Optional[str], Optional[str]]:
    """返回 (当前版本, 最新版本)。"""
    return backend.version(), latest_version()


# ---------------------------------------------------------------- 升级

def update(on_line: Callable[[str], None], timeout: int = 1800) -> tuple[bool, str]:
    """执行 ``pip install -U pymobiledevice3``，逐行回调输出。"""
    args = pip_args()
    if not args:
        return False, "找不到可用的 pip（没有检测到 Python 环境）"

    on_line("$ " + " ".join(args))
    try:
        proc = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=backend.CREATE_NO_WINDOW,
        )
    except Exception as exc:                       # noqa: BLE001
        return False, f"启动 pip 失败：{exc}"

    started = time.time()
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            on_line(line.rstrip())
            if time.time() - started > timeout:
                proc.kill()
                return False, "升级超时"
    except Exception as exc:                       # noqa: BLE001
        proc.kill()
        return False, f"读取 pip 输出失败：{exc}"

    code = proc.wait()
    if code != 0:
        return False, f"pip 返回 {code}"

    return True, backend.version() or ""


def should_check(interval_hours: int = 24) -> bool:
    """是否该做一次自动检查（启动时用）。"""
    cfg = backend.load_config()
    last = cfg.get("last_update_check", 0)
    try:
        return time.time() - float(last) > interval_hours * 3600
    except Exception:
        return True


def remember_check(latest: Optional[str]) -> None:
    cfg = backend.load_config()
    cfg["last_update_check"] = time.time()
    if latest:
        cfg["latest_version"] = latest
    backend.save_config(cfg)
