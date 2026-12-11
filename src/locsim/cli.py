"""命令行入口。

    locsim check                    环境检查
    locsim pick                     地图选点（本地网页）
    locsim set 116.39 39.90         直接设坐标（默认 WGS-84）
    locsim set ... --gcj            输入按高德坐标解释
    locsim update                   升级 pymobiledevice3
    locsim stop / clear / status
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__ in (None, ""):                      # 从源码直接运行 cli.py
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from locsim import __version__, backend, coords, updater   # noqa: E402

ANSI = os.environ.get("NO_COLOR") is None and bool(sys.stdout and sys.stdout.isatty())


def _c(text: str, code: str) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if ANSI else text


def say(msg: str = "") -> None:
    try:
        print(msg, flush=True)
    except Exception:
        pass


def ok(t: str) -> str:
    return _c("✓", "32") + " " + t


def bad(t: str) -> str:
    return _c("✗", "31") + " " + t


def dim(t: str) -> str:
    return _c(t, "90")


def head(t: str) -> str:
    return _c(t, "36;1")


def init_console() -> None:
    if os.name == "nt":
        try:
            import ctypes

            k = ctypes.windll.kernel32
            k.SetConsoleOutputCP(65001)
            handle = k.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k.GetConsoleMode(handle, ctypes.byref(mode)):
                k.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def asset_path(name: str) -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        p = Path(base) / "locsim" / "assets" / name
        if p.exists():
            return p
    return Path(__file__).resolve().parent / "assets" / name


# ---------------------------------------------------------------- 检查

def cmd_check() -> int:
    say(head("环境检查"))
    items = backend.check_env()
    for item in items:
        if item.ok:
            say(ok(f"{item.label} {dim(item.hint)}".rstrip()))
        else:
            say(bad(f"{item.label} — {item.hint}"))
    return 0 if all(i.ok for i in items) else 1


def cmd_status() -> int:
    say(head("状态"))
    ver = backend.version()
    if not ver:
        say(bad("找不到 pymobiledevice3 — 先安装：pip install pymobiledevice3"))
        return 1
    say(dim(f"pymobiledevice3 {ver}"))

    dev = backend.pick_device()
    if dev:
        say(ok(f"设备 {dev.get('DeviceName')} · iOS {dev.get('ProductVersion')} · "
               f"{backend.short_udid(dev.get('UniqueDeviceID'))}"))
    else:
        say(bad("未检测到设备"))

    info = backend.read_session()
    if info and any(backend.pid_alive(info.get(k)) for k in ("holder_pid", "child_pid")):
        say(ok(f"模拟定位中 {info['lat']:.6f}, {info['lng']:.6f}（{info.get('at', '')}）"))
    else:
        say(dim("当前没有后台定位会话"))
    return 0


# ---------------------------------------------------------------- 应用

def _hold_foreground(lat: float, lng: float) -> bool:
    backend.stop_session()
    child = backend.start_set(lat, lng)

    import time
    time.sleep(4.5)
    if child.poll() is not None:
        err = ""
        try:
            err = (child.stderr.read() or "").strip()
        except Exception:
            pass
        say(bad("设置失败"))
        for line in (err or "").strip().splitlines()[-6:]:
            say(dim("    " + line))
        return False

    say(ok(f"已应用：{lat:.6f}, {lng:.6f}"))
    backend.write_session({"child_pid": child.pid, "lat": lat, "lng": lng,
                           "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    say(dim("    会话保持中，按 Ctrl+C 结束（定位随即恢复真实位置）"))
    try:
        while child.poll() is None:
            time.sleep(1)
    except KeyboardInterrupt:
        say("")
        say(dim("正在结束会话…"))
    finally:
        if child.poll() is None:
            backend.kill_tree(child.pid)
        backend.SESSION_FILE.unlink(missing_ok=True)
        say(dim("会话已结束"))
    return True


def _apply_detached(lat: float, lng: float) -> bool:
    import time

    holder = backend.start_detached(lat, lng)
    time.sleep(6.0)
    log = backend.LOG_FILE
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    if not backend.pid_alive(holder.pid) or "Traceback" in text:
        say(bad("定位进程启动失败"))
        for line in text.strip().splitlines()[-6:]:
            say(dim("    " + line))
        return False
    backend.write_session({"holder_pid": holder.pid, "lat": lat, "lng": lng,
                           "at": time.strftime("%Y-%m-%d %H:%M:%S")})
    say(ok(f"已应用：{lat:.6f}, {lng:.6f}"))
    say(dim(f"    后台会话 PID {holder.pid}，用 locsim stop 结束"))
    return True


# ---------------------------------------------------------------- 更新

def cmd_update() -> int:
    current = backend.version()
    say(head("更新 pymobiledevice3"))
    say(dim(f"  当前版本：{current or '未知'}"))

    latest = updater.latest_version()
    if latest:
        say(dim(f"  最新版本：{latest}"))
        if not updater.is_newer(latest, current):
            say(ok("已经是最新版本"))
            return 0

    def on_line(line: str) -> None:
        say(dim("  " + line))

    good, msg = updater.update(on_line)
    if good:
        say(ok(f"更新完成：{msg}"))
        return 0
    say(bad(f"更新失败：{msg}"))
    return 1


# ---------------------------------------------------------------- 选点

def cmd_pick(detach: bool = False) -> int:
    html = asset_path("picker.html")
    if not html.exists():
        say(bad(f"缺少资源文件：{html}"))
        return 1

    picked: dict = {}
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body, ctype: str = "application/json; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, html.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, "not found", "text/plain; charset=utf-8")

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(size) if size else b""
            if self.path == "/pick":
                try:
                    data = json.loads(raw.decode("utf-8"))
                    picked.update(lat=float(data["lat"]), lng=float(data["lng"]))
                    self._send(200, '{"ok":true}')
                except Exception as exc:          # noqa: BLE001
                    self._send(400, json.dumps({"ok": False, "error": str(exc)}))
            elif self.path == "/cancel":
                picked["cancel"] = True
                self._send(200, '{"ok":true}')
            else:
                self._send(404, "not found", "text/plain; charset=utf-8")
            done.set()
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    say(head("地图选点"))
    say(dim(f"  {url}"))
    say(dim("  在浏览器里点一下位置，然后点“应用到 iPhone”"))

    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    if os.environ.get("LOCSIM_NO_BROWSER") != "1":
        try:
            webbrowser.open(url)
        except Exception:
            say(dim("  没能自动打开浏览器，请手动访问上面的地址"))

    try:
        while not done.is_set():
            done.wait(0.3)
    except KeyboardInterrupt:
        say("")
        say(dim("已取消"))
        return 1
    finally:
        try:
            httpd.shutdown()
        except Exception:
            pass

    if picked.get("cancel") or "lat" not in picked:
        say(dim("已取消"))
        return 1

    say(ok(f"选中 {picked['lat']:.6f}, {picked['lng']:.6f}"))
    if not all(i.ok for i in backend.check_env(with_dvt=False)):
        say(bad("环境检查未通过，先运行 locsim check 看原因"))
        return 1
    say("")
    done_ok = (_apply_detached(picked["lat"], picked["lng"]) if detach
               else _hold_foreground(picked["lat"], picked["lng"]))
    return 0 if done_ok else 1


# ---------------------------------------------------------------- 交互菜单

def interactive() -> int:
    while True:
        say("")
        say(head("LocSim · iOS 模拟定位"))
        say("  1) 地图选点")
        say("  2) 手动输入坐标")
        say("  3) 环境检查")
        say("  4) 状态 / 停止定位")
        say("  5) 检查并更新 pymobiledevice3")
        say("  0) 退出")
        try:
            choice = input(_c("  > ", "36")).strip()
        except (EOFError, KeyboardInterrupt):
            say("")
            return 0

        if choice == "1":
            cmd_pick()
        elif choice == "2":
            try:
                text = input("  坐标（经度,纬度）：").strip()
                if not text:
                    continue
                lng, lat = coords.parse_coords(text)
                if input("  这是高德坐标吗？[y/N] ").strip().lower() == "y":
                    lng, lat = coords.gcj_to_wgs(lng, lat)
                _hold_foreground(lat, lng)
            except ValueError as exc:
                say(bad(str(exc)))
        elif choice == "3":
            cmd_check()
        elif choice == "4":
            cmd_status()
            if input("  停止后台会话？[y/N] ").strip().lower() == "y":
                say(ok("已停止定位会话") if backend.stop_session()
                    else dim("没有正在运行的会话"))
        elif choice == "5":
            cmd_update()
        elif choice == "0":
            return 0


# ---------------------------------------------------------------- 入口

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="locsim", description="iOS 位置模拟器（USB）")
    ap.add_argument("--version", action="version", version=f"locsim {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("check", help="环境检查")
    sub.add_parser("status", help="查看设备与会话")
    sub.add_parser("stop", help="停止后台会话")
    sub.add_parser("clear", help="清除模拟定位")
    sub.add_parser("update", help="升级 pymobiledevice3")

    p_pick = sub.add_parser("pick", help="地图选点")
    p_pick.add_argument("--detach", action="store_true", help="放到后台保持")

    p_set = sub.add_parser("set", help="直接设置坐标")
    p_set.add_argument("lng", help="经度")
    p_set.add_argument("lat", help="纬度")
    p_set.add_argument("--gcj", action="store_true", help="输入的是高德/GCJ-02 坐标")
    p_set.add_argument("--detach", action="store_true", help="放到后台保持")

    return ap


def main(argv: list[str] | None = None) -> int:
    init_console()
    argv = list(sys.argv[1:] if argv is None else argv)

    if "--hold-worker" in argv:
        i = argv.index("--hold-worker")
        backend.hold_worker(float(argv[i + 1]), float(argv[i + 2]))
        return 0

    args = build_parser().parse_args(argv)

    if not args.cmd:
        return interactive()
    if args.cmd == "check":
        return cmd_check()
    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "update":
        return cmd_update()
    if args.cmd == "stop":
        say(ok("已停止定位会话") if backend.stop_session() else dim("没有正在运行的会话"))
        return 0
    if args.cmd == "clear":
        good, err = backend.clear_location()
        say(ok("已清除模拟定位") if good else bad(f"清除失败：{err}"))
        return 0 if good else 1
    if args.cmd == "pick":
        return cmd_pick(detach=args.detach)
    if args.cmd == "set":
        try:
            lng, lat = coords.parse_coords(f"{args.lng},{args.lat}")
        except ValueError as exc:
            say(bad(str(exc)))
            return 2
        if args.gcj:
            lng, lat = coords.gcj_to_wgs(lng, lat)
            say(dim(f"  GCJ-02 → WGS-84: {lng:.6f}, {lat:.6f}"))
        if not all(i.ok for i in backend.check_env(with_dvt=False)):
            say(bad("环境检查未通过，先运行 locsim check"))
            return 1
        say("")
        done = _apply_detached(lat, lng) if args.detach else _hold_foreground(lat, lng)
        return 0 if done else 1

    build_parser().print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
