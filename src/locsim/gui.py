"""图形界面（Tkinter）。

左边是设备状态和坐标输入，右边是可拖动缩放的底图，点一下即选点。
"""

from __future__ import annotations

import json
import math
import os
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from . import backend, coords, tiles, updater

BG = "#0f1115"
PANEL = "#161a20"
CARD = "#1e2229"
LINE = "#2a3039"
TEXT = "#e6e9ee"
MUTED = "#8b939e"
ACCENT = "#3b7cf6"
ACCENT_HI = "#4c8bf5"
OKC = "#3fb950"
ERRC = "#f85149"

TILE = tiles.TILE_SIZE
FAV_FILE = backend.STATE_DIR / "favorites.json"


def load_favorites() -> list[dict]:
    try:
        data = json.loads(FAV_FILE.read_text(encoding="utf-8"))
        return [d for d in data if "lat" in d and "lng" in d]
    except Exception:
        return []


def save_favorites(items: list[dict]) -> None:
    backend.STATE_DIR.mkdir(parents=True, exist_ok=True)
    FAV_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = backend.load_config()
        self.style = "8"
        self.imgs: dict[tuple, tk.PhotoImage] = {}
        self.inflight: set[tuple] = set()
        self.tiles = tiles.TileCache()
        self.pool = ThreadPoolExecutor(max_workers=6)
        self.child = None
        self.busy = False
        self._render_job = None
        self._drag = None
        self._polling = False
        self._device_udid = None
        self._update_dlg = None
        self.favorites = load_favorites()

        lat = self.cfg.get("last_lat")
        lng = self.cfg.get("last_lng")
        if lat is None or lng is None:
            # 首次启动：随机落在地球上某处，不预设任何真实地点
            lng, lat = coords.random_point()
            self.z = 12
        else:
            lat, lng = float(lat), float(lng)
            self.z = 16
        self.lng, self.lat = coords.wgs_to_gcj(lng, lat)
        self.pin = (self.lng, self.lat)

        self._build(lat, lng)
        self._paint_favorites()
        self.root.after(200, self.render)
        self.root.after(300, self.refresh_device)
        self.root.after(1200, self._auto_check_updates)
        self.root.after(8000, self._poll_devices)
        self.root.after(6000, self._tick)

    # ------------------------------------------------------------ 界面

    def _build(self, lat: float, lng: float) -> None:
        self.root.title("LocSim · iOS 模拟定位")
        self.root.configure(bg=BG)
        if self.cfg.get("geometry"):
            try:
                self.root.geometry(self.cfg["geometry"])
            except Exception:
                self.root.geometry("1180x760")
        else:
            self.root.geometry("1180x760")
        self.root.minsize(980, 640)

        panel = tk.Frame(self.root, bg=PANEL, width=344)
        panel.pack(side="left", fill="y")
        panel.pack_propagate(False)
        pad = dict(padx=18)

        header = tk.Frame(panel, bg=PANEL)
        header.pack(fill="x", pady=(16, 2), **pad)
        tk.Label(header, text="iOS 模拟定位", bg=PANEL, fg=TEXT,
                 font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")
        self.update_btn = tk.Button(header, text="⟳", command=self.on_update_click,
                                    bg=PANEL, fg=MUTED, relief="flat", bd=0,
                                    activebackground=LINE, activeforeground=TEXT,
                                    font=("Segoe UI", 12), cursor="hand2", padx=6)
        self.update_btn.pack(side="right")

        tk.Label(panel, text="USB · 开发者隧道 · 不修改设备", bg=PANEL, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(0, 12), **pad)

        card = tk.Frame(panel, bg=CARD)
        card.pack(fill="x", **pad)

        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", padx=12, pady=(11, 2))
        self.dot = tk.Canvas(row, width=10, height=10, bg=CARD, highlightthickness=0)
        self.dot.pack(side="left", pady=(4, 0))
        self.dot_id = self.dot.create_oval(1, 1, 9, 9, fill=MUTED, outline="")
        self.dev_name = tk.Label(row, text="未连接设备", bg=CARD, fg=TEXT,
                                 font=("Microsoft YaHei UI", 10, "bold"))
        self.dev_name.pack(side="left", padx=(8, 0))

        self.dev_sub = tk.Label(card, text="插上数据线并解锁、点“信任”", bg=CARD, fg=MUTED,
                                font=("Microsoft YaHei UI", 8), anchor="w", justify="left")
        self.dev_sub.pack(fill="x", padx=12, pady=(0, 11))

        btns = tk.Frame(panel, bg=PANEL)
        btns.pack(fill="x", pady=(10, 0), **pad)
        self._btn(btns, "检查环境", self.check_env).pack(side="left", expand=True, fill="x")
        self._btn(btns, "停止会话", self.stop_session).pack(
            side="left", expand=True, fill="x", padx=(8, 0))

        tk.Frame(panel, bg=LINE, height=1).pack(fill="x", pady=14, **pad)

        tk.Label(panel, text="目标坐标", bg=PANEL, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w", **pad)

        grid = tk.Frame(panel, bg=PANEL)
        grid.pack(fill="x", pady=(5, 0), **pad)
        grid.columnconfigure(1, weight=1)

        self.lat_var = tk.StringVar(value=f"{lat:.6f}")
        self.lng_var = tk.StringVar(value=f"{lng:.6f}")
        self.cs_var = tk.StringVar(value="wgs")

        tk.Label(grid, text="纬度", bg=PANEL, fg=MUTED, width=5, anchor="w",
                 font=("Microsoft YaHei UI", 9)).grid(row=0, column=0, sticky="w")
        self.lat_entry = self._entry(grid, self.lat_var)
        self.lat_entry.grid(row=0, column=1, sticky="ew", pady=3)
        tk.Label(grid, text="经度", bg=PANEL, fg=MUTED, width=5, anchor="w",
                 font=("Microsoft YaHei UI", 9)).grid(row=1, column=0, sticky="w")
        self.lng_entry = self._entry(grid, self.lng_var)
        self.lng_entry.grid(row=1, column=1, sticky="ew", pady=3)
        for entry in (self.lat_entry, self.lng_entry):
            entry.bind("<Return>", lambda _e: self.apply_location())

        cs = tk.Frame(panel, bg=PANEL)
        cs.pack(fill="x", pady=(6, 0), **pad)
        self._radio(cs, "WGS-84（GPS）", "wgs").pack(side="left")
        self._radio(cs, "GCJ-02（高德）", "gcj").pack(side="left", padx=(14, 0))

        self.apply_btn = self._btn(panel, "应用定位", self.apply_location, primary=True)
        self.apply_btn.pack(fill="x", pady=(12, 0), **pad)
        self._btn(panel, "在地图上定位", self.center_on_input).pack(
            fill="x", pady=(6, 0), **pad)

        tk.Frame(panel, bg=LINE, height=1).pack(fill="x", pady=12, **pad)

        fav_head = tk.Frame(panel, bg=PANEL)
        fav_head.pack(fill="x", **pad)
        tk.Label(fav_head, text="收藏地点", bg=PANEL, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(side="left")
        self._mini(fav_head, "删除", self.remove_favorite).pack(side="right")
        self._mini(fav_head, "添加当前", self.add_favorite).pack(side="right", padx=(0, 6))

        box = tk.Frame(panel, bg=PANEL)
        box.pack(fill="x", pady=(5, 0), **pad)
        self.fav_list = tk.Listbox(box, height=5, bg="#0b0d10", fg=TEXT, bd=0,
                                   highlightthickness=1, highlightbackground=LINE,
                                   selectbackground=LINE, selectforeground=TEXT,
                                   font=("Microsoft YaHei UI", 9), activestyle="none")
        self.fav_list.pack(side="left", fill="both", expand=True)
        self.fav_list.bind("<Double-Button-1>", lambda _e: self.goto_favorite())
        scroll = tk.Scrollbar(box, command=self.fav_list.yview, width=10)
        scroll.pack(side="right", fill="y")
        self.fav_list.configure(yscrollcommand=scroll.set)

        tk.Frame(panel, bg=LINE, height=1).pack(side="bottom", fill="x", **pad)

        self.status = tk.Label(panel, text="准备就绪", bg=PANEL, fg=MUTED, anchor="w",
                               justify="left", wraplength=300,
                               font=("Microsoft YaHei UI", 8))
        self.status.pack(side="bottom", fill="x", pady=(10, 14), **pad)

        holder = tk.Frame(self.root, bg=BG)
        holder.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(holder, bg="#0e1014", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self.hud = tk.Label(holder, text="", bg="#0e1014", fg=MUTED,
                            font=("Consolas", 9), anchor="w")
        self.hud.place(x=14, rely=1.0, anchor="sw", y=-12)

        top = tk.Frame(holder, bg=CARD)
        top.place(relx=1.0, x=-14, y=14, anchor="ne")
        self.tab_buttons = {}
        for text, style in (("街道", "8"), ("卫星", "6")):
            b = self._tab(top, text, style)
            b.pack(side="left", padx=(0 if style == "8" else 6, 0))
            self.tab_buttons[style] = b

        zoombar = tk.Frame(holder, bg=CARD)
        zoombar.place(relx=1.0, rely=1.0, x=-14, y=-14, anchor="se")
        for label, dz in (("+", 1), ("−", -1)):
            tk.Button(zoombar, text=label, command=lambda d=dz: self.zoom_by(d),
                      bg=CARD, fg=TEXT, relief="flat", bd=0, width=2,
                      font=("Consolas", 13), activebackground=LINE,
                      cursor="hand2").pack()

        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<MouseWheel>", self.on_wheel)
        self.canvas.bind("<Motion>", self.on_hover)
        self.canvas.bind("<Configure>", lambda _e: self.render())

    def _btn(self, parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                         bg=ACCENT if primary else CARD,
                         fg="#ffffff" if primary else TEXT,
                         activebackground=ACCENT_HI if primary else LINE,
                         activeforeground="#ffffff" if primary else TEXT,
                         font=("Microsoft YaHei UI", 9), cursor="hand2", pady=7)

    def _mini(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, relief="flat", bd=0,
                         bg=PANEL, fg=MUTED, activebackground=LINE, activeforeground=TEXT,
                         font=("Microsoft YaHei UI", 8), cursor="hand2", padx=4)

    def _tab(self, parent, text, style):
        active = style == self.style
        return tk.Button(parent, text=text, relief="flat", bd=0, padx=12, pady=5,
                         bg=ACCENT if active else CARD, fg="#ffffff" if active else MUTED,
                         font=("Microsoft YaHei UI", 9), cursor="hand2",
                         command=lambda s=style: self.set_style(s))

    def _entry(self, parent, var):
        return tk.Entry(parent, textvariable=var, bg="#0b0d10", fg=TEXT, relief="flat",
                        insertbackground=TEXT, font=("Consolas", 10), bd=0,
                        highlightthickness=1, highlightbackground=LINE,
                        highlightcolor=ACCENT, selectbackground=LINE)

    def _radio(self, parent, text, value):
        return tk.Radiobutton(parent, text=text, value=value, variable=self.cs_var,
                              bg=PANEL, fg=MUTED, selectcolor="#0b0d10",
                              activebackground=PANEL, activeforeground=TEXT,
                              font=("Microsoft YaHei UI", 9), bd=0, highlightthickness=0,
                              cursor="hand2")

    # ------------------------------------------------------------ 地图

    def queue_render(self) -> None:
        if self._render_job:
            return
        self._render_job = self.root.after(16, self.render)

    def render(self) -> None:
        self._render_job = None
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w < 50 or h < 50:
            return
        z = self.z
        cx, cy = coords.lng_to_x(self.lng, z), coords.lat_to_y(self.lat, z)
        n = 2 ** z
        world = coords.out_of_china(self.lng, self.lat)
        self.canvas.delete("tile")

        for tx in range(math.floor(cx - (w / 2) / TILE), math.floor(cx + (w / 2) / TILE) + 1):
            for ty in range(math.floor(cy - (h / 2) / TILE),
                            math.floor(cy + (h / 2) / TILE) + 1):
                if ty < 0 or ty >= n:
                    continue
                key = (self.style, z, tx % n, ty, world)
                left = round((tx - cx) * TILE + w / 2)
                top = round((ty - cy) * TILE + h / 2)
                img = self.imgs.get(key)
                if img is not None:
                    self.canvas.create_image(left, top, anchor="nw", image=img, tags="tile")
                else:
                    self.canvas.create_rectangle(left, top, left + TILE, top + TILE,
                                                 fill="#141821", outline="", tags="tile")
                    self._request(key)

        self.canvas.delete("pin")
        if self.pin:
            px = (coords.lng_to_x(self.pin[0], z) - cx) * TILE + w / 2
            py = (coords.lat_to_y(self.pin[1], z) - cy) * TILE + h / 2
            self.canvas.create_oval(px - 9, py - 9, px + 9, py + 9,
                                    fill="", outline=ACCENT, width=2, tags="pin")
            self.canvas.create_oval(px - 5, py - 5, px + 5, py + 5,
                                    fill=ACCENT, outline="#ffffff", width=2, tags="pin")
        self.canvas.tag_raise("pin")

    def _request(self, key) -> None:
        if key in self.inflight or key in self.imgs:
            return
        self.inflight.add(key)

        def work():
            style, z, x, y, world = key
            path = self.tiles.get(style, z, x, y, world)
            self.root.after(0, lambda: self._tile_ready(key, path))

        self.pool.submit(work)

    def _tile_ready(self, key, path) -> None:
        self.inflight.discard(key)
        if not path:
            return
        try:
            self.imgs[key] = tk.PhotoImage(file=str(path))
        except Exception:
            return
        if len(self.imgs) > 600:
            for old in list(self.imgs)[:100]:
                self.imgs.pop(old, None)
        self.queue_render()

    def set_style(self, style: str) -> None:
        if style == self.style:
            return
        self.style = style
        for st, btn in self.tab_buttons.items():
            active = st == style
            btn.configure(bg=ACCENT if active else CARD,
                          fg="#ffffff" if active else MUTED)
        self.render()

    def zoom_by(self, dz: int) -> None:
        nz = max(tiles.MIN_ZOOM, min(tiles.MAX_ZOOM, self.z + dz))
        if nz != self.z:
            self.z = nz
            self.queue_render()

    def on_wheel(self, event) -> None:
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        mx, my = event.x - w / 2, event.y - h / 2
        gx = coords.x_to_lng(coords.lng_to_x(self.lng, self.z) + mx / TILE, self.z)
        gy = coords.y_to_lat(coords.lat_to_y(self.lat, self.z) + my / TILE, self.z)
        nz = max(tiles.MIN_ZOOM, min(tiles.MAX_ZOOM,
                                     self.z + (1 if event.delta > 0 else -1)))
        if nz == self.z:
            return
        ax, ay = coords.lng_to_x(gx, nz), coords.lat_to_y(gy, nz)
        self.z = nz
        self.lng = coords.x_to_lng(ax - mx / TILE, nz)
        self.lat = coords.y_to_lat(ay - my / TILE, nz)
        self.queue_render()

    def on_press(self, event) -> None:
        self._drag = {"x": event.x, "y": event.y, "lng": self.lng,
                      "lat": self.lat, "moved": False}

    def on_drag(self, event) -> None:
        if not self._drag:
            return
        dx, dy = event.x - self._drag["x"], event.y - self._drag["y"]
        if abs(dx) + abs(dy) > 3:
            self._drag["moved"] = True
        cx = coords.lng_to_x(self._drag["lng"], self.z) - dx / TILE
        cy = coords.lat_to_y(self._drag["lat"], self.z) - dy / TILE
        self.lng = coords.x_to_lng(cx, self.z)
        self.lat = coords.y_to_lat(cy, self.z)
        self.queue_render()

    def on_release(self, event) -> None:
        drag, self._drag = self._drag, None
        if not drag or drag["moved"]:
            return
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        tx = coords.lng_to_x(self.lng, self.z) + (event.x - w / 2) / TILE
        ty = coords.lat_to_y(self.lat, self.z) + (event.y - h / 2) / TILE
        self.set_pin((coords.x_to_lng(tx, self.z), coords.y_to_lat(ty, self.z)))

    def on_hover(self, event) -> None:
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        gx = coords.x_to_lng(coords.lng_to_x(self.lng, self.z) + (event.x - w / 2) / TILE,
                             self.z)
        gy = coords.y_to_lat(coords.lat_to_y(self.lat, self.z) + (event.y - h / 2) / TILE,
                             self.z)
        wgs = coords.gcj_to_wgs(gx, gy)
        self.hud.configure(text=f"{wgs[1]:.6f}, {wgs[0]:.6f}   z{self.z}")

    def set_pin(self, gcj: tuple[float, float]) -> None:
        self.pin = gcj
        lng, lat = coords.gcj_to_wgs(*gcj)
        self.lat_var.set(f"{lat:.6f}")
        self.lng_var.set(f"{lng:.6f}")
        self.cs_var.set("wgs")
        self.set_status(f"已选点  {lat:.6f}, {lng:.6f}  (WGS-84)")
        self.render()

    # ------------------------------------------------------------ 动作

    def set_status(self, text: str, color: str = MUTED) -> None:
        self.status.configure(text=text, fg=color)

    def center_on_input(self) -> None:
        try:
            lat = float(self.lat_var.get().strip())
            lng = float(self.lng_var.get().strip())
        except ValueError:
            self.set_status("坐标格式不对，要十进制数字", ERRC)
            return
        glng, glat = ((lng, lat) if self.cs_var.get() == "gcj"
                      else coords.wgs_to_gcj(lng, lat))
        self.lng, self.lat = glng, glat
        self.pin = (glng, glat)
        self.queue_render()

    def apply_location(self) -> None:
        if self.busy:
            return
        try:
            lat = float(self.lat_var.get().strip())
            lng = float(self.lng_var.get().strip())
        except ValueError:
            self.set_status("坐标格式不对，要十进制数字", ERRC)
            return
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            self.set_status("坐标超出范围", ERRC)
            return
        if self.cs_var.get() == "gcj":
            lng, lat = coords.gcj_to_wgs(lng, lat)

        self.busy = True
        self.apply_btn.configure(state="disabled", text="正在应用…")
        self.set_status("正在应用…")
        self.center_on_input()

        def work():
            self._kill_child()
            try:
                child = backend.start_set(lat, lng)
            except Exception as exc:                       # noqa: BLE001
                self.root.after(0, lambda: self._applied(False, str(exc), lat, lng, None))
                return
            time.sleep(4.5)
            alive = child.poll() is None
            err = ""
            if not alive:
                try:
                    err = (child.stderr.read() or "").strip()
                except Exception:
                    pass
            self.root.after(0, lambda: self._applied(alive, err, lat, lng, child))

        threading.Thread(target=work, daemon=True).start()

    def _applied(self, alive: bool, err: str, lat: float, lng: float, child) -> None:
        self.busy = False
        self.apply_btn.configure(state="normal", text="应用定位")
        if alive:
            self.child = child
            self._remember_location(lat, lng)
            dev = backend.pick_device()
            name = dev.get("DeviceName") if dev else "iPhone"
            self.set_status(f"定位已生效：{lat:.6f}, {lng:.6f}\n{name} 上正在模拟该位置", OKC)
            self._dot(OKC)
        else:
            self.child = None
            tail = err.splitlines()[-1] if err else "未知错误"
            self.set_status(f"设置失败：{tail}", ERRC)
            self._dot(ERRC)

    def _remember_location(self, lat: float, lng: float) -> None:
        self.cfg["last_lat"] = lat
        self.cfg["last_lng"] = lng
        backend.save_config(self.cfg)

    def stop_session(self) -> None:
        self._kill_child()
        backend.stop_session()
        self.set_status("会话已停止，定位恢复真实位置")
        self._dot(MUTED)

    def _kill_child(self) -> None:
        if self.child and self.child.poll() is None:
            backend.kill_tree(self.child.pid)
            try:
                self.child.wait(timeout=3)
            except Exception:
                pass
        self.child = None

    def check_env(self) -> None:
        self.set_status("检查中…")

        def work():
            items = backend.check_env()
            dev = backend.pick_device()
            self.root.after(0, lambda: self._checked(items, dev))

        threading.Thread(target=work, daemon=True).start()

    def _checked(self, items, dev) -> None:
        self._show_device(dev)
        failing = [i for i in items if not i.ok]
        if not failing:
            self.set_status("环境正常：设备、开发者模式、DVT 隧道都可用", OKC)
            return
        first = failing[0]
        self.set_status(f"{first.label}：{first.hint or '不可用'}", ERRC)
        if first.key == "developer_mode":
            self._offer_reveal_developer_mode()

    def _offer_reveal_developer_mode(self) -> None:
        if not messagebox.askyesno(
                "开发者模式", "开发者模式没开。要让开关出现在设置里吗？\n"
                              "（执行 pymobiledevice3 amfi reveal-developer-mode）",
                parent=self.root):
            return

        def work():
            ok, err = backend.reveal_developer_mode()
            msg = ("已开启开关，去 设置 → 隐私与安全性 → 开发者模式 打开后重启手机"
                   if ok else f"失败：{err}")
            self.root.after(0, lambda: self.set_status(msg, OKC if ok else ERRC))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ 收藏

    def _paint_favorites(self) -> None:
        self.fav_list.delete(0, "end")
        for item in self.favorites:
            self.fav_list.insert("end", f"  {item.get('name') or '未命名'}")

    def add_favorite(self) -> None:
        try:
            lat = float(self.lat_var.get().strip())
            lng = float(self.lng_var.get().strip())
        except ValueError:
            self.set_status("坐标格式不对", ERRC)
            return
        name = simpledialog.askstring("收藏地点", "名称：",
                                      initialvalue=f"{lat:.4f}, {lng:.4f}",
                                      parent=self.root)
        if not name:
            return
        self.favorites.append({"name": name.strip(), "lat": lat, "lng": lng})
        save_favorites(self.favorites)
        self._paint_favorites()
        self.set_status(f"已收藏「{name.strip()}」", OKC)

    def remove_favorite(self) -> None:
        sel = self.fav_list.curselection()
        if not sel:
            return
        del self.favorites[sel[0]]
        save_favorites(self.favorites)
        self._paint_favorites()

    def goto_favorite(self) -> None:
        sel = self.fav_list.curselection()
        if not sel:
            return
        item = self.favorites[sel[0]]
        self.lat_var.set(f"{item['lat']:.6f}")
        self.lng_var.set(f"{item['lng']:.6f}")
        self.cs_var.set("wgs")
        self.center_on_input()
        self.set_status(f"「{item.get('name')}」{item['lat']:.6f}, {item['lng']:.6f}")

    # ------------------------------------------------------------ 更新

    def on_update_click(self) -> None:
        latest = self.cfg.get("latest_version")
        current = backend.version()
        if latest and updater.is_newer(latest, current):
            self.open_update_dialog(latest)
            return
        self.set_status("正在检查更新…")
        threading.Thread(target=self._check_worker, args=(False,), daemon=True).start()

    def _auto_check_updates(self) -> None:
        if updater.should_check():
            threading.Thread(target=self._check_worker, args=(True,), daemon=True).start()
        else:
            self._apply_update_hint()

    def _check_worker(self, silent: bool) -> None:
        current, latest = updater.check()
        updater.remember_check(latest)
        self.root.after(0, lambda: self._update_state(current, latest, silent))

    def _update_state(self, current, latest, silent: bool) -> None:
        self.cfg = backend.load_config()
        if latest and updater.is_newer(latest, current):
            self.update_btn.configure(fg=ACCENT, text=f"⟳ {latest}")
            self.set_status(f"pymobiledevice3 有新版本 {latest}，点右上角 ⟳ 更新")
        else:
            self.update_btn.configure(fg=MUTED, text="⟳")
            if not silent:
                self.set_status(f"已是最新版本 {current or ''}".strip(), OKC)

    def _apply_update_hint(self) -> None:
        latest = self.cfg.get("latest_version")
        if latest and updater.is_newer(latest, backend.version()):
            self.update_btn.configure(fg=ACCENT, text=f"⟳ {latest}")

    def open_update_dialog(self, target: str) -> None:
        dlg = tk.Toplevel(self.root)
        dlg.title("更新 pymobiledevice3")
        dlg.configure(bg=BG)
        dlg.geometry("620x460")
        dlg.transient(self.root)
        dlg.grab_set()

        tk.Label(dlg, text=f"正在更新到 {target}", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=16, pady=(14, 6))

        bar = ttk.Progressbar(dlg, mode="indeterminate")
        bar.pack(fill="x", padx=16)
        bar.start(60)

        box = tk.Frame(dlg, bg=BG)
        box.pack(fill="both", expand=True, padx=16, pady=10)
        text = tk.Text(box, bg="#0b0d10", fg="#aeb4bd", bd=0, highlightthickness=1,
                       highlightbackground=LINE, font=("Consolas", 8), wrap="none")
        text.pack(side="left", fill="both", expand=True)
        sb = tk.Scrollbar(box, command=text.yview, width=10)
        sb.pack(side="right", fill="y")
        text.configure(yscrollcommand=sb.set)

        footer = tk.Frame(dlg, bg=BG)
        footer.pack(fill="x", padx=16, pady=(0, 14))
        hint = tk.Label(footer, text="升级期间请不要关闭窗口", bg=BG, fg=MUTED,
                        font=("Microsoft YaHei UI", 8))
        hint.pack(side="left")
        close_btn = tk.Button(footer, text="关闭", command=dlg.destroy, state="disabled",
                              bg=CARD, fg=TEXT, relief="flat", bd=0, padx=18, pady=6,
                              font=("Microsoft YaHei UI", 9), cursor="hand2")
        close_btn.pack(side="right")

        def append(line: str) -> None:
            text.insert("end", line + "\n")
            text.see("end")

        def finish(ok: bool, message: str) -> None:
            bar.stop()
            bar.pack_forget()
            if ok:
                hint.configure(text=f"完成，当前版本 {message}（重新应用定位后生效）", fg=OKC)
            else:
                hint.configure(text=f"更新失败：{message}", fg=ERRC)
            close_btn.configure(state="normal")
            self.update_btn.configure(fg=MUTED, text="⟳")
            self.cfg = backend.load_config()
            self.cfg.pop("latest_version", None)
            backend.save_config(self.cfg)

        def work():
            def on_line(line: str) -> None:
                self.root.after(0, lambda: append(line))

            ok, msg = updater.update(on_line)
            self.root.after(0, lambda: finish(ok, msg))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ 设备状态

    def refresh_device(self) -> None:
        def work():
            dev = backend.pick_device()
            self.root.after(0, lambda: self._show_device(dev))

        threading.Thread(target=work, daemon=True).start()

    def _poll_devices(self) -> None:
        if not self._polling:
            self._polling = True

            def work():
                dev = backend.pick_device()
                self.root.after(0, lambda: self._polled(dev))

            threading.Thread(target=work, daemon=True).start()
        self.root.after(8000, self._poll_devices)

    def _polled(self, dev) -> None:
        self._polling = False
        udid = dev.get("UniqueDeviceID") if dev else None
        if udid != self._device_udid:
            self._show_device(dev)

    def _show_device(self, dev) -> None:
        self._device_udid = dev.get("UniqueDeviceID") if dev else None
        if not dev:
            self.dev_name.configure(text="未连接设备")
            self.dev_sub.configure(text="插上数据线并解锁、点“信任”")
            self._dot(ERRC)
            return
        self.dev_name.configure(text=dev.get("DeviceName") or "iPhone")
        udid = dev.get("UniqueDeviceID") or ""
        self.dev_sub.configure(
            text=f"iOS {dev.get('ProductVersion')} · {backend.short_udid(udid)}\n"
                 f"{dev.get('ConnectionType') or 'USB'} 连接")
        self._dot(OKC)

    def _dot(self, color: str) -> None:
        self.dot.itemconfigure(self.dot_id, fill=color)

    def _tick(self) -> None:
        try:
            if self.child and self.child.poll() is not None:
                self.child = None
                self.set_status("会话已结束（定位恢复真实位置）")
                self._dot(MUTED)
        finally:
            self.root.after(6000, self._tick)

    def close(self) -> None:
        self.cfg["geometry"] = self.root.geometry()
        backend.save_config(self.cfg)
        self._kill_child()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--hold-worker" in argv:
        i = argv.index("--hold-worker")
        backend.hold_worker(float(argv[i + 1]), float(argv[i + 2]))
        return 0

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    root = tk.Tk()
    app = App(root)

    def on_close():
        app.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
