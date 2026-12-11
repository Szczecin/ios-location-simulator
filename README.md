# iOS Location Simulator

[![CI](https://github.com/Szczecin/ios-location-simulator/actions/workflows/ci.yml/badge.svg)](https://github.com/Szczecin/ios-location-simulator/actions/workflows/ci.yml)

Set an iPhone's simulated GPS location from a Windows PC over USB — GUI with a
clickable map, plus a CLI for scripting.

The package and command are called **`locsim`** (location simulator); the repo
keeps the descriptive name so people can find it.

![screenshot](docs/screenshot.png)

It drives [`pymobiledevice3`](https://github.com/doronz88/pymobiledevice3), so it
does **not** jailbreak, patch, or modify anything on the device. The location is
a developer-session simulation and disappears the moment the session ends.

## Features

- **Map picker** — drag/zoom an embedded map, click once, the point is applied.
  Street and satellite layers.
- **GUI + CLI** — the same core, packaged as a single exe or run from Python.
- **Environment self-check** — device, Apple service, Developer Mode, DVT tunnel,
  each with an actionable hint instead of a stack trace. Can reveal the hidden
  Developer Mode switch for you.
- **Updater** — checks PyPI for a newer `pymobiledevice3` and upgrades it in place
  with live pip output, because a new iOS release usually needs a new
  `pymobiledevice3` before location simulation works again.
- **Correct coordinates** — the map speaks GCJ-02, iOS speaks WGS-84; the
  400–700 m offset is converted, never silently dropped.
- **Favorites and last location** — saved between runs.
- **Smooth tiles** — IPv4 forcing, connection reuse and a disk cache keep
  panning responsive even on networks with broken IPv6 (60 s → 10 ms per tile).

## Requirements

- Windows 10/11
- An iPhone on a **USB data cable**, unlocked, “Trust” accepted
- iTunes or the Apple device drivers — `Apple Mobile Device Service` must be running
- Developer Mode enabled on the iPhone (Settings → Privacy & Security → Developer Mode)
- Python 3.10+ and `pymobiledevice3`

## Install

```bat
git clone https://github.com/OWNER/ios-location-simulator.git
cd ios-location-simulator
py -3 -m venv .venv
.venv\Scripts\python -m pip install -U pip
.venv\Scripts\pip install -e .
```

This gives you `locsim` (CLI) and `locsim-gui` (window).

Prefer a single file? Build it:

```bat
scripts\build_exe.cmd
```

`dist\LocSim.exe` still needs `pymobiledevice3` at runtime. Lookup order:
`LOCSIM_PYMD3` → `pymd3` in `%LOCALAPPDATA%\locsim\config.json` → next to the exe
→ the current interpreter → `PATH`.

## Usage

### GUI

```bat
locsim-gui
```

Left side: device card, coordinate fields, favorites, update button (⟳).
Right side: the map. Click to drop a point, press **Apply**. Closing the window
(or **Stop**) restores the real location.

### CLI

```bat
locsim check                      :: environment check
locsim pick                       :: pick on a local web map, then apply
locsim set 116.391184 39.907826   :: apply directly (longitude first, WGS-84)
locsim set 116.397428 39.909230 --gcj   :: input is a GCJ-02 (AMap) coordinate
locsim update                     :: upgrade pymobiledevice3
locsim status / stop / clear
```

`set` and `pick` hold the session in the foreground — `Ctrl+C` ends it. Add
`--detach` to keep it running in the background (then `locsim stop`).

## Keeping up with iOS

A new iOS release often lands before `pymobiledevice3` catches up. When the
device updates, run **⟳** in the GUI (or `locsim update`):

1. it asks PyPI for the latest version and compares with the local one;
2. if newer, it runs `pip install -U pymobiledevice3` and streams pip's output
   into a window;
3. re-apply the location afterwards so the new binary is used.

On a slow network the updater reuses your system proxy, or a local one on
port 7897/7890/1080/10809. Override with `pip_proxy` or `pip_args` in
`%LOCALAPPDATA%\locsim\config.json`, e.g. a faster index:

```json
{ "pip_args": ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"] }
```

## Coordinates

iOS takes **WGS-84**. Chinese map providers render **GCJ-02**, which differs by
400–700 m inside China. A coordinate copied from an AMap link must be marked
(`--gcj`, or the GCJ radio button), otherwise the point lands one block away.

The map itself uses AMap inside China and Esri's public tiles elsewhere (AMap has
no detailed coverage abroad). Because the GCJ↔WGS conversion is a no-op outside
China, the same coordinate handling works on both layers.

On first launch the app drops a pin at a random point on Earth — it never assumes
a starting location, and the last used one is remembered afterwards.

## How it works

```
GUI / CLI
   └── locsim.backend  ──subprocess──▶  pymobiledevice3 developer dvt simulate-location set
                                              │
                                              └── USB → usbmuxd → lockdown → RSD tunnel → DVT
```

`simulate-location set` blocks until interrupted; that blocking process *is* the
session. `locsim` keeps its stdin open and holds it for as long as the app runs.
For `--detach`, a small holder process does the same in the background.

The `pymobiledevice3` API is intentionally **not** imported: the iOS 17+ tunnel is
set up inside its CLI layer, and reusing that is version-fragile. Shelling out
keeps this tool working across `pymobiledevice3` releases.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `未检测到设备` | Unlock, tap “Trust”, try another cable, close phone-manager apps that grab usbmuxd |
| Developer Mode missing in Settings | The app offers to run `pymobiledevice3 amfi reveal-developer-mode` |
| `DVT 隧道不可用` | Run `pymobiledevice3 developer dvt ls /` and read the error |
| Location does not change | `locsim status` — the session probably ended |
| Map blank / very slow | A proxy or broken IPv6; the app forces IPv4 |

## Project layout

```
src/locsim/
  coords.py     GCJ-02 ↔ WGS-84, tile math
  backend.py    pymobiledevice3 bridge: checks, sessions, config
  updater.py    version check + pip upgrade
  tiles.py      tile cache, IPv4 forcing, keep-alive
  cli.py        command line + local web picker
  gui.py        Tkinter app
  assets/       picker.html
tests/          unit tests (no device needed)
scripts/        build_exe.cmd, make_shortcut.ps1, launcher.py
```

## Development

```bat
.venv\Scripts\pip install -e . pytest
.venv\Scripts\pytest -q
```

CI runs the tests on Windows and Linux, then builds the exe as an artifact.

## Disclaimer

This is an unofficial tool. It is not affiliated with, endorsed by, or supported
by Apple, iToolab, AMap or Esri. "iPhone", "iOS" and "Apple Watch" are trademarks
of Apple Inc., used here only to describe what the tool interoperates with.

It drives Apple's developer services through `pymobiledevice3`: no jailbreak, no
patch, no modification of the device, and no circumvention of any copy
protection. A simulated location only lasts while the session is open.

**Intended use** — development and QA on devices you own or are authorised to
test, reproducing region-dependent bugs, and working around a region lock you
are entitled to bypass.

**Do not use it to:**

- fake attendance, delivery or ride-hailing work, or commit any other form of
  fraud;
- evade a platform's risk controls, or a legal restriction that applies to you;
- deceive other people about where you or your device are.

The software is provided "as is", without warranty of any kind. You are solely
responsible for how you use it and for complying with the laws and terms of
service that apply to you. This notice does not change the licence below; it
describes the author's intent, not additional terms.

## License

MIT — see [LICENSE](LICENSE).
