# iOS 位置模拟器（iOS Location Simulator）

[![CI](https://github.com/Szczecin/ios-location-simulator/actions/workflows/ci.yml/badge.svg)](https://github.com/Szczecin/ios-location-simulator/actions/workflows/ci.yml)

通过 USB 在 Windows 上给 iPhone 设置模拟定位：带地图选点的图形界面，外加命令行。

包名和命令叫 **`locsim`**（location simulator）；仓库名用描述性全称，方便别人搜到。

![截图](docs/screenshot.png)

底层调用 [`pymobiledevice3`](https://github.com/doronz88/pymobiledevice3) 的开发者服务，
**不越狱、不打补丁、不修改设备**。定位是开发者会话级别的模拟，会话一结束就恢复真实位置。

## 功能

- **地图选点**：内置可拖动缩放的底图，点一下即定位，街道/卫星两种图层。
- **GUI + CLI**：同一套核心逻辑，可打包成单个 exe，也能直接用 Python 跑。
- **环境自检**：设备、Apple 服务、开发者模式、DVT 隧道逐项检查；开发者模式开关是隐藏的，
  程序可以帮你把它调出来。
- **更新器**：去 PyPI 查 `pymobiledevice3` 新版本并就地升级，pip 输出实时显示。
  iOS 一发新版往往要先升级它才能继续用。
- **坐标不会错位**：地图是 GCJ-02，iOS 要 WGS-84，国内那 400~700 米偏移自动换算。
- **收藏地点 + 记住上次位置**：重开程序不用重新输。
- **瓦片流畅**：强制 IPv4 + 连接复用 + 磁盘缓存，单块瓦片 60 秒降到 10 毫秒。

## 环境要求

- Windows 10/11
- iPhone 用**数据线**连接、解锁、已点「信任」
- iTunes 或 Apple 设备驱动（`Apple Mobile Device Service` 必须在运行）
- iPhone 已开启开发者模式（设置 → 隐私与安全性 → 开发者模式）
- Python 3.10+ 与 `pymobiledevice3`

## 安装

```bat
git clone https://github.com/OWNER/ios-location-simulator.git
cd ios-location-simulator
py -3 -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\pip install -e .
```

安装后得到 `locsim`（命令行）和 `locsim-gui`（窗口）。

想要一个 exe：

```bat
scripts\build_exe.cmd
```

`dist\LocSim.exe` 运行时仍需要 `pymobiledevice3`，查找顺序：
`LOCSIM_PYMD3` → `%LOCALAPPDATA%\locsim\config.json` 里的 `pymd3` → exe 同目录 →
当前解释器 → `PATH`。

## 用法

### 图形界面

```bat
locsim-gui
```

左边：设备状态、坐标输入、收藏、右上角 ⟳ 更新。右边：地图，点一下选点，按「应用定位」。
关窗口或按「停止会话」恢复真实位置。

### 命令行

```bat
locsim check                      :: 环境检查
locsim pick                       :: 本地网页地图选点后应用
locsim set 116.391184 39.907826   :: 直接设置（经度在前，WGS-84）
locsim set 116.397428 39.909230 --gcj   :: 输入的是高德坐标
locsim update                     :: 升级 pymobiledevice3
locsim status / stop / clear
```

`set` 和 `pick` 默认前台保持会话，`Ctrl+C` 结束；加 `--detach` 放后台，用 `locsim stop` 收工。

## 跟着 iOS 版本走

iOS 大版本更新后，`pymobiledevice3` 往往要等几天才跟上。设备升级后点界面上的 **⟳**
（或跑 `locsim update`）：

1. 向 PyPI 查询最新版本并与本地比较；
2. 有新版就执行 `pip install -U pymobiledevice3`，把 pip 输出实时显示在窗口里；
3. 完成后再应用一次定位，让新版本生效。

网络慢时更新器会自动复用系统代理，或本机 7897/7890/1080/10809 上的代理。
也可以在 `%LOCALAPPDATA%\locsim\config.json` 里覆盖 `pip_proxy` / `pip_args`，比如换镜像：

```json
{ "pip_args": ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"] }
```

## 关于坐标系

iOS 只认 **WGS-84**；国内地图显示的是 **GCJ-02**，两者相差 400~700 米。
从高德链接抄来的坐标必须标明来源（`--gcj` 或界面单选框），否则会整体偏一条街。

底图在中国境内用高德，境外用 Esri 的公开瓦片（高德在境外没有详细底图）。
因为 GCJ↔WGS 的转换在境外是恒等变换，同一套坐标逻辑在两种底图上都成立。

首次启动时定位点是**地球上随机一点**，程序不预设任何真实地点；之后会记住你上次用的位置。

## 实现方式

```
GUI / CLI
   └── locsim.backend  ──子进程──▶  pymobiledevice3 developer dvt simulate-location set
                                          │
                                          └── USB → usbmuxd → lockdown → RSD 隧道 → DVT
```

`simulate-location set` 会一直阻塞到被中断，这个阻塞进程本身就是“会话”。`locsim` 一直
持有它的 stdin，所以应用活着定位就在。`--detach` 时由一个小 holder 进程在后台做同样的事。

**没有**直接 import `pymobiledevice3` 的 API：iOS 17+ 的隧道是在它的 CLI 层里建的，
借用属于依赖内部实现，版本一变就崩。走子进程换来的是对版本的宽容。

## 常见问题

| 现象 | 处理 |
|---|---|
| 检测不到设备 | 解锁点「信任」；换数据线；关掉抢占 usbmuxd 的手机助手 |
| 设置里没有开发者模式 | 程序会提示自动执行 `pymobiledevice3 amfi reveal-developer-mode` |
| DVT 隧道不可用 | 手动跑 `pymobiledevice3 developer dvt ls /` 看报错 |
| 定位没变 | `locsim status` 确认会话还在；关窗口、拔线都会结束会话 |
| 地图空白或极慢 | 代理或 IPv6 问题，程序已强制 IPv4 |

## 目录结构

```
src/locsim/
  coords.py     坐标转换与瓦片数学
  backend.py    pymobiledevice3 桥接：检查、会话、配置
  updater.py    版本检查与 pip 升级
  tiles.py      瓦片缓存、IPv4 强制、长连接
  cli.py        命令行 + 本地网页选点
  gui.py        Tkinter 界面
  assets/       picker.html
tests/          单元测试（不需要设备）
scripts/        打包与快捷方式脚本
```

## 开发

```bat
.venv\Scripts\pip install -e . pytest
.venv\Scripts\pytest -q
```

CI 会在 Windows / Linux 上跑测试，然后产出 exe 作为构建产物。

## 免责声明

本项目是第三方工具，与 Apple、iToolab、高德、Esri 均无隶属关系，也未获其背书。
"iPhone"、"iOS"、"Apple Watch" 是 Apple Inc. 的商标，此处仅用于说明工具对接的对象。

它通过 `pymobiledevice3` 调用 Apple 的开发者服务：不越狱、不打补丁、不修改设备，
也不绕过任何拷贝保护。模拟定位只在会话保持期间有效。

**适用场景**：在自己所有或经授权测试的设备上做开发与测试、复现与地区相关的缺陷、
绕过你本来就有权绕过的区域限制。

**不要用于：**

- 伪造考勤、外卖或网约车的在岗位置，或其他任何形式的欺诈；
- 规避平台风控，或规避对你适用的法律限制；
- 就你或你的设备所在位置欺骗他人。

软件按「现状」提供，不附带任何担保。使用方式以及是否遵守适用的法律和服务条款，
完全由你负责。本声明不改变下方许可条款，它表达的是作者意图，不构成附加条款。

## 许可

MIT，见 [LICENSE](LICENSE)。
