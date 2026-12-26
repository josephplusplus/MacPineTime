# PineTime macOS Watch Face Workshop

> **AS-IS / USE AT YOUR OWN RISK:** This repository is an unofficial, community macOS wrapper and patch set for [InfiniTime](https://github.com/InfiniTimeOrg/InfiniTime) and [InfiniSim](https://github.com/InfiniTimeOrg/InfiniSim). Flashing firmware over BLE carries inherent risk — keep your PineTime charged (ideally on its charging dock) during updates, and always verify your build in the simulator before flashing real hardware. No warranty is provided.
> Code created heavily with Gemini 4 Neon.

A local macOS workflow for creating, live-previewing, compiling, and BLE-flashing custom **InfiniTime** watch faces for the **PINE64 PineTime** — without needing Linux or a separate mobile flasher app.

Tested on **Apple Silicon macOS (Tahoe / macOS 26)** with Homebrew, SDL2 (`sdl2-compat`/SDL3), Colima/Docker, and InfiniTime `1.16.x`.

---

## What's Included

- **`pt`** — Single CLI covering setup, watch face scaffolding, native macOS preview, Docker ARM firmware builds, BLE scanning, and BLE OTA flashing.
- **`patches/`** — Minimal macOS compatibility patches applied automatically during `./pt setup`:
  - `infinisim-macos.patch` — Moves SDL event polling & rendering onto macOS's main thread (fixes `NSInternalInconsistencyException` on Cocoa/SDL3), replaces `MoveScreen()`'s cross-thread `SDL_RenderReadPixels()` with a race-free `memmove` on the framebuffer (fixes Metal `SIGSEGV` when swiping into Settings), and binds **`Esc` / `Space` / `Backspace`** to the watch side button for MacBook trackpads.
  - `lv_drivers-macos.patch` — Exposes main-thread SDL tick for macOS and adds framebuffer bounds checks in `monitor_flush()`.
  - `infinitime-macos.patch` — Adds a standard C++ `time_point_cast` in `DateTimeController.cpp` for macOS `libc++` microsecond `system_clock`, and `FORCE`-refreshes CMake's `WATCHFACE_TYPES` list when adding/removing watch faces.
- **`tools/`**
  - `new_watchface.py` — Scaffolds and wires up (or cleanly removes) custom C++ LVGL watch faces across InfiniTime's registration files.
  - `ble_scan.py` — Native macOS CoreBluetooth (`bleak`) scanner that checks PineTime firmware version, battery level, and DFU readiness.
  - `ble_flash.py` — Native macOS BLE OTA flasher implementing InfiniTime's Nordic Legacy DFU protocol (`0x1530`), with progress output, CRC verification, and a `<20%` battery safeguard (`--force` to override).

---

## Prerequisites

- **macOS** (Apple Silicon or Intel) with Xcode Command Line Tools (`xcode-select --install`)
- **Homebrew** (`https://brew.sh`) + **Node.js** (`brew install node`) + **Python 3** (`brew install python`)
- **Docker** (via [Colima](https://github.com/abiosoft/colima), [OrbStack](https://orbstack.dev), or Docker Desktop) — only required for `./pt build` (ARM firmware compilation); `./pt preview` works natively without Docker.
- **Bluetooth permission** for your terminal app in **System Settings → Privacy & Security → Bluetooth** (for `./pt scan` and `./pt flash`).

---

## Quick Start

### 1. One-time setup
```bash
./pt setup
```
This installs `cmake`, `ninja`, `sdl2`, and `libpng` via Homebrew (if missing), clones `InfiniSim` + `InfiniTime` at a tested commit, applies the 3 macOS patches, installs `lv_font_conv`, sets up `.venv` (`bleak`, `Pillow`), and pulls the `infinitime/infinitime-build` Docker image.

### 2. Scaffold a new watch face
```bash
./pt new-face Minimal --title "Minimal"
```
This creates `WatchFaceMinimal.h` and `WatchFaceMinimal.cpp` in `InfiniSim/InfiniTime/src/displayapp/screens/` and automatically registers it in `Apps.h.in`, `apps/CMakeLists.txt`, `UserApps.h`, and `src/CMakeLists.txt`.

List or remove custom faces anytime:
```bash
./pt list-faces
./pt remove-face Minimal
```

### 3. Preview live on macOS
```bash
./pt preview
```
Rebuilds `InfiniSim` incrementally (a couple of seconds after the first build), loads InfiniTime's external resources into virtual SPI flash, and opens the simulator at 2× zoom (`--zoom 3` or `--hide-status` also supported).

To view your face in the simulator: swipe **right** → tap **Settings (⚙️)** → **Watch face (🏠)**.

**Simulator controls:**
- **Left click / drag** — Tap / swipe
- **Right click / `Esc` / `Space` / `Delete`** — Physical side button (back / home / wake / sleep)
- **Arrow keys** — Swipe directions
- **`i` / `I`** — Save PNG screenshot / record GIF (saved in `InfiniSim/build/`)
- **`s` / `S`** — Steps +/- 500
- **`h` / `H`** — Heart rate +/- / stop
- **`v` / `V`** — Battery +/- (`c` / `C` toggle charging)
- **`b` / `B`** — Toggle Bluetooth icon (`w` / `W` toggle simulated weather)

### 4. Build ARM firmware DFU `.zip`
Ensure Docker (Colima / OrbStack / Docker Desktop) is running, then:
```bash
./pt build
```
Compiles InfiniTime using the official `infinitime/infinitime-build` container and copies `pinetime-mcuboot-app-dfu-*.zip` (and `infinitime-resources-*.zip`) into `out/`.

### 5. Scan and flash over BLE
Before flashing on InfiniTime `1.16+`:
1. Disconnect any phone companion app (e.g. InfiniLink/Gadgetbridge) so the watch advertises over BLE.
2. Put your PineTime on its charger (battery should be ≥ 20%).
3. On the watch, enable OTA updates: **Settings (⚙️) → Over-the-air (🛡️) → Enabled** (or **Till reboot**).

Then run:
```bash
./pt scan
./pt flash
```
Other useful flags:
```bash
./pt flash out/pinetime-mcuboot-app-dfu-1.16.0.zip
./pt flash --dry-run
./pt flash --force     # override <20% battery check (not recommended off-charger)
```

> **MCUBoot Safe Rollback:** After flashing, your PineTime reboots into the new firmware in test mode. Verify everything works, then go to **Settings → ✓ Firmware → Validate** to make it permanent. If anything goes wrong, holding the side button (~10s) to reboot automatically rolls back to your previous working firmware.

---

## Licensing & Upstream Credits

- Scripts, CLI wrapper (`pt`), and tooling in this repository are licensed under the **MIT License** (see [LICENSE](LICENSE)).
- [InfiniTime](https://github.com/InfiniTimeOrg/InfiniTime) and [InfiniSim](https://github.com/InfiniTimeOrg/InfiniSim) are licensed under **GPL-3.0**.
- [lv_drivers](https://github.com/lvgl/lv_drivers) is licensed under the **MIT License**.
