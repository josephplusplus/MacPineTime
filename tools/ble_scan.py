#!/usr/bin/env python3
"""Scan for PineTime / InfiniTime devices over BLE on macOS and inspect device info."""

from __future__ import annotations

import argparse
import asyncio
import sys
from bleak import BleakClient, BleakScanner

DFU_SERVICE_UUID = "00001530-1212-efde-1523-785feabcd123"
BATTERY_LEVEL_UUID = "00002a19-0000-1000-8000-00805f9b34fb"
MANUFACTURER_UUID = "00002a29-0000-1000-8000-00805f9b34fb"
MODEL_UUID = "00002a24-0000-1000-8000-00805f9b34fb"
FIRMWARE_REV_UUID = "00002a26-0000-1000-8000-00805f9b34fb"
HARDWARE_REV_UUID = "00002a27-0000-1000-8000-00805f9b34fb"
SOFTWARE_REV_UUID = "00002a28-0000-1000-8000-00805f9b34fb"


async def read_text_char(client: BleakClient, uuid: str) -> str | None:
    try:
        raw = await client.read_gatt_char(uuid)
        return raw.decode("utf-8", errors="replace").strip("\x00 ")
    except Exception:
        return None


async def inspect_device(address: str, name: str) -> None:
    print(f"\nInspecting {name} ({address})...")
    async with BleakClient(address, timeout=15.0) as client:
        has_dfu = False
        for service in client.services:
            if service.uuid.lower() == DFU_SERVICE_UUID:
                has_dfu = True

        manufacturer = await read_text_char(client, MANUFACTURER_UUID)
        model = await read_text_char(client, MODEL_UUID)
        firmware = await read_text_char(client, FIRMWARE_REV_UUID)
        hardware = await read_text_char(client, HARDWARE_REV_UUID)
        software = await read_text_char(client, SOFTWARE_REV_UUID)

        battery = None
        try:
            raw_batt = await client.read_gatt_char(BATTERY_LEVEL_UUID)
            if raw_batt:
                battery = f"{raw_batt[0]}%"
        except Exception:
            pass

        print(f"  Manufacturer : {manufacturer or 'n/a'}")
        print(f"  Model        : {model or 'n/a'}")
        print(f"  Firmware     : {firmware or 'n/a'}")
        print(f"  Hardware     : {hardware or 'n/a'}")
        print(f"  Software     : {software or 'n/a'}")
        print(f"  Battery      : {battery or 'n/a'}")
        print(f"  DFU OTA Ready: {'YES' if has_dfu else 'NO (0x1530 service not found)'}")


async def scan(timeout: float, show_all: bool, inspect: bool) -> int:
    print(f"Scanning for BLE devices ({timeout:.0f}s)...", flush=True)
    try:
        discovered = await asyncio.wait_for(
            BleakScanner.discover(timeout=timeout, return_adv=True),
            timeout=timeout + 6.0,
        )
    except asyncio.TimeoutError:
        print(
            "\nBLE scan timed out waiting for macOS CoreBluetooth.",
            file=sys.stderr,
        )
        print(
            "This usually means your terminal/app needs Bluetooth permission:\n"
            "  System Settings -> Privacy & Security -> Bluetooth\n"
            "Or run this script directly from Terminal.app / iTerm2.",
            file=sys.stderr,
        )
        return 1

    matches = []
    others = []

    for device, adv in discovered.values():
        name = device.name or adv.local_name or ""
        service_uuids = [u.lower() for u in (adv.service_uuids or [])]
        is_pinetime = (
            "infinitime" in name.lower()
            or "pinetime" in name.lower()
            or DFU_SERVICE_UUID in service_uuids
        )
        entry = (device, adv, name, is_pinetime)
        if is_pinetime:
            matches.append(entry)
        else:
            others.append(entry)

    matches.sort(key=lambda item: item[1].rssi if item[1].rssi is not None else -999, reverse=True)
    others.sort(key=lambda item: item[1].rssi if item[1].rssi is not None else -999, reverse=True)

    if matches:
        print(f"\nFound {len(matches)} PineTime / InfiniTime device(s):")
        for device, adv, name, _ in matches:
            print(f"  - {name or '<unnamed>'}  [{device.address}]  RSSI={adv.rssi} dBm")
        if inspect:
            for device, _, name, _ in matches:
                try:
                    await inspect_device(device.address, name or "<unnamed>")
                except Exception as exc:
                    print(f"  Could not inspect {device.address}: {exc}")
    else:
        print("\nNo PineTime / InfiniTime devices found.")
        print("Tip: Wake the watch screen and make sure Bluetooth is enabled in InfiniTime settings,")
        print("     and disconnect any phone companion app currently paired to it.")

    if show_all:
        print(f"\nOther BLE devices ({len(others)}):")
        for device, adv, name, _ in others:
            if name or adv.service_uuids:
                print(
                    f"  - {name or '<unnamed>'}  [{device.address}]  RSSI={adv.rssi} dBm"
                    + (f"  services={adv.service_uuids}" if adv.service_uuids else "")
                )

    return 0 if matches else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan for PineTime / InfiniTime BLE devices.")
    parser.add_argument("--timeout", type=float, default=6.0, help="Scan duration in seconds (default: 6)")
    parser.add_argument("--all", action="store_true", help="Also list other nearby named BLE devices")
    parser.add_argument("--no-inspect", action="store_true", help="Skip connecting to read firmware/battery info")
    args = parser.parse_args()

    try:
        return asyncio.run(scan(timeout=args.timeout, show_all=args.all, inspect=not args.no_inspect))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"BLE scan error: {exc}", file=sys.stderr)
        print(
            "Check System Settings -> Privacy & Security -> Bluetooth for terminal access.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
