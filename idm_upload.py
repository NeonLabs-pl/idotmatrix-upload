#!/usr/bin/env python3
"""Upload an animated GIF to an iDotMatrix LED panel over Bluetooth LE.

By default the GIF is shown right away but is lost when the panel is power cycled.
With --slot N it is stored in one of the panel's saved slots, so it survives a restart,
the same way the official iDotMatrix app saves it.

Usage:
    python idm_upload.py animation.gif              # show now (temporary)
    python idm_upload.py animation.gif --slot 0     # save permanently in slot 0
    python idm_upload.py animation.gif --slot 0 --brightness 80

Make sure the phone app is closed (or Bluetooth is off on the phone): the panel accepts
only one connection at a time and is invisible to scans while the app holds it.
"""
import argparse
import asyncio
import struct
import sys
import time
import zlib

from bleak import BleakClient, BleakScanner

WRITE_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"
CHUNK = 4096
TEMPORARY = 13          # header index byte for "show now, don't save"
SLOTS = 12              # saved slots 0..11

ACK_CHUNK = bytes.fromhex("05 00 01 00 01")
ACK_DONE = bytes.fromhex("05 00 01 00 03")


def gif_packets(data: bytes, index: int) -> list[bytes]:
    """Split a GIF into 4 KiB chunks, each with the 16-byte iDotMatrix media header."""
    crc = zlib.crc32(data) & 0xFFFFFFFF
    packets = []
    for i in range(0, len(data), CHUNK):
        chunk = data[i:i + CHUNK]
        header = struct.pack(
            "<HBBBII",
            len(chunk) + 16,    # packet length, header included
            1, 0,               # media type: GIF
            2 if i else 0,      # 0 = first chunk, 2 = continuation
            len(data),          # total GIF size
            crc,                # CRC32 of the whole GIF
        ) + bytes([5, 0, index])  # 5 = carousel interval (s), 0, slot index (13 = temporary)
        packets.append(header + chunk)
    return packets


def make_unique(data: bytes) -> bytes:
    """The panel ignores a GIF whose CRC it already holds, so add a GIF comment block with
    the current time right after the NETSCAPE loop extension. The image is unchanged."""
    i = data.find(b"\x21\xff\x0bNETSCAPE2.0")
    if i < 0:
        sys.exit("The GIF has no NETSCAPE loop extension; re-save it as a looping GIF.")
    end = i + 19        # 21 ff 0b + 11-byte name + 03 01 lo hi 00
    tag = str(time.time_ns()).encode()
    return data[:end] + b"\x21\xfe" + bytes([len(tag)]) + tag + b"\x00" + data[end:]


async def find_panel(name: str | None, address: str | None, timeout: float):
    if address:
        return await BleakScanner.find_device_by_address(address, timeout=timeout)
    prefix = name or "IDM-"
    return await BleakScanner.find_device_by_filter(
        lambda d, adv: bool(adv.local_name) and adv.local_name.startswith(prefix), timeout=timeout)


async def upload(path: str, slot: int | None, brightness: int | None,
                 name: str | None, address: str | None, timeout: float) -> None:
    data = make_unique(open(path, "rb").read())
    device = await find_panel(name, address, timeout)
    if not device:
        sys.exit("No iDotMatrix panel found. Is it on, in range, and not connected to the phone app?")
    print(f"Connecting to {device.name or device.address}")

    async with BleakClient(device) as client:
        acks: asyncio.Queue[bytes] = asyncio.Queue()
        await client.start_notify(NOTIFY_UUID, lambda _, d: acks.put_nowait(bytes(d)))

        async def command(payload: bytes) -> bytes:
            await client.write_gatt_char(WRITE_UUID, payload, response=True)
            return await asyncio.wait_for(acks.get(), 15)

        # Screen on. The panel answers this too; drop the reply so later acks line up.
        await client.write_gatt_char(WRITE_UUID, bytes.fromhex("05 00 07 01 01"), response=True)
        await asyncio.sleep(1)
        while not acks.empty():
            acks.get_nowait()

        if brightness is not None:
            print("brightness:", (await command(bytes([5, 0, 4, 0x80, brightness]))).hex(" "))

        if slot is not None:
            # What the app sends before saving: slot-list mode on, then the list of slots 0..11.
            print("slot mode:", (await command(bytes.fromhex("04 00 0a 01"))).hex(" "))
            print("slot list:", (await command(bytes([0x11, 0x00, 0x02, 0x01, SLOTS, *range(SLOTS)]))).hex(" "))

        # Each chunk must be written with response AND acknowledged by the panel before the
        # next one, or the panel drops data and can hang until it is power cycled.
        packets = gif_packets(data, TEMPORARY if slot is None else slot)
        for i, packet in enumerate(packets):
            ack = await command(packet)
            want = ACK_DONE if i == len(packets) - 1 else ACK_CHUNK
            if ack != want:
                print(f"unexpected ack {ack.hex(' ')} after chunk {i + 1}/{len(packets)}, wanted {want.hex(' ')}")
            print(f"\rsent {i + 1}/{len(packets)} chunks", end="", flush=True)
        print()
        await asyncio.sleep(2)  # let the panel finish before the link drops

    where = f"saved in slot {slot}" if slot is not None else "shown (temporary)"
    print(f"Done: {len(data)} bytes, {where}.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Upload an animated GIF to an iDotMatrix panel over BLE.")
    ap.add_argument("gif", help="animated GIF sized for the panel (e.g. 32x32), looping")
    ap.add_argument("--slot", type=int, choices=range(SLOTS), metavar=f"0-{SLOTS - 1}",
                    help="save permanently in this slot (survives a power cycle)")
    ap.add_argument("--brightness", type=int, choices=range(101), metavar="0-100",
                    help="set panel brightness in percent")
    ap.add_argument("--name", help="Bluetooth name or name prefix of the panel (default: IDM-)")
    ap.add_argument("--address", help="Bluetooth address (Windows/Linux) or UUID (macOS) of the panel")
    ap.add_argument("--timeout", type=float, default=20, help="scan timeout in seconds (default: 20)")
    args = ap.parse_args()
    asyncio.run(upload(args.gif, args.slot, args.brightness, args.name, args.address, args.timeout))


if __name__ == "__main__":
    main()
