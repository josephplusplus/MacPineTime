#!/usr/bin/env python3
"""Flash an InfiniTime DFU .zip package to a PineTime over BLE (Nordic Legacy DFU).

Protocol matches InfiniTime's src/components/ble/DfuService.cpp:
  - Service        : 00001530-1212-efde-1523-785feabcd123
  - Control Point  : 00001531-1212-efde-1523-785feabcd123 (write + notify)
  - Packet         : 00001532-1212-efde-1523-785feabcd123 (write without response)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import struct
import sys
import time
import zipfile
from pathlib import Path
from bleak import BleakClient, BleakScanner

DFU_SERVICE_UUID = "00001530-1212-efde-1523-785feabcd123"
DFU_CONTROL_POINT_UUID = "00001531-1212-efde-1523-785feabcd123"
DFU_PACKET_UUID = "00001532-1212-efde-1523-785feabcd123"
BATTERY_LEVEL_UUID = "00002a19-0000-1000-8000-00805f9b34fb"

OP_START_DFU = 0x01
OP_INIT_DFU_PARAMS = 0x02
OP_RECEIVE_FIRMWARE = 0x03
OP_VALIDATE_FIRMWARE = 0x04
OP_ACTIVATE_AND_RESET = 0x05
OP_PRN_REQUEST = 0x08
OP_RESPONSE = 0x10
OP_PRN = 0x11

IMAGE_TYPE_APPLICATION = 0x04

ERROR_CODES = {
    0x01: "NoError",
    0x02: "InvalidState",
    0x03: "NotSupported",
    0x04: "DataSizeExceedsLimits",
    0x05: "CrcError",
    0x06: "OperationFailed",
}

CHUNK_SIZE = 20  # Matches DfuService.cpp dfuImage.Init(20, ...)
DEFAULT_PRN = 10  # 10 * 20 = 200 bytes, matching DfuImage::bufferSize = 200


def load_dfu_zip(zip_path: Path) -> tuple[bytes, bytes, str]:
    if not zip_path.is_file():
        raise FileNotFoundError(f"DFU zip not found: {zip_path}")

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if "manifest.json" not in names:
            raise ValueError(f"{zip_path} does not contain manifest.json (not a valid DFU zip)")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        app = manifest.get("manifest", {}).get("application")
        if not app:
            raise ValueError("manifest.json does not contain a manifest.application entry")

        bin_name = app["bin_file"]
        dat_name = app["dat_file"]
        firmware_bin = zf.read(bin_name)
        init_packet = zf.read(dat_name)
        return init_packet, firmware_bin, bin_name


async def find_pinetime(address: str | None, timeout: float) -> tuple[str, str]:
    if address:
        return address, address

    print(f"Scanning for PineTime / InfiniTime ({timeout:.0f}s)...", flush=True)
    discovered = await asyncio.wait_for(
        BleakScanner.discover(timeout=timeout, return_adv=True),
        timeout=timeout + 6.0,
    )

    matches = []
    for device, adv in discovered.values():
        name = device.name or adv.local_name or ""
        services = [u.lower() for u in (adv.service_uuids or [])]
        if "infinitime" in name.lower() or "pinetime" in name.lower() or DFU_SERVICE_UUID in services:
            matches.append((device, adv, name or "PineTime"))

    if not matches:
        raise RuntimeError(
            "No PineTime / InfiniTime device found. Wake the watch, ensure BLE is enabled, "
            "and disconnect any companion phone app."
        )

    matches.sort(key=lambda item: item[1].rssi if item[1].rssi is not None else -999, reverse=True)
    device, adv, name = matches[0]
    print(f"Found {name} [{device.address}] (RSSI={adv.rssi} dBm)", flush=True)
    return device.address, name


async def wait_notification(queue: asyncio.Queue[bytes], timeout: float, label: str) -> bytes:
    try:
        return await asyncio.wait_for(queue.get(), timeout=timeout)
    except asyncio.TimeoutError as exc:
        raise TimeoutError(f"Timed out waiting for watch response during: {label}") from exc


def expect_response(payload: bytes, expected_op: int, label: str) -> None:
    if len(payload) < 3 or payload[0] != OP_RESPONSE or payload[1] != expected_op:
        raise RuntimeError(f"Unexpected response during {label}: {payload.hex()}")
    status = payload[2]
    if status != 0x01:
        err_name = ERROR_CODES.get(status, f"Unknown(0x{status:02x})")
        raise RuntimeError(f"DFU failed during {label}: {err_name}")


async def flash_dfu(
    zip_path: Path,
    address: str | None,
    scan_timeout: float,
    prn: int,
    packet_delay: float,
    dry_run: bool,
    force: bool,
) -> int:
    init_packet, firmware_bin, bin_name = load_dfu_zip(zip_path)
    total_bytes = len(firmware_bin)
    print(f"Loaded DFU package: {zip_path.name}")
    print(f"  Binary      : {bin_name} ({total_bytes:,} bytes)")
    print(f"  Init packet : {len(init_packet)} bytes")

    if total_bytes > 475136:
        raise ValueError(f"Firmware binary ({total_bytes} bytes) exceeds InfiniTime max DFU size (475136 bytes)")

    if dry_run:
        print("Dry-run check passed (no BLE connection made).")
        return 0

    target_addr, target_name = await find_pinetime(address, scan_timeout)
    notifications: asyncio.Queue[bytes] = asyncio.Queue()

    def on_notify(_sender: object, data: bytearray) -> None:
        notifications.put_nowait(bytes(data))

    print(f"Connecting to {target_name}...", flush=True)
    async with BleakClient(target_addr, timeout=20.0) as client:
        # Battery safety check
        try:
            raw_batt = await client.read_gatt_char(BATTERY_LEVEL_UUID)
            if raw_batt:
                batt = raw_batt[0]
                print(f"Watch battery: {batt}%", flush=True)
                if batt < 20 and not force:
                    raise RuntimeError(
                        f"Watch battery is {batt}% (below 20% safety threshold). "
                        "Place your PineTime on its charger before flashing, or re-run with --force to override."
                    )
                if batt < 20:
                    print("WARNING: Battery is below 20% (--force specified). Keep watch on charger!", flush=True)
        except RuntimeError:
            raise
        except Exception:
            pass

        await client.start_notify(DFU_CONTROL_POINT_UUID, on_notify)

        # 1. Start DFU (Application)
        print("Starting DFU and erasing external flash staging area...", flush=True)
        try:
            await client.write_gatt_char(
                DFU_CONTROL_POINT_UUID,
                bytes([OP_START_DFU, IMAGE_TYPE_APPLICATION]),
                response=True,
            )
        except Exception as exc:
            raise RuntimeError(
                f"Watch rejected Start DFU ({exc}). Check Settings -> Firmware/BLE -> OTA/DFU is enabled on the watch."
            ) from exc

        size_packet = struct.pack("<III", 0, 0, total_bytes)
        await client.write_gatt_char(DFU_PACKET_UUID, size_packet, response=False)

        resp = await wait_notification(notifications, timeout=30.0, label="Start DFU / Flash Erase")
        expect_response(resp, OP_START_DFU, "Start DFU")

        # 2. Send Init Packet
        print("Sending DFU init parameters...", flush=True)
        await client.write_gatt_char(
            DFU_CONTROL_POINT_UUID,
            bytes([OP_INIT_DFU_PARAMS, 0x00]),
            response=True,
        )
        await client.write_gatt_char(DFU_PACKET_UUID, init_packet, response=False)
        await client.write_gatt_char(
            DFU_CONTROL_POINT_UUID,
            bytes([OP_INIT_DFU_PARAMS, 0x01]),
            response=True,
        )
        resp = await wait_notification(notifications, timeout=15.0, label="Init DFU Parameters")
        expect_response(resp, OP_INIT_DFU_PARAMS, "Init DFU Parameters")

        # 3. Configure Packet Receipt Notification (PRN)
        await client.write_gatt_char(
            DFU_CONTROL_POINT_UUID,
            struct.pack("<BH", OP_PRN_REQUEST, prn),
            response=True,
        )

        # 4. Stream Firmware Image in 20-byte chunks
        print(f"Transferring firmware ({total_bytes:,} bytes, PRN={prn})...", flush=True)
        await client.write_gatt_char(
            DFU_CONTROL_POINT_UUID,
            bytes([OP_RECEIVE_FIRMWARE]),
            response=True,
        )

        start_time = time.monotonic()
        packets_sent = 0
        bytes_sent = 0
        last_print = 0.0

        for offset in range(0, total_bytes, CHUNK_SIZE):
            chunk = firmware_bin[offset : offset + CHUNK_SIZE]
            await client.write_gatt_char(DFU_PACKET_UUID, chunk, response=False)
            packets_sent += 1
            bytes_sent += len(chunk)

            if packet_delay > 0:
                await asyncio.sleep(packet_delay)

            if prn > 0 and (packets_sent % prn == 0) and bytes_sent < total_bytes:
                prn_pkt = await wait_notification(notifications, timeout=15.0, label=f"PRN at {bytes_sent} bytes")
                if len(prn_pkt) == 5 and prn_pkt[0] == OP_PRN:
                    ack_bytes = struct.unpack("<I", prn_pkt[1:5])[0]
                    if ack_bytes != bytes_sent:
                        raise RuntimeError(
                            f"Byte count mismatch during transfer: sent {bytes_sent}, watch acked {ack_bytes}"
                        )
                else:
                    raise RuntimeError(f"Expected PRN notification, got: {prn_pkt.hex()}")

                now = time.monotonic()
                if now - last_print >= 0.4 or bytes_sent == total_bytes:
                    pct = (bytes_sent / total_bytes) * 100.0
                    rate = bytes_sent / max(now - start_time, 0.001) / 1024.0
                    print(f"\r  {pct:5.1f}%  ({bytes_sent:,}/{total_bytes:,} bytes, {rate:.1f} KiB/s)", end="", flush=True)
                    last_print = now

        print(f"\r  100.0%  ({total_bytes:,}/{total_bytes:,} bytes)                    ", flush=True)

        resp = await wait_notification(notifications, timeout=20.0, label="Firmware Transfer Complete")
        expect_response(resp, OP_RECEIVE_FIRMWARE, "Receive Firmware Image")

        # 5. Validate CRC on watch
        print("Validating firmware CRC on watch...", flush=True)
        await client.write_gatt_char(
            DFU_CONTROL_POINT_UUID,
            bytes([OP_VALIDATE_FIRMWARE]),
            response=True,
        )
        resp = await wait_notification(notifications, timeout=20.0, label="Validate Firmware")
        expect_response(resp, OP_VALIDATE_FIRMWARE, "Validate Firmware")

        # 6. Activate and Reset
        print("CRC valid! Activating new firmware and rebooting PineTime...", flush=True)
        try:
            await client.write_gatt_char(
                DFU_CONTROL_POINT_UUID,
                bytes([OP_ACTIVATE_AND_RESET]),
                response=True,
            )
        except Exception:
            # Watch immediately reboots and drops BLE connection
            pass

    elapsed = time.monotonic() - start_time
    print(f"\nDone in {elapsed:.1f}s!")
    print("Your PineTime is rebooting into the new firmware.")
    print("Once you've verified it works, tap 'Validate' on the watch (Settings -> Firmware)")
    print("so MCUBoot keeps it permanently. (Rebooting before validating rolls back safely.)")
    return 0


def find_latest_dfu_zip(search_dir: Path) -> Path | None:
    candidates = sorted(
        search_dir.glob("pinetime-mcuboot-app-dfu-*.zip"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else None


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    default_out = root / "InfiniSim" / "InfiniTime" / "build" / "output"

    parser = argparse.ArgumentParser(description="Flash InfiniTime DFU .zip to PineTime over BLE.")
    parser.add_argument(
        "dfu_zip",
        nargs="?",
        type=Path,
        help="Path to pinetime-mcuboot-app-dfu-*.zip (defaults to latest built DFU zip)",
    )
    parser.add_argument("--address", help="BLE device UUID/address (auto-scans for InfiniTime if omitted)")
    parser.add_argument("--scan-timeout", type=float, default=8.0, help="BLE scan timeout in seconds (default: 8)")
    parser.add_argument("--prn", type=int, default=DEFAULT_PRN, help=f"Packets per receipt notification (default: {DEFAULT_PRN})")
    parser.add_argument("--packet-delay", type=float, default=0.005, help="Delay between 20-byte packets in seconds (default: 0.005)")
    parser.add_argument("--dry-run", action="store_true", help="Validate DFU zip structure without connecting over BLE")
    parser.add_argument("--force", action="store_true", help="Flash even if watch battery is below 20%%")
    args = parser.parse_args()

    zip_path = args.dfu_zip
    if zip_path is None:
        zip_path = find_latest_dfu_zip(default_out)
        if zip_path is None:
            print(
                f"No built DFU zip found in {default_out}.\n"
                "Run './pt build' first, or pass a path to a DFU .zip file.",
                file=sys.stderr,
            )
            return 1

    try:
        return asyncio.run(
            flash_dfu(
                zip_path=zip_path,
                address=args.address,
                scan_timeout=args.scan_timeout,
                prn=args.prn,
                packet_delay=args.packet_delay,
                dry_run=args.dry_run,
                force=args.force,
            )
        )
    except KeyboardInterrupt:
        print("\nAborted by user.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
