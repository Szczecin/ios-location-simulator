"""与 pymobiledevice3 的桥接：环境检查、会话启停、配置。

定位本身由 pymobiledevice3 的 ``developer dvt simulate-location`` 完成。这里把它的
命令行包了一层，而不是在进程内调用它的 API：

* 隧道（iOS 17+）的建立逻辑在 pymobiledevice3 的 CLI 依赖注入里，属于内部实现，
  直接借用会随版本变化而崩；
* 子进程方式对 pymobiledevice3 版本最宽容，升级后也不用改代码。

代价是运行时需要能找到 ``pymobiledevice3`` 可执行文件，见 :func:`find_pymd3`。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

APP_NAME = "locsim"

STATE_DIR = (Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
             / APP_NAME)
CONFIG_FILE = STATE_DIR / "config.json"
SESSION_FILE = STATE_DIR / "session.json"
LOG_FILE = STATE_DIR / "session.log"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
DETACHED = 0x00000008 if os.name == "nt" else 0
NEW_GROUP = 0x00000200 if os.name == "nt" else 0


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


# ---------------------------------------------------------------- 配置

def load_config() -> dict:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config(data: dict) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    except Exception:
        pass


def config_path() -> Path:
    return CONFIG_FILE


# ---------------------------------------------------------------- 定位可执行文件

def find_pymd3() -> list[str]:
    """返回调用 pymobiledevice3 的命令前缀。

    查找顺序：``LOCSIM_PYMD3`` 环境变量 → 配置文件 ``pymd3`` → 程序同目录 →
    当前解释器 → PATH。
    """
    env = os.environ.get("LOCSIM_PYMD3")
    if env and Path(env).exists():
        return [env]

    configured = load_config().get("pymd3")
    if configured and Path(configured).exists():
        return [configured]

    candidates = [Path(sys.executable).with_name("pymobiledevice3.exe")]
    if _frozen():
        candidates.insert(0, Path(sys.argv[0]).resolve().parent / "pymobiledevice3.exe")
    for cand in candidates:
        if cand.exists():
            return [str(cand)]

    if not _frozen():
        return [sys.executable, "-m", "pymobiledevice3"]

    found = shutil.which("pymobiledevice3")
    return [found] if found else ["pymobiledevice3"]


def pymd3_executable() -> Optional[Path]:
    """pymobiledevice3 可执行文件路径（找不到则 None）。"""
    cmd = find_pymd3()
    if len(cmd) == 1 and Path(cmd[0]).exists():
        return Path(cmd[0])
    return None


def pymd3_python() -> Optional[Path]:
    """能执行 pip 的解释器：优先用 pymobiledevice3 所在 venv 的 python。"""
    exe = pymd3_executable()
    if exe and exe.suffix.lower() == ".exe":
        sibling = exe.with_name("python.exe")
        if sibling.exists():
            return sibling
    if not _frozen():
        return Path(sys.executable)
    return None


def pymd3_available() -> bool:
    try:
        return run(["version"], timeout=20).returncode == 0
    except Exception:
        return False


def run(args: list[str], timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(
        find_pymd3() + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def version() -> Optional[str]:
    try:
        r = run(["version"], timeout=20)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    return lines[-1] if lines else None


# ---------------------------------------------------------------- 设备

def service_running(name: str = "Apple Mobile Device Service") -> bool:
    if os.name != "nt":
        return False
    try:
        r = subprocess.run(["sc", "query", name], capture_output=True, text=True,
                           creationflags=CREATE_NO_WINDOW)
        return "RUNNING" in (r.stdout or "")
    except Exception:
        return False


def devices() -> list[dict]:
    try:
        r = run(["usbmux", "list"], timeout=30)
    except Exception:
        return []
    if r.returncode != 0:
        return []
    try:
        data = json.loads(r.stdout)
    except Exception:
        return []
    return data if isinstance(data, list) else []


def pick_device(udid: Optional[str] = None) -> Optional[dict]:
    found = devices()
    if not found:
        return None
    if udid:
        return next((d for d in found if d.get("UniqueDeviceID") == udid), None)
    return found[0]


def short_udid(udid: Optional[str]) -> str:
    if not udid:
        return "?"
    return f"{udid[:8]}…{udid[-4:]}" if len(udid) > 14 else udid


def developer_mode_enabled() -> bool:
    try:
        r = run(["amfi", "developer-mode-status"], timeout=40)
    except Exception:
        return False
    return "true" in (r.stdout or "").lower()


def reveal_developer_mode() -> tuple[bool, str]:
    """让「开发者模式」开关出现在设置里（没有 Mac 配对的机器默认是隐藏的）。"""
    try:
        r = run(["amfi", "reveal-developer-mode"], timeout=60)
    except Exception as exc:                      # noqa: BLE001
        return False, str(exc)
    if r.returncode == 0:
        return True, ""
    tail = [ln for ln in (r.stderr or "").strip().splitlines() if ln]
    return False, tail[-1] if tail else "未知错误"


def dvt_available() -> tuple[bool, str]:
    """试一次 DVT 列目录，确认隧道可用。返回 (可用, 说明)。"""
    t0 = time.time()
    try:
        r = run(["developer", "dvt", "ls", "/"], timeout=90)
    except Exception as exc:                      # noqa: BLE001
        return False, str(exc)
    dt = time.time() - t0
    if r.returncode == 0 and "/usr" in (r.stdout or ""):
        return True, f"{dt:.1f}s"
    tail = [ln for ln in (r.stderr or "").strip().splitlines() if ln]
    return False, tail[-1] if tail else "未知错误"


# ---------------------------------------------------------------- 检查项

@dataclass
class CheckItem:
    key: str
    ok: bool
    label: str
    hint: str = ""


def check_env(with_dvt: bool = True, udid: Optional[str] = None) -> list[CheckItem]:
    items: list[CheckItem] = []

    ver = version()
    if ver:
        items.append(CheckItem("pymobiledevice3", True, "pymobiledevice3", ver))
    else:
        items.append(CheckItem("pymobiledevice3", False, "pymobiledevice3",
                               "未找到可执行文件，见 README 的安装说明"))
        return items

    if os.name == "nt":
        ok = service_running()
        items.append(CheckItem("service", ok, "Apple Mobile Device Service",
                               "" if ok else "未运行，需要安装 iTunes / Apple 设备驱动"))

    dev = pick_device(udid)
    if not dev:
        items.append(CheckItem("device", False, "USB 设备",
                               "插线、解锁，并在手机上点“信任”"))
        return items

    items.append(CheckItem("device", True,
                           f"{dev.get('DeviceName')} · iOS {dev.get('ProductVersion')}",
                           short_udid(dev.get("UniqueDeviceID"))))

    dm = developer_mode_enabled()
    items.append(CheckItem("developer_mode", dm, "开发者模式",
                           "" if dm else "设置 → 隐私与安全性 → 开发者模式"))

    if with_dvt:
        ok, detail = dvt_available()
        items.append(CheckItem("dvt", ok, "DVT 隧道", detail))

    return items


# ---------------------------------------------------------------- 会话

def read_session() -> Optional[dict]:
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_session(data: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def pid_alive(pid: Optional[int]) -> bool:
    if not pid:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                       capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    return str(pid) in (r.stdout or "")


def kill_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, creationflags=CREATE_NO_WINDOW)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def stop_session() -> bool:
    """停掉后台会话（如果有），返回是否真的杀了进程。"""
    info = read_session()
    if not info:
        return False
    killed = False
    for key in ("holder_pid", "child_pid"):
        pid = info.get(key)
        if pid and pid_alive(pid):
            kill_tree(pid)
            killed = True
    SESSION_FILE.unlink(missing_ok=True)
    return killed


def start_set(lat: float, lng: float) -> subprocess.Popen:
    """启动一个 set 会话，调用方负责一直持有返回的进程（否则定位会失效）。"""
    return subprocess.Popen(
        find_pymd3() + ["developer", "dvt", "simulate-location", "set", "--",
                        f"{lat:.6f}", f"{lng:.6f}"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )


def clear_location(timeout: int = 90) -> tuple[bool, str]:
    try:
        r = run(["developer", "dvt", "simulate-location", "clear"], timeout=timeout)
    except Exception as exc:                      # noqa: BLE001
        return False, str(exc)
    if r.returncode == 0:
        return True, ""
    lines = [ln for ln in (r.stderr or "").strip().splitlines() if ln]
    return False, lines[-1] if lines else "未知错误"


# ---------------------------------------------------------------- 后台保活

def _self_command(*args: str) -> list[str]:
    """构造“再启动一个自己”的命令（用于 --detach 的常驻进程）。"""
    if _frozen():
        return [sys.executable, *args]
    return [sys.executable, str(Path(__file__).resolve().parent / "cli.py"), *args]


def start_detached(lat: float, lng: float) -> subprocess.Popen:
    """在后台保持一个定位会话，返回 holder 进程。"""
    stop_session()
    return subprocess.Popen(
        _self_command("--hold-worker", f"{lat:.6f}", f"{lng:.6f}"),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=DETACHED | NEW_GROUP,
    )


def hold_worker(lat: float, lng: float) -> None:
    """常驻循环：起 CLI 子进程并一直拿着它的 stdin，直到自己被结束。"""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "w", encoding="utf-8", errors="replace") as log:
        child = subprocess.Popen(
            find_pymd3() + ["developer", "dvt", "simulate-location", "set", "--",
                            f"{lat:.6f}", f"{lng:.6f}"],
            stdin=subprocess.PIPE, stdout=log, stderr=log,
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            while child.poll() is None:
                time.sleep(2)
        except KeyboardInterrupt:
            pass
        finally:
            if child.poll() is None:
                kill_tree(child.pid)
