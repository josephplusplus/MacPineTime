#!/usr/bin/env python3
"""Scaffold, list, or remove custom watch faces in InfiniTime."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INFINITIME = ROOT / "InfiniSim" / "InfiniTime"
SCREENS_DIR = INFINITIME / "src" / "displayapp" / "screens"
APPS_H_IN = INFINITIME / "src" / "displayapp" / "apps" / "Apps.h.in"
APPS_CMAKE = INFINITIME / "src" / "displayapp" / "apps" / "CMakeLists.txt"
USER_APPS_H = INFINITIME / "src" / "displayapp" / "UserApps.h"
SRC_CMAKE = INFINITIME / "src" / "CMakeLists.txt"


HEADER_TEMPLATE = """#pragma once

#include <lvgl/src/lv_core/lv_obj.h>
#include <chrono>
#include <cstdint>
#include "displayapp/screens/Screen.h"
#include "components/datetime/DateTimeController.h"
#include "components/ble/BleController.h"
#include "displayapp/widgets/StatusIcons.h"
#include "utility/DirtyValue.h"
#include "displayapp/apps/Apps.h"

namespace Pinetime {{
  namespace Controllers {{
    class Settings;
    class Battery;
    class Ble;
    class AlarmController;
    class MotionController;
  }}

  namespace Applications {{
    namespace Screens {{

      class WatchFace{name} : public Screen {{
      public:
        WatchFace{name}(Controllers::DateTime& dateTimeController,
                        const Controllers::Battery& batteryController,
                        const Controllers::Ble& bleController,
                        const Controllers::AlarmController& alarmController,
                        Controllers::Settings& settingsController,
                        Controllers::MotionController& motionController);
        ~WatchFace{name}() override;

        void Refresh() override;

      private:
        Utility::DirtyValue<std::chrono::time_point<std::chrono::system_clock, std::chrono::minutes>> currentDateTime {{}};
        Utility::DirtyValue<std::chrono::time_point<std::chrono::system_clock, std::chrono::days>> currentDate {{}};
        Utility::DirtyValue<uint32_t> stepCount {{}};
        Utility::DirtyValue<uint8_t> batteryPercent {{}};

        lv_obj_t* labelTime;
        lv_obj_t* labelAmPm;
        lv_obj_t* labelDate;
        lv_obj_t* labelSteps;
        lv_obj_t* labelBattery;
        lv_obj_t* accentBar;

        Controllers::DateTime& dateTimeController;
        const Controllers::Battery& batteryController;
        Controllers::Settings& settingsController;
        Controllers::MotionController& motionController;

        lv_task_t* taskRefresh;
        Widgets::StatusIcons statusIcons;
      }};
    }}

    template <>
    struct WatchFaceTraits<WatchFace::{name}> {{
      static constexpr WatchFace watchFace = WatchFace::{name};
      static constexpr const char* name = "{title}";

      static Screens::Screen* Create(AppControllers& controllers) {{
        return new Screens::WatchFace{name}(controllers.dateTimeController,
                                            controllers.batteryController,
                                            controllers.bleController,
                                            controllers.alarmController,
                                            controllers.settingsController,
                                            controllers.motionController);
      }}

      static bool IsAvailable(Pinetime::Controllers::FS& /*filesystem*/) {{
        return true;
      }}
    }};
  }}
}}
"""


CPP_TEMPLATE = """#include "displayapp/screens/WatchFace{name}.h"

#include <lvgl/lvgl.h>
#include "displayapp/screens/Symbols.h"
#include "components/battery/BatteryController.h"
#include "components/ble/BleController.h"
#include "components/motion/MotionController.h"
#include "components/settings/Settings.h"

using namespace Pinetime::Applications::Screens;

WatchFace{name}::WatchFace{name}(Controllers::DateTime& dateTimeController,
                                 const Controllers::Battery& batteryController,
                                 const Controllers::Ble& bleController,
                                 const Controllers::AlarmController& alarmController,
                                 Controllers::Settings& settingsController,
                                 Controllers::MotionController& motionController)
  : dateTimeController {{dateTimeController}},
    batteryController {{batteryController}},
    settingsController {{settingsController}},
    motionController {{motionController}},
    statusIcons(batteryController, bleController, alarmController) {{

  // Black background
  lv_obj_set_style_local_bg_color(lv_scr_act(), LV_OBJ_PART_MAIN, LV_STATE_DEFAULT, LV_COLOR_BLACK);

  statusIcons.Create();

  // Horizontal accent bar
  accentBar = lv_obj_create(lv_scr_act(), nullptr);
  lv_obj_set_size(accentBar, 180, 4);
  lv_obj_set_style_local_bg_color(accentBar, LV_OBJ_PART_MAIN, LV_STATE_DEFAULT, lv_color_hex(0x00D4FF));
  lv_obj_set_style_local_border_width(accentBar, LV_OBJ_PART_MAIN, LV_STATE_DEFAULT, 0);
  lv_obj_set_style_local_radius(accentBar, LV_OBJ_PART_MAIN, LV_STATE_DEFAULT, 2);
  lv_obj_align(accentBar, lv_scr_act(), LV_ALIGN_CENTER, 0, 26);

  // Main time label
  labelTime = lv_label_create(lv_scr_act(), nullptr);
  lv_obj_set_style_local_text_font(labelTime, LV_LABEL_PART_MAIN, LV_STATE_DEFAULT, &jetbrains_mono_76);
  lv_obj_set_style_local_text_color(labelTime, LV_LABEL_PART_MAIN, LV_STATE_DEFAULT, LV_COLOR_WHITE);
  lv_label_set_text_static(labelTime, "00:00");
  lv_obj_align(labelTime, lv_scr_act(), LV_ALIGN_CENTER, 0, -24);

  // AM/PM indicator (only shown in 12h mode)
  labelAmPm = lv_label_create(lv_scr_act(), nullptr);
  lv_obj_set_style_local_text_color(labelAmPm, LV_LABEL_PART_MAIN, LV_STATE_DEFAULT, lv_color_hex(0x00D4FF));
  lv_label_set_text_static(labelAmPm, "");
  lv_obj_align(labelAmPm, lv_scr_act(), LV_ALIGN_IN_TOP_LEFT, 8, 4);

  // Date label
  labelDate = lv_label_create(lv_scr_act(), nullptr);
  lv_obj_set_style_local_text_color(labelDate, LV_LABEL_PART_MAIN, LV_STATE_DEFAULT, lv_color_hex(0xBBBBBB));
  lv_label_set_text_static(labelDate, "");
  lv_obj_align(labelDate, lv_scr_act(), LV_ALIGN_CENTER, 0, 48);

  // Steps (bottom-left)
  labelSteps = lv_label_create(lv_scr_act(), nullptr);
  lv_obj_set_style_local_text_color(labelSteps, LV_LABEL_PART_MAIN, LV_STATE_DEFAULT, lv_color_hex(0x00FFE7));
  lv_label_set_text_static(labelSteps, "");
  lv_obj_align(labelSteps, lv_scr_act(), LV_ALIGN_IN_BOTTOM_LEFT, 8, -6);

  // Battery percent (bottom-right)
  labelBattery = lv_label_create(lv_scr_act(), nullptr);
  lv_obj_set_style_local_text_color(labelBattery, LV_LABEL_PART_MAIN, LV_STATE_DEFAULT, lv_color_hex(0xAAAAAA));
  lv_label_set_text_static(labelBattery, "");
  lv_obj_align(labelBattery, lv_scr_act(), LV_ALIGN_IN_BOTTOM_RIGHT, -8, -6);

  taskRefresh = lv_task_create(RefreshTaskCallback, LV_DISP_DEF_REFR_PERIOD, LV_TASK_PRIO_MID, this);
  Refresh();
}}

WatchFace{name}::~WatchFace{name}() {{
  lv_task_del(taskRefresh);
  lv_obj_clean(lv_scr_act());
}}

void WatchFace{name}::Refresh() {{
  statusIcons.Update();

  currentDateTime = std::chrono::time_point_cast<std::chrono::minutes>(dateTimeController.CurrentDateTime());
  if (currentDateTime.IsUpdated()) {{
    uint8_t hour = dateTimeController.Hours();
    uint8_t minute = dateTimeController.Minutes();

    if (settingsController.GetClockType() == Controllers::Settings::ClockType::H12) {{
      const char* ampm = "AM";
      if (hour == 0) {{
        hour = 12;
      }} else if (hour == 12) {{
        ampm = "PM";
      }} else if (hour > 12) {{
        hour -= 12;
        ampm = "PM";
      }}
      lv_label_set_text_static(labelAmPm, ampm);
      lv_label_set_text_fmt(labelTime, "%2d:%02d", hour, minute);
    }} else {{
      lv_label_set_text_static(labelAmPm, "");
      lv_label_set_text_fmt(labelTime, "%02d:%02d", hour, minute);
    }}
    lv_obj_align(labelTime, lv_scr_act(), LV_ALIGN_CENTER, 0, -24);

    currentDate = std::chrono::time_point_cast<std::chrono::days>(currentDateTime.Get());
    if (currentDate.IsUpdated()) {{
      lv_label_set_text_fmt(labelDate,
                            "%s %s %d",
                            dateTimeController.DayOfWeekShortToString(),
                            dateTimeController.MonthShortToString(),
                            dateTimeController.Day());
      lv_obj_align(labelDate, lv_scr_act(), LV_ALIGN_CENTER, 0, 48);
    }}
  }}

  stepCount = motionController.NbSteps();
  if (stepCount.IsUpdated()) {{
    lv_label_set_text_fmt(labelSteps, "%s %lu", Symbols::shoe, stepCount.Get());
    lv_obj_align(labelSteps, lv_scr_act(), LV_ALIGN_IN_BOTTOM_LEFT, 8, -6);
  }}

  batteryPercent = batteryController.PercentRemaining();
  if (batteryPercent.IsUpdated()) {{
    lv_label_set_text_fmt(labelBattery, "%d%%", batteryPercent.Get());
    lv_obj_align(labelBattery, lv_scr_act(), LV_ALIGN_IN_BOTTOM_RIGHT, -8, -6);
  }}
}}
"""


def validate_name(name: str) -> str:
    if not re.fullmatch(r"[A-Z][A-Za-z0-9]*", name):
        raise ValueError(
            f"Invalid watch face name '{name}'. Use PascalCase starting with an uppercase letter (e.g. 'Minimal', 'NeonClock')."
        )
    return name


def list_watchfaces() -> list[str]:
    text = APPS_H_IN.read_text(encoding="utf-8")
    m = re.search(r"enum class WatchFace : uint8_t \{(.*?)\};", text, re.S)
    if not m:
        return []
    return [line.strip().rstrip(",") for line in m.group(1).splitlines() if line.strip() and not line.strip().startswith("//")]


def create_watchface(name: str, title: str) -> None:
    validate_name(name)
    existing = list_watchfaces()
    if name in existing:
        raise ValueError(f"Watch face '{name}' is already registered.")

    header_path = SCREENS_DIR / f"WatchFace{name}.h"
    cpp_path = SCREENS_DIR / f"WatchFace{name}.cpp"
    if header_path.exists() or cpp_path.exists():
        raise FileExistsError(f"WatchFace{name}.h/.cpp already exists in {SCREENS_DIR}")

    header_path.write_text(HEADER_TEMPLATE.format(name=name, title=title), encoding="utf-8")
    cpp_path.write_text(CPP_TEMPLATE.format(name=name, title=title), encoding="utf-8")

    # 1. Register enum in Apps.h.in
    apps_h = APPS_H_IN.read_text(encoding="utf-8")
    apps_h_new = re.sub(
        r"(enum class WatchFace : uint8_t \{.*?)(\n    \};)",
        rf"\1\n      {name},\2",
        apps_h,
        count=1,
        flags=re.S,
    )
    if apps_h_new == apps_h:
        raise RuntimeError(f"Could not update {APPS_H_IN}")
    APPS_H_IN.write_text(apps_h_new, encoding="utf-8")

    # 2. Register in displayapp/apps/CMakeLists.txt
    apps_cmake = APPS_CMAKE.read_text(encoding="utf-8")
    marker = '    set(WATCHFACE_TYPES "${DEFAULT_WATCHFACE_TYPES}" CACHE STRING'
    insert_line = f'    set(DEFAULT_WATCHFACE_TYPES "${{DEFAULT_WATCHFACE_TYPES}}, WatchFace::{name}")\n'
    if marker not in apps_cmake:
        raise RuntimeError(f"Could not update {APPS_CMAKE}")
    APPS_CMAKE.write_text(apps_cmake.replace(marker, insert_line + marker, 1), encoding="utf-8")

    # 3. Include header in UserApps.h
    user_apps = USER_APPS_H.read_text(encoding="utf-8")
    inc_line = f'#include "displayapp/screens/WatchFace{name}.h"\n'
    anchor = "\nnamespace Pinetime {"
    if anchor not in user_apps:
        raise RuntimeError(f"Could not update {USER_APPS_H}")
    USER_APPS_H.write_text(user_apps.replace(anchor, "\n" + inc_line.rstrip("\n") + anchor, 1), encoding="utf-8")

    # 4. Add cpp to src/CMakeLists.txt
    src_cmake = SRC_CMAKE.read_text(encoding="utf-8")
    cmake_marker = "\n        ##\n\n        main.cpp"
    cmake_entry = f"\n        displayapp/screens/WatchFace{name}.cpp"
    if cmake_marker not in src_cmake:
        raise RuntimeError(f"Could not update {SRC_CMAKE}")
    SRC_CMAKE.write_text(src_cmake.replace(cmake_marker, cmake_entry + cmake_marker, 1), encoding="utf-8")

    # Touch InfiniSim/CMakeLists.txt and DisplayApp.cpp so Ninja/Make always pick up watch face list changes
    (ROOT / "InfiniSim" / "CMakeLists.txt").touch()
    (INFINITIME / "src" / "displayapp" / "DisplayApp.cpp").touch()

    print(f"Created and registered watch face '{name}' (display name: '{title}')!")
    print(f"  Header : {header_path}")
    print(f"  Source : {cpp_path}")
    print("\nNext steps:")
    print("  1. Preview on Mac : ./pt preview")
    print("  2. Build firmware : ./pt build")
    print("  3. Flash over BLE : ./pt flash")


def remove_watchface(name: str) -> None:
    validate_name(name)
    for path in (SCREENS_DIR / f"WatchFace{name}.h", SCREENS_DIR / f"WatchFace{name}.cpp"):
        if path.exists():
            path.unlink()

    APPS_H_IN.write_text(
        re.sub(rf"^\s*{re.escape(name)},\s*\n", "", APPS_H_IN.read_text(encoding="utf-8"), flags=re.M),
        encoding="utf-8",
    )
    APPS_CMAKE.write_text(
        re.sub(
            rf'^\s*set\(DEFAULT_WATCHFACE_TYPES "\$\{{DEFAULT_WATCHFACE_TYPES\}}, WatchFace::{re.escape(name)}"\)\n',
            "",
            APPS_CMAKE.read_text(encoding="utf-8"),
            flags=re.M,
        ),
        encoding="utf-8",
    )
    USER_APPS_H.write_text(
        re.sub(
            rf'^#include "displayapp/screens/WatchFace{re.escape(name)}\.h"\n',
            "",
            USER_APPS_H.read_text(encoding="utf-8"),
            flags=re.M,
        ),
        encoding="utf-8",
    )
    SRC_CMAKE.write_text(
        re.sub(
            rf"^\s*displayapp/screens/WatchFace{re.escape(name)}\.cpp\n",
            "",
            SRC_CMAKE.read_text(encoding="utf-8"),
            flags=re.M,
        ),
        encoding="utf-8",
    )
    (ROOT / "InfiniSim" / "CMakeLists.txt").touch()
    (INFINITIME / "src" / "displayapp" / "DisplayApp.cpp").touch()
    print(f"Removed watch face '{name}'.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Create, list, or remove custom InfiniTime watch faces.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Create and register a new watch face")
    p_new.add_argument("name", help="PascalCase C++ identifier (e.g. Neon, CleanDigital)")
    p_new.add_argument("--title", help="Label shown in watch Settings -> Watch face (defaults to name)")

    sub.add_parser("list", help="List all registered watch faces")

    p_rm = sub.add_parser("remove", help="Remove a custom watch face and unregister it")
    p_rm.add_argument("name", help="PascalCase watch face name to remove")

    args = parser.parse_args()
    try:
        if args.cmd == "list":
            for wf in list_watchfaces():
                print(f"  - {wf}")
        elif args.cmd == "new":
            create_watchface(args.name, args.title or args.name)
        elif args.cmd == "remove":
            remove_watchface(args.name)
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
